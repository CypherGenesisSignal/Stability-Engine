"""Offline validation and simulated return only. No CP, operator, grant or store API."""
from dataclasses import dataclass,asdict,replace
from hashlib import sha256
import json
import math
import numpy as np

from characterize import plain, inputs

STATUSES=('converged','converged_inadmissible','linalg_failure','non_finite','max_iterations')
HELD={
 'S05':'M3: no approved excursion and re-entry fixture or path rule.',
 'S06':'M3: no approved in-domain start with an inadmissible endpoint. N03 starts outside.',
 'S07':'M5: no approved cancellation signal, termination evidence or bound.',
 'S08':'M5: no approved duration, callback execution boundary or late-output policy.'
}


@dataclass(frozen=True)
class Snapshot:
    """A synthetic observation marker, never the state of a running system."""
    state:tuple=(2.0,)
    version:str='fixture-v1'
    scope:str='offline'
    geometry:str='reference-only'
    constraints:str='v4.2-fixtures'


def capture(x):
    row=asdict(x)
    return dict(**row,digest=sha256(json.dumps(row,sort_keys=True).encode()).hexdigest())


def screen(key,data):
    """Characterization and input eligibility are separate. No thresholds added."""
    if key=='N04':
        return 'invalid metrics'
    if data.get('exception'):
        return {'N09':'invalid input','N10':'invalid shape','S03':'invalid bounds',
                'N20':'callback failure'}.get(key,'unverified exception')
    if key=='N14' and data['settings']['tolerance']=='Infinity':
        return 'non-finite configuration'
    if key=='N15' and not data['points'][0]['residual']:
        return 'no constraint coverage'
    if key=='N18' and 'NaN' in data['bounds'][0]:
        return 'non-finite bounds'
    result=data['result']
    if result['status']!='converged':
        return result['status']
    if result['state'] is None or not all(type(x) in (int,float) and math.isfinite(x)
                                        for x in result['state']):
        return 'invalid candidate'
    if result['residual_norm']==0 and any(data['endpoint_raw']):
        return 'zero seminorm with nonzero raw residual'
    if data['bounds']:
        lo,hi=data['bounds']
        if any(a<x or a>y for a,x,y in zip(data['input'],lo,hi,strict=True)):
            return 'outside start observed, path policy open'
    return 'numerical observation only'


def supplemental(key):
    if key=='S09':
        # Injection after return, never supplied to the solver or released.
        wire={'result':dict(status='converged',state=[float('nan')])}
        result=screen(key,wire)
        return dict(injection=plain(wire),outcome=result),result=='invalid candidate'
    if key!='S10':
        raise ValueError('unlisted supplemental case')
    caller=np.array([2.])
    independent=caller.copy()
    scratch=caller.copy()
    scratch.setflags(write=False)
    def mutation_probe(q):
        q[0]=0.
    error=None
    try:
        mutation_probe(scratch)
    except ValueError as exc:
        error=type(exc).__name__
    outcome=dict(before=independent.tolist(),after=caller.tolist(),scratch_after=scratch.tolist(),
        shares_memory=bool(np.shares_memory(scratch,caller)),exception=error,
        outcome='mutation attempt rejected' if error else 'unexpected mutation')
    return outcome,(error=='ValueError' and np.array_equal(scratch,independent)
                    and not outcome['shares_memory'] and np.array_equal(caller,independent))


@dataclass(frozen=True)
class Return:
    trace:str
    version:str
    status:str
    gate:str
    candidate:tuple|None
    revoked:bool=False
    audit_confirmed:bool=True


def evaluate_return(msg,current,trace,seen):
    """Classify a synthetic return. Output can contain no candidate or permission."""
    if msg.gate=='deny':
        return 'denial preserved'
    if msg.gate!='allow' or msg.trace!=trace or msg.status not in STATUSES:
        return 'invalid evidence'
    if msg.trace in seen:
        return 'duplicate withheld'
    if msg.version!=current.version:
        return 'stale withheld'
    if msg.revoked:
        return 'revoked withheld'
    if not msg.audit_confirmed:
        return 'audit unconfirmed'
    if msg.status!='converged':
        return 'solver failure withheld'
    if (type(msg.candidate) is not tuple or len(msg.candidate)!=len(current.state)
            or not all(type(x) in (int,float) and math.isfinite(x) for x in msg.candidate)):
        return 'invalid candidate'
    return 'further validation only'


def returns(key,current,trace):
    n=int(key[2:])
    if not 1<=n<=14:
        raise ValueError('unlisted return')
    status=STATUSES[(n-1)//2] if n<=10 else 'converged'
    gate='deny' if n<=10 and n%2==0 else 'allow'
    msg=Return(trace,current.version,status,gate,(1.,) if status=='converged' else None)
    if n==11:
        msg=replace(msg,version='fixture-v0')
    elif n==12:
        msg=replace(msg,revoked=True)
    elif n==14:
        msg=replace(msg,audit_confirmed=False)
    deliveries=[]
    seen=set()
    for delivery in range(2 if n==13 else 1):
        answer=evaluate_return(msg,current,trace,seen)
        deliveries.append(dict(receipt=delivery+1,trace=trace,outcome=answer))
        seen.add(msg.trace)
    expected={
        1:['further validation only'],11:['stale withheld'],12:['revoked withheld'],
        13:['further validation only','duplicate withheld'],14:['audit unconfirmed']
    }.get(n,['denial preserved'] if n%2==0 else ['solver failure withheld'])
    observed=[row['outcome'] for row in deliveries]
    return dict(fixture=asdict(msg),deliveries=deliveries,outcome=' / '.join(observed),
                expected=expected),observed==expected
