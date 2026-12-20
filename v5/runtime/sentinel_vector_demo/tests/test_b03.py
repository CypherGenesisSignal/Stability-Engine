"""B03 lifecycle, failure injection and independent observations of local stores."""
import unittest
from itertools import product
from unittest.mock import patch
from concurrent.futures import CancelledError
from core.types import ComponentID as C, MemoryTier, OperationalMode, DriftReport, DriftSeverity
import test_runtime_enforcement as fixtures


class Lifecycle(unittest.TestCase):
    setUp = fixtures.TestRuntimeEnforcement.setUp
    request = fixtures.TestRuntimeEnforcement._safe_request

    def issue(self, **kwargs):
        return self.assess(self.request(**kwargs))

    def test_ac16_ac21_all_exits_and_no_raw_history(self):
        for case in ("success", "refusal", "error", "cancel", "hold", "cp_denial"):
            with self.subTest(case=case):
                self.setUp()
                cp = self.control_plane
                marker = "operation-only-marker"
                self.commit("demo_agent",0, "private", marker)
                self.commit("agent_red",0, "private", "other")
                self.seed(dict(tier=0, actor="demo_agent", payload={"private": marker}))
                payload = self.request(agent_id="demo_agent")["payload"]
                payload["data_vector"] = [3.,4.] if case == "hold" else [0.,-13.]
                payload["private"] = marker
                original = self.interposer.evaluate
                def probe(req):
                    if req.get("action") == "local_write":
                        return original(req)
                    self.commit("demo_agent",0, "later", marker)
                    self.seed(dict(tier=0, actor="demo_agent", payload={"late": marker}))
                    if case in ("error", "cancel"):
                        raise (CancelledError if case == "cancel" else RuntimeError)(marker)
                    return original(req)
                with patch.object(self.interposer, "evaluate", side_effect=probe):
                    result = self.issue(agent_id="demo_agent", payload=payload,
                        touches_identity=case == "refusal", escalate=case == "cp_denial")
                self.assertIs(result["allowed"], case == "success")
                if case == "cp_denial":
                    self.assertEqual(result["refusal_code"], "REFUSAL_CAPABILITY_ESCALATION")
                self.assertFalse(cp._tier_0_store.get("demo_agent"))
                if case not in ("error", "cancel"):
                    self.assertEqual(cp._tier_0_store["agent_red"]["private"], "other")
                self.assertEqual(self.memory._tier_stores[MemoryTier.TIER_0], [])
                self.assertFalse(self.qams.get_message_lineage(result["trace_id"]))
                for view in (self.tsrl1.observation_log, self.tsrl1.state_snapshots,
                             self.qams._msg_index, self.qams._queues, self.tsrl2.routing_ledger,
                             self.tsrl3.stability_history, self.audit_log.get_entries(),
                             self.orchestrator.execution_trace, self.memory.export_audit_entries(), result):
                    self.assertNotIn(marker, repr(view))

    def test_ac16_cancellation_unwinds_without_swallowing(self):
        evaluate = self.interposer.evaluate
        def cancel(req):
            if req.get("action") == "local_write":
                return evaluate(req)
            self.commit("agent_blue",0,"late",3)
            raise KeyboardInterrupt()
        with patch.object(self.interposer, "evaluate", side_effect=cancel):
            with self.assertRaises(KeyboardInterrupt):
                self.issue()
        self.assertFalse(self.control_plane._tier_0_store)
        self.assertFalse(self.qams._msg_index)
        self.assertNotIn("request_payload", repr(self.tsrl1.state_snapshots))

    def test_ac17_end_two_sessions_two_agents(self):
        other = Lifecycle()
        other.setUp()
        for i, fixture in enumerate((self, other)):
            for agent in ("demo_agent", "human_prime"):
                cp = fixture.control_plane
                self.assertIn(agent, cp.active_agents)
                fixture.commit(agent,1,"same",[i,agent])
                fixture.commit(agent,0,"temp","wipe")
                row = dict(tier=1, actor=agent, payload={"same": [i, agent]})
                self.assertEqual(fixture.seed(row)["status"], "written")
                self.assertFalse(fixture.memory.query_recall(dict(row, requesting_agent_id="other"), binding=fixture.bindings[agent]))
                with self.assertRaises(PermissionError):
                    cp.get_agent_state(agent, requesting_agent_id="other")
            self.assertEqual(cp._tier_1_store["demo_agent"]["same"], [i,"demo_agent"])
        self.orchestrator.end_session(authority=self.operator)
        self.orchestrator.end_session(authority=self.operator)
        self.assertEqual(other.control_plane._tier_1_store["demo_agent"]["same"], [1, "demo_agent"])
        other.control_plane.end_session(authority=other.operator)
        for fixture in (self, other):
            cp = fixture.control_plane
            self.assertFalse(cp._tier_1_store or cp._tier_0_store or cp.active_agents)
            self.assertFalse(sum(fixture.memory.tier_entry_count().values()))
            self.assertFalse(fixture.issue()["allowed"])
            with self.assertRaises(RuntimeError):
                cp.register_agent("demo_agent",authority=fixture.operator)
            with self.assertRaises((RuntimeError, ValueError)):
                fixture.commit("demo_agent",1,"n",1)
            self.assertEqual(fixture.memory.append_event_log(row)["status"], "refused")
            self.assertFalse(fixture.memory.query_recall(row))

    def test_ac17_28_freeze_denial_and_fresh_control(self):
        self.control_plane.apply_interposer_directive({"type":"memory_freeze"}, authority=self.operator)
        with self.assertRaises(ValueError):
            self.commit("agent_blue",1,"x",1)
        self.assertEqual(self.memory.append_event_log(dict(tier=1, actor="demo_agent"))["status"], "refused")
        with self.assertRaises(ValueError):
            self.seed(dict(tier=1, actor="demo_agent"))
        self.assertFalse(self.issue()["allowed"])
        fresh = Lifecycle()
        fresh.setUp()
        fresh.commit("agent_blue",1,"x",1)
        self.assertTrue(fresh.issue()["allowed"])
        self.assertEqual(self.control_plane.get_mode(), OperationalMode.COOLDOWN)

    def test_ac18_19_disabled_t2_and_local_direction(self):
        for s, t, access, representation, token in product(range(3), range(3), ("read", "write"),
                                                          ("raw","sanitized"), (None, "approved")):
            req = self.request(source_tier=s, target_tier=t, memory_access=access,
                               representation=representation, human_prime_signature=token)
            verdict = self.interposer.evaluate(req)
            if 2 in (s,t) or s != t:
                self.assertFalse(verdict.allowed)
            else:
                self.assertTrue(verdict.allowed)
            self.assertIs(self.assess(req)["allowed"], s == t and t < 2)
        for actor in ("agent_blue","human_prime","demo_agent",None):
            for action in ("write","revoke","freeze","fork","rollback"):
                r = self.memory.append_event_log(dict(tier=2, actor=actor, action=action), "approved")
                self.assertEqual(r["status"], "refused")
        self.assertEqual(sum(self.memory.tier_entry_count().values()), 0)

    def test_ac19_explicit_purple_declarations(self):
        for missing in (("agent_id",), ("source_tier",), ("target_tier",), ("memory_access",),
                        ("source_tier", "target_tier", "memory_access")):
            self.setUp()
            req = self.request()
            for key in missing:
                del req[key]
            self.assertFalse(self.assess(req)["allowed"])
            self.assertIsNone(self.geometry.last_payload)
            self.assertFalse(self.qams.get_transport_log())
        for s,t in ((0,1),(1,0),(2,1),(1,2)):
            row = dict(tier=t, source_tier=s, target_tier=t, actor="demo_agent")
            self.assertEqual(self.memory.append_event_log(row)["status"], "refused")
            self.assertFalse(self.memory.query_recall(row))
        self.assertFalse(sum(self.memory.tier_entry_count().values()))

    def test_ac20_nested_markers_and_empty_actor(self):
        cp = self.control_plane
        for tier, fn in enumerate((cp.write_tier_0, cp.write_tier_1)):
            with self.assertRaises(ValueError):
                self.commit("demo_agent",tier,"plain",[{"identity_anchor":"x"}])
            with self.assertRaises(ValueError):
                fn("", "key", 1, authority=self.operator)
        self.assertFalse(cp._tier_0_store or cp._tier_1_store)
        self.assertEqual(self.memory.append_event_log(dict(tier=0))["status"], "refused")

    def test_ac21_mutable_views_and_evidence_loss(self):
        r = self.issue()
        r["stability_certificate"].clear()
        self.orchestrator.execution_trace[0].clear()
        self.assertTrue(self.orchestrator.get_execution_trace()[0])
        self.assertTrue(self.tsrl3.get_stability_history()[-1]["certified"])
        self.assertTrue(self.audit_log.get_entries_by_trace(r["trace_id"]))
        with patch.object(self.audit_log, "record", side_effect=OSError()):
            stopped = self.issue()
        self.assertFalse(stopped["allowed"])
        self.assertEqual(stopped["incident"]["record"], "failed")
        self.assertEqual(self.control_plane.get_mode(), OperationalMode.LOCKDOWN)

    def test_ac27_missing_mode_and_read_only(self):
        with self.assertRaises(AttributeError):
            self.orchestrator.operational_mode = OperationalMode.NORMAL
        with patch.object(self.control_plane, "get_mode", None):
            self.assertFalse(self.issue()["allowed"])
        self.assertIsNone(self.geometry.last_payload)
        self.assertFalse(self.qams.get_transport_log())

    def test_ac27_routes_fixed_independent_of_arrival(self):
        table = {"geometry": C.INTERPOSER, "identity_check": C.INTERPOSER,
                 "drift_signal": C.STABILITY_METRICS, "audit": C.AUDIT_LOG}
        for i in range(100):
            names = list(table)
            if i%2:
                names.reverse()
            names = names[i%4:] + names[:i%4]
            self.assertEqual({k:self.control_plane.route_request({"type":k}) for k in names}, table)

    def test_ac28_no_retry_or_unconfirmed_cooldown(self):
        cp = self.control_plane
        with patch.object(cp, "submit_request") as submit:
            recovery = cp.execute_recovery(dict(agent_id="agent_blue", allow_retry=True,
                                                 original_request=self.request()), authority=self.operator)
        submit.assert_not_called()
        self.assertEqual(recovery["retry_result"]["status"], "retry_blocked")
        with patch.object(cp, "apply_interposer_directive", return_value={}):
            failure = self.orchestrator.coordinate_drift_response(DriftReport(severity=DriftSeverity.HIGH, radial_drift=1.3), authority=self.operator)
        self.assertFalse(failure["allowed"])
        self.assertFalse(self.audit_log.get_entries_by_action("DRIFT_RESPONSE_COMPLETE"))
        self.assertEqual(cp.get_mode(), OperationalMode.LOCKDOWN)

    def test_ac15_ac47_preserve_explicit_refusals(self):
        with patch.object(self.presence, "get_presence_summary",
                          return_value=dict(status="refused", refusal_code="presence_denial")):
            r = self.issue()
            self.assertFalse(r["allowed"])
            self.assertEqual(r["refusal_code"], "presence_denial")
        geometry = self.interposer.evaluate_geometry_request
        def contradictory(request):
            return dict(geometry(request), refusal_code="explicit_denial")
        with patch.object(self.interposer, "evaluate_geometry_request", side_effect=contradictory):
            r = self.issue()
        self.assertFalse(r["allowed"])
        self.assertEqual(r["refusal_code"], "explicit_denial")
        self.assertEqual(self.control_plane.get_mode(), OperationalMode.LOCKDOWN)
