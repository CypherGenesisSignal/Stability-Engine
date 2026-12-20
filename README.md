# Stability Engine v5.0

**v5.0.0-preview.1 · Research Prototype / Technical Preview · Target 21 December 2026**

Stability Engine studies how a local system can constrain a request before it changes state. Start with the [reproduction guide](v5/docs/REPRODUCE.md) to run the complete offline experiment. The full replay uses Python, NumPy and pytest. It needs no service, account or collaborator connection.

## What you can inspect

| Layer | Demonstrated here | Evidence boundary |
|---|---|---|
| [R3 · B00 to B03](v5/runtime/sentinel_vector_demo) | Local routing, gate decisions, refusal, session memory controls and fault responses | Cooperative Python process, in-memory fixtures and mock adapters |
| [CP1 · B04 and B05](v5/coordination) | Geometry exchange trials, drift observations and tri-unit coordination cases | Selected host effects are measured. Other transitions are modeled or held. |
| [CP2 · B06](v5/correction) | Offline characterization of the [v4.2 solver](releases/v4.2/integrity_unit_v4_2.py) and simulated return messages | No write path from the solver to protected state |

The [preview replay](v5/verification/README.md) reproduced 137 R3 tests, 23 CP1 tests, seven canonical solver tests, six demonstrations and seven observations. Of 44 B06 groups, 26 were numerical or detached checks, 14 were return simulations and four were withheld. A match can mean a known failure was reproduced.

**Why the distinction matters.** [N06](v5/correction/evidence/cases/N06.json) reports convergence with a zero seminorm while the raw residual is 1. A solver status alone cannot establish that the constraint holds.

## Where to start

- [Architecture and decisions](v5/docs/ARCHITECTURE.md) · [Known limitations](v5/docs/LIMITATIONS.md) · [Qualification and proposed handoff](v5/docs/QUALIFICATION.md)
- [Phase One dispositions](v5/coordination/Ratified_dispositions.csv) · [CP1 trace](v5/coordination/Phase_Two_Trace.csv) · [B06 trace](v5/correction/B06_Traceability.csv) · [Advisory reviews](v5/reviews/README.md)
- [Roadmap](Roadmap.md) · [Version history](VERSION_HISTORY.md) · [Changes](CHANGELOG.md) · [Pre-release notes](v5/docs/RELEASE_NOTES.md)
- [Frozen checkpoint package](v5/checkpoints/CP2.zip) · [File origins](v5/SOURCE_MAP.csv) · [Payload checksums](v5/SHA256SUMS.txt)

## Repository history

Use `v5/` for this preview. Root `runtime/` is the earlier contract scaffold. The root agents, router, CLI material, `Version` file and earlier planning documents preserve Sentinel Vector history. Their commands and collaborator lists do not describe the preview. The [previous README](https://github.com/CypherGenesisSignal/Stability-Engine/blob/1bd31752429a67ccb5afdfeef9de42a00373610e/README.md) remains in Git history.

Research use only within the demonstrated scope. No autonomous enforcement guarantee, live correction, positive Tier 2 access or external integration is claimed. See the repository [license](LICENSE).
