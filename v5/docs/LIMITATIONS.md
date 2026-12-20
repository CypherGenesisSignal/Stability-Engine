# Known limitations

## Local effects and authority

- This is a synchronous, cooperative, in-memory program. Trusted setup, local operator capabilities and Python object boundaries do not establish authenticated external identity or resistance to arbitrary in-process modification.
- Denied recall and successful erasure are different outcomes. Failed rollback or purge can leave inaccessible data. Audit loss and compound stop failures can leave partial protection. Inspect gate state and witnessed effects even if a summary says NORMAL.
- Unsupported input from one bound actor may cause INTERNAL_ERROR and instance-wide LOCKDOWN. Independent D17 sessions remain separate. Overlap can be detected after a write. Unrecognized continuity markers can escape the heuristic. See [amended risks](../coordination/reference/Phase_One_Residual_Risks.csv) and [advisories](../reviews/README.md).
- The [R3 ledger](../phase-one/review/Implementation_ledger.csv) retains one Pass, 24 Blocked and 22 Excluded at that checkpoint. The [owner register](../coordination/Ratified_dispositions.csv) recognizes 11 local results and defers 13. Full acceptance remains withheld for all 24.
- The mocks demonstrate selected interactions. No durable audit, persistent memory service, cross-tier copy, positive Tier 2, automatic reopening or backend qualification is included.

## Experiments and mathematics

B04 records projection samples and priority comparisons. NONE with flags and MODERATE remain discrepant. X14 and X26 stay open. B05 produced three of four requested host effects. Dedicated safe mode and positive restoration were unavailable. Self-labeled reports and modeled stops do not prove autonomous multi-agent enforcement.

| Open choice | Evidence boundary |
|---|---|
| M1 · Mandatory constraints | [N06](../correction/evidence/cases/N06.json) and [S01](../correction/evidence/cases/S01.json) show why the weighted norm can hide a raw violation. Independent tolerances, units and allowed metrics remain open. |
| M2 · Numerical policy | Rank, conditioning, cap semantics and total displacement limits remain undefined for integration. |
| M3 · Domain and path | Endpoint checks cannot witness a complete trajectory. S05 and S06 await approved excursion and endpoint fixtures. |
| M4 · Budget | N07 and N08 expose evaluation accounting. Preserve exhaustion and its reported point. |
| M5 · Callbacks | S07 and S08 lack cancellation and deadline rules. A detached assignment check proves no general callback isolation. |
| M6 · Acceptance and effects | RT01 to RT14 use synthetic messages. No independent geometry witness, live grant, durable receipt or atomic commit is established. |

The recorder depends on exact v4.2 source lines. Some labels depend on case IDs. A zero-only screen can miss a small nonzero norm. The [advisory record](../reviews/README.md) discusses these limits. No integration authority follows from `ok`, convergence, fixture immutability or a replay match.
