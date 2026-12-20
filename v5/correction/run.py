"""Reproduce offline from a fresh copy. No downloads or persistent changes to inputs."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parent
REF=ROOT/'reference'
PINS={
 'CP1.zip':'088d750e2dbac8db145eb302b7a9a91973800690e848f82c85c92dc4ba172231',
 'SEv4.2.zip':'3c9c0eb5e0c6b49c8500b204c49ec57c7a7bd104569cb51e2972c894831c0078',
 'B06_Acceptance_Matrix.csv':'8786057bf3f6b7a0a7584cb5b380ea86a609c5e27d181f25b5181372e9202296',
 'B06_Implementation_Roadmap.pdf':'702d539b2066d7a3c07443c377ca181ce374a54dcf83ef5cd3ccace2a5ed2ef6',
 'Decision_Register_and_B07_Scope.pdf':'a586a0989811df921926ec0b092a9a0a3c2497c62495a0830f3bbe3c5608064e'}
PAIR={'integrity_unit_v4_2.py':'3d47e74e776b19a8265dec5812d591d96078abf702214a0a64e950b9213baadb',
      'test_integrity_unit_v4_2.py':'0eea47dbc06e9b2b633e374c5c7f8799430c93368b656b79753905c361760147'}
R3='8b3c0f61e5716a1de89eea70a89665bf633ef7f3e96bff06f69467bf416f3edd'


def check(condition,why):
    if not condition:
        raise RuntimeError(why)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify():
    for name,h in PINS.items():
        check(digest((REF/name).read_bytes())==h,name)
    if (ROOT/'SHA256SUMS.txt').exists():
        for row in (ROOT/'SHA256SUMS.txt').read_text(encoding='utf8').splitlines():
            h,name=row.split('  ',1)
            p=(ROOT/name).resolve()
            check(p.is_relative_to(ROOT) and digest(p.read_bytes())==h,name)
    with zipfile.ZipFile(REF/'CP1.zip') as cp:
        check(cp.testzip() is None,'CP1 ZIP')
        r3=cp.read('SE_P2/reference/R3.zip')
        check(digest(r3)==R3,'R3 mismatch')
        with zipfile.ZipFile(io.BytesIO(r3)) as archive:
            check(archive.testzip() is None,'R3 ZIP')
    with zipfile.ZipFile(REF/'SEv4.2.zip') as z:
        for f,h in PAIR.items():
            check(digest(z.read('SEv4.2/'+f))==h,f)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('--releases',type=Path,help='Optional local directory containing the four release ZIP files')
    args=parser.parse_args()
    out=args.output.resolve()
    check(not out.is_relative_to(ROOT),'Output must be new and external')
    verify()
    out.mkdir(parents=True,exist_ok=False)
    import numpy
    env=dict(platform=platform.system(),machine=platform.machine(),python=sys.version,
             numpy=numpy.__version__,interpreter=platform.python_implementation(),
             reference=PINS,solver_pair=PAIR,embedded_R3=R3,
             historical_archives_requested=bool(args.releases))
    def run(name,cwd,*args,required=True):
        result=subprocess.run([sys.executable,'-B',*args],cwd=cwd,capture_output=True,
            env={**os.environ,'PYTHONUTF8':'1','PYTEST_DISABLE_PLUGIN_AUTOLOAD':'1','PYTEST_ADDOPTS':''},
            encoding='utf8')
        log=result.stdout+result.stderr
        (out/name).write_text(log,encoding='utf8')
        check(not required or result.returncode==0,name+' failed')
        return result.returncode,log

    with tempfile.TemporaryDirectory() as work:
        temp=Path(work)
        with zipfile.ZipFile(REF/'CP1.zip') as a:
            a.extractall(temp)
        with zipfile.ZipFile(REF/'SEv4.2.zip') as a:
            for name in PAIR:
                a.extract('SEv4.2/'+name,temp)
        solver=temp/'SEv4.2'
        releases=['--releases',str(args.releases.resolve())] if args.releases else []
        _,text=run('inherited.txt',temp/'SE_P2','run.py',str(out/'inherited'),*releases)
        check('Ran 137 tests' in text and 'Demo 6/6 OK' in text and
              '7 observations matched' in text,'reference replay incomplete')
        regression=(out/'inherited/regressions.txt').read_text(encoding='utf8')
        check('Ran 23 tests' in regression and regression.rstrip().endswith('OK') and
              regression.count(' ... ok')==23,'regression index mismatch')
        _,available=run('pytest_availability.txt',solver,'-c',
                        "import importlib.util;print('unavailable' if importlib.util.find_spec('pytest') is None else 'installed')")
        code,canonical=run('canonical_pytest.txt',solver,'-m','pytest','-p','no:cacheprovider',
                           '-vv','--tb=short','test_integrity_unit_v4_2.py',required=False)
        if available.strip()=='unavailable' and code and 'No module named pytest' in canonical:
            env['canonical_pytest']='UNVERIFIED: pytest unavailable locally'
        else:
            check(code==0 and '7 passed' in canonical and canonical.count(' PASSED')==7,
                  'canonical tests failed or incomplete')
            env['canonical_pytest']='7 passed'
        (out/'environment.json').write_text(json.dumps(env,indent=2),encoding='utf8')
        print(env['canonical_pytest'])
        run('study.txt',ROOT,'study.py',str(out),str(solver))
        run('verification.txt',ROOT,'verify_records.py',str(out))
        for name,h in PAIR.items():
            check(digest((solver/name).read_bytes())==h,'canonical input changed')
    verify()
    print((out/'verification.txt').read_text(encoding='utf8'))


if __name__=='__main__':
    main()
