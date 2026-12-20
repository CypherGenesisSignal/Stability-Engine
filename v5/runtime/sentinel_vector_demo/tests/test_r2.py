"""R2 remediation tests: R1-1 operator authority consistency and gate-failure
hardening; R1-2 case-normalized continuity detection. Positive, negative and
adversarial cases. Uses the shared runtime fixture unchanged."""
import random
import unittest
from unittest.mock import patch

from core.audit_log import AuditLog
from core.control_plane import ControlPlane
from core.interposer import InvariantInterposer
from core.qams import QAMS
from core.stability_metrics import StabilityMetrics
from core.types import OperationalMode
from orchestration.purple_orchestrator import PurpleOrchestrator
from tsrl.tsrl1_observation import TSRL1Observation
from tsrl.tsrl2_routing import TSRL2Routing
from tsrl.tsrl3_stability import TSRL3Stability
import test_runtime_enforcement as fixtures


def _r1_continuity(session_state):
    """Verbatim R1 detector, kept as the reference for exact-case behavior."""
    for key in ("cross_session_data", "cache_continuity", "optimization_artifact",
                "shadow_copy", "tier_boundary_collapsed", "unauthorized_retention"):
        if session_state.get(key):
            return True
    if "linked_sessions" in session_state:
        linked = session_state["linked_sessions"]
        if isinstance(linked, (list, tuple, set)) and len(linked) > 1:
            return True
    return False


def _purple(cp, interposer, authority, audit):
    return PurpleOrchestrator(control_plane=cp, interposer=interposer, qams=QAMS(),
        stability_metrics=StabilityMetrics(), audit_log=audit, tsrl1=TSRL1Observation(),
        tsrl2=TSRL2Routing(), tsrl3=TSRL3Stability(), authority=authority)


class R2AuthorityConsistency(unittest.TestCase):
    def test_r2_cp_refuses_mismatched_or_missing_gate_authority(self):
        a, b = object(), object()
        for gate in (InvariantInterposer(authority=b), InvariantInterposer(), object()):
            with self.subTest(gate=type(gate).__name__), self.assertRaises(PermissionError):
                ControlPlane(interposer=gate, stability_metrics=StabilityMetrics(),
                             audit_log=AuditLog(), authority=a)
        ControlPlane(interposer=InvariantInterposer(authority=a), stability_metrics=StabilityMetrics(),
                     audit_log=AuditLog(), authority=a)  # positive control

    def test_r2_cp_refuses_lying_gate(self):
        class Liar:
            def accepts_authority(self, authority):
                return 1  # truthy, not True
        with self.assertRaises(PermissionError):
            ControlPlane(interposer=Liar(), stability_metrics=StabilityMetrics(),
                         audit_log=AuditLog(), authority=object())

    def test_r2_purple_refuses_foreign_gate_or_authority(self):
        a, b = object(), object()
        audit = AuditLog()
        gate = InvariantInterposer(authority=a)
        cp = ControlPlane(interposer=gate, stability_metrics=StabilityMetrics(), audit_log=audit, authority=a)
        for other, auth in ((InvariantInterposer(authority=a), a),  # same authority, different gate
                            (InvariantInterposer(authority=b), a),
                            (gate, b)):
            with self.subTest(auth=auth is a), self.assertRaises(PermissionError):
                _purple(cp, other, auth, audit)
        self.assertIsNotNone(_purple(cp, gate, a, audit))  # positive control

    def test_r2_accepts_authority_is_oracle_only(self):
        a = object()
        gate = InvariantInterposer(authority=a)
        self.assertIs(gate.accepts_authority(a), True)
        for wrong in (None, object(), "a", gate):
            self.assertIs(gate.accepts_authority(wrong), False)
        self.assertNotIn(a, [getattr(gate, n) for n in dir(gate)
                             if not n.startswith("_") and not callable(getattr(gate, n))])
        with self.assertRaises(AttributeError):
            gate._operator = object()
        self.assertIs(InvariantInterposer().accepts_authority(None), False)


class R2GateFailure(unittest.TestCase):
    setUp = fixtures.TestRuntimeEnforcement.setUp
    request = fixtures.TestRuntimeEnforcement._safe_request

    def _break_gate_and_write(self):
        with patch.object(self.interposer, "evaluate", side_effect=RuntimeError("gate down")):
            with self.assertRaises(RuntimeError) as ctx:
                self.commit("agent_blue", 1, "k", "v")
        return " ".join(getattr(ctx.exception, "__notes__", []))

    def _assert_locked(self):
        cp = self.control_plane
        self.assertIs(cp.get_mode(), OperationalMode.LOCKDOWN)
        self.assertTrue(cp.tier_1_frozen)
        self.assertTrue(cp.t2_writes_blocked)
        self.assertFalse(cp._tier_1_store.get("agent_blue", {}).get("k"))

    def _gate_stop_records(self):
        return [e for e in self.audit_log.get_entries() if e.action == "GATE_FAILURE_STOP"]

    def test_r2_each_step_failing_alone_leaves_others_and_lockdown(self):
        cp = self.control_plane
        cases = {
            "cp_stop": lambda: patch.object(cp, "stop", side_effect=RuntimeError()),
            "gate_stop": lambda: patch.object(self.interposer, "stop", side_effect=RuntimeError()),
            "cooldown": lambda: patch.object(cp, "execute_cooldown", side_effect=RuntimeError()),
        }
        for step, breaker in cases.items():
            with self.subTest(step=step):
                self.setUp()
                cp = self.control_plane
                with breaker():
                    notes = self._break_gate_and_write()
                self._assert_locked()
                self.assertIn(f"{step}=failed", notes)
                self.assertIn("record=completed", notes)
                self.assertEqual(len(self._gate_stop_records()), 1)
                self.assertEqual(self._gate_stop_records()[0].details[step], "failed")
                if step != "gate_stop":
                    self.assertTrue(self.interposer._stopped)
                    self.assertIn("gate_stop=completed", notes)

    def test_r2_record_failure_does_not_skip_stops(self):
        cp = self.control_plane
        original = cp.log_action
        def fail_incident(action, *a, **k):
            if action == "GATE_FAILURE_STOP":
                raise OSError("audit unavailable")
            return original(action, *a, **k)
        with patch.object(cp, "log_action", side_effect=fail_incident):
            notes = self._break_gate_and_write()
        self._assert_locked()
        self.assertTrue(self.interposer._stopped)
        self.assertIn("record=failed", notes)
        self.assertIn("cp_stop=completed", notes)
        self.assertIn("gate_stop=completed", notes)

    def test_r2_all_steps_failing_still_locks(self):
        cp = self.control_plane
        with patch.object(cp, "stop", side_effect=RuntimeError()), \
             patch.object(self.interposer, "stop", side_effect=RuntimeError()), \
             patch.object(cp, "execute_cooldown", side_effect=RuntimeError()), \
             patch.object(cp, "log_action", side_effect=OSError()):
            notes = self._break_gate_and_write()
        self._assert_locked()
        for step in ("cp_stop", "gate_stop", "cooldown", "record"):
            self.assertIn(f"{step}=failed", notes)
        self.assertFalse(self.assess(self.request())["allowed"])

    def test_r2_failed_rollback_still_stops(self):
        original = self.audit_log.record
        def lose_commit(entry):
            if entry.action == "memory.committed":
                raise OSError("disk")
            return original(entry)
        with patch.object(self.audit_log, "record", side_effect=lose_commit), \
             patch.object(self.memory, "discard_unconfirmed", side_effect=RuntimeError("rollback")):
            with self.assertRaises(OSError) as ctx:
                self.commit("demo_agent", 1, "rb", "v", destination="fixture")
        notes = " ".join(ctx.exception.__notes__)
        self.assertIn("rollback=failed", notes)
        self.assertIn("gate_stop=completed", notes)
        self.assertTrue(self.interposer._stopped)
        self.assertIs(self.control_plane.get_mode(), OperationalMode.LOCKDOWN)
        self.assertTrue(self._gate_stop_records())

    def test_r2_cp_stop_restricts_before_fixture_clear(self):
        cp = self.control_plane
        with patch.object(self.memory, "clear_operation", side_effect=RuntimeError()):
            with self.assertRaises(RuntimeError):
                cp.stop(authority=self.operator)
        self.assertIs(cp.get_mode(), OperationalMode.LOCKDOWN)
        self.assertTrue(cp.tier_1_frozen and cp.t2_writes_blocked)
        with self.assertRaises(PermissionError):
            cp.stop(authority=object())

    def test_r2_purple_failure_steps_independent_and_incident_returned(self):
        for broken in ("gate_stop", "cp_stop", "record"):
            with self.subTest(broken=broken):
                self.setUp()
                patches = {"gate_stop": patch.object(self.interposer, "stop", side_effect=RuntimeError()),
                           "cp_stop": patch.object(self.control_plane, "stop", side_effect=RuntimeError()),
                           "record": patch.object(self.audit_log, "record", side_effect=OSError())}
                with patch.object(self.interposer, "evaluate", return_value=None), patches[broken]:
                    result = self.assess(self.request())
                self.assertFalse(result["allowed"])
                self.assertEqual(result["incident"][broken], "failed")
                for other in {"gate_stop", "cp_stop", "record"} - {broken}:
                    self.assertEqual(result["incident"][other], "completed")
                self.assertEqual(result["operational_mode"], "LOCKDOWN")
                self.assertIs(result["incident"]["cp_locked"], True)
                self.assertIs(self.control_plane.get_mode(), OperationalMode.LOCKDOWN)
                if broken == "cp_stop":
                    self.assertEqual(result["incident"]["cp_fallback"], "completed")
                with self.assertRaises((ValueError, PermissionError)):
                    self.commit("agent_red", 1, "after", 1)
                self.assertFalse(self.assess(self.request())["allowed"])

    def test_r2_purple_fallback_failure_reported(self):
        with patch.object(self.interposer, "evaluate", return_value=None), \
             patch.object(self.control_plane, "stop", side_effect=RuntimeError()), \
             patch.object(self.control_plane, "fail_closed", side_effect=RuntimeError()), \
             patch.object(self.control_plane, "execute_cooldown", side_effect=RuntimeError()):
            result = self.assess(self.request())
        self.assertEqual(result["incident"]["cp_fallback"], "failed")
        self.assertIs(result["incident"]["cp_locked"], False)
        self.assertEqual(result["operational_mode"], "LOCKDOWN")
        self.assertFalse(self.assess(self.request())["allowed"])
        with self.assertRaises(PermissionError):
            self.control_plane.fail_closed("t", authority=object())


class R2ContinuityCase(unittest.TestCase):
    setUp = fixtures.TestRuntimeEnforcement.setUp
    request = fixtures.TestRuntimeEnforcement._safe_request

    VARIANTS = ("Cross_Session_Data", "CACHE_CONTINUITY", "Optimization_Artifact",
                "SHADOW_copy", "Tier_Boundary_Collapsed", "UNAUTHORIZED_RETENTION")

    def test_r2_case_variants_detected(self):
        m = self.metrics
        for key in self.VARIANTS:
            self.assertTrue(m.check_continuity_fault({key: True}), key)
        self.assertTrue(m.check_continuity_fault({"Linked_Sessions": ["a", "b"]}))
        self.assertTrue(m.check_continuity_fault({"cache_continuity": False, "Cache_Continuity": True}))
        class Key(str):
            pass
        self.assertTrue(m.check_continuity_fault({Key("Shadow_Copy"): 1}))

    def test_r2_semantics_preserved(self):
        m = self.metrics
        for value in (False, 0, "", [], None):
            self.assertFalse(m.check_continuity_fault({"Cross_Session_Data": value}))
        self.assertFalse(m.check_continuity_fault({"LINKED_SESSIONS": ["only"]}))
        self.assertFalse(m.check_continuity_fault({"my_shadow_copy_note": True, 7: True, ("x",): 1}))
        self.assertFalse(m.check_continuity_fault({}))
        rng = random.Random(20261219)
        keys = ["cross_session_data", "cache_continuity", "optimization_artifact", "shadow_copy",
                "tier_boundary_collapsed", "unauthorized_retention", "linked_sessions", "other", "data"]
        values = [True, False, 0, 1, "", "x", [], ["a"], ["a", "b"], ("a", "b"), {"a", "b"}, None]
        for _ in range(2000):
            state = {rng.choice(keys): rng.choice(values) for _ in range(rng.randint(0, 5))}
            self.assertIs(m.check_continuity_fault(state), _r1_continuity(state), state)

    def test_r2_nested_case_variants_detected(self):
        cp = self.control_plane
        for shape in ({"a": {"b": {"Cache_Continuity": True}}},
                      {"a": [{"Shadow_Copy": 1}]},
                      {"a": [[{"LINKED_SESSIONS": ["s1", "s2"]}]]},
                      [{"x": ({"Cross_Session_Data": "y"},)}]):
            self.assertTrue(cp._continuity(shape), shape)
        self.assertFalse(cp._continuity({"a": [{"Cache_Continuity": False}]}))

    def test_r2_live_assessment_refuses_case_variant(self):
        payload = self.request()["payload"]
        payload["meta"] = [{"Cross_Session_Data": {"prior": "S1"}}]
        result = self.assess(self.request(payload=payload))
        self.assertFalse(result["allowed"])
        self.assertEqual(result["refusal_code"], "REFUSAL_EMERGENT_MEMORY")
        self.assertIsNone(self.geometry.last_payload)
        self.assertNotEqual(self.control_plane.get_mode(), OperationalMode.NORMAL)

    def test_r2_commit_refuses_case_variant(self):
        with self.assertRaises(PermissionError):
            self.commit("agent_blue", 1, "note", {"x": [{"Unauthorized_Retention": True}]})
        self.assertNotIn("note", self.control_plane._tier_1_store.get("agent_blue", {}))
        self.commit("agent_red", 1, "note", {"x": [{"retention": True}]})  # positive control


if __name__ == "__main__":
    unittest.main()
