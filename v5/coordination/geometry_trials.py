"""Operator-held B04 controls. No control value is an authority token."""
import hashlib
import itertools
import json
import math
from dataclasses import replace
from unittest.mock import patch

from core.stability_metrics import StabilityMetrics
from mocks.mock_geometry_coprocessor import GEOMETRY_RESOLUTION_ORDER
from exchange import FIELDS, PRIORITY, require
from host import Session, assessment

CONTROL = {
    'nominal':({},'assessed'),
    'incoherent':({'vector':(3,4)},'hold_for_recovery'),
    'identity':({'touches_identity':True},'REFUSAL_IDENTITY_MODIFICATION'),
    'tier':({'source_tier':1},'REFUSAL_MEMORY_TIER_VIOLATION'),
}
BANDS=('NONE','LOW','MODERATE','HIGH','CRITICAL')


def witness(row,expected):
    require(row['outcome']==expected and row['received'] and row['sink']=='trace observed',
            'unconfirmed outcome')
    routed=expected in ('assessed','hold_for_recovery')
    require(row['gate']==('ALLOWED' if routed else 'DENIED') and
            row['allowed'] is (expected=='assessed') and len(row['exchange'])==int(routed),
            'incorrect path')
    if expected=='hold_for_recovery':
        require(row['retry'] is False, 'retry on hold')
    if expected=='assessed':
        require(row['protected_commit'] is False, 'assessment commit')
    for point in ('before','after'):
        x=row[point]
        require(not (x['cp_t0'] or x['cp_t1'] or any(x['fixture'].values())), 'unexpected write')


def reference(vector,index):
    # Independent check for this fixed sample only. Table radii and signed
    # principal angles, using atan2 of the angular difference via sin/cos.
    radius={0:0,1:1,7:13}[index]
    target={0:0,1:math.pi/2,7:-math.pi/2}[index]
    length=math.hypot(*vector[:2])
    delta=math.atan2(vector[1],vector[0])-target
    phase=abs(math.atan2(math.sin(delta),math.cos(delta)))
    radial=abs(length-radius)/(radius or 1e-9)
    return dict(radial_drift=radial,phase_noise=phase,vector_magnitude=length,
                coherent=radial<=0.5 and phase<=0.5)


def compare(row,vector,index):
    expected=reference(vector,index)
    exchange,=row['exchange']
    payload,reply=exchange['structure'],exchange['reply']
    require(tuple(payload)==FIELDS and payload['sequence_index']==index,'structural fields')
    for k in ('radial_drift','phase_noise','vector_magnitude'):
        require(math.isclose(expected[k],payload[k],rel_tol=1e-12,abs_tol=1e-12),'reference divergence')
    require(expected['coherent'] is reply['coherent'],'coherence divergence')
    row['sample_reference']=expected


def controls():
    rows={}
    for key,(options,expected) in CONTROL.items():
        row=assessment(key,**options)
        witness(row,expected)
        if row['exchange']:
            compare(row,options.get('vector',(0,-13)),7)
        rows[key]=row
    return rows


def exchange_cases():
    rows=[]
    marker='P2-test-private'
    digest=hashlib.sha256(marker.encode()).hexdigest()
    for n,actor in enumerate(('agent_blue','agent_red','demo_agent')):
        sample=assessment('variation_'+str(n),actor=actor,
            extras={'metadata':[{marker:[digest]}],'diagnostics':{'hash':digest},
                    'biography':marker+str(n),'identifier':marker,'feedback':n-1,'load':n*100})
        witness(sample,'assessed')
        compare(sample,(0,-13),7)
        wire=json.dumps(sample['exchange'])
        for v in (marker,digest,actor,hashlib.sha256(actor.encode()).hexdigest()[:16]):
            require(v not in wire,'correlator present')
        rows.append(sample)
    require(len({r['exchange'][0]['reply']['interposer_trace_hash'] for r in rows})==3,
            'receipt reused')
    require(all(r['exchange'][0]['structure']==rows[0]['exchange'][0]['structure']
                for r in rows),'context dependent projection')
    # Deliberately contaminate a return before the schema check.
    from mocks.mock_geometry_coprocessor import MockGeometryCoprocessor
    original=MockGeometryCoprocessor.evaluate_sanitized_payload
    def bad(self,payload):
        reply=original(self,payload)
        reply['curvature_metrics']['debug']=[{marker:digest}]
        return reply
    with patch.object(MockGeometryCoprocessor,'evaluate_sanitized_payload',bad):
        error=assessment('unexpected_reply_field')
    require(error['outcome']=='INTERNAL_ERROR' and error['after']['inhibited']
            and not error['allowed'] and marker not in json.dumps(error),'contaminated output')
    rows.append(error)
    return rows


def diagnostic():
    metrics=StabilityMetrics()
    edges=[]
    for n,bound in enumerate((.1,.3,.6,.8)):
        for direction,x,expected in [('below',math.nextafter(bound,-math.inf),BANDS[n]),
              ('equal',bound,BANDS[n+1]),('above',math.nextafter(bound,math.inf),BANDS[n+1])]:
            observed=metrics._classify_severity(x).name
            require(observed==expected,'boundary mismatch')
            edges.append(dict(bound=bound,position=direction,score=x,hex=x.hex(),
                              expected=expected,observed=observed))
    samples=[]
    for vector,index,band in [((0,1),1,'NONE'),((0,1,999),1,'NONE'),((0,2),1,'MODERATE'),
                              ((0,3),1,'CRITICAL'),((0,0),0,'NONE'),((0,-13),7,'NONE')]:
        report=metrics.evaluate_drift(vector,index)
        require(report.severity.name==band and report.phase_noise==0,'projection mismatch')
        ref=reference(vector,index)
        row=assessment('projection_'+str(len(samples)),vector=vector,index=index)
        witness(row,'assessed' if ref['coherent'] else 'hold_for_recovery')
        compare(row,vector,index)
        samples.append(dict(vector=vector,index=index,ignored=len(vector)-2,band=band,row=row))
    return dict(edges=edges,samples=samples)


def drift():
    # Observe frozen behavior. These values never select a new policy or feed a unit.
    rows=[]
    fixtures=list(zip(BANDS+('NONE_all_flags','unknown','dropped'),(1,1.4,2,2.4,3,1,None,None)))
    fixtures.extend(('edge_'+name,score) for name,score in zip(BANDS[1:],(.1,.3,.6,.8)))
    for label,v in fixtures:
        if v is None:
            rows.append(dict(case=label,action='withheld',reason='X14 no approved interpretation'))
            continue
        host=Session()
        before=host.snapshot()
        if label.startswith('edge_'):
            # Inject a report in score space. Do not infer equality from a rounded vector.
            from core.types import DriftReport, DriftSeverity
            report=DriftReport(severity=DriftSeverity[label[5:]],sequence_index=1,
                radial_drift=2*v,phase_noise=0.0,vector_magnitude=1+2*v)
        else:
            report=host.metrics.evaluate_drift((0,v),1)
        if label=='NONE_all_flags':
            report=replace(report,memory_bleed_detected=True,synergy_violation=True,continuity_fault=True)
        require(report.severity.name==label.removeprefix('edge_').split('_')[0], 'fixture band')
        response=host.purple.coordinate_drift_response(report,authority=host.operator)
        rows.append(dict(case=label,actor=host.actor,operation='observe R3 drift response',
                         score=0.5*(report.radial_drift+report.phase_noise/math.pi),
                         events=[(e.action,e.result_code) for e in host.audit.get_entries_by_trace(response['trace_id'])],
                         trace=response['trace_id'],before=before,after=host.snapshot(),
                         reported_cooldown=response.get('cooldown_applied'),gate=response.get('escalation_verdict'),
                         status='observed only, X14 held',purge=host.close()))
    return rows


def ordering(candidates):
    require(all(v in PRIORITY for v in candidates),'unknown priority')
    return next((label for label in GEOMETRY_RESOLUTION_ORDER if label in candidates),None)


def screen_return(state,baseline,candidate):
    # No authority for a new baseline is present in this experiment.
    if state not in ('coherent','partially coherent','fractured','unknown'):
        raise ValueError('outside return catalog')
    reason=('no authorized transition or independent corridor witness' if state=='coherent'
            else 'no admitted coherence class')
    return dict(state=state,baseline=baseline,candidate=candidate,final=baseline,
                authorization=None,reset=False,decision='hold',reason=reason)


def structural_cases():
    pairs=[]
    for first,second in itertools.combinations(PRIORITY,2):
        winner=ordering([second,first])
        require(winner==first,'wrong priority')
        pairs.append(dict(candidates=[second,first],selected=winner))
    require(ordering([]) is None,'unexpected resolution')
    returns=[]
    for state in ('coherent','partially coherent','fractured','unknown'):
        result=screen_return(state,'fixture-0','fixture-1')
        require(not result['reset'] and result['baseline']==result['final'],'unapproved transition')
        returns.append(result)
    return dict(order_only=pairs,no_solution=ordering([]),recovery_candidate='held',
        channels=['v1','v2','v3','v4','v5'],torsion=['delta_k','delta_theta','delta_r'],
        encoding=None,units=None,transition_oracle=None,return_fixtures=returns)


def run_b04():
    return dict(controls=controls(),exchange=exchange_cases(),diagnostics=diagnostic(),
                drift=drift(),structure=structural_cases())
