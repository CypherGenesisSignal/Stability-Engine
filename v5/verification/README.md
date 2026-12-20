# Preview verification · 20 December 2026

This is a new local replay of the original CP2 ZIP with all four optional historical release archives supplied. The historical CP2 report could not verify pytest locally. That statement is preserved. The preview run exercised the actual canonical tests.

| Scope | Observation | Evidence |
|---|---|---|
| Phase One R3 | 137 tests passed, six scenarios passed, seven observation paths matched | [Run summary](inherited.txt) · [Frozen test names](../phase-one/review/R3-tests.txt) · [Demo](../phase-one/review/R3-demo.txt) |
| Earlier probes and fault controls | Captured original, R1 and R3 outcomes reproduced with stated frame exclusions and remaining heuristic gaps | [Controls](inherited/controls.txt) |
| CP1 | 23 tests passed, 12 requirement rows preserved. Three of four host effects witnessed. | [Regression log](inherited/regressions.txt) · [Trace](../coordination/Phase_Two_Trace.csv) |
| v4.2 | Seven canonical pytest cases passed with no skips | [Test log](canonical_pytest.txt) |
| CP2 | 20 historical and six supplemental groups matched. Fourteen synthetic return groups matched. Four groups withheld. | [Study](study.txt) · [Summary](summary.json) · [Record checks](verification.txt) |

The 160 R3 and CP1 tests plus seven canonical tests are 167 distinct test executions in one complete pass. Demos, observations, controls, study groups and reruns are excluded from that count. The seven observations cover nominal, original vector, explicit denial, cross-tier, missing declaration, gate failure and missing handler. See [recorded effects](../coordination/evidence/observations.json).

All 44 JSON case records and the trace CSV matched frozen bytes on this host. The four withheld records document non-execution. Inherited IDs, timestamps, trace values and durations can change. Use effect comparisons for those records.

## Inputs

| Archive | SHA-256 |
|---|---|
| CP2 | `33c6611a56d1bf5969cf6cb0e39aa20d00c6054a7eb264307ee382bcb3008aa1` |
| CP1 inside CP2 | `088d750e2dbac8db145eb302b7a9a91973800690e848f82c85c92dc4ba172231` |
| R3 inside CP1 | `8b3c0f61e5716a1de89eea70a89665bf633ef7f3e96bff06f69467bf416f3edd` |
| v4.2 inside CP2 | `3c9c0eb5e0c6b49c8500b204c49ec57c7a7bd104569cb51e2972c894831c0078` |

The manifests covered 78 CP2, 30 CP1 and 117 R3 files. The optional run verified 203 historical release records and the 37-file B00 baseline. See [environment and solver hashes](environment.json).

## Reproduction limits

Windows AMD64, CPython 3.11.9, NumPy 2.4.6. Package-index DNS was unavailable. Verification used upstream pytest 8.3.5, pluggy 1.6.0 and iniconfig 2.1.0 sources checked against Git blob IDs, with local version metadata for the source checkout, pip-vendored packaging and local colorama. External pytest plugin autoload was disabled. No test code was substituted. A fresh online pip install and other platforms were not verified here. The pytest log omits interpreter path and temporary root lines. This is implementation-side verification.
