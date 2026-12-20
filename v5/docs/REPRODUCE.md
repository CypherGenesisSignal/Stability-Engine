# Reproduce the preview

Run from a fresh, short, writable path. Use the directory containing the top-level README. The ZIP contains all project inputs for the default replay. Python and third-party packages are prerequisites. A network connection is needed only if you choose to download dependencies.

## 1 · Check the artifact

Before extraction, compare the SHA-256 of `Stability-Engine-v5.0.0-preview.1.zip` with the separately supplied `SHA256SUMS.txt`. In PowerShell use `Get-FileHash -Algorithm SHA256 .\Stability-Engine-v5.0.0-preview.1.zip`. Use the named release asset for that comparison. GitHub-generated source downloads have different ZIP bytes.

From the extracted root this optional check verifies all listed files, excluding the manifest itself. Run it on the archive extraction before any editor changes line endings.

~~~powershell
python -B -c "from pathlib import Path as P; from hashlib import sha256; rows=[r.split('  ',1) for r in P('v5/SHA256SUMS.txt').read_text(encoding='utf8').splitlines()]; bad=[p for h,p in rows if sha256(P(p).read_bytes()).hexdigest()!=h]; print(len(rows),'checked',bad); raise SystemExit(bool(bad))"
~~~

## 2 · Prepare Python

The reference platform was 64-bit Windows, CPython 3.11.9. With a matching Python on PATH, create the environment once outside the tree. PowerShell commands use the interpreter directly.

~~~powershell
python -m venv ../se-env
../se-env/Scripts/python.exe -m pip install -r requirements-preview.txt
../se-env/Scripts/python.exe -m pip check
~~~

For an offline install use an existing wheel directory with `--no-index --find-links ../wheels` on the install line. For POSIX environments substitute `../se-env/bin/python`. Other platforms can produce different floating-point results. The [verification record](../verification/README.md) describes the actual dependency setup and its limits.

## 3 · Replay

Use empty, previously unused sibling names. In a prepared environment with `python` on PATH run the following. If using the environment above without activation, replace `python` on each line with `../se-env/Scripts/python.exe`.

~~~powershell
python -B -m zipfile -e v5/checkpoints/CP2.zip ../se-input
python -B ../se-input/B06/run.py ../se-output
python -B ../se-input/B06/verify_records.py ../se-output
~~~

The runner validates pinned inputs and extracts CP1, R3 and the solver pair into temporary storage. It executes tests, demonstrations and numerical checks there. Use this entry point instead of root-level discovery or either browsable `run.py` mirror. Those files depend on the complete original archive layout. Replays require a new output directory each time.

## 4 · Inspect the results

| Output under `../se-output` | Check |
|---|---|
| `inherited.txt`, `inherited/regressions.txt` | 137 R3 tests, 6/6 demos, 7 observations, 23 CP1 tests and no failures |
| `inherited/controls.txt`, `inherited/protection.json`, `inherited/B04.json`, `inherited/B05.json` | Adverse control parity and actual fixture effects, including known gaps |
| `canonical_pytest.txt` | Require **7 passed**. A completed runner can still report pytest unavailable. |
| `verification.txt`, `summary.json`, `cases/` | 44 records, 40 matches, S05 through S08 withheld |
| `B06_Traceability.csv` | Compare to the [frozen rows](../correction/B06_Traceability.csv) and inspect raw residuals independently of status |

Trace IDs, timestamps and durations can vary. A held case carries a record even though its experiment did not execute. Preserve mismatches with the interpreter and NumPy version.

Optional historical audit only, if you separately hold `SEv3.2.zip`, `SEv4.0.zip`, `SEv4.1.zip` and `SEv4.2.zip` in `../releases-local`, run `python -B ../se-input/B06/run.py ../se-lineage --releases ../releases-local`. The default run does not require those four external files.
