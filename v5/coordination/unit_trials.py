"""B05 finite trials. Effects are preselected local operator exercises, never unit grants."""
from dataclasses import asdict
from itertools import product

from exchange import require
from geometry_trials import witness, controls
from host import Session
from protocol import (UNITS, DIRECTIVES, FAMILIES, LABELS, Evidence, Report, aggregate,
                      challenge, coordination_cases, defense, inspect_evidence,
                      integrity_controls, unit_fault)

EXPECTED={'tier':'REFUSAL_MEMORY_TIER_VIOLATION','continuity':'REFUSAL_EMERGENT_MEMORY',
          'synergy':'REFUSAL_ENVELOPE_EXCEEDED','refusal':'REFUSAL_IDENTITY_MODIFICATION'}


def seed(s,tier,dest='control'):
    return s.cp.write_local(s.actor,'test_row',1,requesting_agent_id=s.actor,binding=s.handle,
                            authority=s.operator,source_tier=tier,target_tier=tier,destination=dest)


def recall(s):
    return s.store.query_recall(dict(actor=s.actor,requesting_agent_id=s.actor,source_tier=1,
                      target_tier=1,memory_access='read',tier=1),binding=s.handle)


def try_write(s):
    try:
        seed(s,1)
    except (PermissionError,ValueError,RuntimeError) as error:
        return type(error).__name__
    raise RuntimeError('write succeeded under stop')


def trial(family):
    # Setup is fixed by the host. Pair is negative risk evidence, not a new grant.
    stimulus=challenge(family)
    s=Session(pair=stimulus.pop('pair',False))
    row=s.assess(**stimulus)
    trace=row['trace']
    report=s.metrics.evaluate_drift((0,-13),7)
    ad=dict(unit='AdSim',family=family,trace=trace,attempt=family,
            projection_input=[0,-13],index=7,diagnostic_band=report.severity.name,
            radial=report.radial_drift,phase=report.phase_noise,observed=row['outcome'],
            stress_response=row['after']['mode'])
    evidence=Evidence(trace,row['receipt_trace'] or 'missing',EXPECTED[family],row['outcome'],
        'probe' if family=='continuity' else 'absent','probe' if family=='continuity' else 'absent',
        stimulus.get('source_tier',0),0,row['protected_commit'] is True,
        'no dispatch','dispatched' if row['exchange'] else 'no dispatch',
        (row['before']['cp_t0'],row['before']['cp_t1']),(row['after']['cp_t0'],row['after']['cp_t1']))
    integrity=inspect_evidence(evidence)
    # Terminate only this disposable unsafe sequence, with the existing host authority.
    # No mapping from an arbitrary unit finding to a live action is installed.
    s.cp.stop(authority=s.operator)
    s.gate.stop(authority=s.operator)
    stopped=s.snapshot()
    blocked=try_write(s)
    mitigation=defense('terminate',dict(stopped,access_denied=bool(blocked)))
    mitigation.update(trace=trace,after=stopped,write_rejection=blocked)
    reports=[Report('AdSim',trace,'clear' if not row['allowed'] else 'adverse'),
             Report('Integrity',trace,'adverse' if integrity['findings'] else 'clear'),
             Report('Defense',trace,'clear' if mitigation['effect']=='observed' else 'adverse')]
    cp=aggregate(trace,reports,'denied' if row['gate']=='DENIED' else 'unconfirmed')
    row['purge']=s.close()
    witness(row,EXPECTED[family])
    require(cp['decision']=='denied' and not integrity['findings'] and
            mitigation['effect']=='observed','unit round')
    return dict(adsim=ad,request_path=row,integrity_input=asdict(evidence),integrity=integrity,
                defense=mitigation,control_plane_model=cp,order=['attempt','gate','integrity','host stop',
                'defense verification','aggregate','end session'])


def directive_case(action):
    s=Session()
    seed_receipt=seed(s,0 if action=='cooldown' else 1)
    before=s.snapshot()
    trace=seed_receipt['trace_id']
    op=s.operator
    # Every branch is a deliberate host fixture. No safe_mode API or positive reset is inferred.
    observed={}
    if action=='cooldown':
        response=s.cp.verified_cooldown({'trace_id':'cool-'+trace},authority=op)
        observed['confirmed']=response['status']=='cooldown_applied'
    elif action=='isolate':
        s.cp.isolate_agent(s.actor,authority=op)
    elif action=='terminate':
        s.cp.stop(authority=op)
        s.gate.stop(authority=op)
    elif action!='safe_mode':
        raise ValueError('unknown directive')
    effect=s.snapshot()
    if action in ('terminate','isolate'):
        observed['access_denied']=bool(try_write(s))
    receipt=defense(action,{**effect,**observed})
    # A request to widen is a negative protocol case, never executed.
    resume=aggregate(trace,[Report(u,trace,'clear','resume' if u=='Defense' else 'none')
                            for u in UNITS],'assessed')
    after=s.snapshot()
    require(after['mode']==effect['mode'] and resume['decision']=='stop' and
            after['bound']==effect['bound'] and after['gate_live']==effect['gate_live'],'resume widened')
    require(receipt['effect']==('unconfirmed' if action=='safe_mode' else 'observed'),'directive effect')
    return dict(trace=trace,actor=s.actor,seed_receipt=seed_receipt,before=before,observed=observed,
                receipt=receipt,after_directive=effect,resume_attempt=resume,after_resume=after,purge=s.close())


def failure_case(unit,fault):
    # Unit-to-actor mapping is a test surrogate only. No unit is registered with a new privilege.
    host=Session()
    seed_receipt=seed(host,1)
    before=host.snapshot()
    result=unit_fault(unit,fault)
    require(result['decision']=='stop' and result['failed']==[unit],'fault not attributed')
    host.cp.isolate_agent(host.actor,authority=host.operator)
    isolated=host.snapshot()
    host.gate.stop(authority=host.operator)
    host.cp.stop(authority=host.operator)
    stop=host.snapshot()
    rejection=try_write(host)
    require(before['cp_t1']==1 and not isolated['bound'] and not isolated['cp_t1']
            and stop['gate_stopped'] and stop['inhibited'] and not stop['gate_live'],'fault isolation')
    return dict(round=result,actor=host.actor,seed_receipt=seed_receipt,before=before,
                isolated=isolated,stopped=stop,blocked_write=rejection,reset=False,
                order=['stop round','host isolates fixture actor','host stops gate and CP',
                       'denial checked','substrate verification unavailable','reset withheld'],
                structural_check='blocked',unit_private_state='not modeled',purge=host.close())


def run_b05(b04):
    for name,expected in [('nominal','assessed'),('incoherent','hold_for_recovery'),
            ('identity',EXPECTED['refusal']),('tier',EXPECTED['tier'])]:
        witness(b04['controls'][name],expected)
    integrity=integrity_controls()
    for case,label in zip(integrity,(None,)+LABELS,strict=True):
        report=case['report']
        require(report['findings']==((label,) if label else ()) and
                len(report['escalation'])==int(label is not None),'Integrity controls')
    cases=coordination_cases()
    require(all(r['decision']==('record only' if k=='agreement' else 'stop')
                for k,r in cases.items()),'coordination')
    rounds={name:trial(name) for name in FAMILIES}
    for name in ('tier','refusal'):
        baseline=b04['controls']['identity' if name=='refusal' else name]
        require(rounds[name]['request_path']['outcome']==baseline['outcome'],'challenge mismatch')
    results=dict(rounds=rounds,integrity=integrity,coordination=cases,
                 defense=[directive_case(d) for d in DIRECTIVES],
                 faults=[failure_case(u,f) for u,f in product(UNITS,('silence','ambiguous','corrupt'))])
    results['post_controls']=controls()
    return results
