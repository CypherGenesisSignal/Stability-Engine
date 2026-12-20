"""Evidence consistency checks independent of the solver's status and ok flags."""
from pathlib import Path
import sys
import json
import csv
import hashlib
import math
from collections import Counter


def require(condition,label):
    if not condition:
        raise RuntimeError(label)


def rows(file):
    with file.open(encoding='utf-8-sig',newline='') as stream:
        return list(csv.DictReader(stream))


def verify(out):
    matrix=Path(__file__).resolve().parent/'reference/B06_Acceptance_Matrix.csv'
    digest=hashlib.sha256(matrix.read_bytes()).hexdigest()
    source=rows(matrix)
    actual=rows(out/'B06_Traceability.csv')
    require(len(actual)==len(source)==44,'44 groups')
    require(len(set(r['trace'] for r in actual))==44,'trace reuse')
    require(len(list((out/'cases').glob('*.json')))==44,'missing record')
    held={'S05','S06','S07','S08'}
    raw={}
    for a,r in zip(source,actual,strict=True):
        key=a['case_id']
        record=json.loads((out/'cases'/(key+'.json')).read_text(encoding='utf8'))
        require(record['matrix_sha256']==digest and record['trace']==r['trace'],key)
        require(all(a[k]==r[k] for k in ('case_id','requirements','criteria','fixture','source')),key)
        require(a['owner_dependencies']==r['owner_decisions'] and
                a['expected_observation']==r['expected'],key)
        require(record['before']==record['after'] and record['before']['version']=='fixture-v1',key)
        require(record['check']==r['local_check']==('WITHHELD' if key in held else 'MATCH'),key)
        require(record['terminal']==('withheld' if key in held else 'evidence only'),key)
        data=record['observed']
        raw[key]=data
        if key in held:
            require(data=={'outcome':'not executed'},key)
        if 'input' in data:
            require(data['input']==data['caller_after'] and data['caller_unchanged'],key)
        if 'result' in data:
            result=data['result']
            require((result['status']=='converged')==(result['state'] is not None),key)
            require(len(data['points'])==result['iterations'],key)
            for left,right in zip(data['points'],data['points'][1:]):
                require(left['after_update']==right['checked'],key+' step linkage')
            for p in data['points']:
                if 'delta' in p:
                    require([q-d for q,d in zip(p['checked'],p['delta'],strict=True)]==
                            p['after_update'],key+' subtraction')
    for key,drift,endpoint in [('N01',1.25,[1,0]),('N02',1.92,[0,1])]:
        d=raw[key]
        require(abs(d['initial_drift']-drift)<=1e-12,key)
        require(all(abs(x-y)<=1e-6 for x,y in zip(d['result']['state'],endpoint,strict=True)),key)
    require([x['exception'] for x in raw['N04']['subcases']]==['ValueError']*3,'N04')
    require(raw['N06']['initial_drift']==raw['S01']['initial_drift']==0 and
            raw['N06']['endpoint_raw']==[1.] and raw['S01']['endpoint_raw']==[0.,1.],'null space')
    require(raw['N07']['points'][-1]['checked']==[1.25] and
            raw['N07']['result']['residual_norm']==.25 and raw['N07']['result']['state'] is None,'N07')
    require(raw['N13']['domain_checks']==[dict(point=[1.],result=True)],'N13')
    for key,goal in [('S02',[.5,.5]),('N17',[.75,.25])]:
        require(all(abs(a-b)<=1e-9 for a,b in zip(raw[key]['result']['state'],goal,strict=True)),key)
    require(raw['S09']['outcome']=='invalid candidate' and
            raw['S10']['before']==raw['S10']['after']==raw['S10']['scratch_after']
            and raw['S10']['exception']=='ValueError','supplemental refusals')
    statuses=('converged','converged_inadmissible','linalg_failure','non_finite','max_iterations')
    require({(raw[f'RT{i:02d}']['fixture']['status'],raw[f'RT{i:02d}']['fixture']['gate'])
              for i in range(1,11)}=={(s,g) for s in statuses for g in ('allow','deny')},'return grid')
    outcomes=[raw[f'RT{i:02d}']['outcome'] for i in range(1,15)]
    require(Counter(outcomes[:10])==Counter({'further validation only':1,'denial preserved':5,
                                           'solver failure withheld':4}),'grid dispositions')
    require(outcomes[10:]==['stale withheld','revoked withheld',
                            'further validation only / duplicate withheld','audit unconfirmed'],'return faults')
    print('R34-R39: 44 distinct trace records linked to 44 approved matrix rows.')
    print('20 historical plus 6 supplemental plus 14 simulated returns matched local observations.')
    print('4 withheld without execution: S05 S06 S07 S08. No dependent policy accepted.')
    print('No synthetic state or version change observed. No protected state connected.')


if __name__=='__main__':
    verify(Path(sys.argv[1]))
