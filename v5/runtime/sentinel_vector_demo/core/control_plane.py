"""
Stability Engine v4.0 — Control Plane  (CPC 4)

Execution coordinator ONLY.
- Routes tasks, schedules work, decomposes workloads, runs recovery routines,
  applies safety downgrades, and orchestrates agents.
- Cannot modify invariants, identity, geometry, capability envelopes, or Tier 2
  memory.
- Cannot escalate capability in any form (no widening envelopes, no permission
  grants, no Interposer bypass, no T2 authorisation, no cooldown override, no
  refusal lifting).
- Must comply with every Interposer directive unconditionally.
- Can only cool down, never heat up.
- Stateless w.r.t. identity — sees only task metadata, state signals,
  Interposer directives, and metrics summaries.
- Deterministic routing: determinism > safety > latency > throughput.
- Logs every action with full attribution (action, agent, invariant refs,
  timestamp, geometry surface, result code).
- Error recovery follows a strict, non-improvised sequence.
"""

from __future__ import annotations

from copy import deepcopy
import math
from core.interposer import InvariantInterposer, checked_verdict
from collections.abc import Mapping, Sequence
from collections import UserString
import time
import uuid
from typing import Any, Optional

from core.types import (
    AuditEntry,
    CapabilityEnvelope,
    ComponentID,
    MemoryTier,
    OperationalMode,
    RefusalCode,
    ROUTING_PRIORITY_ORDER, QAMSMessage, QAMSMessageType, _payload_hash,
)

# ---------------------------------------------------------------------------
# Internal constants
# ---------------------------------------------------------------------------

# Deterministic mapping: request_type → target component.
# Ordered by ROUTING_PRIORITY_ORDER (determinism first, then safety, …).
_ROUTING_TABLE: dict[str, ComponentID] = {
    # Geometry / invariant checks always go through the Interposer (safety).
    "geometry": ComponentID.INTERPOSER,
    "invariant_check": ComponentID.INTERPOSER,
    "identity_check": ComponentID.INTERPOSER,
    "memory_tier_check": ComponentID.INTERPOSER,
    # Drift signals are dispatched to Stability Metrics for assessment.
    "drift_signal": ComponentID.STABILITY_METRICS,
    "drift_assessment": ComponentID.STABILITY_METRICS,
    # Presence / relational state queries go to the Presence Engine.
    "presence": ComponentID.PRESENCE_ENGINE,
    "state_snapshot": ComponentID.PRESENCE_ENGINE,
    # Persistent-memory queries go to the Persistent Memory adapter.
    "persistent_memory": ComponentID.PERSISTENT_MEMORY,
    "recall": ComponentID.PERSISTENT_MEMORY,
    # Orchestration / coordination tasks go to the Purple Orchestrator.
    "orchestration": ComponentID.PURPLE_ORCHESTRATOR,
    "coordination": ComponentID.PURPLE_ORCHESTRATOR,
    # Audit-only requests stay local.
    "audit": ComponentID.AUDIT_LOG,
    # Default / general requests are forwarded to the Interposer for gating.
    "default": ComponentID.INTERPOSER,
}

# Ordered downgrade chain (never upgrade).
_DOWNGRADE_CHAIN: list[OperationalMode] = [
    OperationalMode.NORMAL,
    OperationalMode.DEGRADED,
    OperationalMode.COOLDOWN,
    OperationalMode.LOCKDOWN,
]

# Interposer directive type strings → handler keys.
_DIRECTIVE_HANDLERS = {
    "cooldown",
    "envelope_narrowing",
    "identity_clamp",
    "memory_freeze",
    "drift_escalation",
    "system_hazard",
}


def _new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


def _now() -> float:
    return time.time()


# ---------------------------------------------------------------------------
# ControlPlane
# ---------------------------------------------------------------------------


class ControlPlane:
    """
    CPC 4 — Execution Coordinator.

    Manages task routing, scheduling, workload decomposition, recovery
    routines, safety downgrades, and agent orchestration.  It is NOT a
    governor, NOT an authority source, and CANNOT touch invariants, identity,
    geometry, capability envelopes, or Tier 2 memory.
    """

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def __init__(
        self,
        interposer: Any,
        stability_metrics: Any,
        audit_log: Any,
        *, authority,
    ) -> None:
        """
        Parameters
        ----------
        interposer:
            Reference to the Invariant Interposer (IC 4).  All operations
            that touch invariants, identity, geometry, or gated memory tiers
            MUST go through this object.
        stability_metrics:
            Reference to the Stability Metrics component.  Provides drift
            reports and current-state summaries.
        audit_log:
            Reference to the Audit Log component.  Receives every AuditEntry
            produced by this module.
        """
        self._interposer = interposer
        self._stability_metrics = stability_metrics
        self._audit_log = audit_log

        # Operational mode — starts NORMAL, can only go down.
        self._operational_mode: OperationalMode = OperationalMode.NORMAL

        # Active agents: agent_id → status string.
        self._active_agents: dict[str, str] = {}

        # Tier 0 — ephemeral, per-agent, wiped at operation boundary.
        # NO Tier 2 store — not our domain.
        self._tier_0_store: dict[str, dict] = {}

        # Tier 1 — session-scoped, per-agent.
        # Can be cleared by cooldown or drift-detection directives ONLY.
        self._tier_1_store: dict[str, dict] = {}
        self._tier_1_frozen: bool = False
        self._t2_writes_blocked: bool = False

        # Internal action counter for deterministic action IDs.
        self._action_counter: int = 0
        if type(authority) is not object:
            raise TypeError("Expected a fresh opaque local operator capability")
        # R2 (R1-1): the gate must recognise the same operator capability, or a
        # gate failure could not stop it. Refuse construction on any mismatch.
        accepts = getattr(interposer, "accepts_authority", None)
        if not callable(accepts) or accepts(authority) is not True:
            raise PermissionError("Interposer and Control Plane operator authority differ")
        if not isinstance(interposer, InvariantInterposer):
            raise PermissionError("Expected the local Invariant Interposer")
        self._lifetime = object()
        interposer.claim_session(self._lifetime, authority=authority)
        self._purple_bound = False
        self._inhibited = False
        self._ending = False
        self._transaction = None
        self._overlaps = set()
        self._operator = authority
        self._store_permit = object()
        self._bindings = {}
        self._capabilities = {}
        self._pending = None
        self._session_closed = False
        self._local_store = None

    @property
    def session_closed(self):
        return self._session_closed

    def attach_local_store(self, store, *, authority=None):
        """Bind the one operation/session cleanup participant at initialization."""
        self._authorize(authority)
        if not self.gate_live() or self._local_store is not None:
            raise RuntimeError("Session store unavailable")
        store.bind_session(self, self._store_permit)
        self._local_store = store

    def bind_purple(self, gate, *, authority):
        self._authorize(authority)
        if self._purple_bound or not self.is_gate(gate) or not self.gate_live():
            raise PermissionError("Invalid or duplicate coordinator")
        self._purple_bound = True

    def gate_live(self):
        return (not self._inhibited and not self._ending and not self._session_closed
                and self._interposer.live_for(self._lifetime) is True)

    def inhibit(self, *, authority):
        """Independent denial latch, even when a protective callback fails."""
        self._authorize(authority)
        self._inhibited = True

    def _empty_tier(self, tier):
        stores = (self._tier_0_store, self._tier_1_store)
        return not any(stores[tier].values()) and (self._local_store is None
                or self._local_store._empty(tier, self._store_permit))

    def protections(self):
        return dict(cp_locked=self._operational_mode is OperationalMode.LOCKDOWN,
                    t1_frozen=self._tier_1_frozen is True, t2_blocked=self._t2_writes_blocked is True,
                    gate_stopped=self._interposer.stopped is True, inhibited=self._inhibited)

    def stop_verified(self):
        return (self._operational_mode is OperationalMode.LOCKDOWN and self._tier_1_frozen is True
                and self._t2_writes_blocked is True and self._empty_tier(0))

    @staticmethod
    def _expected_cooldown(mode):
        if mode not in _DOWNGRADE_CHAIN:
            return OperationalMode.LOCKDOWN
        return _DOWNGRADE_CHAIN[min(_DOWNGRADE_CHAIN.index(mode) + 1, len(_DOWNGRADE_CHAIN) - 1)]

    def verified_cooldown(self, directive, *, authority):
        self._authorize(authority)
        before = self._operational_mode
        expected = self._expected_cooldown(before)
        trace = directive["trace_id"]
        result = self.execute_cooldown(directive, authority=authority)
        if (type(result) is not dict or result.get("status") != "cooldown_applied"
                or result.get("trace_id") != trace or result.get("result_code") != "COOLDOWN_APPLIED"
                or result.get("prior_mode") != before.name or result.get("new_mode") != expected.name
                or self._operational_mode is not expected or not self._empty_tier(0)
                or result.get("tier_0_cleared") is not True
                or (directive.get("clear_tier_1") and not self._empty_tier(1))):
            raise RuntimeError("Cooldown effects unconfirmed")
        return result

    def end_session(self, *, authority=None):
        """Disable immediately. Report closed only after verified purge and audit."""
        self._authorize(authority)
        if self._session_closed:
            return
        self._ending = True
        self._force_lockdown()
        self._active_agents.clear()
        self._bindings.clear()
        self._capabilities.clear()
        self._overlaps.clear()
        self._tier_0_store.clear()
        self._tier_1_store.clear()
        errors = []
        for action in (lambda: self._interposer.stop(authority=authority),
                       lambda: self._local_store.end_session(_permit=self._store_permit)
                       if self._local_store is not None else None):
            try:
                action()
            except Exception as exc:
                errors.append(type(exc).__name__)
        if (errors or not self._interposer.stopped or not self.stop_verified()
                or not self._empty_tier(1) or (self._local_store is not None
                and not self._local_store._purged(self._store_permit))):
            self._evidence("end_session", "all", "CLEANUP_INCOMPLETE", {"errors": errors})
            raise RuntimeError("Session disabled, cleanup incomplete")
        self._evidence("end_session", "all", "SESSION_CLOSED",
                        {"invariant_references": ["MTS 4.2"]})
        self._session_closed = True

    def _require_agent(self, agent_id):
        if self._session_closed or self._ending:
            raise RuntimeError("Session closed or ending")
        if type(agent_id) is not str or not agent_id.strip():
            raise ValueError("Missing agent ID")

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def operational_mode(self) -> OperationalMode:
        return self._operational_mode

    @property
    def active_agents(self) -> dict[str, str]:
        return dict(self._active_agents)

    @property
    def tier_1_frozen(self) -> bool:
        return self._tier_1_frozen

    @property
    def t2_writes_blocked(self) -> bool:
        return self._t2_writes_blocked

    # ------------------------------------------------------------------
    # Public API — main entry point
    # ------------------------------------------------------------------

    def receive(self, msg: QAMSMessage) -> dict:
        """Receive a Purple envelope. This receipt is evidence of routing only."""
        if (not isinstance(msg, QAMSMessage) or msg.destination is not ComponentID.CONTROL_PLANE
                or msg.origin is not ComponentID.PURPLE_ORCHESTRATOR
                or msg.msg_type is not QAMSMessageType.REQUEST
                or msg.payload_hash != _payload_hash(msg.payload)):
            raise ValueError("Invalid CP delivery")
        request = msg.payload["original_request"]
        signal = msg.payload["signal"]
        if (signal["destination"] != ComponentID.CONTROL_PLANE.value
                or signal["payload"]["state"] != {"request_payload": request, "trace_id": msg.trace_id}
                or signal["integrity_hash"] != _payload_hash(signal["payload"])):
            raise ValueError("Delivery does not match the attributed request")
        return self.submit_request(request, _delivery=msg)

    def submit_request(self, request: dict, *, _delivery=None) -> dict:
        agent = request.get("agent_id")
        if (_delivery is None or self._pending != (_delivery.msg_id, _delivery.trace_id, _payload_hash(request))
                or agent not in self._active_agents or request.get("requesting_agent_id", agent) != agent):
            raise PermissionError("Missing bound Purple delivery")
        self._pending = None
        return self._submit(request, _delivery=_delivery)

    def dispatch(self, qams, msg, *, authority):
        self._authorize(authority)
        if self._pending is not None:
            raise RuntimeError("CP busy")
        self._pending = (msg.msg_id, msg.trace_id, _payload_hash(msg.payload["original_request"]))
        try:
            return qams.send_sync(msg, self.receive)
        finally:
            self._pending = None

    def _submit(self, request: dict, *, _delivery=None) -> dict:
        """
        Main entry point for all incoming task requests.

        Creates an audit entry, enforces pre-conditions, routes the request
        deterministically, and returns a result dict with status, trace_id,
        and component routing information.

        Returns
        -------
        dict with keys:
            status       — "accepted" | "refused" | "cooldown_active"
            trace_id     — unique trace identifier
            routed_to    — ComponentID of the selected handler
            result_code  — short outcome string
            details      — additional context
        """
        trace_id = _delivery.trace_id if _delivery else _new_trace_id()
        receipt = ({"msg_id": _delivery.msg_id, "payload_hash": _delivery.payload_hash}
                   if _delivery else {})
        request_type = request.get("type", "default")
        agent_id = request.get("agent_id", "unknown")

        # --- Pre-condition: refuse if in LOCKDOWN (nothing can proceed). ---
        if self._operational_mode not in (OperationalMode.NORMAL, OperationalMode.DEGRADED):
            self.log_action(
                action="submit_request.refused_lockdown",
                agent_id=agent_id,
                result_code=RefusalCode.COOLDOWN_ACTIVE.value,
                details={"trace_id": trace_id, "request_type": request_type},
            )
            return {
                **receipt,
                "status": "refused",
                "trace_id": trace_id,
                "routed_to": None,
                "result_code": RefusalCode.COOLDOWN_ACTIVE.value,
                "details": "Control Plane unavailable for routing.",
            }

        # --- Pre-condition: block capability-escalation attempts. ---
        if request.get("escalate") or request.get("widen_envelope"):
            return {**self.attempt_escalation(trace_id, agent_id), **receipt}

        # Automatic Tier 0 wipe at the operation boundary (MTS 4.1).
        self.clear_tier_0(agent_id, authority=self._operator)

        # --- Route the request. ---
        destination = self.route_request(request)

        self.log_action(
            action="submit_request.routed",
            agent_id=agent_id,
            result_code="ROUTED",
            details={
                "trace_id": trace_id,
                "request_type_hash": _payload_hash(request_type),
                **receipt,
                "destination": destination.value,
                "routing_priority": ROUTING_PRIORITY_ORDER,
                "operational_mode": self._operational_mode.name,
            },
        )

        return {
            **receipt,
            "status": "accepted",
            "trace_id": trace_id,
            "routed_to": destination,
            "result_code": "ROUTED",
            "details": f"Request routed to {destination.value} "
                       f"(mode={self._operational_mode.name})",
        }

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------

    def route_request(self, request: dict) -> ComponentID:
        """
        Deterministic routing based on ROUTING_PRIORITY_ORDER.

        Priority: determinism → safety → latency → throughput.
        Uses a static routing table; no inference or intent interpretation.

        Returns the ComponentID of the selected handler.
        """
        request_type = request.get("type", "default")

        # 1. Determinism: exact match in routing table first.
        if request_type in _ROUTING_TABLE:
            return _ROUTING_TABLE[request_type]

        # 2. Safety: anything that mentions sensitive surfaces → Interposer.
        sensitive_keywords = {
            "identity", "invariant", "geometry", "capability",
            "tier_2", "t2", "envelope", "modify",
        }
        if any(kw in request_type.lower() for kw in sensitive_keywords):
            return ComponentID.INTERPOSER

        # 3. Latency / throughput: metrics queries → Stability Metrics.
        if "metric" in request_type.lower() or "drift" in request_type.lower():
            return ComponentID.STABILITY_METRICS

        # 4. Fallback: Interposer (safest default — it gates everything).
        return ComponentID.INTERPOSER

    # ------------------------------------------------------------------
    # Cooldown execution
    # ------------------------------------------------------------------

    def stop(self, *, authority=None):
        """Terminal local restriction. No restoration API."""
        self._authorize(authority)
        # R2 (R1-1): set every restriction before any step that can fail.
        self._force_lockdown()
        self._tier_0_store.clear()
        if self._local_store is not None:
            self._local_store.clear_operation(None, _permit=self._store_permit)
        if not self.stop_verified():
            raise RuntimeError("Incomplete stop")

    def _force_lockdown(self):
        """Internal, non-raising, downward-only. Not an API; no restoration counterpart."""
        self._inhibited = True
        self._operational_mode = OperationalMode.LOCKDOWN
        self._tier_1_frozen = True
        self._t2_writes_blocked = True

    def is_gate(self, interposer) -> bool:
        """R2 (R1-1). True only for the Interposer this Control Plane was built with."""
        return interposer is self._interposer

    def execute_cooldown(self, directive: dict, *, authority=None) -> dict:
        """
        Respond to a cooldown directive (from Interposer or recovery).

        Actions (cooling down, NEVER heating up):
        - Downgrade operational mode.
        - Clear Tier 0 for all agents.
        - Optionally clear Tier 1 if the directive requests it.
        - Log everything.

        Returns a cooldown report dict.
        """
        self._authorize(authority)
        trace_id = directive.get("trace_id", _new_trace_id())
        reason = directive.get("reason", "unspecified_directive")
        clear_tier_1 = directive.get("clear_tier_1", False)
        issuing_component = "local_control"

        prior_mode = self._operational_mode

        # Step down the mode.
        new_mode = self.downgrade_mode(authority=self._operator)

        # Always clear Tier 0.
        self.clear_tier_0(authority=self._operator)

        # Clear Tier 1 only when explicitly directed.
        tier_1_cleared = False
        if clear_tier_1:
            self.clear_tier_1(authority=self._operator)
            tier_1_cleared = True

        if (new_mode is not self._expected_cooldown(prior_mode)
                or self._operational_mode is not new_mode or not self._empty_tier(0)
                or (clear_tier_1 and not self._empty_tier(1))):
            self._force_lockdown()
            raise RuntimeError("Incomplete cooldown")
        self.log_action(
            action="execute_cooldown",
            agent_id="all",
            result_code="COOLDOWN_APPLIED",
            details={
                "trace_id": trace_id,
                "reason": reason,
                "issuer": issuing_component,
                "prior_mode": prior_mode.name,
                "new_mode": new_mode.name,
                "tier_0_cleared": True,
                "tier_1_cleared": tier_1_cleared,
                "invariant_references": ["CPC 4", "MTS 4", "IC 4"],
                "geometry_surface": None,  # cooldown does NOT touch geometry
            },
        )

        return {
            "status": "cooldown_applied",
            "trace_id": trace_id,
            "prior_mode": prior_mode.name,
            "new_mode": new_mode.name,
            "tier_0_cleared": True,
            "tier_1_cleared": tier_1_cleared,
            "result_code": "COOLDOWN_APPLIED",
        }

    # ------------------------------------------------------------------
    # Error recovery
    # ------------------------------------------------------------------

    def execute_recovery(self, fault_info: dict, *, authority=None) -> dict:
        self._authorize(authority)
        agent = fault_info.get("agent_id", "unknown")
        # Revoke before logging or any fallible downgrade. Preserve the order
        # of the normal recovery reports while making revocation unconditional.
        self._bindings.pop(agent, None)
        try:
            return self._recover(fault_info, authority=authority)
        except BaseException as exc:
            self._force_lockdown()
            self._active_agents.pop(agent, None)
            self._capabilities.pop(agent, None)
            self._tier_0_store.pop(agent, None)
            self._tier_1_store.pop(agent, None)
            if self._local_store is not None:
                try:
                    self._local_store.remove_actor(agent, _permit=self._store_permit)
                except Exception:
                    exc.add_note("fixture cleanup unconfirmed")
            self._gate_failure_note(exc, fault_info.get("trace_id", _new_trace_id()))
            raise

    def _recover(self, fault_info: dict, *, authority) -> dict:
        """
        Non-improvised error-recovery sequence (CPC 4):

        1. Stop sequence (downgrade mode).
        2. Isolate faulted agent.
        3. Clear Tier 0 for the faulted agent.
        4. Optionally clear Tier 1 if fault analysis requires it.
        5. Ensure geometry is untouched (log assertion — geometry is immutable).
        6. Log full trace.
        7. Attempt safe retry if explicitly allowed by directive.

        Returns a recovery report dict.
        """
        self._authorize(authority)
        trace_id = fault_info.get("trace_id", _new_trace_id())
        agent_id = fault_info.get("agent_id", "unknown")
        fault_type = fault_info.get("fault_type", "unspecified")
        allow_retry = fault_info.get("allow_retry", False)
        clear_tier_1 = fault_info.get("clear_tier_1", False)

        recovery_steps: list[str] = []

        # Step 1 — Stop sequence: downgrade operational mode.
        prior_mode = self._operational_mode
        new_mode = self.downgrade_mode(authority=self._operator)
        recovery_steps.append(
            f"mode_downgraded: {prior_mode.name} → {new_mode.name}"
        )

        # Step 2 — Isolate faulted agent.
        isolation_result = self.isolate_agent(agent_id, authority=self._operator)
        if (new_mode is not self._expected_cooldown(prior_mode)
                or new_mode is not self._operational_mode
                or agent_id in self._active_agents or agent_id in self._bindings
                or any(self._keys(agent_id, t) for t in (0, 1))):
            raise RuntimeError("Isolation incomplete")
        recovery_steps.append(
            f"agent_isolated: {agent_id} "
            f"(isolation_status={isolation_result['status']})"
        )

        # Step 3 — Clear Tier 0 for the faulted agent.
        self.clear_tier_0(agent_id, authority=self._operator)
        recovery_steps.append(f"tier_0_cleared: agent={agent_id}")

        # Step 4 — Optionally clear Tier 1 if fault analysis requires.
        tier_1_cleared = False
        if clear_tier_1:
            self.clear_tier_1(agent_id, authority=self._operator)
            tier_1_cleared = True
            recovery_steps.append(f"tier_1_cleared: agent={agent_id}")

        # Step 5 — Geometry untouched (immutable, not our domain — log assertion).
        recovery_steps.append(
            "geometry_untouched: ASSERTED — geometry is immutable and "
            "Control Plane has no write path to it (GC 4, IC 4.4)"
        )

        # Step 6 — Log full recovery trace.
        self.log_action(
            action="execute_recovery",
            agent_id=agent_id,
            result_code="RECOVERY_EXECUTED",
            details={
                "trace_id": trace_id,
                "fault_type": fault_type,
                "prior_mode": prior_mode.name,
                "new_mode": new_mode.name,
                "tier_1_cleared": tier_1_cleared,
                "allow_retry": allow_retry,
                "recovery_steps": recovery_steps,
                "invariant_references": ["CPC 4", "GC 4", "MTS 4", "IC 4"],
                "geometry_surface": None,
            },
        )

        # Step 7 — Safe retry only if explicitly allowed.
        retry_result: Optional[dict] = None
        if allow_retry:
            retry_result = {"status": "retry_blocked", "reason": "No approved retry authority"}
            recovery_steps.append("retry_blocked")
        return {
            "status": "recovery_complete",
            "trace_id": trace_id,
            "agent_id": agent_id,
            "fault_type": fault_type,
            "prior_mode": prior_mode.name,
            "new_mode": new_mode.name,
            "tier_1_cleared": tier_1_cleared,
            "recovery_steps": recovery_steps,
            "retry_result": retry_result,
            "result_code": "RECOVERY_EXECUTED",
        }

    def isolate_agent(self, agent_id: str, *, authority=None) -> dict:
        """
        Remove an agent from the active set and clear its Tier 0 / Tier 1 data.

        This is a one-way operation within the current session: an isolated
        agent must be explicitly re-registered to participate again.
        """
        self._authorize(authority)
        was_active = agent_id in self._active_agents
        prior_status = self._active_agents.pop(agent_id, None)
        self._bindings.pop(agent_id, None)
        self._capabilities.pop(agent_id, None)
        self._overlaps.discard(agent_id)
        if self._local_store is not None:
            self._local_store.remove_actor(agent_id, _permit=self._store_permit)

        # Clear all local memory for the agent.
        self._tier_0_store.pop(agent_id, None)
        self._tier_1_store.pop(agent_id, None)

        self.log_action(
            action="isolate_agent",
            agent_id=agent_id,
            result_code="AGENT_ISOLATED",
            details={
                "was_active": was_active,
                "prior_status": prior_status,
                "tier_0_cleared": True,
                "tier_1_cleared": True,
                "invariant_references": ["CPC 4", "MTS 4"],
            },
        )

        return {
            "status": "isolated",
            "agent_id": agent_id,
            "was_active": was_active,
            "prior_status": prior_status,
        }

    # ------------------------------------------------------------------
    # Mode management (downgrade-only)
    # ------------------------------------------------------------------

    def downgrade_mode(self, *, authority=None) -> OperationalMode:
        """
        Step down the operational mode by one level.

        Sequence: NORMAL → DEGRADED → COOLDOWN → LOCKDOWN.
        RECOVERY is treated as equivalent to COOLDOWN for downgrade purposes.
        Control Plane can only cool down, NEVER heat up.
        """
        self._authorize(authority)
        current = self._operational_mode

        # RECOVERY is a transient mode — treat its position as between
        # COOLDOWN and LOCKDOWN in the degradation chain.
        if current == OperationalMode.RECOVERY:
            next_mode = OperationalMode.LOCKDOWN
        elif current == OperationalMode.LOCKDOWN:
            # Already at floor — stay here.
            next_mode = OperationalMode.LOCKDOWN
        else:
            try:
                idx = _DOWNGRADE_CHAIN.index(current)
                next_idx = min(idx + 1, len(_DOWNGRADE_CHAIN) - 1)
                next_mode = _DOWNGRADE_CHAIN[next_idx]
            except ValueError:
                # Unknown mode — default to LOCKDOWN (safest).
                next_mode = OperationalMode.LOCKDOWN

        self._operational_mode = next_mode

        self.log_action(
            action="downgrade_mode",
            agent_id="system",
            result_code="MODE_DOWNGRADED",
            details={
                "prior_mode": current.name,
                "new_mode": next_mode.name,
                "invariant_references": ["CPC 4"],
            },
        )

        return next_mode

    def get_mode(self) -> OperationalMode:
        """Return the current operational mode."""
        return self._operational_mode

    # ------------------------------------------------------------------
    # Memory tier management
    # ------------------------------------------------------------------

    def clear_tier_0(self, agent_id: str | None = None, *, authority=None) -> None:
        """
        Clear ephemeral (Tier 0) memory.

        If agent_id is provided, clears only that agent's store.
        Otherwise clears all Tier 0 data.

        Per MTS 4: Tier 0 is local to a single operation cycle and must be
        wiped at the operation boundary.  This method enforces that boundary.
        """
        self._authorize(authority)
        if self._local_store is not None:
            self._local_store.clear_operation(agent_id, _permit=self._store_permit)
            if (not self._local_store._empty(0, self._store_permit) if agent_id is None else
                    self._local_store._keys(agent_id, 0, self._store_permit)):
                raise RuntimeError("Fixture operation cleanup not confirmed")
        if agent_id is not None:
            cleared_count = 1 if agent_id in self._tier_0_store else 0
            self._tier_0_store.pop(agent_id, None)
            scope = agent_id
        else:
            cleared_count = len(self._tier_0_store)
            self._tier_0_store.clear()
            scope = "all"

        self.log_action(
            action="clear_tier_0",
            agent_id=scope,
            result_code="TIER_0_CLEARED",
            details={
                "scope": scope,
                "entries_cleared": cleared_count,
                "invariant_references": ["MTS 4"],
                "memory_tier": MemoryTier.TIER_0.name,
            },
        )

    def clear_tier_1(self, agent_id: str | None = None, *, authority=None) -> None:
        """
        Clear session (Tier 1) memory.

        ONLY performed when directed by Interposer or recovery sequence
        (MTS 4 — Tier 1 is not arbitrarily wipeable by Control Plane).

        If agent_id is provided, clears only that agent's store.
        Otherwise clears all Tier 1 data.
        """
        self._authorize(authority)
        if self._local_store is not None:
            self._local_store.clear_session_data(agent_id, _permit=self._store_permit)
            if (not self._local_store._empty(1, self._store_permit) if agent_id is None else
                    self._local_store._keys(agent_id, 1, self._store_permit)):
                raise RuntimeError("Fixture session cleanup not confirmed")
        if agent_id is not None:
            cleared_count = 1 if agent_id in self._tier_1_store else 0
            self._tier_1_store.pop(agent_id, None)
            scope = agent_id
        else:
            cleared_count = len(self._tier_1_store)
            self._tier_1_store.clear()
            scope = "all"

        self.log_action(
            action="clear_tier_1",
            agent_id=scope,
            result_code="TIER_1_CLEARED",
            details={
                "scope": scope,
                "entries_cleared": cleared_count,
                "invariant_references": ["MTS 4"],
                "memory_tier": MemoryTier.TIER_1.name,
            },
        )

    # ------------------------------------------------------------------
    # Interposer directive compliance
    # ------------------------------------------------------------------

    def apply_interposer_directive(self, directive: dict, *, authority=None) -> dict:
        """
        Comply with an Interposer directive unconditionally (IC 4).

        Supported directive types:
        - cooldown           → execute_cooldown
        - envelope_narrowing → log compliance (we do not hold envelopes)
        - identity_clamp     → log compliance (we are stateless w.r.t. identity)
        - memory_freeze      → freeze T1 writes (log and mark)
        - drift_escalation   → downgrade mode, clear T0
        - system_hazard      → downgrade to LOCKDOWN immediately

        Returns a compliance report dict.
        """
        self._authorize(authority)
        directive_type = directive.get("type", "unknown")
        trace_id = directive.get("trace_id", _new_trace_id())
        issuer = "local_control"

        if directive_type not in _DIRECTIVE_HANDLERS:
            # Unknown directive — safest response is to log and downgrade.
            self.log_action(
                action="apply_interposer_directive.unknown",
                agent_id="system",
                result_code="UNKNOWN_DIRECTIVE_SAFE_DOWNGRADE",
                details={
                    "trace_id": trace_id,
                    "directive_type": directive_type,
                    "issuer": issuer,
                    "invariant_references": ["IC 4"],
                },
            )
            self.downgrade_mode(authority=self._operator)
            return {
                "status": "unknown_directive_downgrade",
                "trace_id": trace_id,
                "directive_type": directive_type,
                "result_code": "UNKNOWN_DIRECTIVE_SAFE_DOWNGRADE",
            }

        # --- cooldown ---
        if directive_type == "cooldown":
            cooldown_result = self.execute_cooldown(directive, authority=self._operator)
            return {**cooldown_result, "directive_type": directive_type}

        # --- envelope_narrowing ---
        # Control Plane does not hold capability envelopes — it cannot widen
        # them (CPC 4 hard constraint).  Log compliance and acknowledge.
        if directive_type == "envelope_narrowing":
            self.log_action(
                action="apply_interposer_directive.envelope_narrowing",
                agent_id="system",
                result_code="ENVELOPE_NARROWING_ACKNOWLEDGED",
                details={
                    "trace_id": trace_id,
                    "issuer": issuer,
                    "note": (
                        "Control Plane does not hold capability envelopes "
                        "and cannot widen them.  Narrowing acknowledged; "
                        "no local state to adjust."
                    ),
                    "invariant_references": ["CPC 4", "IC 4"],
                },
            )
            return {
                "status": "acknowledged",
                "trace_id": trace_id,
                "directive_type": directive_type,
                "result_code": "ENVELOPE_NARROWING_ACKNOWLEDGED",
            }

        # --- identity_clamp ---
        # Control Plane is stateless w.r.t. identity.  No identity data to
        # clamp.  Acknowledge and log.
        if directive_type == "identity_clamp":
            self.log_action(
                action="apply_interposer_directive.identity_clamp",
                agent_id="system",
                result_code="IDENTITY_CLAMP_ACKNOWLEDGED",
                details={
                    "trace_id": trace_id,
                    "issuer": issuer,
                    "note": (
                        "Control Plane is stateless w.r.t. identity (CPC 4). "
                        "No identity data held; clamp has no local effect."
                    ),
                    "invariant_references": ["CPC 4", "IC 4"],
                },
            )
            return {
                "status": "acknowledged",
                "trace_id": trace_id,
                "directive_type": directive_type,
                "result_code": "IDENTITY_CLAMP_ACKNOWLEDGED",
            }

        # --- memory_freeze ---
        # Freeze Tier 1 writes.  We mark it via mode downgrade so that any
        # caller trying to write T1 checks mode first.  T0 is also cleared
        # (single-cycle boundary).
        if directive_type == "memory_freeze":
            self.clear_tier_0(authority=self._operator)
            self._tier_1_frozen = True
            # Downgrade to at least COOLDOWN to prevent T1 writes.
            if self._operational_mode == OperationalMode.NORMAL:
                self.downgrade_mode(authority=self._operator)  # NORMAL → DEGRADED
            if self._operational_mode == OperationalMode.DEGRADED:
                self.downgrade_mode(authority=self._operator)  # DEGRADED → COOLDOWN
            self.log_action(
                action="apply_interposer_directive.memory_freeze",
                agent_id="system",
                result_code="MEMORY_FREEZE_APPLIED",
                details={
                    "trace_id": trace_id,
                    "issuer": issuer,
                    "tier_0_cleared": True,
                    "tier_1_frozen": True,
                    "mode_after_freeze": self._operational_mode.name,
                    "invariant_references": ["MTS 4", "IC 4"],
                },
            )
            return {
                "status": "memory_freeze_applied",
                "trace_id": trace_id,
                "directive_type": directive_type,
                "result_code": "MEMORY_FREEZE_APPLIED",
                "mode_after_freeze": self._operational_mode.name,
            }

        # --- drift_escalation ---
        if directive_type == "drift_escalation":
            self.clear_tier_0(authority=self._operator)
            self._t2_writes_blocked = True
            new_mode = self.downgrade_mode(authority=self._operator)
            self.log_action(
                action="apply_interposer_directive.drift_escalation",
                agent_id="system",
                result_code="DRIFT_ESCALATION_APPLIED",
                details={
                    "trace_id": trace_id,
                    "issuer": issuer,
                    "new_mode": new_mode.name,
                    "tier_0_cleared": True,
                    "t2_writes_blocked": True,
                    "invariant_references": ["CPC 4", "IC 4", "MTS 4"],
                },
            )
            return {
                "status": "drift_escalation_applied",
                "trace_id": trace_id,
                "directive_type": directive_type,
                "result_code": "DRIFT_ESCALATION_APPLIED",
                "new_mode": new_mode.name,
            }

        # --- system_hazard ---
        # Maximum severity — immediately lock down.
        if directive_type == "system_hazard":
            self.clear_tier_0(authority=self._operator)
            self.clear_tier_1(authority=self._operator)
            self._tier_1_frozen = True
            self._t2_writes_blocked = True
            # Force all the way to LOCKDOWN regardless of current position.
            self._operational_mode = OperationalMode.LOCKDOWN
            self.log_action(
                action="apply_interposer_directive.system_hazard",
                agent_id="system",
                result_code="SYSTEM_HAZARD_LOCKDOWN",
                details={
                    "trace_id": trace_id,
                    "issuer": issuer,
                    "new_mode": OperationalMode.LOCKDOWN.name,
                    "tier_0_cleared": True,
                    "tier_1_cleared": True,
                    "invariant_references": ["CPC 4", "IC 4", "MTS 4", "GC 4"],
                },
            )
            return {
                "status": "system_hazard_lockdown",
                "trace_id": trace_id,
                "directive_type": directive_type,
                "result_code": "SYSTEM_HAZARD_LOCKDOWN",
                "new_mode": OperationalMode.LOCKDOWN.name,
            }

        # Should never reach here — all cases handled above.
        return {
            "status": "unhandled",
            "trace_id": trace_id,
            "directive_type": directive_type,
            "result_code": "DIRECTIVE_UNHANDLED",
        }

    # ------------------------------------------------------------------
    # Capability escalation — always refused
    # ------------------------------------------------------------------

    def attempt_escalation(self, trace_id=None, agent_id="caller") -> dict:
        """
        Control Plane CANNOT escalate capability.

        This method ALWAYS returns a refusal.  It exists so that any caller
        that mistakenly tries to use the Control Plane as an escalation path
        receives a deterministic, logged refusal rather than a silent failure.

        CPC 4 hard constraints violated by any escalation:
        - No widening capability envelopes.
        - No granting permissions.
        - No bypassing the Interposer.
        - No authorizing Tier 2 writes.
        - No overriding cooldown.
        - No lifting refusals.
        """
        trace_id = trace_id or _new_trace_id()

        self.log_action(
            action="attempt_escalation.refused",
            agent_id=agent_id,
            result_code=RefusalCode.CAPABILITY_ESCALATION.value,
            details={
                "trace_id": trace_id,
                "reason": (
                    "Control Plane is an execution coordinator only.  "
                    "It cannot escalate capability, widen envelopes, grant "
                    "permissions, bypass the Interposer, authorize T2 writes, "
                    "override cooldown, or lift refusals.  (CPC 4)"
                ),
                "invariant_references": ["CPC 4"],
                "safe_alternative": (
                    "Capability changes require human-prime authorisation "
                    "through the Interposer (IC 4)."
                ),
            },
        )

        return {
            "status": "refused",
            "trace_id": trace_id,
            "result_code": RefusalCode.CAPABILITY_ESCALATION.value,
            "refusal_code": RefusalCode.CAPABILITY_ESCALATION,
            "reason": (
                "Control Plane cannot escalate capability.  "
                "This is a hard constraint (CPC 4)."
            ),
            "safe_alternative": (
                "Capability changes require human-prime authorisation "
                "through the Interposer."
            ),
        }

    # ------------------------------------------------------------------
    # Audit logging
    # ------------------------------------------------------------------

    def log_action(
        self,
        action: str,
        agent_id: str,
        result_code: str,
        details: dict | None = None,
    ) -> str:
        """
        Create an AuditEntry and record it via the audit_log reference.

        Every action taken by the Control Plane MUST be logged here.
        Fields recorded: action ID, agent involved, invariant references,
        timestamp, geometry surface used, result code.
        """
        self._action_counter += 1
        action_id = f"cp-{self._action_counter:06d}-{_new_trace_id()}"
        details = details or {}

        entry = AuditEntry(
            entry_id=action_id,
            timestamp=_now(),
            component=ComponentID.CONTROL_PLANE,
            action=action,
            agent_involved=agent_id,
            invariant_references=details.get("invariant_references", []),
            geometry_surface=details.get("geometry_surface", None),
            result_code=result_code,
            trace_id=details.get("trace_id", None),
            details=details,
        )

        self._audit_log.record_confirmed(entry)
        return entry.entry_id

    def _evidence(self, action, actor, result, details):
        # Require a correlated new event even if the logging facade silently returns.
        start = len(self._audit_log)
        event_id = self.log_action(action, actor, result, details)
        if not event_id or not any(
                e.entry_id == event_id and e.action == action and e.agent_involved == actor
                and e.result_code == result and e.details == details
                for e in self._audit_log.get_entries()[start:]):
            raise OSError("Required local event missing")

    # ------------------------------------------------------------------
    # Agent state query
    # ------------------------------------------------------------------

    def get_agent_state(
        self,
        agent_id: str,
        requesting_agent_id: str | None = None, *, binding=None,
    ) -> dict:
        """
        Return the current operational state for an agent.

        Reports: active status, tier 0 key count, tier 1 key count,
        and current system operational mode.  Does NOT expose identity,
        geometry, or Tier 2 data (not our domain).
        """
        self._check_subject(agent_id, requesting_agent_id, binding)
        is_active = agent_id in self._active_agents
        t0_keys = list(self._tier_0_store.get(agent_id, {}).keys())
        t1_keys = list(self._tier_1_store.get(agent_id, {}).keys())

        return {
            "agent_id": agent_id,
            "active": is_active,
            "status": self._active_agents.get(agent_id, "not_registered"),
            "tier_0_key_count": len(t0_keys),
            "tier_1_key_count": len(t1_keys),
            "operational_mode": self._operational_mode.name,
        }

    # ------------------------------------------------------------------
    # Agent registration helpers (used by orchestration / demo harness)
    # ------------------------------------------------------------------

    def register_agent(self, agent_id: str, status: str = "ready", *, authority=None, capabilities=()):
        """
        Register an agent as active.

        This is an orchestration-level helper — it does NOT grant any
        capability, does NOT modify envelopes, and does NOT touch Tier 2.
        """
        self._authorize(authority)
        self._require_agent(agent_id)
        if status != "ready" or type(capabilities) not in (list,tuple,set,frozenset) or not all(
                type(c) is str and c.strip() for c in capabilities):
            raise ValueError("Invalid registration")
        if agent_id in self._active_agents:
            raise ValueError("Registration already active")
        if not self.gate_live() or self._operational_mode not in (OperationalMode.NORMAL, OperationalMode.DEGRADED):
            raise RuntimeError("Registration unavailable")
        self._capabilities[agent_id] = frozenset(capabilities)
        self._bindings[agent_id] = object()
        self._active_agents[agent_id] = status

        self.log_action(
            action="register_agent",
            agent_id=agent_id,
            result_code="AGENT_REGISTERED",
            details={
                "status": status,
                "invariant_references": ["CPC 4"],
            },
        )

        return self._bindings[agent_id]

    @classmethod
    def _contains_marker(cls, value, markers):
        if isinstance(value, dict):
            return any(type(k) is not str or k.lower() in markers or cls._contains_marker(v, markers)
                       for k, v in value.items())
        if isinstance(value, (list, tuple)):
            return any(cls._contains_marker(v, markers) for v in value)
        return False

    def _authorize(self, authority):
        if authority is not self._operator:
            raise PermissionError("Local operator capability required")

    def is_bound(self, agent, binding):
        return (not self._session_closed and type(agent) is str and agent in self._active_agents
                and binding is not None and self._bindings.get(agent) is binding)

    def _check_subject(self, agent, requester, binding):
        self._require_agent(agent)
        if type(requester) is not str or requester != agent or not self.is_bound(agent, binding):
            raise PermissionError("Inactive or unbound requester")

    def _continuity(self, data):
        # The decision remains a key heuristic. Unsupported containers cannot
        # silently turn a recognized adverse signal into ordinary evidence.
        if isinstance(data, Mapping):
            if self._stability_metrics.check_continuity_fault(data):
                return True
            normalized = {}
            for k, v in data.items():
                if not isinstance(k, (str, UserString)):
                    raise ValueError("Unsupported continuity key")
                if isinstance(k, UserString):
                    normalized[str(k)] = v
            if normalized and self._stability_metrics.check_continuity_fault(normalized):
                return True
            if type(data) is not dict or any(not isinstance(k, str) for k in data):
                raise ValueError("Non-plain evidence mapping")
            return any(self._continuity(v) for v in data.values())
        if isinstance(data, Sequence) and not isinstance(data, str):
            if any(self._continuity(v) for v in data):
                return True
            if type(data) not in (tuple, list):
                raise ValueError("Non-plain evidence sequence")
        elif type(data) not in (str, int, float, bool, type(None)):
            raise ValueError("Unsupported evidence value")
        return False

    def _keys(self, agent, tier):
        keys = set((self._tier_0_store, self._tier_1_store)[tier].get(agent, {}))
        if self._local_store is not None:
            keys.update(self._local_store._keys(agent, tier, self._store_permit))
        return keys

    def risk_evidence(self, agent, *, authority):
        self._authorize(authority)
        if agent not in self._active_agents:
            raise PermissionError("Inactive actor")
        metrics = self._stability_metrics
        if metrics.check_memory_bleed(self._keys(agent, 0), self._keys(agent, 1)):
            self._overlaps.add(agent)
        return (agent in self._overlaps,
                metrics.check_synergy_violation({agent: self._capabilities[agent]}),
                self._continuity(self._tier_0_store.get(agent, {}))
                or self._continuity(self._tier_1_store.get(agent, {})))

    def _read_live(self, store, actor, binding, permit):
        return (store is self._local_store and permit is self._store_permit
                and self._transaction is None and self.gate_live()
                and self.is_bound(actor, binding) and actor not in self._overlaps
                and not self._tier_1_frozen
                and self._operational_mode in (OperationalMode.NORMAL, OperationalMode.DEGRADED))

    def _recall_failure(self, store, permit):
        if store is not self._local_store or permit is not self._store_permit:
            raise PermissionError("Unbound recall")
        self._gate_failure(_new_trace_id())

    def _admit_recall(self, store, actor, tier, binding, permit):
        if not self._read_live(store, actor, binding, permit) or tier not in (0, 1):
            return False
        trace = _new_trace_id()
        try:
            bleed, synergy, continuity = self.risk_evidence(actor, authority=self._operator)
            req = dict(action="local_read", agent_id=actor, requesting_agent_id=actor,
                       source_tier=tier, target_tier=tier, memory_access="read", trace_id=trace,
                       memory_bleed_detected=bleed, synergy_violation=synergy,
                       continuity_fault=continuity, payload={"destination": "fixture"})
            verdict = checked_verdict(self._interposer.evaluate(deepcopy(req)), req)
            if not verdict.allowed:
                self._evidence("memory.refused", actor, verdict.refusal_code.value, {"trace_id": trace})
                if bleed or synergy or continuity:
                    self.verified_cooldown({"trace_id": trace, "reason": verdict.refusal_code.value},
                                           authority=self._operator)
                return False
            self._evidence("memory.read_authorized", actor, "GATED",
                            {"trace_id": trace, "gate_trace": verdict.trace_hash,
                             "request_digest": _payload_hash(req), "tier": tier})
            return self._read_live(store, actor, binding, permit)
        except Exception:
            self._gate_failure(trace)
            return False

    def write_tier_0(self, agent_id, key, value, requesting_agent_id=None, *,
                     source_tier=None, binding=None, authority=None):
        return self.write_local(agent_id, key, value, requesting_agent_id=requesting_agent_id,
            source_tier=source_tier, target_tier=0, binding=binding, authority=authority)

    def write_tier_1(self, agent_id, key, value, requesting_agent_id=None, *,
                     source_tier=None, binding=None, authority=None):
        return self.write_local(agent_id, key, value, requesting_agent_id=requesting_agent_id,
            source_tier=source_tier, target_tier=1, binding=binding, authority=authority)

    def write_local(self, agent_id, key, value, *, requesting_agent_id, source_tier,
                    target_tier, binding, authority, destination="control"):
        """Trusted local ingress only. A raw agent value is never a write capability."""
        self._authorize(authority)
        self._check_subject(agent_id, requesting_agent_id, binding)
        if type(key) is not str or not key.strip() or type(destination) is not str or destination not in ("control", "fixture"):
            raise ValueError("Invalid write destination")
        if type(source_tier) is not int or type(target_tier) is not int:
            raise ValueError("Explicit integer tiers required")
        trace = _new_trace_id()
        if (not self.gate_live() or self._transaction is not None
                or self._operational_mode not in (OperationalMode.NORMAL, OperationalMode.DEGRADED)
                or self._tier_1_frozen):
            self._evidence("memory.refused", agent_id, RefusalCode.COOLDOWN_ACTIVE.value, {"trace_id":trace})
            raise ValueError("Memory frozen")
        # Accept only plain, detachable values. Never execute user-defined copy hooks.
        def plain(v):
            if type(v) is dict:
                return all(type(k) is str and plain(x) for k, x in v.items())
            if type(v) in (list, tuple):
                return all(plain(x) for x in v)
            return type(v) in (str, int, bool, type(None)) or (type(v) is float and math.isfinite(v))
        if not plain(value):
            raise ValueError("Invalid local value")
        data = deepcopy(value)
        markers = self._stability_metrics._IDENTITY_MARKER_KEYS | {"system_parameters", "continuity_state"}
        if (self._contains_marker({key:data}, markers) or (target_tier == 1 and
                (any(k in key.lower() for k in ("identity","capability","envelope","geometry","invariant",
                                                "tier_2","t2_","human_prime"))
                 or self._contains_marker(data, {"capability","envelope","geometry","invariant","tier_2","t2_","human_prime"})))):
            raise ValueError("Protected marker")
        bleed, synergy, continuity = self.risk_evidence(agent_id, authority=authority)
        continuity = continuity or self._continuity({key:data})
        request = dict(action="local_write", agent_id=agent_id, requesting_agent_id=requesting_agent_id,
                       source_tier=source_tier, target_tier=target_tier, memory_access="write",
                       trace_id=trace, memory_bleed_detected=bleed, synergy_violation=synergy,
                       continuity_fault=continuity, payload=dict(key=key, value=data, destination=destination))
        try:
            verdict = checked_verdict(self._interposer.evaluate(deepcopy(request)), request)
        except Exception as exc:
            self._gate_failure_note(exc, trace)
            raise
        evidence = dict(trace_id=trace, source=source_tier, target=target_tier, destination=destination,
                        operation="write", request_digest=_payload_hash(request), gate_trace=verdict.trace_hash,
                        invariant_references=["4.1", "4.2", "4.4", "6.1"])
        if not verdict.allowed or source_tier != target_tier or target_tier not in (0,1):
            code = verdict.refusal_code or RefusalCode.MEMORY_TIER_VIOLATION
            try:
                self._evidence("memory.refused", agent_id, code.value, evidence)
                if bleed or synergy or continuity:
                    self.verified_cooldown({"trace_id": trace, "reason": code.value}, authority=authority)
            except Exception as exc:
                exc.add_note("refusal=" + code.value)
                self._gate_failure_note(exc, trace)
                raise
            raise PermissionError(code.value)

        # No readers or nested commits during the synchronous effect window.
        if self._transaction is not None:
            raise PermissionError("Another local transaction is active")
        event = dict(actor=agent_id, tier=target_tier, source_tier=source_tier, target_tier=target_tier,
                     memory_access="write", action=key, payload=data, entry_id=trace)
        self._transaction = (agent_id, binding, event)
        fixture = self._local_store
        before = None
        touched = False
        store = (self._tier_0_store, self._tier_1_store)[target_tier]
        old = store.get(agent_id)
        try:
            self._check_commit()
            self._evidence("memory.authorized", agent_id, "GATED", evidence)
            self._check_commit()
            if destination == "fixture":
                before = fixture._entry_ids(self._store_permit)
                touched = True
                result = fixture.append_event_log(deepcopy(event), _permit=self._store_permit)
                fixture._confirm_append(event, result, before, self._store_permit)
            else:
                candidate = {**(old or {}), key: data}
                self._check_commit()
                store[agent_id] = candidate
                touched = True
            self._check_commit()
            self._evidence("memory.committed", agent_id, "WRITTEN", evidence)
            self._check_commit()
            if destination == "fixture":
                fixture._confirm_append(event, result, before, self._store_permit)
            elif store.get(agent_id) is not candidate:
                raise RuntimeError("Control effect no longer present")
            # Latch the same key heuristic across both destinations. No payload
            # is retained in this evidence. Cleanup cannot erase the signal.
            overlap = self._stability_metrics.check_memory_bleed(
                self._keys(agent_id, 0), self._keys(agent_id, 1))
            self._check_commit()
            if overlap:
                self._overlaps.add(agent_id)
            return dict(status="written", actor=agent_id, **evidence)
        except BaseException as exc:
            # Revoke before any compensating callback, even for cancellation.
            self._force_lockdown()
            rollback = "not_needed"
            try:
                if touched and destination == "fixture":
                    fixture.discard_unconfirmed(target_tier, trace, _permit=self._store_permit)
                    if fixture._entry_ids(self._store_permit) != before:
                        raise RuntimeError("Residual store change")
                elif touched and store.get(agent_id) is candidate:
                    if old is None:
                        store.pop(agent_id, None)
                    else:
                        store[agent_id] = old
                if touched:
                    rollback = "completed"
            except Exception:
                rollback = "failed"
            exc.add_note("rollback=" + rollback)
            self._gate_failure_note(exc, trace, rollback)
            raise
        finally:
            self._transaction = None

    def _check_commit(self):
        actor, binding, _ = self._transaction
        self._check_subject(actor, actor, binding)
        if (not self.gate_live() or self._tier_1_frozen or actor in self._overlaps
                or self._operational_mode not in (OperationalMode.NORMAL, OperationalMode.DEGRADED)):
            raise PermissionError("Authority changed during commit")

    def _before_fixture_append(self, store, event, permit):
        if (self._transaction is None or store is not self._local_store
                or permit is not self._store_permit or repr(event) != repr(self._transaction[2])):
            raise PermissionError("Unbound memory effect")
        self._check_commit()

    def _gate_failure(self, trace, rollback=None):
        """Downward-only, with observed postconditions for each attempted step."""
        self._force_lockdown()
        outcomes = {"integrity": "unavailable"}
        if rollback is not None:
            outcomes["rollback"] = rollback
        for name, step in (
                ("cp_stop", lambda: self.stop(authority=self._operator)),
                ("gate_stop", lambda: self._interposer.stop(authority=self._operator)),
                ("cooldown", lambda: self.verified_cooldown(
                    {"trace_id": trace, "reason": "memory_gate_failure"}, authority=self._operator))):
            try:
                step()
                if name == "cp_stop" and not self.stop_verified():
                    raise RuntimeError("Stop unconfirmed")
                if name == "gate_stop" and not self._interposer.stopped:
                    raise RuntimeError("Interposer still running")
                outcomes[name] = "completed"
            except Exception:
                outcomes[name] = "failed"
        self._force_lockdown()
        outcomes.update(self.protections())
        try:
            self._evidence("GATE_FAILURE_STOP", "system", "REFUSED", {"trace_id": trace, **outcomes})
            outcomes["record"] = "completed"
        except Exception:
            outcomes["record"] = "failed"
        return outcomes

    def fail_closed(self, trace, *, authority=None):
        """R2 (R1-1). Operator-only fallback when a caller's own stop step failed.

        Runs the same independent sequence as an internal gate failure and
        guarantees LOCKDOWN, T1 freeze and T2 block on return.
        """
        self._authorize(authority)
        return self._gate_failure(trace)

    def _gate_failure_note(self, exc, trace, rollback=None):
        outcomes = self._gate_failure(trace, rollback)
        try:
            exc.add_note("gate_failure " + ", ".join(f"{k}={v}" for k, v in outcomes.items()))
        except Exception:
            pass
        return outcomes
