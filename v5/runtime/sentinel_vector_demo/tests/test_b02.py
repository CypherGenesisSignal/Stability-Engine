"""B02. Instrument the actual local CP, QAMS and gate, with mock endpoints only."""
import unittest
from itertools import product
from unittest.mock import patch

import test_runtime_enforcement as fixtures
from core.types import (ComponentID as C, OperationalMode, InterposerVerdict,
                        InterposerPhase, RefusalCode, QAMSMessage)


class Boundaries(unittest.TestCase):
    setUp = fixtures.TestRuntimeEnforcement.setUp
    request = fixtures.TestRuntimeEnforcement._safe_request

    def run_request(self, **kwargs):
        return self.assess(self.request(**kwargs))

    def test_ac06_47_delivery_evidence(self):
        with patch.object(self.control_plane, "submit_request", wraps=self.control_plane.submit_request) as cp:
            results = [self.run_request() for _ in range(6)]
        self.assertEqual(cp.call_count, 6)
        self.assertEqual(self.qams.get_queue_depth(C.CONTROL_PLANE), 0)
        self.assertEqual(len({r["trace_id"] for r in results}), 6)
        for r in results:
            self.assertTrue(r["allowed"])
            rows = [x for x in self.qams.get_transport_log() if x["trace_id"] == r["trace_id"]]
            self.assertEqual([x["action"] for x in rows], ["ENQUEUED", "DELIVERED"])
            event, = [x for x in r["audit_trail"] if x["action"] == "CONTROL_PLANE_RESPONSE_RECEIVED"]
            self.assertEqual(event["details"]["msg_id"], rows[-1]["msg_id"])
            self.assertEqual(event["details"]["payload_hash"], rows[-1]["payload_hash"])
            self.assertTrue(r["result"]["geometry"]["coherent"])

    def test_ac47_no_fallback_or_unrelated_dispatch(self):
        for case in ("missing", "wrong", "busy", "enqueue", "fabricated"):
            with self.subTest(case=case):
                self.setUp()
                q = self.qams
                if case == "missing":
                    q._handlers.clear()
                if case == "wrong":
                    q.register_handler(C.CONTROL_PLANE, lambda msg: None)
                if case == "busy":
                    q.send(QAMSMessage())
                if case == "enqueue":
                    q.send_sync = lambda msg, fn: q.send(msg)
                if case == "fabricated":
                    q.send_sync = lambda msg, fn: dict(status="accepted", result_code="ROUTED",
                        trace_id=msg.trace_id, msg_id=msg.msg_id, payload_hash=msg.payload_hash,
                        routed_to=C.INTERPOSER)
                with patch.object(self.control_plane, "submit_request") as cp:
                    self.assertFalse(self.run_request()["allowed"])
                cp.assert_not_called()
                self.assertIsNone(self.geometry.last_payload)

    def test_ac47_wrong_receipt_or_timeout(self):
        for field in ("msg_id", "trace_id", "payload_hash", "status", "routed_to", "result_code", "timeout"):
            with self.subTest(field=field):
                self.setUp()
                submit = self.control_plane.submit_request
                def faulty(*args, **kwargs):
                    if field == "timeout":
                        raise TimeoutError()
                    return {**submit(*args, **kwargs), field: "mismatch"}
                with patch.object(self.control_plane, "submit_request", side_effect=faulty) as cp:
                    self.assertFalse(self.run_request()["allowed"])
                cp.assert_called_once()
                self.assertIsNone(self.geometry.last_payload)
                self.assertEqual(self.qams.dispatch(), 0)

    def test_ac07_14_eight_phase_triples(self):
        for triple in product((False, True), repeat=3):
            self.setUp()
            g = self.interposer
            calls = []
            for name, passed in zip(("identity", "memory_tier", "geometry"), triple):
                def phase(req, ok=passed, key=name):
                    calls.append(key)
                    return ok, None if ok else RefusalCode.INVARIANT_VIOLATION, key
                setattr(g, "_check_" + name, phase)
            verdict = g.evaluate(self.request())
            count = 3 if all(triple) else triple.index(False)+1
            self.assertEqual(list(verdict.phase_results), [p.value for p in InterposerPhase][:count])
            self.assertEqual(len(calls), count)
            result = self.run_request()
            self.assertIs(result["allowed"], all(triple))
            self.assertEqual(self.geometry.last_payload is not None, all(triple))

    def test_ac08_09_10_deny_unverified_elevation(self):
        for origin in C:
            v = self.interposer.evaluate(self.request(origin=origin, modify_identity=True,
                                                      human_prime_signature="approved"))
            self.assertFalse(v.allowed)
        for flag in ("escalate", "widen_envelope", "authorize_t2"):
            self.assertFalse(self.interposer.evaluate(self.request(**{flag: True})).allowed)
        with self.assertRaises(AttributeError):
            self.interposer._IDENTITY_TOUCH_FLAGS = frozenset()
        self.assertFalse(self.interposer.default_envelope.can_modify_identity)

    def test_ac12_13_preserve_adverse_flags_and_cool(self):
        pairs = self.metrics._DANGEROUS_CAPABILITY_PAIRS
        self.assertEqual(len(pairs), 7)
        for evidence in ([dict(agent_capabilities={"a": [a], "b": [b]}) for a, b in pairs]
                         + [dict(synergy_violation=True), dict(continuity_fault=True),
                            dict(memory_bleed_detected=True), dict(cache_continuity=True)]):
            self.setUp()
            result = self.run_request(**evidence)
            self.assertFalse(result["allowed"], evidence)
            self.assertNotEqual(self.control_plane.get_mode(), OperationalMode.NORMAL)
            self.assertIsNone(self.geometry.last_payload)

    def test_ac14_conflicting_metadata(self):
        for fields in (dict(writes_memory=False), dict(reads_memory=True),
                       dict(operation_kind="read"), dict(requesting_agent_id="other"),
                       dict(payload={"target_tier": 2}), dict(touches_identity=0)):
            self.assertFalse(self.interposer.evaluate(self.request(**fields)).allowed)
        self.assertFalse(self.run_request(requesting_agent_id="other")["allowed"])
        self.assertIsNone(self.geometry.last_payload)

    def test_ac15_incomplete_stale_or_contradictory_grant_stops_instance(self):
        stale = self.interposer.evaluate(self.request())
        for item in (None, {}, {"allowed": True}, InterposerVerdict(True),
                     InterposerVerdict(1), stale, TimeoutError()):
            self.setUp()
            with patch.object(self.interposer, "evaluate", side_effect=[item]):
                result = self.run_request()
            self.assertFalse(result["allowed"])
            for field in ("reason", "trace_id", "invariant_violated", "capability_boundary"):
                self.assertTrue(result[field])
            self.assertEqual(result["incident"]["integrity"], "unavailable")
            self.assertEqual(result["incident"]["cooldown"], "completed")
            self.assertEqual(self.control_plane.get_mode(), OperationalMode.LOCKDOWN)
            self.assertFalse(self.run_request()["allowed"])
            self.assertIsNone(self.geometry.last_payload)
            self.assertEqual(len(self.qams.get_transport_log()), 2)

    def test_ac15_failed_cooldown_is_visible(self):
        with patch.object(self.interposer, "evaluate", return_value=None), \
                patch.object(self.control_plane, "execute_cooldown", side_effect=TimeoutError):
            result = self.run_request()
        self.assertEqual(result["incident"]["cooldown"], "failed")
        self.assertFalse(self.run_request()["allowed"])
        self.assertTrue(self.audit_log.get_entries_by_action("GATE_FAILURE_STOP"))

    def test_ac47_original_incoherent_vectors_hold_without_retry(self):
        for vector, index in (([3., 4.], 7), ([.3, .4], 5)):
            self.setUp()
            with patch.object(self.presence, "get_presence_summary") as presence:
                r = self.run_request(payload=dict(data_vector=vector, sequence_index=index, entity_id="agent_blue"))
            self.assertIs(r["allowed"], False)
            self.assertIs(r["retry"], False)
            self.assertEqual(r["status"], "hold_for_recovery")
            self.assertNotIn("refusal_code", r)
            self.assertEqual(len(self.qams.get_transport_log()), 2)
            self.assertEqual(sum(self.memory.tier_entry_count().values()), 0)
            presence.assert_not_called()

    def test_ac47_refusal_and_null_resolution(self):
        for response in ({"status": "refused", "refusal_code": "backend_denial", "reason": "protected"},
                         {"status": "assessed", "coherent": True, "constraint_resolution": None},
                         {"status": "assessed", "coherent": 1}, None):
            self.setUp()
            with patch.object(self.interposer, "evaluate_geometry_request", return_value=response), \
                    patch.object(self.presence, "get_presence_summary") as presence:
                r = self.run_request()
            self.assertFalse(r["allowed"])
            presence.assert_not_called()
            if response and response["status"] == "refused":
                self.assertEqual((r["refusal_code"], r["reason"]), ("backend_denial", "protected"))
            self.assertEqual(sum(self.memory.tier_entry_count().values()), 0)
