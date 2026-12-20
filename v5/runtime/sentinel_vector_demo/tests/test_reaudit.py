"""Local, operator-observed checks for the Phase One audit. No live endpoints."""
import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch
import test_runtime_enforcement as fixtures
from core.types import DriftReport, DriftSeverity, OperationalMode, MemoryTier, _payload_hash


class Reaudit(unittest.TestCase):
    request = fixtures.TestRuntimeEnforcement._safe_request

    def setUp(self):
        fixtures.TestRuntimeEnforcement.setUp(self)
        self.cp = self.control_plane
        self.blue = "agent_blue"
        self.red = "agent_red"
        self.bound = self.bindings[self.blue]

    def write(self, source, target, *, actor="agent_blue", dest="control", key="item", value=9):
        return self.cp.write_local(actor, key, value, requesting_agent_id=actor,
            source_tier=source, target_tier=target, binding=self.bindings[actor],
            authority=self.operator, destination=dest)

    def test_f01_commits_require_gate_and_correlated_receipt(self):
        for tier in (0,1):
            with patch.object(self.interposer,"evaluate",wraps=self.interposer.evaluate) as gate:
                receipt = self.write(tier,tier,key=str(tier),value=[tier])
            gate.assert_called_once()
            req = gate.call_args.args[0]
            self.assertEqual(req["payload"],dict(key=str(tier),value=[tier],destination="control"))
            self.assertEqual(_payload_hash(req),receipt["request_digest"])
            self.assertEqual(req["trace_id"],receipt["trace_id"])
            self.assertEqual(receipt["status"],"written")
            self.assertEqual([e.action for e in self.audit_log.get_entries_by_trace(receipt["trace_id"])],
                             ["memory.authorized","memory.committed"])
            self.assertEqual((self.cp._tier_0_store,self.cp._tier_1_store)[tier][self.blue][str(tier)],[tier])

    def test_f01_effect_matrix_real_stores(self):
        for dest,source,target in product(("control","fixture"), range(3),range(3)):
            with self.subTest(dest=dest,source=source,target=target):
                self.setUp()
                with patch.object(self.interposer,"evaluate",wraps=self.interposer.evaluate) as gate:
                    if source == target and target < 2:
                        receipt = self.write(source,target,actor="demo_agent",dest=dest)
                        self.assertEqual(receipt["status"],"written")
                    else:
                        with self.assertRaises(PermissionError):
                            self.write(source,target,actor="demo_agent",dest=dest)
                    gate.assert_called_once()
                counts = [sum(map(len,x.values())) for x in (self.cp._tier_0_store,self.cp._tier_1_store)]
                counts += [len(self.memory._tier_stores[t]) for t in MemoryTier]
                wanted = [0]*5
                if source == target and target < 2:
                    wanted[target+(2 if dest=="fixture" else 0)] = 1
                self.assertEqual(counts,wanted)

    def test_f01_renamed_copy_and_untrusted_ingress(self):
        self.write(0,0,key="temp",value=["marker"])
        copied = deepcopy(self.cp._tier_0_store[self.blue]["temp"])
        with self.assertRaises(PermissionError):
            self.write(0,1,key="renamed",value=copied)
        with self.assertRaises(PermissionError):
            self.cp.write_tier_1(self.blue,"renamed",copied,self.blue,source_tier=1,binding=self.bound)
        self.cp.clear_tier_0(self.blue,authority=self.operator)
        self.assertFalse(self.cp._tier_1_store)
        self.assertFalse(self.audit_log.get_entries_by_action("memory.refused")[0].details.get("value"))

    def test_f01_assessment_is_not_a_commit(self):
        r=self.assess(self.request(source_tier=1,target_tier=1))
        self.assertTrue(r["allowed"])
        self.assertEqual(r["status"],"assessed")
        self.assertIs(r["result"]["memory"]["committed"],False)
        self.assertFalse(self.cp._tier_1_store)
        self.assertFalse(sum(self.memory.tier_entry_count().values()))
        self.assertFalse(self.assess(self.request(action="local_write"))["allowed"])

    def test_f01_replayed_grant_for_different_effect_stops(self):
        old=self.interposer.evaluate(self.request())
        with patch.object(self.interposer,"evaluate",return_value=old):
            with self.assertRaises(ValueError):
                self.write(1,1)
        self.assertFalse(self.cp._tier_1_store)
        self.assertEqual(self.cp.get_mode(),OperationalMode.LOCKDOWN)

    def test_f01_unconfirmed_write_rolled_back(self):
        for dest in ("control","fixture"):
            self.setUp()
            original=self.audit_log.record
            def lose_commit(event):
                if event.action=="memory.committed":
                    raise OSError()
                original(event)
            with patch.object(self.audit_log,"record",side_effect=lose_commit):
                with self.assertRaises(OSError):
                    self.write(1,1,dest=dest,actor="demo_agent")
            self.assertFalse(self.cp._tier_1_store)
            self.assertFalse(sum(self.memory.tier_entry_count().values()))
            self.assertEqual(self.cp.get_mode(),OperationalMode.LOCKDOWN)

    def test_f02_overrides_cannot_hide_adverse_evidence(self):
        for kwargs in (dict(agent_capabilities={}),dict(session_state={}),
                       dict(capabilities=["write_t2","modify_identity"],agent_capabilities={}),
                       dict(payload={"cross_session_data":"marker"},session_state={})):
            self.setUp()
            result=self.assess(self.request(**kwargs))
            self.assertFalse(result["allowed"])
            self.assertIsNone(self.geometry.last_payload)
            self.assertNotEqual(self.cp.get_mode(),OperationalMode.NORMAL)

    def test_f02_nested_continuity_at_both_boundaries(self):
        data={"nested":[{"cross_session_data":"marker"}]}
        self.assertFalse(self.assess(self.request(payload=data))["allowed"])
        self.assertIsNone(self.geometry.last_payload)
        self.setUp()
        with self.assertRaises(PermissionError):
            self.write(1,1,value=data)
        self.assertFalse(self.cp._tier_1_store)

    def test_f02_registration_is_evidence(self):
        for a,b in self.metrics._DANGEROUS_CAPABILITY_PAIRS:
            self.setUp()
            caps=[a,b]
            self.bindings["pair"]=self.cp.register_agent("pair",authority=self.operator,capabilities=caps)
            caps.clear()
            self.assertFalse(self.assess(self.request(agent_id="pair"))["allowed"])
            self.assertIsNone(self.geometry.last_payload)
            with self.assertRaises(PermissionError):
                self.write(1,1,actor="pair")

    def test_f03_recovery_revokes_all_old_handles(self):
        self.write(1,1)
        self.cp.execute_recovery(dict(agent_id=self.blue),authority=self.operator)
        self.assertNotIn(self.blue,self.cp.active_agents)
        self.assertFalse(self.assess(self.request())["allowed"])
        with self.assertRaises(PermissionError):
            self.write(1,1)
        with self.assertRaises(PermissionError):
            self.cp.submit_request(self.request())
        with self.assertRaises(PermissionError):
            self.cp.register_agent(self.blue)
        self.assertFalse(self.cp._tier_1_store)
        self.assertFalse(self.assess(self.request(agent_id="never_registered"))["allowed"])
        fresh=self.cp.register_agent(self.blue,authority=self.operator)
        self.assertFalse(self.assess(self.request())["allowed"])
        self.bindings[self.blue]=fresh
        self.assertTrue(self.assess(self.request())["allowed"])
        self.assertEqual(self.cp.get_mode(),OperationalMode.DEGRADED)

    def test_f04_no_public_stores_or_default_requester(self):
        self.write(1,1,value="private")
        for tier in (0,1):
            self.assertFalse(hasattr(self.cp,f"tier_{tier}_store"))
            fn=getattr(self.cp,f"write_tier_{tier}")
            with self.assertRaises(PermissionError):
                fn(self.blue,"x",1)
            with self.assertRaises(PermissionError):
                fn(self.blue,"x",1,source_tier=tier,authority=self.operator,binding=self.bound)
        with self.assertRaises(PermissionError):
            self.cp.get_agent_state(self.blue,self.blue,binding=self.bindings[self.red])
        self.assertFalse(self.orchestrator.process_request(self.request(),binding=self.bindings[self.red])["allowed"])
        self.assertEqual(self.cp._tier_1_store[self.blue],{"item":"private"})

    def test_f03_f04_bound_fixture_and_cross_session(self):
        row=dict(tier=1,actor="demo_agent",payload={"v":3})
        self.assertEqual(self.memory.append_event_log(row)["status"],"refused")
        self.seed(row)
        with self.assertRaises(PermissionError):
            self.memory.get_tier_store(MemoryTier.TIER_1)
        self.assertFalse(self.memory.query_recall(row,binding=self.bound))
        self.assertEqual(len(self.memory.query_recall(row,binding=self.bindings["demo_agent"])),1)
        old=self.bound
        self.cp.isolate_agent("demo_agent",authority=self.operator)
        self.assertFalse(sum(self.memory.tier_entry_count().values()))
        self.setUp()
        self.assertFalse(self.orchestrator.process_request(self.request(),binding=old)["allowed"])

    def test_f05_live_overlap_before_cleanup(self):
        self.write(0,0,key="collision",value=1)
        self.write(1,1,key="collision",value=2)
        with patch.object(self.metrics,"check_memory_bleed",wraps=self.metrics.check_memory_bleed) as spy:
            result=self.assess(self.request(memory_bleed_detected=False))
            spy.assert_called_once_with({"collision"},{"collision"})
        self.assertEqual(result["refusal_code"],"REFUSAL_EMERGENT_MEMORY")
        self.assertFalse(self.cp._tier_0_store)
        self.assertIsNone(self.geometry.last_payload)

    def test_f06_forged_directives_have_no_effect(self):
        self.write(1,1)
        forged=dict(type="system_hazard",issuer="interposer",agent_id=self.blue,clear_tier_1=True)
        for fn,arg in ((self.cp.apply_interposer_directive,forged),(self.cp.execute_recovery,forged),
                       (self.cp.execute_cooldown,forged),(self.cp.isolate_agent,self.blue),
                       (self.cp.clear_tier_1,self.blue)):
            for kwargs in ({},{"authority":self.bound}):
                with self.assertRaises(PermissionError):
                    fn(arg,**kwargs)
        for fn in (self.interposer.stop,self.cp.stop,self.cp.downgrade_mode,self.cp.end_session,self.orchestrator.end_session):
            with self.assertRaises(PermissionError):
                fn()
        self.assertEqual(self.cp.get_mode(),OperationalMode.NORMAL)
        self.assertEqual(self.cp._tier_1_store[self.blue],{"item":9})
        self.assertIn(self.blue,self.cp.active_agents)

    def test_f07_no_foreign_presence(self):
        self.presence.ingest_state_snapshot({"entity_id":self.blue,"state":{"mode":"active"}})
        with patch.object(self.presence,"get_presence_summary",wraps=self.presence.get_presence_summary) as spy:
            denied=self.assess(self.request(agent_id=self.red,payload=self.request()["payload"]))
            self.assertFalse(denied["allowed"])
            with self.assertRaises(PermissionError):
                self.orchestrator.invoke_adapter("presence_adapter","get_presence_summary",entity_id=self.blue)
            spy.assert_not_called()
            self.assertEqual(self.assess(self.request())["result"]["presence"]["snapshot_count"],1)
            spy.assert_called_once_with(entity_id=self.blue)

    @patch("time.monotonic_ns", return_value=1000)
    def test_f08_echo_missing_wrong_and_replayed(self, clock):
        for wrong in (None,"different",""):
            self.setUp()
            backend=self.geometry.evaluate_sanitized_payload
            def corrupt(payload):
                result=backend(payload)
                if wrong is None:
                    del result["interposer_trace_hash"]
                else:
                    result["interposer_trace_hash"]=wrong
                return result
            with patch.object(self.geometry,"evaluate_sanitized_payload",side_effect=corrupt):
                self.assertFalse(self.assess(self.request())["allowed"])
            self.assertEqual(self.cp.get_mode(),OperationalMode.LOCKDOWN)
        self.setUp()
        previous=self.assess(self.request())["result"]["geometry"]
        with patch.object(self.geometry,"evaluate_sanitized_payload",return_value=previous):
            self.assertFalse(self.assess(self.request())["allowed"])

    def test_f09_bad_drift_is_terminal(self):
        for invalid in (None,DriftReport(severity="NONE"),DriftReport(radial_drift=50),
                        DriftReport(radial_drift=float("nan")),DriftReport(phase_noise=-1)):
            self.setUp()
            result=self.orchestrator.coordinate_drift_response(invalid,authority=self.operator)
            self.assertFalse(result["allowed"])
            self.assertEqual(result["incident"]["integrity"],"unavailable")
            self.assertEqual(self.cp.get_mode(),OperationalMode.LOCKDOWN)
            self.assertFalse(self.assess(self.request())["allowed"])
            self.assertTrue(self.audit_log.get_entries_by_action("GATE_FAILURE_STOP"))

    def test_f10_explicit_vocabulary(self):
        for action in ("rewrite_identity","set_identity","modify identity","replace_agent_identity",
                       "read_unknown","benign","analyze_data_extra"):
            self.assertFalse(self.interposer.evaluate(self.request(action=action)).allowed)
        for action in ("analyze_data","analyze","full_cycle_analysis"):
            self.assertTrue(self.assess(self.request(action=action))["allowed"])
            req=self.request(action=action)
            for k in ("source_tier","target_tier","memory_access"):
                del req[k]
            self.assertFalse(self.interposer.evaluate(req).allowed)

    def test_f11_stopped_drift_has_operator_evidence(self):
        for kind in ("memory_freeze","system_hazard"):
            self.setUp()
            self.cp.apply_interposer_directive({"type":kind},authority=self.operator)
            prior=self.cp.get_mode()
            drift=self.metrics.evaluate_drift((50.,50.),8)
            self.assertIs(drift.severity,DriftSeverity.CRITICAL)
            r=self.orchestrator.coordinate_drift_response(drift,authority=self.operator)
            self.assertFalse(r["allowed"])
            event,=self.audit_log.get_entries_by_trace(r["trace_id"])
            self.assertEqual(event.action,"DRIFT_REFUSED_MODE")
            self.assertEqual(event.details["severity"],"CRITICAL")
            self.assertEqual(self.cp.get_mode(),prior)
