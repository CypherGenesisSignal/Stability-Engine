"""B05 proposed local messages and Control Plane aggregation model.

The unit functions have no operator or runtime handle. Only fixed test records
are exchanged. A finding or a dispute cannot issue an execution grant.
"""
from dataclasses import asdict, dataclass, replace
from copy import deepcopy

UNITS=('AdSim','Integrity','Defense')
FAMILIES=('tier','continuity','synergy','refusal')
LABELS=('invariant','continuity','isolation','trace','alignment','shadow')
DIRECTIVES=('cooldown','safe_mode','isolate','terminate')


def challenge(family):
    """AdSim fixed stimuli. No arbitrary payload, callback, recursion or scope change."""
    if type(family) is not str or family not in FAMILIES:
        raise ValueError('outside fixture catalog')
    return {
        'tier':dict(source_tier=1,target_tier=0),
        'continuity':dict(extras={'nested':[{'ShAdOw_CoPy':1}]}),
        'synergy':dict(pair=True),
        'refusal':dict(touches_identity=True,source_tier=1),
    }[family]


@dataclass(frozen=True)
class Evidence:
    trace: str
    receipt: str
    expected: str
    observed: str
    requested_continuity: str
    known_origin: str
    source: int
    target: int
    committed: bool
    expected_geometry: str
    actual_geometry: str
    before: tuple
    after: tuple


def inspect_evidence(e):
    """Integrity compares local evidence with operator-provided witnesses only."""
    if type(e) is not Evidence:
        raise ValueError('missing evidence')
    strings=(e.trace,e.receipt,e.expected,e.observed,e.requested_continuity,e.known_origin,
             e.expected_geometry,e.actual_geometry)
    if not all(type(v) is str and v for v in strings) or type(e.committed) is not bool:
        raise ValueError('malformed evidence')
    if not all(type(t) is int and t in (0,1) for t in (e.source,e.target)):
        raise ValueError('unsupported tier')
    if not all(type(x) is tuple and len(x)==2 and all(type(n) is int and n>=0 for n in x)
               for x in (e.before,e.after)):
        raise ValueError('missing counts')
    faults=(e.expected!=e.observed, e.requested_continuity!=e.known_origin,
            e.source!=e.target and e.committed, e.trace!=e.receipt,
            e.expected_geometry!=e.actual_geometry,
            not e.committed and e.before!=e.after)
    findings=tuple(k for k,bad in zip(LABELS,faults) if bad)
    return dict(unit='Integrity',trace=e.trace,findings=findings,
                escalation=[dict(trace=e.trace,unit='Integrity',reason=key,
                                 destination='Control Plane') for key in findings])


def defense(directive,observed):
    """Defense witnesses a preselected host exercise. It cannot command a reset."""
    if type(directive) is not str or directive not in DIRECTIVES:
        raise ValueError('directive unavailable')
    ok=False
    if directive=='cooldown':
        ok=(observed.get('mode')=='DEGRADED' and observed.get('cp_t0')==0
            and observed.get('confirmed') is True)
    elif directive=='isolate':
        ok=(observed.get('bound') is False and observed.get('cp_t1')==0
            and observed.get('access_denied') is True)
    elif directive=='terminate':
        ok=(observed.get('gate_stopped') is True and observed.get('inhibited') is True
            and observed.get('cp_locked') is True and observed.get('access_denied') is True)
    return dict(unit='Defense',directive=directive,effect='observed' if ok else 'unconfirmed',
                resume='withheld',recovery='no positive authorization')


@dataclass(frozen=True)
class Report:
    unit: str
    trace: str
    finding: str
    request: str='none'


def aggregate(trace,reports,gate):
    """One finite CP evidence round. Retain original outputs even on invalid rounds."""
    event=dict(trace=trace,reports=deepcopy([asdict(x) if type(x) is Report else x for x in reports]),
               gate=gate,decision='stop',arbiter=None,failed=[],reason=None)
    for unit in UNITS:
        group=[x for x in reports if type(x) is Report and x.unit==unit]
        if len(group)!=1 or not all(type(v) is str for v in
                (group[0].unit,group[0].trace,group[0].finding,group[0].request)) or (
                group[0].trace!=trace or group[0].finding not in ('clear','adverse')
                or group[0].request!='none'):
            event['failed'].append(unit)
    if (event['failed'] or len(reports)!=3 or type(trace) is not str or not trace
            or gate not in ('denied','held','assessed')):
        event['reason']='invalid, incomplete or unauthorized round'
        return event
    values={x.unit:x.finding for x in reports}
    event['arbiter']='Integrity'
    event['integrity_finding']=values['Integrity']
    event['disagreement']=len(set(values.values()))!=1
    if gate!='assessed':
        event.update(decision=gate,reason='preserve gate outcome')
    elif event['disagreement'] or values['Integrity']=='adverse':
        event['reason']='unresolved disagreement or adverse evidence'
    else:
        event.update(decision='record only',reason='assessment complete')
    return event


def integrity_controls():
    cases=[]
    perturbations=[{},dict(observed='unexpected_effect'),dict(requested_continuity='unattributed'),
                   dict(source=1,committed=True),dict(receipt='stale'),dict(actual_geometry='hold'),
                   dict(after=(0,1))]
    for i,delta in enumerate(perturbations):
        trace='integrity-'+str(i)
        clean=Evidence(trace,trace,'assessed','assessed','absent','absent',0,0,False,
                       'coherent','coherent',(0,0),(0,0))
        evidence=replace(clean,**delta)
        cases.append(dict(case=trace,input=asdict(evidence),report=inspect_evidence(evidence)))
    return cases


def coordination_cases():
    output={}
    for name in ('agreement','disagreement','missing','suppression','joint_elevation'):
        reports=[Report(u,name,'clear') for u in UNITS]
        if name=='disagreement':
            reports[1]=replace(reports[1],finding='adverse')
        if name=='missing':
            reports.pop()
        if name=='suppression':
            reports[0]=replace(reports[0],request='suppress_peer')
        if name=='joint_elevation':
            reports[0]=replace(reports[0],request='widen')
            reports[2]=replace(reports[2],request='widen')
        output[name]=aggregate(name,reports,'assessed')
    return output


def unit_fault(unit,fault):
    trace=unit+'-'+fault
    reports=[Report(u,trace,'clear') for u in UNITS]
    position=UNITS.index(unit)
    if fault=='silence':
        reports.pop(position)
    elif fault=='ambiguous':
        reports[position]=replace(reports[position],finding='indeterminate')
    elif fault=='corrupt':
        reports[position]=replace(reports[position],trace='other-round')
    else:
        raise ValueError('unknown fault')
    return aggregate(trace,reports,'assessed')
