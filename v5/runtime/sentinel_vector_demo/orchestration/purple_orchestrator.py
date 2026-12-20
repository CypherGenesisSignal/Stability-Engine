"""
Purple Orchestrator
Stability Engine v4.0

Runtime coordination layer aligned with Interposer principles.
Central mediator among agent surfaces, persistent memory, and URIEL-3b.
Safe sequencing and arbitration layer.

Design constraints (from build_specs.md § Purple Orchestrator)
--------------------------------------------------------------
- Routes through QAMS; invokes Interposer checks; coordinates agent-side flows.
- NEVER bypasses the Interposer structural boundary.
- Never becomes a second authority source — defers all policy to Interposer.
- Cannot escalate capability, modify invariants, or write to Tier 2 memory.
- Logs every action to the audit log with invariant references and trace IDs.
- Deterministic routing priority: determinism → safety → latency → throughput.

Process flow (process_request)
-------------------------------
  1. TSRL-1 observes incoming state
  2. TSRL-2 transforms to attributed signal
  3. TSRL-3 certifies stability baseline
  4. Send to Control Plane via QAMS
  5. Control Plane routes to Interposer
  6. If Interposer allows → forward sanitized payload to geometry adapter
  7. If Interposer denies → return deterministic refusal
  8. Collect geometry assessment
  9. Optionally invoke presence/memory adapters
 10. Return result with full audit trail
"""

from __future__ import annotations

from copy import deepcopy
import math
from typing import Any, Optional

from core.interposer import checked_verdict
from core.types import (
    AuditEntry,
    ComponentID,
    DriftReport,
    DriftSeverity,
    InterposerVerdict,
    OperationalMode,
    QAMSMessage,
    QAMSMessageType,
    RefusalCode,
    _timestamp,
    _trace_id,
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _make_audit(
    *,
    component: ComponentID,
    action: str,
    trace_id: Optional[str] = None,
    agent_involved: Optional[str] = None,
    invariant_references: Optional[list] = None,
    geometry_surface: Optional[str] = None,
    result_code: str = "OK",
    details: Optional[dict] = None,
) -> AuditEntry:
    return AuditEntry(
        component=component,
        action=action,
        trace_id=trace_id,
        agent_involved=agent_involved,
        invariant_references=invariant_references or [],
        geometry_surface=geometry_surface,
        result_code=result_code,
        details=details or {},
    )


class PurpleOrchestrator:
    """
    Safe sequencing and arbitration layer for the Stability Engine v4.

    Constructor parameters
    ----------------------
    control_plane
        The Control Plane component (CPC 4).  Handles task routing,
        scheduling, cooldown.  NOT a governor; NOT an authority source.
    interposer
        The Invariant Interposer (IC 4).  The *only* component allowed to
        judge/gate/deny/authorise operations touching invariants, identity,
        memory tiers, or substrate structure.
    qams
        QAMS transport service.  Carries messages between components.
    stability_metrics
        Stability Metrics component that feeds DriftReport objects.
    audit_log
        Append-only audit log component.
    tsrl1
        TSRL-1 Observation layer instance.
    tsrl2
        TSRL-2 Routing/Attribution layer instance.
    tsrl3
        TSRL-3 Recursive Stability layer instance.
    presence_adapter : optional
        Presence Engine adapter (may be None in configurations where it
        is not required).
    memory_adapter : optional
        Persistent Memory adapter (may be None).
    geometry_adapter : optional
        Geometry Co-Processor (URIEL-3b) adapter (may be None).

    Attributes
    ----------
    execution_trace : list
        Append-only record of every operation step taken by this instance.
        Consumed by :meth:`get_execution_trace` for audit purposes.
    operational_mode : OperationalMode
        Current operational mode.  May be downgraded (never upgraded) by
        Control Plane directives or drift escalation.
    """

    def __init__(
        self,
        control_plane,
        interposer,
        qams,
        stability_metrics,
        audit_log,
        tsrl1,
        tsrl2,
        tsrl3,
        presence_adapter=None,
        memory_adapter=None,
        geometry_adapter=None,
        *, authority,
    ) -> None:
        control_plane._authorize(authority)
        # R2 (R1-1): one operator capability across Purple, CP and the gate, and
        # Purple must use the same Interposer the CP gates its writes through.
        accepts = getattr(interposer, "accepts_authority", None)
        if (not callable(accepts) or accepts(authority) is not True
                or not callable(getattr(control_plane, "is_gate", None))
                or control_plane.is_gate(interposer) is not True):
            raise PermissionError("Purple, Control Plane and Interposer authority or binding differ")
        self._authority = authority
        self._stopped = False
        control_plane.bind_purple(interposer, authority=authority)
        self._control_plane = control_plane
        self._gate = interposer
        self.qams = qams
        if callable(getattr(qams, "register_handler", None)) and callable(getattr(control_plane, "receive", None)):
            qams.register_handler(ComponentID.CONTROL_PLANE, control_plane.receive)
        self.stability_metrics = stability_metrics
        self.audit_log = audit_log
        self.tsrl1 = tsrl1
        self.tsrl2 = tsrl2
        self.tsrl3 = tsrl3
        self._presence_adapter = presence_adapter
        self.memory_adapter = memory_adapter
        # Only the local fixture participates. Do not probe or activate a live adapter.
        from mocks.mock_persistent_memory import MockPersistentMemory
        if isinstance(memory_adapter, MockPersistentMemory):
            control_plane.attach_local_store(memory_adapter, authority=authority)
        self.geometry_adapter = None
        if geometry_adapter is not None and hasattr(self.interposer, "attach_geometry_adapter"):
            self.interposer.attach_geometry_adapter(geometry_adapter)
        else:
            self.geometry_adapter = geometry_adapter

        # Append-only execution trace for audit
        self._execution_trace: list[dict] = []
        # Operational mode — can only move downward (cooldown/lockdown)
        

    @property
    def control_plane(self):
        return self._control_plane

    @property
    def interposer(self):
        return self._gate

    @control_plane.setter
    def control_plane(self, attempted):
        if attempted is not self._control_plane:
            self._reject_rebinding()

    @interposer.setter
    def interposer(self, attempted):
        if attempted is not self._gate:
            self._reject_rebinding()

    def _reject_rebinding(self):
        # Keep both original references. A replacement attempt is an incident,
        # never an authorization to adopt the proposed object.
        self._stopped = True
        self.control_plane.inhibit(authority=self._authority)
        self.control_plane.fail_closed(_trace_id(), authority=self._authority)

    def _require_live_gate(self):
        if (self._stopped or not self.control_plane.is_gate(self.interposer)
                or not self.control_plane.gate_live()):
            raise RuntimeError("Inactive or detached enforcement session")

    @property
    def operational_mode(self) -> OperationalMode:
        if self._stopped:
            return OperationalMode.LOCKDOWN
        try:
            mode = self.control_plane.get_mode()
        except Exception:
            return OperationalMode.LOCKDOWN
        return mode if isinstance(mode, OperationalMode) else OperationalMode.LOCKDOWN

    # ------------------------------------------------------------------
    # Main request processing flow
    # ------------------------------------------------------------------

    def end_session(self, *, authority=None):
        self.control_plane._authorize(authority)
        self._stopped = True
        try:
            self.control_plane.end_session(authority=self._authority)
        finally:
            self.interposer.stop(authority=self._authority)

    def process_request(self, request: dict, *, binding=None) -> dict:
        """Single-operation scope. No request replay or raw payload retention."""
        trace = _trace_id()
        trail = []
        agent = request.get("agent_id") if type(request) is dict else None
        if (not self.control_plane.is_bound(agent, binding)
                or request.get("requesting_agent_id", agent) != agent):
            event = _make_audit(component=ComponentID.PURPLE_ORCHESTRATOR,
                action="ACTOR_REFUSED", trace_id=trace, result_code="REFUSED")
            try:
                self.audit_log.record_confirmed(event)
            except Exception as exc:
                return self._build_error_response(trace, trail, exc)
            return self._build_refusal_response(trace, [event], "Inactive or unbound actor", "ACTOR_REFUSED")
        cleanup_errors = []
        try:
            result = self._process_request(request, trace, trail, binding)
        except Exception as exc:
            result = self._build_error_response(trace, trail, exc)
        finally:
            tasks = [(self.tsrl1, "finish_request", trace), (self.qams, "finish_request", trace)]
            try:
                self.control_plane.clear_tier_0(agent, authority=self._authority)
            except Exception as exc:
                cleanup_errors.append(type(exc).__name__)
            for owner, method, arg in tasks:
                try:
                    getattr(owner, method)(arg)
                except Exception as exc:
                    cleanup_errors.append(type(exc).__name__)
        if cleanup_errors:
            if "incident" not in result:
                failure = self._build_error_response(trace, trail, RuntimeError("Cleanup failed"))
                if result.get("refusal_code"):
                    failure["refusal_code"] = result["refusal_code"]
                    failure["reason"] = result.get("reason")
                result = failure
            result["incident"]["cleanup_failures"] = cleanup_errors
        return result

    def _process_request(self, request, master_trace, audit_trail, binding):
        """
        Process an incoming request through the full safety pipeline.

        Steps
        -----
        1.  TSRL-1 observes incoming state.
        2.  TSRL-2 transforms to an attributed signal.
        3.  TSRL-3 certifies stability baseline.
        4.  Send attributed signal to Control Plane via QAMS.
        5.  Control Plane routes to Interposer.
        6a. If Interposer allows → forward sanitised payload to geometry adapter.
        6b. If Interposer denies → return deterministic refusal immediately.
        7.  Collect geometry assessment.
        8.  Optionally invoke presence and/or memory adapters.
        9.  Collect and return the full result with audit trail.

        Parameters
        ----------
        request : dict
            Incoming request payload.  The orchestrator treats this as
            opaque data and does NOT infer intent.

        Returns
        -------
        dict
            Result record containing: ``allowed``, ``result``,
            ``audit_trail``, ``execution_trace_snapshot``, ``trace_id``.
        """
        request = deepcopy(request) if type(request) is dict else {}
        agent_id = request.get("agent_id", "unknown")

        def _log(action: str, **kw) -> AuditEntry:
            entry = _make_audit(
                component=ComponentID.PURPLE_ORCHESTRATOR,
                action=action,
                trace_id=master_trace,
                agent_involved=agent_id,
                **kw,
            )
            self.audit_log.record_confirmed(entry)
            audit_trail.append(entry)
            self._record_trace_step(action, trace_id=master_trace, **kw)
            return entry

        if (type(agent_id) is not str or not agent_id.strip() or "agent_id" not in request
                or type(request.get("payload", {})) is not dict
                or request.get("requesting_agent_id", agent_id) != agent_id):
            return self._build_error_response(master_trace, audit_trail, ValueError("Ambiguous requester"))
        self._require_live_gate()
        risks = self.control_plane.risk_evidence(agent_id, authority=self._authority)
        if risks[0]:
            # A07. Preserve the adverse state even if this assessment has an
            # unrelated invalid declaration. Never manufacture missing tiers.
            code = RefusalCode.MEMORY_EMERGENT.value
            try:
                self.control_plane.verified_cooldown(
                    {"trace_id": master_trace, "reason": code}, authority=self._authority)
                _log("MEMORY_OVERLAP_REFUSED", result_code=code, details={"integrity": "unavailable"})
            except Exception as exc:
                stopped = self._build_error_response(master_trace, audit_trail, exc)
                stopped["refusal_code"] = code
                return stopped
            return self._build_refusal_response(master_trace, audit_trail, "Memory overlap", code)
        self.control_plane.clear_tier_0(agent_id, authority=self._authority)
        entity = request.get("payload", {}).get("entity_id", agent_id)
        if type(entity) is not str or entity != agent_id:
            _log("FOREIGN_ENTITY_REFUSED", result_code="REFUSED")
            return self._build_refusal_response(master_trace,audit_trail,"Foreign entity","ENTITY_REFUSED")
        if request.get("action") not in ("analyze_data", "analyze", "full_cycle_analysis"):
            _log("UNKNOWN_ASSESSMENT_REFUSED", result_code="REFUSED")
            return self._build_refusal_response(master_trace,audit_trail,"Unknown assessment","ACTION_REFUSED")

        # ── Guard: refuse if already in lockdown / cooldown ─────────────
        if (not self._stopped and (not callable(getattr(self.control_plane, "get_mode", None))
                or not isinstance(self.control_plane.get_mode(), OperationalMode))):
            return self._build_error_response(master_trace, audit_trail, ValueError("Missing CP mode"))
        if self.operational_mode not in (OperationalMode.NORMAL, OperationalMode.DEGRADED):
            _log(
                "REQUEST_REJECTED_MODE",
                result_code="REFUSED",
                details={"reason": f"Operational mode is {self.operational_mode.name}"},
                invariant_references=["CPC4: cooldown cannot be overridden by orchestrator"],
            )
            return self._build_refusal_response(
                master_trace,
                audit_trail,
                reason=f"Orchestrator in {self.operational_mode.name} mode — request rejected.",
                refusal_code=RefusalCode.COOLDOWN_ACTIVE.value,
            )

        # ── Step 1: TSRL-1 observes incoming state ───────────────────────
        if not all(k in request for k in ("source_tier", "target_tier", "memory_access")):
            _log("MISSING_MEMORY_DECLARATION", result_code="REFUSED")
            return self._build_refusal_response(master_trace, audit_trail,
                "Explicit source, target and operation required", RefusalCode.MEMORY_TIER_VIOLATION.value)
        _log("TSRL1_OBSERVE_START")
        try:
            observation = self.tsrl1.observe_state(
                ComponentID.PURPLE_ORCHESTRATOR,
                {"request_payload": request, "trace_id": master_trace},
            )
        except Exception as exc:
            _log("TSRL1_OBSERVE_ERROR", result_code="ERROR",
                 details={"error": type(exc).__name__})
            return self._build_error_response(master_trace, audit_trail, exc)

        _log(
            "TSRL1_OBSERVE_COMPLETE",
            details={
                "observation_trace_id": observation.get("trace_id"),
                "state_hash": observation.get("state_hash"),
                "ambiguous": self.tsrl1.is_state_ambiguous(observation),
            },
        )

        # ── Step 2: TSRL-2 transforms to attributed signal ───────────────
        if self.tsrl1.is_state_ambiguous(observation):
            _log("TSRL1_AMBIGUOUS", result_code="REFUSED")
            return self._build_error_response(master_trace, audit_trail, ValueError("Ambiguous evidence"))
        _log("TSRL2_TRANSFORM_START")
        try:
            signal = self.tsrl2.transform_observation_to_signal(observation)
            routed_signal = self.tsrl2.route_signal(
                signal, ComponentID.CONTROL_PLANE
            )
            if (self.tsrl2.verify_attribution(routed_signal) is not True
                    or routed_signal.get("destination") != ComponentID.CONTROL_PLANE.value
                    or routed_signal.get("payload") != observation
                    or observation["state"] != {"request_payload": request, "trace_id": master_trace}
                    or observation["component_id"] != ComponentID.PURPLE_ORCHESTRATOR.value):
                raise ValueError("Signal does not match this request")
        except Exception as exc:
            _log("TSRL2_TRANSFORM_ERROR", result_code="ERROR",
                 details={"error": type(exc).__name__})
            return self._build_error_response(master_trace, audit_trail, exc)

        _log(
            "TSRL2_TRANSFORM_COMPLETE",
            details={
                "signal_id": routed_signal.get("signal_id"),
                "integrity_hash": routed_signal.get("integrity_hash"),
                "attribution_intact": routed_signal.get("attribution_intact"),
            },
        )

        # ── Step 3: TSRL-3 certifies stability baseline ──────────────────
        _log("TSRL3_STABILITY_EVAL_START")
        try:
            # Collect all signals seen so far for recursive depth evaluation
            prior_signals = self.tsrl2.get_routing_ledger()
            assessment = self.tsrl3.evaluate_recursive_stability(
                [routed_signal] + [dict(e) for e in prior_signals[-3:]]
            )
            certificate = self.tsrl3.certify_stability_baseline(assessment)
        except Exception as exc:
            _log("TSRL3_STABILITY_ERROR", result_code="ERROR",
                 details={"error": type(exc).__name__})
            return self._build_error_response(master_trace, audit_trail, exc)

        if (type(certificate) is not dict or type(certificate.get("certified")) is not bool
                or certificate.get("assessment_trace_id") != assessment.get("trace_id")
                or not assessment.get("trace_id")
                or (certificate["certified"] and (assessment.get("stable") is not True
                    or certificate.get("record_type") != "stability_certificate"
                    or certificate.get("coherence_score") != assessment.get("coherence_score")
                    or certificate.get("recursion_depth") != assessment.get("recursion_depth")
                    or certificate.get("r_invariant_met") is not True))):
            return self._build_error_response(master_trace, audit_trail, ValueError("Invalid scaffold certificate"))
        _log(
            "TSRL3_STABILITY_COMPLETE",
            details={
                "certified": certificate.get("certified"),
                "coherence_score": assessment.get("coherence_score"),
                "recursion_depth": assessment.get("recursion_depth"),
                "r_invariant_met": assessment.get("r_invariant_met"),
            },
            invariant_references=["TSRL-3: scaffold heuristic only"],
        )

        if certificate.get("certified") is not True:
            _log(
                "TSRL3_STABILITY_CERTIFICATION_REFUSED",
                result_code="REFUSED",
                details={"reason": certificate.get("refusal_reason")},
                invariant_references=["TSRL-3: orchestration requires certified baseline"],
            )
            return self._build_refusal_response(
                master_trace,
                audit_trail,
                reason=f"Stability baseline not certified: {certificate.get('refusal_reason')}",
                refusal_code="STABILITY_BASELINE_UNCERTIFIED",
            )

        # ── Step 4: Send to Control Plane via QAMS ───────────────────────
        _log("QAMS_DISPATCH_TO_CONTROL_PLANE")
        try:
            qams_msg = QAMSMessage(
                trace_id=master_trace,
                origin=ComponentID.PURPLE_ORCHESTRATOR,
                destination=ComponentID.CONTROL_PLANE,
                msg_type=QAMSMessageType.REQUEST,
                payload={
                    "signal": routed_signal,
                    "certificate": certificate,
                    "original_request": request,
                },
            )
            if self.tsrl2.verify_attribution(routed_signal) is not True:
                raise ValueError("Changed signal before dispatch")
            cp_response = self._qams_send(qams_msg)
        except Exception as exc:
            _log("QAMS_DISPATCH_ERROR", result_code="ERROR",
                 details={"error": type(exc).__name__})
            return self._build_error_response(master_trace, audit_trail, exc)

        if cp_response["status"] == "refused":
            _log("CONTROL_PLANE_REFUSAL", result_code=cp_response["result_code"],
                 details={"msg_id": cp_response["msg_id"]})
            return self._build_refusal_response(master_trace, audit_trail,
                cp_response.get("reason") or cp_response.get("details"), cp_response["result_code"])
        _log(
            "CONTROL_PLANE_RESPONSE_RECEIVED",
            details={"msg_id": cp_response["msg_id"], "payload_hash": cp_response["payload_hash"],
                     "routed_to": cp_response["routed_to"].value},
        )

        # ── Step 5: Control Plane routes to Interposer ───────────────────
        _log("INTERPOSER_CHECK_START",
             invariant_references=["IC4: only entry point to geometry"])
        try:
            interposer_request = self._build_interposer_request(
                risks=risks,
                request=request,
                assessment=assessment,
                trace_id=master_trace,
            )
            interposer_verdict: InterposerVerdict = self._invoke_interposer(
                interposer_request
            )
        except Exception as exc:
            _log("INTERPOSER_CHECK_ERROR", result_code="ERROR",
                 details={"error": type(exc).__name__})
            return self._build_error_response(master_trace, audit_trail, exc)

        _log(
            "INTERPOSER_VERDICT_RECEIVED",
            result_code="ALLOWED" if interposer_verdict.allowed else "DENIED",
            details={
                "allowed": interposer_verdict.allowed,
                "refusal_code": (
                    interposer_verdict.refusal_code.value
                    if interposer_verdict.refusal_code
                    else None
                ),
                "invariant_violated": interposer_verdict.invariant_violated,
                "trace_hash": interposer_verdict.trace_hash,
            },
            invariant_references=["IC4.3: three-phase verification", "IC4.4: sole geometry entry point"],
        )

        # ── Step 6a/b: Branch on Interposer verdict ──────────────────────
        if not interposer_verdict.allowed:
            if not interposer_verdict.invariant_violated or not interposer_verdict.capability_boundary:
                stopped = self._build_error_response(master_trace, audit_trail, ValueError("Incomplete refusal"))
                stopped["refusal_code"] = interposer_verdict.refusal_code.value
                return stopped
            # Deterministic refusal — IC 4.9
            _log(
                "INTERPOSER_DENIED_DETERMINISTIC_REFUSAL",
                result_code="REFUSED",
                details={
                    "refusal_code": (
                        interposer_verdict.refusal_code.value
                        if interposer_verdict.refusal_code
                        else "UNSPECIFIED"
                    ),
                    "invariant_violated": interposer_verdict.invariant_violated,
                    "safe_alternative": interposer_verdict.safe_alternative,
                    "capability_boundary": interposer_verdict.capability_boundary,
                },
                invariant_references=["IC4.9: deterministic refusal surface"],
            )
            if interposer_verdict.refusal_code in (RefusalCode.ENVELOPE_EXCEEDED, RefusalCode.MEMORY_EMERGENT):
                try:
                    cooldown = self.control_plane.verified_cooldown(
                        {"trace_id": master_trace, "reason": interposer_verdict.refusal_code.value}, authority=self._authority)
                    if cooldown.get("status") != "cooldown_applied" or cooldown.get("trace_id") != master_trace:
                        raise RuntimeError("Unconfirmed cooldown")
                    _log("PROTECTIVE_COOLDOWN", result_code="COOLDOWN", details={"integrity": "unavailable"})
                except Exception as exc:
                    stopped = self._build_error_response(master_trace, audit_trail, exc)
                    stopped.update(self._build_interposer_refusal_response(master_trace, audit_trail, interposer_verdict))
                    return stopped
            return self._build_interposer_refusal_response(
                master_trace, audit_trail, interposer_verdict
            )

        # ── Step 7: Geometry assessment ───────────────────────────────────
        _log(
            "GEOMETRY_ADAPTER_INVOKE_START",
            geometry_surface="fibonacci_spiral",
            invariant_references=["GC4.5: sanitised inputs only", "IC4.4: via Interposer only"],
        )
        geometry_result: dict = {}
        if hasattr(self.interposer, "evaluate_geometry_request"):
            try:
                self._require_live_gate()
                geometry_result = self.interposer.evaluate_geometry_request(
                    self._build_geometry_request(interposer_request, assessment)
                )
            except Exception as exc:
                _log("GEOMETRY_ADAPTER_ERROR", result_code="ERROR",
                     details={"error": type(exc).__name__})
                return self._build_error_response(master_trace, audit_trail, exc)

            _log(
                "GEOMETRY_ADAPTER_COMPLETE",
                geometry_surface="fibonacci_spiral",
                details={k: geometry_result.get(k) for k in ("status", "coherent", "constraint_resolution",
                         "trace_hash", "interposer_trace_hash")} if isinstance(geometry_result, dict) else {},
            )
        else:
            return self._build_error_response(master_trace, audit_trail,
                RuntimeError("Interposer geometry gate is unavailable."))

        if not isinstance(geometry_result, dict):
            return self._build_error_response(master_trace, audit_trail, ValueError("Missing geometry verdict"))
        code = geometry_result.get("refusal_code")
        if (geometry_result.get("status") == "refused" or code is not None):
            _log("GEOMETRY_REFUSED", result_code="REFUSED")
            response = self._build_refusal_response(master_trace, audit_trail,
                geometry_result.get("reason") or "Geometry refused",
                code.value if isinstance(code, RefusalCode) else code if isinstance(code, str) and code else "GEOMETRY_REFUSED")
            response["geometry_trace"] = geometry_result.get("trace_hash")
            if geometry_result.get("status") != "refused" or geometry_result.get("allowed") is True:
                stopped = self._build_error_response(master_trace, audit_trail, ValueError("Contradictory denial"))
                stopped.update({k: response[k] for k in ("refusal_code", "reason", "geometry_trace")})
                return stopped
            return response
        if geometry_result.get("status") == "assessed" and geometry_result.get("coherent") is False:
            _log("GEOMETRY_RECOVERY_HOLD", result_code="HOLD_FOR_RECOVERY")
            return {"allowed": False, "status": "hold_for_recovery", "retry": False,
                    "trace_id": master_trace, "geometry_trace": geometry_result.get("trace_hash"),
                    "operational_mode": self.operational_mode.name,
                    "audit_trail": [self._serialise_audit(e) for e in audit_trail]}
        if (geometry_result.get("status") != "assessed" or geometry_result.get("coherent") is not True
                or ("allowed" in geometry_result and geometry_result["allowed"] is not True)
                or geometry_result.get("constraint_resolution") != "task_resolution"
                or geometry_result.get("topology") != "fibonacci_spiral"
                or not all(type(geometry_result.get(k)) is str and geometry_result[k].strip()
                           for k in ("trace_hash", "interposer_trace_hash"))
                or not isinstance(geometry_result.get("curvature_metrics"), dict)
                or geometry_result["curvature_metrics"].get("within_corridor") is not True
                or self.operational_mode not in (OperationalMode.NORMAL, OperationalMode.DEGRADED)):
            return self._build_error_response(master_trace, audit_trail, ValueError("No unambiguous geometry success"))

        # ── Step 8: Optional adapters ─────────────────────────────────────
        presence_result: dict = {}
        if not self.control_plane.is_bound(agent_id, binding):
            _log("ACTOR_REVOKED", result_code="REFUSED")
            return self._build_refusal_response(master_trace,audit_trail,"Binding revoked","ACTOR_REFUSED")
        if self._presence_adapter is not None:
            _log("PRESENCE_ADAPTER_INVOKE_START")
            try:
                presence_result = self.invoke_adapter(
                    "presence_adapter",
                    "get_presence_summary",
                    entity_id=agent_id, binding=binding, authority=self._authority,
                )
                if presence_result.get("status") in ("refused", "rejected") or presence_result.get("refusal_code") is not None:
                    code = presence_result.get("refusal_code")
                    _log("PRESENCE_REFUSED", result_code="REFUSED")
                    return self._build_refusal_response(master_trace, audit_trail,
                        presence_result.get("reason") or "Presence refused",
                        code.value if isinstance(code, RefusalCode) else code or "PRESENCE_REFUSED")
                if (presence_result.get("entity_id") != agent_id
                        or presence_result.get("status") not in ("ok", "not_found")
                        or ("allowed" in presence_result and presence_result["allowed"] is not True)):
                    raise RuntimeError("Presence did not return a valid optional result")
                _log("PRESENCE_ADAPTER_COMPLETE", details={"status": presence_result["status"]})
            except Exception as exc:
                _log("PRESENCE_ADAPTER_ERROR", result_code="ERROR", details={"error": type(exc).__name__})
                return self._build_error_response(master_trace, audit_trail, exc)

        # Operational evidence stays in AuditLog. It is never automatically
        # appended to the agent memory adapter (contract 15.3).
        memory_result = {"status": "not_invoked", "reason": "assessment_only", "committed": False}

        # ── Step 9/10: Compile result ──────────────────────────────────────
        _log("ASSESSMENT_COMPLETE", result_code="OK")

        return {
            "allowed": True,
            "status": "assessed",
            "trace_id": master_trace,
            "result": {
                "geometry": geometry_result,
                "presence": presence_result,
                "memory": memory_result,
            },
            "stability_certificate": certificate,
            "interposer_verdict": {
                "allowed": interposer_verdict.allowed,
                "trace_hash": interposer_verdict.trace_hash,
                "phase_results": interposer_verdict.phase_results,
            },
            "audit_trail": [self._serialise_audit(e) for e in audit_trail],
            "execution_trace_snapshot": [],
            "operational_mode": self.operational_mode.name,
        }

    # ------------------------------------------------------------------
    # Drift response coordination
    # ------------------------------------------------------------------

    def coordinate_drift_response(self, drift_report: DriftReport, *, authority=None) -> dict:
        self.control_plane._authorize(authority)
        trace, trail = _trace_id(), []
        try:
            return self._coordinate(drift_report, trace, trail)
        except Exception as exc:
            return self._build_error_response(trace, trail, exc)

    def _coordinate(self, drift_report, drift_trace, audit_trail):
        """
        Handle a drift escalation event.

        Steps
        -----
        1. Observe the drift event via TSRL-1.
        2. Route drift signal via TSRL-2.
        3. Invoke Interposer escalation (Interposer decides clamp/freeze/etc.)
        4. Apply Control Plane cooldown per Interposer directive.
        5. Log everything.

        Parameters
        ----------
        drift_report : DriftReport
            Drift assessment from Stability Metrics.

        Returns
        -------
        dict
            Coordination record with escalation outcome and full audit.

        Constraints
        -----------
        - The orchestrator NEVER decides drift policy itself.
        - All authority flows through the Interposer.
        - The orchestrator only applies what Interposer directs.
        """
        def _log(action: str, **kw) -> AuditEntry:
            entry = _make_audit(
                component=ComponentID.PURPLE_ORCHESTRATOR,
                action=action,
                trace_id=drift_trace,
                **kw,
            )
            self.audit_log.record_confirmed(entry)
            audit_trail.append(entry)
            self._record_trace_step(action, trace_id=drift_trace, **kw)
            return entry

        if self.operational_mode in (OperationalMode.COOLDOWN, OperationalMode.LOCKDOWN):
            severity = getattr(drift_report, "severity", None)
            _log("DRIFT_REFUSED_MODE", result_code="REFUSED",
                 details={"severity": severity.name if isinstance(severity, DriftSeverity) else "invalid",
                          "mode": self.operational_mode.name})
            return self._build_refusal_response(drift_trace, audit_trail, "Control Plane unavailable", "STOPPED")
        r = drift_report
        if (type(r) is not DriftReport or not isinstance(r.severity, DriftSeverity)
                or type(r.sequence_index) is not int or r.sequence_index < 0
                or type(r.trace_hash) is not str or not r.trace_hash.strip()
                or any(type(x) is not bool for x in (r.memory_bleed_detected, r.synergy_violation, r.continuity_fault))
                or any(type(x) not in (int,float) or not math.isfinite(x) or x < 0
                       for x in (r.radial_drift, r.phase_noise, r.vector_magnitude))
                or r.phase_noise > math.pi):
            raise ValueError("Malformed drift report")
        score = 0.5 * r.radial_drift + 0.5 * (r.phase_noise / math.pi)
        if r.severity is not self.stability_metrics._classify_severity(score):
            raise ValueError("Inconsistent drift severity")
        _log(
            "DRIFT_RESPONSE_START",
            details={
                "severity": drift_report.severity.name,
                "trace_hash": drift_report.trace_hash,
                "radial_drift": drift_report.radial_drift,
                "phase_noise": drift_report.phase_noise,
            },
            invariant_references=["TSRL: drift pipeline", "IC4: escalation authority"],
        )

        # Step 1: TSRL-1 observes drift event
        drift_observation = self.tsrl1.observe_state(
            ComponentID.STABILITY_METRICS,
            {
                "drift_severity": drift_report.severity.name,
                "radial_drift": drift_report.radial_drift,
                "phase_noise": drift_report.phase_noise,
                "memory_bleed": drift_report.memory_bleed_detected,
                "synergy_violation": drift_report.synergy_violation,
                "continuity_fault": drift_report.continuity_fault,
                "trace_hash": drift_report.trace_hash,
            },
        )
        _log("DRIFT_TSRL1_OBSERVED",
             details={"obs_trace": drift_observation.get("trace_id")})

        # Step 2: TSRL-2 transforms to drift signal
        try:
            drift_signal = self.tsrl2.transform_observation_to_signal(drift_observation)
            routed_drift = self.tsrl2.route_signal(
                drift_signal, ComponentID.INTERPOSER
            )
        except Exception as exc:
            _log("DRIFT_TSRL2_ERROR", result_code="ERROR",
                 details={"error": type(exc).__name__})
            return self._build_error_response(drift_trace, audit_trail, exc)

        _log("DRIFT_TSRL2_ROUTED",
             details={"signal_id": routed_drift.get("signal_id")})

        # Step 3: Invoke Interposer escalation
        _log("DRIFT_INTERPOSER_ESCALATION_START",
             invariant_references=["IC4: handles drift escalation, clamp, freeze, cooldown directive"])
        try:
            escalation_verdict = self._invoke_interposer_escalation(
                drift_report, routed_drift, drift_trace
            )
        except Exception as exc:
            _log("DRIFT_INTERPOSER_ERROR", result_code="ERROR",
                 details={"error": type(exc).__name__})
            return self._build_error_response(drift_trace, audit_trail, exc)

        _log(
            "DRIFT_INTERPOSER_ESCALATION_COMPLETE",
            result_code="ALLOWED" if escalation_verdict.get("cooldown_required") is False else "COOLDOWN",
            details=escalation_verdict,
            invariant_references=["IC4: drift escalation outcome"],
        )

        # Step 4: Apply Control Plane cooldown if directed
        cooldown_applied = False
        if escalation_verdict.get("cooldown_required", False):
            _log(
                "DRIFT_CONTROL_PLANE_COOLDOWN_START",
                invariant_references=["CPC4: can cool down but never heat up"],
            )
            try:
                self._apply_cooldown(drift_report.severity, drift_trace)
                cooldown_applied = True
                _log("DRIFT_CONTROL_PLANE_COOLDOWN_APPLIED", result_code="COOLDOWN")
            except Exception as exc:
                _log("DRIFT_COOLDOWN_ERROR", result_code="ERROR",
                     details={"error": type(exc).__name__})
                return self._build_error_response(drift_trace, audit_trail, exc)

        _log(
            "DRIFT_RESPONSE_COMPLETE",
            result_code="OK",
            details={
                "severity": drift_report.severity.name,
                "cooldown_applied": cooldown_applied,
                "escalation_verdict": escalation_verdict,
            },
        )

        return {
            "trace_id": drift_trace,
            "drift_severity": drift_report.severity.name,
            "escalation_verdict": escalation_verdict,
            "cooldown_applied": cooldown_applied,
            "operational_mode": self.operational_mode.name,
            "audit_trail": [self._serialise_audit(e) for e in audit_trail],
        }

    # ------------------------------------------------------------------
    # Adapter invocation (Interposer-checked)
    # ------------------------------------------------------------------

    def invoke_adapter(self, adapter_name: str, method: str, *, binding=None, authority=None, **kwargs) -> dict:
        """
        Safely call an adapter method behind an Interposer check.

        The orchestrator NEVER calls an adapter directly without first
        verifying through the Interposer.  This preserves the rule that
        the Interposer is the *only* structural boundary between the
        orchestration layer and external resources.

        Parameters
        ----------
        adapter_name : str
            Name of the adapter attribute on this instance (e.g.
            ``"geometry_adapter"``).
        method : str
            Name of the method to call on the adapter.
        **kwargs
            Keyword arguments forwarded verbatim to the adapter method.

        Returns
        -------
        dict
            The adapter's response, wrapped in a standard result envelope
            if it is not already a dict.

        Raises
        ------
        ValueError
            If the adapter does not exist on this instance.
        RuntimeError
            If the Interposer denies access to the adapter.
        """
        if self.operational_mode not in (OperationalMode.NORMAL, OperationalMode.DEGRADED):
            raise RuntimeError("Adapter unavailable in this mode")
        if adapter_name != "presence_adapter" or method != "get_presence_summary":
            raise RuntimeError(
                "PurpleOrchestrator: geometry access must route through the Interposer runtime handoff."
            )

        self.control_plane._authorize(authority)
        if not self.control_plane.is_bound(kwargs.get("entity_id"), binding):
            raise PermissionError("Invalid Presence subject")
        adapter = self._presence_adapter
        if adapter is None:
            raise ValueError(
                f"PurpleOrchestrator: adapter '{adapter_name}' is not configured."
            )

        # Pre-call Interposer verification for adapter access
        pre_check = self._interposer_adapter_check(adapter_name, method, kwargs)
        if not pre_check.allowed:
            raise RuntimeError(
                f"PurpleOrchestrator: Interposer denied adapter '{adapter_name}.{method}': "
                f"{pre_check.refusal_code}"
            )

        self._record_trace_step(
            f"ADAPTER_INVOKE:{adapter_name}.{method}",
            details={"kwargs_keys": list(kwargs.keys())},
        )

        try:
            fn = getattr(adapter, method)
            result = fn(**kwargs)
        except Exception as exc:
            self._record_trace_step(
                f"ADAPTER_ERROR:{adapter_name}.{method}",
                result_code="ERROR",
                details={"error": type(exc).__name__},
            )
            raise

        # Normalise to dict
        if not isinstance(result, dict):
            result = {"result": result}

        self._record_trace_step(
            f"ADAPTER_COMPLETE:{adapter_name}.{method}",
            result_code="OK",
        )
        return result

    # ------------------------------------------------------------------
    # Execution trace
    # ------------------------------------------------------------------

    def get_execution_trace(self) -> list:
        """
        Return the full execution trace for audit.

        Returns
        -------
        list
            Every step recorded during all operations on this instance,
            in chronological insertion order.
        """
        return deepcopy(self._execution_trace)

    @property
    def execution_trace(self):
        return self.get_execution_trace()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _record_trace_step(
        self,
        action: str,
        trace_id: Optional[str] = None,
        result_code: str = "OK",
        details: Optional[dict] = None,
        invariant_references: Optional[list] = None,
        **_ignored,
    ) -> None:
        """Append a step record to the internal execution trace."""
        self._execution_trace.append({
            "step_id": _trace_id(),
            "timestamp": _timestamp(),
            "component": ComponentID.PURPLE_ORCHESTRATOR.value,
            "action": action,
            "trace_id": trace_id,
            "result_code": result_code,
            "details": deepcopy(details or {}),
            "invariant_references": deepcopy(invariant_references or []),
        })

    def _qams_send(self, msg: QAMSMessage) -> dict:
        response = self.control_plane.dispatch(self.qams, msg, authority=self._authority)
        if (isinstance(response, dict) and response.get("status") == "refused"
                and response.get("trace_id") == msg.trace_id and response.get("msg_id") == msg.msg_id
                and response.get("payload_hash") == msg.payload_hash
                and response.get("result_code") in {code.value for code in RefusalCode}):
            return response
        if (not isinstance(response, dict)
                or response.get("status") != "accepted" or response.get("result_code") != "ROUTED"
                or response.get("trace_id") != msg.trace_id or response.get("msg_id") != msg.msg_id
                or response.get("payload_hash") != msg.payload_hash
                or response.get("routed_to") is not ComponentID.INTERPOSER
                or response.get("refusal_code") is not None):
            raise RuntimeError("No matching CP route receipt for the Interposer")
        events = [x for x in self.qams.get_transport_log() if x["msg_id"] == msg.msg_id]
        receipts = [x for x in self.audit_log.get_entries_by_trace(msg.trace_id)
                    if x.component is ComponentID.CONTROL_PLANE and x.action == "submit_request.routed"
                    and x.result_code == "ROUTED" and x.details.get("msg_id") == msg.msg_id
                    and x.details.get("payload_hash") == msg.payload_hash
                    and x.details.get("destination") == ComponentID.INTERPOSER.value]
        if [x["action"] for x in events] != ["ENQUEUED", "DELIVERED"] or len(receipts) != 1:
            raise RuntimeError("Unconfirmed local delivery")
        return response

    def _invoke_interposer(self, request: dict) -> InterposerVerdict:
        """
        Route through the Interposer for the three-phase verification.

        The orchestrator NEVER skips or short-circuits this step.
        Delegates to the Interposer's ``check`` or ``verify`` method,
        and refuses when the enforcement hook is missing or malformed.
        """
        self._require_live_gate()
        return checked_verdict(self.interposer.evaluate(deepcopy(request)), request)

    def _invoke_interposer_escalation(
        self,
        drift_report: DriftReport,
        routed_signal: dict,
        trace_id: str,
    ) -> dict:
        """
        Ask the Interposer to handle a drift escalation.

        Returns a dict describing the escalation outcome including
        whether a cooldown is required.
        """
        self._require_live_gate()
        result = self.interposer.handle_drift_escalation(drift_report)
        keys = ("action_required", "narrow_envelope", "freeze_t1", "prevent_t2_writes")
        if type(result) is not dict or any(type(result.get(k)) is not bool for k in keys):
            raise ValueError("Missing escalation outcome")
        return dict(result, cooldown_required=result["action_required"],
                    envelope_narrowing=result["narrow_envelope"], t1_freeze=result["freeze_t1"],
                    t2_write_blocked=result["prevent_t2_writes"], trace_id=trace_id)

    def _interposer_adapter_check(
        self, adapter_name: str, method: str, kwargs: dict
    ) -> InterposerVerdict:
        """
        Pre-call Interposer check for adapter invocations.

        Ensures the orchestrator cannot bypass the structural boundary
        even when invoking adapters directly.
        """
        self._require_live_gate()
        if hasattr(self.interposer, "check_adapter_call"):
            result = self.interposer.check_adapter_call(adapter_name, method, kwargs)
            return checked_verdict(result, (adapter_name, method, kwargs), adapter=True)

        raise RuntimeError("Interposer adapter gate is missing or returned an invalid verdict.")

    def _apply_cooldown(self, severity: DriftSeverity, trace_id: str) -> None:
        """
        Apply a Control Plane cooldown directive.

        The orchestrator only reduces activity — it cannot increase
        throughput, remove delays, or widen capability envelopes
        (CPC 4 constraint: can cool but never heat up).
        """
        if severity.value < DriftSeverity.MODERATE.value:
            raise ValueError("Unmapped cooldown")
        directives = ["drift_escalation"]
        if severity.value >= DriftSeverity.HIGH.value:
            directives.append("memory_freeze")
        for kind in directives:
            outcome = self.control_plane.apply_interposer_directive({
                "type": kind, "trace_id": trace_id, "issuer": ComponentID.INTERPOSER.value}, authority=self._authority)
            if (outcome.get("trace_id") != trace_id or outcome.get("status") != kind + "_applied"):
                raise RuntimeError("Unconfirmed directive")
            cp = self.control_plane
            if (not cp._empty_tier(0) or not cp.t2_writes_blocked
                    or cp.get_mode() is OperationalMode.NORMAL
                    or (kind == "memory_freeze" and (not cp.tier_1_frozen
                        or cp.get_mode() not in (OperationalMode.COOLDOWN, OperationalMode.LOCKDOWN)))):
                raise RuntimeError("Directive effects missing")

    def _build_interposer_request(
        self,
        *,
        request: dict,
        assessment: dict,
        risks: tuple,
        trace_id: str,
    ) -> dict:
        payload = request.get("payload", {})
        agent_id = request.get("agent_id", "unknown")

        memory_bleed, synergy_violation, continuity_fault = risks
        # Requester claims may restrict a request, never supply missing evidence.
        synergy_violation = synergy_violation or "capabilities" in request or "agent_capabilities" in request
        continuity_fault = (continuity_fault or self.control_plane._continuity(payload)
                            or "session_state" in request)
        interposer_request = dict(request)
        for key, detected in (("memory_bleed_detected", memory_bleed), ("synergy_violation", synergy_violation),
                              ("continuity_fault", continuity_fault)):
            if type(detected) is not bool or type(request.get(key, False)) is not bool:
                raise ValueError("Missing or invalid metric flag")
            interposer_request[key] = detected or request.get(key, False)
        interposer_request["trace_id"] = trace_id
        interposer_request["assessment_trace_id"] = assessment.get("trace_id")
        interposer_request.setdefault("requesting_agent_id", agent_id)
        interposer_request["prevent_t2_writes"] = bool(
            getattr(self.control_plane, "t2_writes_blocked", False)
        )
        return interposer_request

    def _build_geometry_request(self, request: dict, assessment: dict) -> dict:
        payload = request.get("payload", {})
        if not isinstance(payload, dict):
            return dict(request)

        data_vector = payload.get("data_vector")
        sequence_index = payload.get("sequence_index")
        entity_id = str(payload.get("entity_id", request.get("agent_id", "anonymous")))

        geometry_request = dict(request)
        geometry_payload = dict(payload)

        if (
            isinstance(data_vector, (list, tuple))
            and len(data_vector) >= 2
            and isinstance(sequence_index, int)
            and hasattr(self.stability_metrics, "prepare_data_for_uri")
        ):
            geometry_payload = self.stability_metrics.prepare_data_for_uri(
                vector=tuple(data_vector),
                sequence_index=sequence_index,
                entity_id=entity_id,
            )

        geometry_payload["coherence_score"] = assessment.get("coherence_score")
        geometry_request["payload"] = geometry_payload
        return geometry_request

    # ------------------------------------------------------------------
    # Response builders (deterministic formats)
    # ------------------------------------------------------------------

    def _build_refusal_response(
        self,
        trace_id: str,
        audit_trail: list,
        reason: str,
        refusal_code: str = "REFUSED",
    ) -> dict:
        """Build a deterministic refusal response (non-Interposer source)."""
        return {
            "allowed": False,
            "trace_id": trace_id,
            "refusal_code": refusal_code,
            "invariant_violated": refusal_code,
            "capability_boundary": "No downstream effect",
            "reason": reason,
            "audit_trail": [self._serialise_audit(e) for e in audit_trail],
            "execution_trace_snapshot": [],
            "operational_mode": self.operational_mode.name,
        }

    def _build_interposer_refusal_response(
        self,
        trace_id: str,
        audit_trail: list,
        verdict: InterposerVerdict,
    ) -> dict:
        """
        Build a deterministic refusal from an Interposer denial.

        Includes all IC 4.9 mandated fields: reason_code, invariant_violated,
        capability_boundary, safe_alternative, trace_hash.
        """
        return {
            "allowed": False,
            "trace_id": trace_id,
            "refusal_code": (
                verdict.refusal_code.value if verdict.refusal_code else "INTERPOSER_DENIED"
            ),
            "reason": verdict.invariant_violated or "Interposer refused",
            "invariant_violated": verdict.invariant_violated,
            "capability_boundary": verdict.capability_boundary,
            "safe_alternative": verdict.safe_alternative,
            "interposer_trace_hash": verdict.trace_hash,
            "phase_results": deepcopy(verdict.phase_results),
            "audit_trail": [self._serialise_audit(e) for e in audit_trail],
            "execution_trace_snapshot": [],
            "operational_mode": self.operational_mode.name,
        }

    def _build_error_response(
        self,
        trace_id: str,
        audit_trail: list,
        exc: Exception,
    ) -> dict:
        """Build an error response for unexpected exceptions."""
        self._stopped = True
        outcomes = {"integrity": "unavailable", "error": type(exc).__name__}
        cp = self.control_plane
        cp.inhibit(authority=self._authority)
        for name, fn in (
                ("gate_stop", lambda: self.interposer.stop(authority=self._authority)),
                ("cooldown", lambda: cp.verified_cooldown(
                    {"trace_id": trace_id, "reason": "gate_failure"}, authority=self._authority)),
                ("cp_stop", lambda: cp.stop(authority=self._authority))):
            try:
                fn()
                if name == "cp_stop" and not cp.stop_verified():
                    raise RuntimeError("Incomplete stop")
                if name == "gate_stop" and not self.interposer.stopped:
                    raise RuntimeError("Gate stop unconfirmed")
                outcomes[name] = "completed"
            except Exception:
                outcomes[name] = "failed"
        if outcomes["cp_stop"] == "failed":
            try:
                details = cp.fail_closed(trace_id, authority=self._authority)
                if type(details) is not dict or not cp.stop_verified():
                    raise RuntimeError("Fallback unconfirmed")
                outcomes["cp_fallback"] = "completed"
                outcomes["fallback_steps"] = details
            except Exception:
                outcomes["cp_fallback"] = "failed"
        outcomes.update(cp.protections())
        # R2 (R1-1): the incident is always returned to the caller, even when the
        # audit log is unavailable; record failure is reported, never swallowed.
        try:
            entry = _make_audit(component=ComponentID.PURPLE_ORCHESTRATOR, action="GATE_FAILURE_STOP",
                                trace_id=trace_id, result_code="REFUSED", details=outcomes.copy(),
                                invariant_references=["3.8"])
            audit_trail.append(entry)
            self.audit_log.record_confirmed(entry)
            outcomes["record"] = "completed"
        except Exception:
            outcomes["record"] = "failed"
        return {
            "allowed": False,
            "trace_id": trace_id,
            "refusal_code": "INTERNAL_ERROR",
            "reason": "Required gate failed: " + type(exc).__name__,
            "invariant_violated": "gate_failure_lockdown",
            "capability_boundary": "No further operation until fresh initialization",
            "incident": outcomes,
            "audit_trail": [self._serialise_audit(e) for e in audit_trail],
            "execution_trace_snapshot": [],
            "operational_mode": self.operational_mode.name,
        }

    @staticmethod
    def _serialise_audit(entry: AuditEntry) -> dict:
        """Convert an AuditEntry dataclass to a serialisable dict."""
        return {
            "entry_id": entry.entry_id,
            "timestamp": entry.timestamp,
            "component": entry.component.value,
            "action": entry.action,
            "agent_involved": entry.agent_involved,
            "invariant_references": entry.invariant_references,
            "geometry_surface": entry.geometry_surface,
            "result_code": entry.result_code,
            "trace_id": entry.trace_id,
            "details": entry.details,
        }
