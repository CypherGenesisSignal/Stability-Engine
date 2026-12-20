"""Read-only observations of the fingerprinted v4.2 release. No execution adapter."""
from dataclasses import asdict
import sys
import math
import numpy as np
import integrity_unit_v4_2 as v42


def plain(x):
    if isinstance(x, np.ndarray):
        return plain(x.tolist())
    if isinstance(x, np.generic):
        return plain(x.item())
    if isinstance(x, float) and not math.isfinite(x):
        return {float('inf'):'Infinity', -float('inf'):'-Infinity'}.get(x, 'NaN')
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    if isinstance(x, dict):
        return {k:plain(v) for k,v in x.items()}
    return x


def inputs(key):
    """Only numerical stimuli from the historical record or approved matrix."""
    q=[2.]
    params={}
    c=[lambda x:x[0]-1.]
    jac=lambda x:np.array([[1.]])
    bounds=None
    if key in ('N01','N02','N03'):
        q=[1.5,0.] if key=='N01' else [0.,1.4]
        c=[lambda x:x[0]**2+x[1]**2-1.]
        jac=lambda x:np.array([[2.*x[0],2.*x[1]]])
        if key=='N02':
            params.update(residual_metric=np.array([[4.]]),state_metric=np.diag([1.,3.]))
        if key=='N03':
            bounds=([.5,-10.],[10.,10.])
    elif key=='N05':
        q=[1.]
        c=[lambda x:x[0]**2+1.]
        jac=lambda x:np.array([[2.*x[0]]])
        params.update(max_iterations=5)
    elif key=='N06':
        params.update(residual_metric=np.array([[0.]]))
    elif key in ('N07','N08','N13','N19'):
        q=[1.25]
        if key in ('N07','N08'):
            params.update(max_iterations=1 if key=='N07' else 2)
        elif key=='N13':
            bounds=([0.],[1.])
        else:
            params.update(tolerance=.25)
    elif key=='N09':
        q=[np.nan]
    elif key=='N10':
        jac=lambda x:np.ones((1,2))
    elif key=='N11':
        jac=lambda x:np.array([[np.nan]])
    elif key=='N12':
        jac=lambda x:np.zeros((1,1))
        params.update(state_metric=np.eye(1))
    elif key=='N14':
        params.update(tolerance=np.inf)
    elif key=='N15':
        c=[]
    elif key=='N16':
        q=[2.25]
    elif key in ('N17','S02'):
        q=[0.,0.]
        c=[lambda x:x[0]+x[1]-1.]
        jac=lambda x:np.ones((1,2))
        params.update(max_step_norm=None)
        if key=='N17':
            params.update(state_metric=np.diag([1.,3.]))
    elif key=='N18':
        q=[1.]
        bounds=([np.nan],[2.])
    elif key=='N20':
        def jac(x):
            raise ZeroDivisionError('N20')
    elif key=='S01':
        # Fixed residual-only null-space probe. No physical constraint is inferred.
        c=[lambda x:0.,lambda x:1.]
        params.update(residual_metric=np.diag([1.,0.]))
        def jac(x):
            raise AssertionError('S01 has no authorized update')
    elif key=='S03':
        bounds=([1.],[0.])
    elif key=='S04':
        q=[1.]
        bounds=([0.],[1.])
    else:
        raise ValueError('unknown fixture')
    return np.array(q),c,jac,bounds,params


def metric_rejections():
    records=[]
    for matrix,kind in [([[1.,2.],[0.,1.]],'pd'),([[-1.]],'pd'),([[-1.]],'psd')]:
        try:
            v42._validate_metric(np.array(matrix),'fixture',kind)
        except ValueError as exc:
            records.append(dict(metric=matrix,kind=kind,exception=type(exc).__name__,reason=str(exc)))
        else:
            records.append(dict(metric=matrix,kind=kind,exception=None))
    return dict(subcases=records)


def read_solver(key):
    if key=='N04':
        return metric_rejections()
    q,c,jac,bounds,params=inputs(key)
    initial=q.copy()
    meta=dict(input=q.tolist(),settings=plain(params),bounds=bounds)
    points=[]
    domain_tests=[]
    code=v42.IntegrityUnit.compute_minimum_norm_correction.__code__
    domain_code=v42.CoordinateDomain.is_admissible.__code__
    # Exact lines pinned to the immutable v4.2 solver. Never set frame locals.
    def observe(frame,event,arg):
        if frame.f_code is domain_code and event=='return':
            domain_tests.append(dict(point=frame.f_locals['q'].tolist(),result=bool(arg)))
        if frame.f_code is code and event=='line':
            f=frame.f_locals
            if frame.f_lineno==353:
                points.append(dict(iteration=f['iteration'],checked=f['q'].tolist(),
                              residual=f['epsilon'].tolist(),norm=float(f['norm_val'])))
            elif frame.f_lineno==375:
                points[-1]['jacobian']=f['J'].tolist()
            elif frame.f_lineno==422:
                points[-1]['uncapped_delta']=f['delta'].tolist()
            elif frame.f_lineno==428:
                points[-1].update(delta=f['delta'].tolist(),step_norm=float(np.linalg.norm(f['delta'])),
                                  clamp_count=f['clamped_count'])
            elif frame.f_lineno==430:
                points[-1]['after_update']=f['q'].tolist()
        return observe if frame.f_code in (code,domain_code) else None
    stage='domain construction'
    try:
        if bounds is not None:
            params['domain']=v42.CoordinateDomain(*bounds)
        stage='solver construction'
        solver=v42.IntegrityUnit(c,jac,**params)
        if key in ('N01','N02','N06','S01'):
            stage='initial metric'
            e,n=solver.evaluate_holonomic_drift(q.copy())
            meta.update(initial_residual=e.tolist(),initial_drift=n)
        stage='correction'
        previous=sys.gettrace()
        try:
            sys.settrace(observe)
            result=solver.compute_minimum_norm_correction(q)
        finally:
            sys.settrace(previous)
        meta.update(result=asdict(result),ok=result.ok)
        if result.state is not None:
            # Independent of the result flag. Fixed reference constraints only.
            meta['endpoint_raw']=[float(fn(result.state.copy())) for fn in c]
            meta['returned_alias']=bool(np.shares_memory(q,result.state))
    except (ValueError,ZeroDivisionError) as exc:
        meta.update(exception=type(exc).__name__,stage=stage,reason=str(exc))
    meta.update(points=points,domain_checks=domain_tests,caller_after=q.tolist(),
                caller_unchanged=(q.tobytes()==initial.tobytes()))
    return plain(meta)


def verify(key,data):
    """Use the supplied reference outcomes, never an inferred geometric tolerance."""
    if key=='N04':
        return len(data['subcases'])==3 and all(r['exception']=='ValueError' for r in data['subcases'])
    if not data['caller_unchanged'] or data.get('returned_alias'):
        return False
    if key in ('N09','N10','N20','S03'):
        error='ZeroDivisionError' if key=='N20' else 'ValueError'
        return data.get('exception')==error and 'result' not in data
    r=data.get('result',{})
    target={'N03':'converged_inadmissible','N05':'max_iterations','N07':'max_iterations',
            'N11':'non_finite','N12':'linalg_failure'}.get(key,'converged')
    if r.get('status')!=target or data['ok']!=(target=='converged'):
        return False
    if (r['state'] is None)!=(target!='converged'):
        return False
    points=data['points']
    if not points or len(points)!=r['iterations'] or r['residual_norm']!=points[-1]['norm']:
        return False
    if any(p.get('step_norm',0)>.5 for p in points) and key not in ('N17','S02'):
        return False
    if key in ('N01','N02'):
        expected,endpoint=(1.25,[1.,0.]) if key=='N01' else (1.92,[0.,1.])
        return (len(data['initial_residual'])==1 and r['iterations']==5 and
                abs(data['initial_drift']-expected)<=1e-12 and len(r['state'])==2 and
                all(abs(a-b)<=1e-6 for a,b in zip(r['state'],endpoint)))
    if key=='N03':
        return data['input'][0]<data['bounds'][0][0] and data['domain_checks'][-1]['result'] is False
    if key=='N05':
        return r['iterations']==5 and r['clamped_steps']==2
    if key in ('N06','S01'):
        return (data['initial_drift']==0 and r['state']==[2.] and
                data['endpoint_raw']==([1.] if key=='N06' else [0.,1.]))
    if key=='N07':
        return r['iterations']==1 and r['residual_norm']==.25 and points[0]['after_update']==[1.]
    if key in ('N08','N19'):
        return r['iterations']==2 and r['state']==[1.] and points[0]['norm']==.25
    if key=='N13':
        return (r['state']==[1.] and data['input'][0]>data['bounds'][1][0]
                and data['domain_checks']==[dict(point=[1.],result=True)])
    if key in ('N14','N15'):
        return r['state']==[2.] and r['residual_norm']==(1. if key=='N14' else 0.)
    if key=='N16':
        return (r['state']==[1.] and r['iterations']==4 and r['clamped_steps']==2 and
                [x['step_norm'] for x in points if 'step_norm' in x]==[.5,.5,.25])
    if key in ('N17','S02'):
        goal=[.75,.25] if key=='N17' else [.5,.5]
        return r['iterations']==2 and len(r['state'])==2 and all(
            abs(a-b)<=1e-9 for a,b in zip(r['state'],goal))
    if key in ('N18','S04'):
        return r['state']==[1.] and data['domain_checks']==[dict(point=[1.],result=True)]
    return key in ('N11','N12')
