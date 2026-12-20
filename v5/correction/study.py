"""Execute only the approved 44 groups. Run through run.py with an isolated v4.2 path."""
import csv
import json
from collections import Counter
from pathlib import Path
import sys
from hashlib import sha256

ROOT=Path(__file__).resolve().parent


def write(path,data):
    path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf8')


def summarize(key,raw):
    if key=='N04':
        return ' / '.join(r['exception'] for r in raw['subcases'])
    if 'outcome' in raw:
        return raw['outcome']
    if 'exception' in raw:
        return raw['exception']+' during '+raw['stage']
    r=raw['result']
    return (f"{r['status']} | state {r['state']} | iterations {r['iterations']} | "
            f"last checked norm {r['residual_norm']} | clamps {r['clamped_steps']}")


def run(folder,solver):
    sys.path.insert(0,str(solver))
    import characterize as ch
    import boundary as b
    if Path(ch.v42.__file__).resolve()!=solver/'integrity_unit_v4_2.py':
        raise RuntimeError('unexpected solver origin')
    cases=folder/'cases'
    cases.mkdir()
    matrix=ROOT/'reference/B06_Acceptance_Matrix.csv'
    with matrix.open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    catalog=[p+f'{i:02d}' for p,count in [('N',20),('S',10),('RT',14)] for i in range(1,count+1)]
    if [r['case_id'] for r in rows]!=catalog:
        raise RuntimeError('case order or coverage mismatch')
    results=[]
    for row in rows:
        key=row['case_id']
        raw=None
        trace='B06-CP2-'+key
        current=b.Snapshot()
        before=b.capture(current)
        entry=dict(case_id=key,trace=trace,reference='SEv4.2',baseline='Phase Two CP1',
                   owner_dependencies=row['owner_dependencies'],before=before,
                   matrix_sha256=sha256(matrix.read_bytes()).hexdigest())
        if key in b.HELD:
            status='WITHHELD'
            raw={'outcome':'not executed'}
            reason=b.HELD[key]
            functions='boundary.HELD'
            kind='No experiment'
        else:
            try:
                if key.startswith('RT'):
                    raw,ok=b.returns(key,current,trace)
                    reason=raw['outcome']
                    functions='boundary.returns / evaluate_return'
                    kind='Return simulation'
                elif key in ('S09','S10'):
                    raw,ok=b.supplemental(key)
                    reason=raw['outcome']
                    functions='boundary.supplemental / screen' if key=='S09' else 'boundary.supplemental'
                    kind='Detached negative control'
                else:
                    raw=ch.read_solver(key)
                    ok=ch.verify(key,raw)
                    reason=b.screen(key,raw)
                    kind='Reference observation' if key.startswith('N') else 'Supplemental observation'
                    functions='characterize.read_solver / verify / boundary.screen'
                if not ok or before!=b.capture(current):
                    raise RuntimeError('unexpected outcome or changed state')
            except Exception as exc:
                entry.update(error_type=type(exc).__name__,status='FAILED',after=b.capture(current),
                             observed=raw)
                write(cases/(key+'.json'),entry)
                raise
            status='MATCH'
        after=b.capture(current)
        entry.update(after=after,execution=kind,check=status,observed=raw,validation=reason,
                     terminal='withheld' if status=='WITHHELD' else 'evidence only',
                     disposition='No authorization, handoff or protected operation available',
                     comparison='unchanged' if before==after else 'changed')
        write(cases/(key+'.json'),entry)
        results.append(dict(case_id=key,requirements=row['requirements'],criteria=row['criteria'],
            local_check=status,kind=kind,observation=summarize(key,raw),boundary_or_blocker=reason,
            owner_decisions=row['owner_dependencies'],integration='Not granted',trace=trace,
            effect='Not executed' if status=='WITHHELD' else 'Fixture unchanged. No commit route.',
            implementation=functions,raw_record='evidence/cases/'+key+'.json',
            fixture=row['fixture'],expected=row['expected_observation'],source=row['source']))
        print(key,status,reason)
    with (folder/'B06_Traceability.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,list(results[0]))
        w.writeheader()
        w.writerows(results)
    write(folder/'summary.json',dict(groups=len(results),status=Counter(x['local_check'] for x in results),
        local_coverage=Counter(x['kind'] for x in results),
        unresolved={k:v for k,v in b.HELD.items()},
        integration='No protected state target. No positive acceptance decisions.',
        canonical_sha256=sha256(Path(ch.v42.__file__).read_bytes()).hexdigest()))


if __name__=='__main__':
    run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
