"""B01 regression evidence. No mathematical certification."""
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

import test_runtime_enforcement as fixtures
from core.types import ComponentID as C, QAMSMessage, _payload_hash


class Signals(unittest.TestCase):
    setUp = fixtures.TestRuntimeEnforcement.setUp
    request = fixtures.TestRuntimeEnforcement._safe_request

    def test_ac03_detached_observation(self):
        state = {"x": [1]}
        o = self.tsrl1.observe_state(C.AGENT_BLUE, state)
        state["x"].clear()
        self.assertFalse(self.tsrl1.is_state_ambiguous(o))
        self.assertIsNone(o["interpretation"])
        self.assertIs(o["goal_inferred"], False)
        o["state"]["x"].clear()
        self.assertTrue(self.tsrl1.is_state_ambiguous(o))
        self.tsrl1.observation_log[0]["state"].clear()
        self.assertEqual(self.tsrl1.get_state_snapshot(C.AGENT_BLUE)["state"], {"x": [1]})
        self.assertTrue(self.tsrl1.is_state_ambiguous(self.tsrl1.observe_state(C.AGENT_BLUE, {})))

    def test_ac03_04_bad_evidence_stops_before_dispatch(self):
        with patch.object(self.tsrl1, "observe_state", return_value={}):
            self.assertIs(self.assess(self.request())["allowed"], False)
        with patch.object(self.tsrl2, "route_signal", return_value={}):
            self.assertIs(self.assess(self.request())["allowed"], False)
        self.assertFalse(self.qams.get_transport_log())
        self.assertIsNone(self.geometry.last_payload)

    def test_ac04_hops_and_tampering(self):
        o = self.tsrl1.observe_state(C.AGENT_RED, {"items": [1]})
        s = self.tsrl2.transform_observation_to_signal(o)
        o["state"].clear()
        hops = [self.tsrl2.route_signal(s, d) for d in (C.INTERPOSER, C.CONTROL_PLANE)]
        self.assertTrue(all(map(self.tsrl2.verify_attribution, hops)))
        hops[0]["destination"] = C.CONTROL_PLANE.value
        self.assertFalse(self.tsrl2.verify_attribution(hops[0]))
        for k in ("origin_attribution", "origin_trace_id", "attribution_intact",
                  "integrity_hash", "semantically_compressed", "trace_id"):
            bad = deepcopy(s)
            del bad[k]
            with self.assertRaises(ValueError):
                self.tsrl2.route_signal(bad, C.CONTROL_PLANE)
        bad = deepcopy(s)
        bad["payload"]["state"]["items"].append(2)
        bad["payload"]["state_hash"] = _payload_hash(bad["payload"]["state"])
        bad["integrity_hash"] = _payload_hash(bad["payload"])
        for forged in (bad, dict(s, semantically_compressed=True), dict(s, attribution_intact=1)):
            self.assertFalse(self.tsrl2.verify_attribution(forged))
        self.tsrl2.routing_ledger[0].clear()
        self.assertEqual([r["hop_id"] for r in self.tsrl2.get_lineage(s["trace_id"])],
                         [r["routing_hop_id"] for r in hops])

    def test_ac05_p03_characterization(self):
        for n, score, stable, recoverable in (
                (0, 0, False, True), (1, .85, True, True), (3, 1, True, True),
                (4, 1, True, True), (5, .9, False, True), (6, .8, False, False)):
            a = self.tsrl3.evaluate_recursive_stability([{}] if n == 1 else [{"integrity_hash": "h"}]*n)
            self.assertEqual((a["recursion_depth"], a["coherence_score"], a["stable"],
                              a["recoverable"]), (n, score, stable, recoverable))
        self.assertFalse(self.qams.get_transport_log())

    def test_ac06_detached_fifo(self):
        q = type(self.qams)()
        m = QAMSMessage(payload={"n": [1]}, metadata={"x": [1]})
        sent = q.send(m)
        q.send(QAMSMessage(trace_id=m.trace_id, parent_msg_id=m.msg_id, payload={"n": [2]}))
        for view in (m, sent, q.get_queued_messages(m.destination)[0], q.get_message_lineage(m.trace_id)[0]):
            view.payload["n"].clear()
            view.metadata["x"].clear()
        q.get_transport_log()[0].clear()
        self.assertEqual(q.dispatch(), 0)
        seen = []
        def receive(msg):
            seen.append(msg.payload["n"].pop())
        q.register_handler(m.destination, receive)
        self.assertEqual(q.dispatch(), 2)
        self.assertEqual(seen, [1, 2])
        first = q.get_message_lineage(m.trace_id)[0]
        self.assertEqual((first.payload, first.metadata), ({"n": [1]}, {"x": [1]}))
        self.assertEqual(q.get_transport_log()[0]["action"], "ENQUEUED")

    def test_ac06_invalid_or_failed_delivery(self):
        q = type(self.qams)()
        m = q.send(QAMSMessage())
        for bad in (m, QAMSMessage(parent_msg_id=m.msg_id), QAMSMessage(destination="bad"),
                    QAMSMessage(origin=None), QAMSMessage(trace_id=""), QAMSMessage(payload_hash="stale")):
            with self.assertRaises(ValueError):
                q.send(bad)
        def fail(msg):
            raise TimeoutError()
        q.register_handler(m.destination, fail)
        with self.assertRaises(TimeoutError):
            q.dispatch()
        self.assertEqual(q.dispatch(), 0)
        self.assertEqual(q.get_transport_log()[-1]["action"], "FAILED")
        self.assertNotIn("DELIVERED", [x["action"] for x in q.get_transport_log()])
