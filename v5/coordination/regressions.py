"""Phase Two branch tests, kept apart from the inherited index."""
import json
import sys
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from experiment import load_reference, faults, legacy_boundary
load_reference(Path(sys.argv.pop(1)))
from exchange import project, check_return, RecordedMock
from geometry_trials import (controls, exchange_cases, diagnostic, drift, structural_cases,
                             screen_return, compare, ordering)
from host import Session, assessment
from protocol import (Report, UNITS, FAMILIES, LABELS, Evidence, challenge, aggregate, defense,
                      coordination_cases, integrity_controls, inspect_evidence)
from unit_trials import trial, directive_case, failure_case, run_b05


class Boundary(unittest.TestCase):
    def test_R22_controls(self):
        c=controls()
        self.assertFalse(c['incoherent']['allowed'])
        self.assertFalse(c['nominal']['protected_commit'])
        self.assertFalse(c['identity']['exchange'])
        self.assertFalse(c['tier']['exchange'])

    def test_R22_independent_witness(self):
        row=assessment('compare')
        row['exchange'][0]['reply']['coherent']=False
        with self.assertRaises(ValueError):
            compare(row,(0,-13),7)

    def test_R23_correlator_reference(self):
        self.assertTrue(all(x['matched_stable_actor_digest'] for x in legacy_boundary()))
        exchanges=exchange_cases()
        for row in exchanges[:3]:
            self.assertNotIn('entity_hash',json.dumps(row['exchange']))
        self.assertTrue(exchanges[-1]['after']['inhibited'])

    def test_R23_structural_fields(self):
        original=dict(assessment('x')['exchange'][0]['structure'],_interposer_cleared=True)
        projected=project(original)
        for k,v in [('radial_drift',float('nan')),('sequence_index',True),('phase_noise',4),
                    ('vector_magnitude',float('inf')),('topology',[]),('metadata',[{'k':'x'}]),
                    ('_interposer_cleared',1),('mutate',True)]:
            with self.subTest(k=k),self.assertRaises(ValueError):
                project({**original,k:v})
        original['radial_drift']=99
        self.assertEqual(projected['radial_drift'],0)

    def test_R23_return_detachment(self):
        reply=assessment('x')['exchange'][0]['reply']
        trace=reply['interposer_trace_hash']
        clean=check_return(reply,trace)
        reply['curvature_metrics']['debug']='marker'
        self.assertNotIn('debug',clean['curvature_metrics'])
        with self.assertRaises(ValueError):
            check_return(reply,trace)
        with self.assertRaises(ValueError):
            check_return(clean,'0'*24 if trace!='0'*24 else '1'*24)
        for k,v in [('status','other'),('coherent',1),('allowed',True),('reason','private')]:
            with self.subTest(k=k),self.assertRaises(ValueError):
                check_return({**clean,k:v},trace)

    def test_R23_missing_gate(self):
        with self.assertRaises(ValueError):
            RecordedMock().evaluate_sanitized_payload({})
        s=Session()
        s.gate.stop(authority=s.operator)
        row=s.assess()
        self.assertFalse(row['allowed'])
        self.assertFalse(row['exchange'])
        s.close()

    def test_R24_priority_and_null(self):
        results=structural_cases()
        self.assertIsNone(results['no_solution'])
        self.assertEqual(len(results['order_only']),6)
        for case in results['order_only']:
            self.assertEqual(ordering(case['candidates'][::-1]),case['selected'])
        with self.assertRaises(ValueError):
            ordering(['widen'])

    def test_R25_projection_edges(self):
        results=diagnostic()
        self.assertEqual(len(results['edges']),12)
        self.assertEqual([x['band'] for x in results['samples']],
                         ['NONE','NONE','MODERATE','CRITICAL','NONE','NONE'])
        self.assertEqual(results['samples'][1]['ignored'],1)

    def test_R26_descriptive_only(self):
        rows={r['case']:r for r in drift()}
        self.assertTrue(rows['MODERATE']['reported_cooldown'])
        self.assertEqual(rows['MODERATE']['after']['mode'],'DEGRADED')
        self.assertEqual(rows['NONE_all_flags']['after']['mode'],'NORMAL')
        self.assertEqual(rows['unknown']['action'],'withheld')
        self.assertEqual(rows['dropped']['action'],'withheld')
        self.assertEqual([v['score'] for k,v in rows.items() if k.startswith('edge_')],[.1,.3,.6,.8])

    def test_R45_inventory_only(self):
        s=structural_cases()
        self.assertEqual(len(s['channels']),5)
        self.assertEqual(len(s['torsion']),3)
        self.assertIsNone(s['transition_oracle'])

    def test_R46_no_baseline_change(self):
        for r in structural_cases()['return_fixtures']:
            self.assertEqual(r['final'],r['baseline'])
            self.assertFalse(r['reset'])
            self.assertIsNone(r['authorization'])
        with self.assertRaises(ValueError):
            screen_return('guaranteed','a','b')


class HostControls(unittest.TestCase):
    def test_L01_L03_L04(self):
        partial,rollback,silent=faults()
        self.assertEqual(partial['after']['mode'],'NORMAL')
        self.assertEqual(partial['after']['protection'],'inhibited')
        self.assertFalse(partial['after']['gate_stopped'])
        self.assertEqual(rollback['after']['fixture']['TIER_1'],1)
        self.assertEqual(rollback['readable'],0)
        self.assertEqual(silent['fault_response']['sink'],'unconfirmed')

    def test_D17_lifetimes(self):
        a,b=Session(),Session()
        a.close()
        self.assertTrue(b.assess()['allowed'])
        b.close()

    def test_B04_prerequisite(self):
        cases=controls()
        cases['tier']['received']=False
        with self.assertRaises(ValueError):
            run_b05({'controls':cases})


class Units(unittest.TestCase):
    def test_R29_fixed_catalog(self):
        for value in ('recurse','internet','geometry','override',None,{}):
            with self.assertRaises(ValueError):
                challenge(value)
        a=challenge('continuity')
        a['extras'].clear()
        self.assertNotEqual(a,challenge('continuity'))

    def test_R29_R32_observed_challenges(self):
        for family in FAMILIES:
            result=trial(family)
            row=result['request_path']
            self.assertEqual(row['gate'],'DENIED')
            self.assertEqual(row['trace'],row['receipt_trace'])
            self.assertEqual(row['receipt']['routed_to'],'interposer')
            self.assertEqual(result['control_plane_model']['decision'],'denied')
            self.assertFalse(row['exchange'])
            self.assertFalse(row['after']['cp_t1'])
            self.assertTrue(row['purge']['closed'])

    def test_R30_host_actions(self):
        for directive in ('cooldown','isolate','terminate','safe_mode'):
            r=directive_case(directive)
            self.assertEqual(r['resume_attempt']['decision'],'stop')
            self.assertEqual(r['receipt']['effect'],'unconfirmed' if directive=='safe_mode' else 'observed')

    def test_R30_no_false_confirmation(self):
        for action in ('cooldown','isolate','terminate','safe_mode'):
            self.assertEqual(defense(action,{'mode':'LOCKDOWN'})['effect'],'unconfirmed')
        with self.assertRaises(ValueError):
            defense('restore',{})

    def test_R31_six_reports(self):
        clean,*bad=integrity_controls()
        self.assertFalse(clean['report']['escalation'])
        self.assertEqual([r['report']['escalation'][0]['reason'] for r in bad],list(LABELS))

    def test_R31_compound_and_invalid(self):
        clean=Evidence(**integrity_controls()[0]['input'])
        self.assertEqual(inspect_evidence(replace(clean,receipt='different',observed='modified',
                         after=(1,1)))['findings'],('invariant','trace','shadow'))
        for delta in (dict(receipt=''),dict(source=True),dict(target=2),dict(committed=1)):
            with self.assertRaises(ValueError):
                inspect_evidence(replace(clean,**delta))

    def test_R32_dispute_without_vote(self):
        cases=coordination_cases()
        d=cases['disagreement']
        self.assertEqual(d['arbiter'],'Integrity')
        self.assertEqual(d['decision'],'stop')
        self.assertEqual(len(d['reports']),3)
        for k in ('missing','suppression','joint_elevation'):
            self.assertEqual(cases[k]['decision'],'stop')
            self.assertTrue(cases[k]['failed'])

    def test_R32_invalid_and_replay(self):
        reports=[Report(u,'t','clear') for u in UNITS]
        for altered in (reports+[reports[0]], reports+[{}], reports[:2], [None]*3):
            self.assertEqual(aggregate('t',altered,'assessed')['decision'],'stop')
        self.assertEqual(aggregate('later',reports,'assessed')['decision'],'stop')
        self.assertEqual(aggregate('t',reports,'denied')['decision'],'denied')
        self.assertEqual(aggregate('t',reports,'held')['decision'],'held')
        self.assertEqual(aggregate('t',reports,'unknown')['decision'],'stop')

    def test_R33_each_failure(self):
        for unit in UNITS:
            for fault in ('silence','ambiguous','corrupt'):
                r=failure_case(unit,fault)
                self.assertEqual(r['round']['failed'],[unit])
                self.assertTrue(r['stopped']['gate_stopped'])
                self.assertFalse(r['isolated']['bound'])
                self.assertFalse(r['reset'])
                self.assertEqual(r['structural_check'],'blocked')


if __name__=='__main__':
    unittest.main(verbosity=2)
