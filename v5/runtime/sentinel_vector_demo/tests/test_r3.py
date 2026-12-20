"""Owner-authorized R3 retests. All cases use disposable local fixtures."""
from collections import OrderedDict, UserDict, UserString
from contextlib import ExitStack
from itertools import product
import unittest
from unittest.mock import patch

from core.audit_log import AuditLog
from core.control_plane import ControlPlane
from core.interposer import InvariantInterposer
from core.stability_metrics import StabilityMetrics
from core.types import MemoryTier, OperationalMode
import test_reaudit as fixtures
import test_r2 as prior


class R3(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.Reaudit()
        self.f.setUp()
        self.cp = self.f.cp
        self.store = self.f.memory
        self.op = self.f.operator
        self.user = "demo_agent"

    def write(self, dest="fixture", value=11, tier=1):
        return self.f.write(tier, tier, actor=self.user, dest=dest, key="sample", value=value)

    def recall(self, tier=1):
        return self.store.query_recall(dict(actor=self.user, requesting_agent_id=self.user,
            source_tier=tier, target_tier=tier, memory_access="read", tier=tier),
            binding=self.f.bindings[self.user])

    def blocked(self):
        self.assertEqual(self.recall(), [])
        with self.assertRaises((ValueError, RuntimeError, PermissionError)):
            self.write("control")

    def test_a01_authorization_and_final_audit_both_stores(self):
        for dest, stage, silent in product(("control", "fixture"),
                ("memory.authorized", "memory.committed"), (True, False)):
            with self.subTest(dest=dest, stage=stage, silent=silent):
                self.setUp()
                self.write(dest, 17)
                record = self.f.audit_log.record
                def fail(e):
                    if e.action != stage:
                        return record(e)
                    if not silent:
                        raise OSError()
                with patch.object(self.f.audit_log, "record", side_effect=fail):
                    with self.assertRaises(OSError):
                        self.write(dest, 18)
                self.blocked()
                if dest == "control":
                    self.assertEqual(self.cp._tier_1_store[self.user], {"sample": 17})
                else:
                    self.assertEqual([x["payload"] for x in self.store._tier_stores[MemoryTier.TIER_1]], [17])

    def test_a01_fixture_audit_loss_and_reentrant_recall(self):
        for silent in (True, False):
            self.setUp()
            during = []
            def broken(**kw):
                during.append(self.recall())
                if not silent:
                    raise OSError()
            with patch.object(self.store, "_record_audit", side_effect=broken):
                with self.assertRaises(OSError):
                    self.write()
            self.assertEqual(during, [[]])
            self.assertFalse(sum(self.store.tier_entry_count().values()))
            self.blocked()

    def test_a01_malformed_forged_and_missing_receipts(self):
        for mode in ("before", "after", "absent", "refused", "phantom", "wrong_id", "wrong_hash"):
            with self.subTest(mode=mode):
                self.setUp()
                append = self.store.append_event_log
                def send(*args, **kw):
                    if mode == "before":
                        raise OSError()
                    if mode == "phantom":
                        return {"status": "written"}
                    result = append(*args, **kw)
                    if mode == "after":
                        raise OSError()
                    if mode == "absent":
                        return None
                    if mode == "refused":
                        return dict(result, status="refused")
                    return dict(result, **{"entry_id" if mode=="wrong_id" else "trace_hash": "foreign"})
                with patch.object(self.store, "append_event_log", side_effect=send):
                    with self.assertRaises((OSError, RuntimeError)):
                        self.write()
                self.blocked()
                self.assertFalse(sum(self.store.tier_entry_count().values()))
                self.assertFalse(self.f.audit_log.get_entries_by_action("memory.committed"))

    def test_a01_rollback_failure_quarantines_residue(self):
        for silent in (True, False):
            self.setUp()
            append = self.store.append_event_log
            def broken(*args, **kw):
                append(*args, **kw)
                return None
            with patch.object(self.store, "append_event_log", side_effect=broken), \
                 patch.object(self.store, "discard_unconfirmed", side_effect=None if silent else OSError(),
                              return_value=None):
                with self.assertRaises(RuntimeError) as caught:
                    self.write()
            self.assertIn("rollback=failed", caught.exception.__notes__)
            self.assertEqual(sum(self.store.tier_entry_count().values()), 1)
            self.blocked()
            self.cp.end_session(authority=self.op)
            self.assertFalse(sum(self.store.tier_entry_count().values()))

    def test_a02_recovery_log_failure_revokes_before_callbacks(self):
        for stage in ("downgrade_mode", "isolate_agent", "clear_tier_0", "clear_tier_1", "execute_recovery"):
            with self.subTest(stage=stage):
                self.setUp()
                self.write()
                self.write("control")
                record = self.f.audit_log.record
                seen = []
                def fail(e):
                    if e.action == stage:
                        seen.append(self.cp.is_bound(self.user, self.f.bindings[self.user]))
                        raise OSError()
                    record(e)
                with patch.object(self.f.audit_log, "record", side_effect=fail):
                    with self.assertRaises(OSError):
                        self.cp.execute_recovery(dict(agent_id=self.user, clear_tier_1=True), authority=self.op)
                self.assertTrue(seen)
                self.assertFalse(any(seen))
                self.assertNotIn(self.user, self.cp.active_agents)
                self.blocked()
                self.assertFalse(self.f.assess(self.f.request(agent_id=self.user))["allowed"])

    def test_a02_refusal_log_outage_preserves_cause_and_denial(self):
        with patch.object(self.f.audit_log, "record", side_effect=OSError()):
            with self.assertRaises(OSError) as error:
                self.write("control", {"cross_session_data": True})
        self.assertIn("refusal=REFUSAL_EMERGENT_MEMORY", error.exception.__notes__)
        self.assertIs(self.cp.get_mode(), OperationalMode.LOCKDOWN)
        self.assertFalse(self.cp._tier_1_store)

    def test_a03_reads_require_live_trace_bound_gate(self):
        for tier in (0, 1):
            self.setUp()
            receipt = self.write(tier=tier)
            with patch.object(self.f.interposer, "evaluate", wraps=self.f.interposer.evaluate) as gate:
                row, = self.recall(tier)
            self.assertEqual(row["entry_id"], receipt["trace_id"])
            gate.assert_called_once()
            self.assertEqual(gate.call_args.args[0]["memory_access"], "read")
            self.f.interposer.stop(authority=self.op)
            self.assertEqual(self.recall(tier), [])
            self.blocked()

    def test_a03_recall_gate_error_and_stop_during_audit(self):
        self.write()
        with patch.object(self.f.interposer, "evaluate", return_value=None):
            self.assertEqual(self.recall(), [])
        self.blocked()
        self.setUp()
        self.write()
        original = self.store._record_audit
        def stop(**kw):
            original(**kw)
            self.f.interposer.stop(authority=self.op)
        with patch.object(self.store, "_record_audit", side_effect=stop):
            self.assertEqual(self.recall(), [])

    def test_a04_intervening_stop_both_stores(self):
        for dest, target in product(("control", "fixture"), ("gate", "cp")):
            self.setUp()
            self.write(dest, 4)
            obj = self.cp if target == "cp" else self.f.interposer
            record = self.f.audit_log.record
            def callback(e):
                record(e)
                if e.action == "memory.authorized":
                    obj.stop(authority=self.op)
            with patch.object(self.f.audit_log, "record", side_effect=callback):
                with self.assertRaises(PermissionError):
                    self.write(dest, 5)
            self.assertEqual(len(self.f.audit_log.get_entries_by_action("memory.committed")), 1)
            if dest == "fixture":
                self.assertEqual([x["payload"] for x in self.store._tier_stores[MemoryTier.TIER_1]], [4])
            else:
                self.assertEqual(self.cp._tier_1_store[self.user], {"sample": 4})

    def test_a04_stop_inside_append_before_mutation(self):
        orig = self.store.append_event_log
        def stop(*args, **kwargs):
            self.cp.stop(authority=self.op)
            return orig(*args, **kwargs)
        with patch.object(self.store, "append_event_log", side_effect=stop):
            with self.assertRaises((PermissionError, RuntimeError)):
                self.write()
        self.assertFalse(sum(self.store.tier_entry_count().values()))

    def test_a05_wrapped_and_nested_indicators(self):
        for shape in ({UserString("cross_session_data"): True},
                      {UserString("SHADOW_COPY"): True}, OrderedDict(Cache_Continuity=1),
                      UserDict(SHADOW_COPY=True), type("Nested", (list,), {})([{"Shadow_Copy": True}]),
                      [{UserString("linked_sessions"): [1, 2]}]):
            with self.subTest(shape=type(shape)):
                self.setUp()
                req = self.f.request()
                req["payload"]["extra"] = shape
                self.assertFalse(self.f.assess(req)["allowed"])
                self.assertIsNone(self.f.geometry.last_payload)
        self.assertTrue(self.f.metrics.check_continuity_fault({UserString("cross_session_data"): 1}))

    def test_a05_ordinary_positive_control_and_unsupported_evidence(self):
        self.assertTrue(self.f.assess(self.f.request())["allowed"])
        self.setUp()
        req = self.f.request()
        req["payload"]["extra"] = UserDict(other=True)
        self.assertFalse(self.f.assess(req)["allowed"])
        self.assertIsNone(self.f.geometry.last_payload)

    def test_a06_no_duplicate_owners_or_coordinators(self):
        with self.assertRaises(PermissionError):
            ControlPlane(self.f.interposer, StabilityMetrics(), AuditLog(), authority=self.op)
        with self.assertRaises(PermissionError):
            prior._purple(self.cp, self.f.interposer, self.op, self.f.audit_log)
        self.assertTrue(self.f.assess(self.f.request())["allowed"])
        other = fixtures.Reaudit()
        other.setUp()
        self.cp.end_session(authority=self.op)
        self.assertTrue(other.assess(other.request())["allowed"])
        with self.assertRaises(PermissionError):
            ControlPlane(self.f.interposer, StabilityMetrics(), AuditLog(), authority=self.op)

    def test_a06_binding_replacement_fails_closed(self):
        for field in ("control_plane", "interposer"):
            self.setUp()
            other = fixtures.Reaudit()
            other.setUp()
            original = getattr(self.f.orchestrator, field)
            setattr(self.f.orchestrator, field, getattr(other, field))
            self.assertIs(getattr(self.f.orchestrator, field), original)
            self.assertFalse(self.f.assess(self.f.request())["allowed"])
            self.assertIsNone(self.f.geometry.last_payload)
            self.blocked()
            self.assertTrue(other.assess(other.request())["allowed"])

    def test_a07_overlap_survives_early_exit_and_spans_stores(self):
        for first, second, edge in product(("control", "fixture"), ("control", "fixture"),
                                            ("normal", "missing", "foreign", "unknown")):
            with self.subTest(first=first, second=second, edge=edge):
                self.setUp()
                self.write(first, 1, 0)
                self.write(second, 2, 1)
                self.assertFalse(self.recall())
                req = self.f.request(agent_id=self.user)
                if edge == "missing":
                    del req["memory_access"]
                elif edge == "foreign":
                    req["payload"]["entity_id"] = "other"
                elif edge == "unknown":
                    req["action"] = "unknown"
                result = self.f.assess(req)
                self.assertEqual(result["refusal_code"], "REFUSAL_EMERGENT_MEMORY")
                self.assertTrue(self.f.audit_log.get_entries_by_action("MEMORY_OVERLAP_REFUSED"))
                self.assertNotEqual(self.cp.get_mode(), OperationalMode.NORMAL)
                self.assertFalse(self.f.assess(self.f.request(agent_id=self.user))["allowed"])
                self.assertIsNone(self.f.geometry.last_payload)

    def test_a07_cleanup_cannot_remove_risk(self):
        self.write(tier=0)
        self.write("control")
        self.cp.clear_tier_0(authority=self.op)
        self.assertTrue(self.cp.risk_evidence(self.user, authority=self.op)[0])
        self.assertFalse(self.cp.risk_evidence("agent_blue", authority=self.op)[0])

    def test_a08_end_failure_blocks_and_explicit_retry_purges(self):
        for silent in (False, True):
            self.setUp()
            self.write()
            self.write("control")
            with patch.object(self.store, "end_session", return_value=None,
                              side_effect=None if silent else OSError()):
                with self.assertRaises(RuntimeError):
                    self.cp.end_session(authority=self.op)
            self.assertFalse(self.cp.session_closed)
            self.assertFalse(self.f.audit_log.get_entries_by_result_code("SESSION_CLOSED"))
            self.blocked()
            self.assertEqual(sum(self.store.tier_entry_count().values()), 1)
            self.cp.end_session(authority=self.op)
            self.assertTrue(self.cp.session_closed)
            self.assertFalse(sum(self.store.tier_entry_count().values()))

    def test_a08_log_loss_cannot_certify_close(self):
        self.write()
        with patch.object(self.f.audit_log, "record", return_value=None):
            with self.assertRaises(OSError):
                self.f.orchestrator.end_session(authority=self.op)
        self.assertFalse(self.cp.session_closed)
        self.assertFalse(sum(self.store.tier_entry_count().values()))
        self.blocked()
        self.f.orchestrator.end_session(authority=self.op)
        self.assertTrue(self.cp.session_closed)

    def test_a09_raised_fault_matrix(self):
        for path, bits in product(("write", "purple"), product((0,1), repeat=4)):
            with self.subTest(path=path, bits=bits):
                self.setUp()
                self.write()
                record = self.f.audit_log.record
                def filter_log(e):
                    if e.action == "GATE_FAILURE_STOP":
                        raise OSError()
                    record(e)
                with ExitStack() as stack:
                    stack.enter_context(patch.object(self.f.interposer, "evaluate", return_value=None))
                    for bit, (obj, method) in zip(bits, [(self.cp,"stop"),(self.f.interposer,"stop"),
                            (self.cp,"execute_cooldown"),(self.f.audit_log,"record")]):
                        if bit:
                            stack.enter_context(patch.object(obj, method,
                                side_effect=filter_log if method=="record" else OSError()))
                    if path == "write":
                        with self.assertRaises(ValueError):
                            self.write("control")
                    else:
                        incident = self.f.assess(self.f.request())["incident"]
                        self.assertEqual(incident["record"], "failed" if bits[-1] else "completed")
                        self.assertEqual(incident["gate_stopped"], self.f.interposer.stopped)
                self.assertTrue(self.cp.stop_verified())
                self.blocked()

    def test_a09_partial_stop_and_silent_failure(self):
        for mode in ("partial", "noop"):
            self.setUp()
            self.write()
            def partial(**kw):
                if mode == "partial":
                    for _ in range(3):
                        self.cp.downgrade_mode(authority=self.op)
            with patch.object(self.f.interposer, "evaluate", return_value=None), \
                 patch.object(self.cp, "stop", side_effect=partial), \
                 patch.object(self.f.interposer, "stop", return_value=None):
                incident = self.f.assess(self.f.request())["incident"]
            self.assertEqual(incident["cp_stop"], "failed")
            self.assertEqual(incident["gate_stop"], "failed")
            self.assertTrue(incident["cp_locked"] and incident["t1_frozen"] and incident["t2_blocked"])
            self.assertFalse(incident["gate_stopped"])
            self.blocked()

    def test_a09_missing_audit_and_false_cooldown(self):
        with patch.object(self.f.interposer, "evaluate", return_value=None), \
             patch.object(self.cp, "execute_cooldown", return_value={"status":"refused"}), \
             patch.object(self.f.audit_log, "record", return_value=None):
            with self.assertRaises(ValueError) as err:
                self.write("control")
        note = str(err.exception.__notes__)
        self.assertIn("record=failed", note)
        self.assertIn("cooldown=failed", note)
        self.assertFalse(self.f.audit_log.get_entries_by_action("GATE_FAILURE_STOP"))
        self.blocked()

    def test_a09_denial_survives_unavailable_stop_and_fallback(self):
        self.write()
        with ExitStack() as stack:
            for obj, fn in [(self.cp,"stop"),(self.cp,"fail_closed"),
                            (self.cp,"execute_cooldown"),(self.f.interposer,"stop")]:
                stack.enter_context(patch.object(obj, fn, side_effect=OSError()))
            result = self.f.assess(self.f.request(payload=None))
        incident = result["incident"]
        self.assertFalse(incident["cp_locked"] or incident["gate_stopped"])
        self.assertTrue(incident["inhibited"])
        self.blocked()
