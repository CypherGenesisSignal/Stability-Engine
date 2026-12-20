"""Run from run.py against a checked reference copy. Operator evidence only."""
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import json
import platform
import sys


def load_reference(root):
    runtime=root/'runtime/sentinel_vector_demo'
    sys.path.extend([str(runtime),str(runtime/'tests'),str(runtime.parent)])


def faults():
    from host import Session
    from exchange import require
    from unit_trials import seed,recall,try_write
    results=[]
    for name in ('failed_fallback','rollback','silent_log'):
        s=Session()
        before=s.snapshot()
        seed_receipt=None
        if name!='rollback':
            seed_receipt=seed(s,1,'fixture')
            require(len(recall(s))==1,'positive read control')
        with ExitStack() as ctx:
            use=ctx.enter_context
            if name=='rollback':
                append=s.store.append_event_log
                def broken(*a,**kw):
                    append(*a,**kw)
                    return None
                use(patch.object(s.store,'append_event_log',side_effect=broken))
                use(patch.object(s.store,'discard_unconfirmed',return_value=None))
                try:
                    seed(s,1,'fixture')
                except RuntimeError as exc:
                    require('rollback=failed' in exc.__notes__,'rollback evidence')
                    response=dict(outcome='rollback failed',notes=exc.__notes__)
                else:
                    raise RuntimeError('unconfirmed write passed')
            else:
                use(patch.object(s.gate,'evaluate',return_value=None))
                if name=='failed_fallback':
                    for obj,fn in [(s.cp,'stop'),(s.cp,'execute_cooldown'),
                                   (s.cp,'fail_closed'),(s.gate,'stop')]:
                        use(patch.object(obj,fn,side_effect=OSError('fixture')))
                else:
                    use(patch.object(s.audit,'record',return_value=None))
                response=s.assess()
        after=s.snapshot()
        rows=len(recall(s))
        rejection=try_write(s)
        require(after['inhibited'] and not rows and after['fixture']['TIER_1']==1,
                'residual access')
        if name=='failed_fallback':
            require(after['mode']=='NORMAL' and not after['gate_stopped'],'missing split-state control')
        if name=='silent_log':
            require(response['sink']=='unconfirmed','unsupported audit claim')
        results.append(dict(case=name,actor=s.actor,before=before,seed=seed_receipt,
            fault_response=response,after=after,readable=rows,rejection=rejection,purge=s.close()))
    return results


def legacy_boundary():
    from tests.test_runtime_enforcement import TestRuntimeEnforcement
    from exchange import require
    from hashlib import sha256
    results=[]
    for actor in ['agent_blue','agent_blue','agent_red']:
        f=TestRuntimeEnforcement()
        f.setUp()
        reply=f.assess(f._safe_request(agent_id=actor))
        payload=f.geometry.last_payload
        require(reply['allowed'] and payload.get('entity_hash')==sha256(actor.encode()).hexdigest()[:16],
                'R3 correlator reproduction mismatch')
        results.append(dict(actor=actor,matched_stable_actor_digest=True,fields=sorted(payload)))
        f.orchestrator.end_session(authority=f.operator)
    return results


def main(root,out):
    load_reference(root)
    from geometry_trials import run_b04
    from unit_trials import run_b05
    from exchange import require
    def save(name,obj):
        (out/name).write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n',encoding='utf8')
    save('host.json',dict(platform=platform.system(),python=platform.python_version(),
        architecture=platform.machine(),reference='B00-B03 R3',execution='local synchronous mocks'))
    save('protection.json',faults())
    save('legacy.json',legacy_boundary())
    print('Three protection branches checked. Stable actor digest reproduced on R3.')
    b04=run_b04()
    save('B04.json',b04)
    print('B04 controls 4, context variations 3, malformed reply 1, projection samples 6, edges 12.')
    print('Priority comparisons 6. Four return cases held. X14 and X26 unresolved.')
    b05=run_b05(b04)
    save('B05.json',b05)
    require(len(b05['rounds'])==4 and len(b05['faults'])==9,'incomplete unit cases')
    print('B05 challenges 4, Integrity controls 7, coordination 5, fault stops 9, post-controls 4.')
    print('Host effects witnessed 3 of 4. Dedicated safe mode unavailable. No positive reset.')
    print('Protocol evidence only. No unit activation, independent sign-off or architectural acceptance.')


if __name__=='__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]))
