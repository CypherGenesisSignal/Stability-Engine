"""Replay in a temporary extraction. No network, installs or edits to R3."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
PIN = '8b3c0f61e5716a1de89eea70a89665bf633ef7f3e96bff06f69467bf416f3edd'


def check(ok, label):
    if not ok:
        raise RuntimeError(label)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path, help='new evidence directory outside the package')
    parser.add_argument('--releases', type=Path, help='optional four original release ZIPs directory')
    args = parser.parse_args()
    out = args.output.resolve()
    check(not out.is_relative_to(ROOT), 'Keep results outside this checkpoint')
    manifest = ROOT/'SHA256SUMS.txt'
    if manifest.exists():
        for row in manifest.read_text(encoding='utf8').splitlines():
            expected, name = row.split('  ', 1)
            file = (ROOT/name).resolve()
            check(file.is_relative_to(ROOT) and sha(file) == expected, name)
    archive = ROOT/'reference'/'R3.zip'
    check(sha(archive) == PIN, 'R3 mismatch')
    out.mkdir(parents=True, exist_ok=False)

    def run(name, cwd, *command):
        result = subprocess.run([sys.executable, '-B', *command], cwd=cwd,
            env={**os.environ, 'PYTHONUTF8':'1'}, capture_output=True, encoding='utf8')
        (out/name).write_text(result.stdout + result.stderr, encoding='utf8')
        check(result.returncode == 0, name + ' failed. See ' + str(out/name))
        return result.stdout

    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        r = Path(tmp)/'Stability_Engine_B00-B03_R3'
        releases = [str(args.releases.resolve())] if args.releases else []
        summary = run('baseline.txt',r,'review/verify.py', *releases)
        check('Package file checksums verified 117' in summary and 'Ran 137 tests' in summary, 'baseline')
        print(summary)
        obs = json.loads(run('observations.json',r,'review/observe.py'))
        old = json.loads((r/'review/R3-observations.json').read_text(encoding='utf-8-sig'))
        for key in ['case','actual','actual_calls','after','closed']:
            check(len(obs['fixtures']) == 7 and [v[key] for v in obs['fixtures']] ==
                  [v[key] for v in old['fixtures']], 'observation drift: '+key)
        run('controls.txt',r,'review/R3-evidence/check_cases.py','--repeat')
        run('experiment.txt', ROOT, 'experiment.py', str(r), str(out))
        run('regressions.txt', ROOT, 'regressions.py', str(r))
        print('7 observations matched, inherited controls replayed.')
        print((out/'experiment.txt').read_text(encoding='utf8'))
        print((out/'regressions.txt').read_text(encoding='utf8').strip().splitlines()[-3:])


if __name__ == '__main__':
    main()
