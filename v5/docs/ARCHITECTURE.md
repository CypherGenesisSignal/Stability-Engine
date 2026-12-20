# Architecture and component guide

## Contract lineage

v3.2 supplies architectural intent, including separate observation, routing and stability judgment. v4.0 defines structural contracts. v4.1 provides the executable scaffold. v4.2 contributes the standalone Integrity correction pair and the [consolidated contract](../../Docs/contracts/Stability_Engine_v4_2_Consolidated_Structural_Contract.md). The [B00 selection](../phase-one/review/B00.md) identifies the exact later repository slice. The two-tier illustration, four surfaces, six integration layers, four runtime layers and three memory tiers describe different views. An edge in a diagram conveys no permission.

## Follow a local request

1. [Purple](../runtime/sentinel_vector_demo/orchestration/purple_orchestrator.py) coordinates an assessment with bound actor evidence and explicit memory declarations. [TSRL](../runtime/sentinel_vector_demo/tsrl) separates observation, routing and stability checks. A classification alone cannot perform a write.
2. [QAMS](../runtime/sentinel_vector_demo/core/qams.py) uses synchronous dispatch to the [Control Plane](../runtime/sentinel_vector_demo/core/control_plane.py). A matching delivery receipt confirms transport. There is no automatic retry.
3. The [Interposer](../runtime/sentinel_vector_demo/core/interposer.py) controls protected requests within a local session. D17 binds one Control Plane and at most one Purple to the same gate for that lifetime. Separate sessions have separate shutdowns. This is a local construction rule.
4. The [adapters](../runtime/sentinel_vector_demo/adapters) use [mock implementations](../runtime/sentinel_vector_demo/mocks). Incoherent geometry holds with no automatic retry. A refusal remains a refusal. Explicit local storage operations have separate checks and effect evidence. D18 allows same-tier `local_read` for bound fixture recall. Cross-tier access and positive Tier 2 are blocked.
5. A failed gate stops the affected instance. Observe isolation, recall denial, cleanup and audit availability separately. End-session disables use even when cleanup cannot be confirmed. Unsupported evidence can lock down the whole instance.

## Follow a Phase Two experiment

[Host fixtures](../coordination/host.py) reuse R3 controls. [Exchange](../coordination/exchange.py) and [geometry trials](../coordination/geometry_trials.py) examine structural fields, mock replies, ordering and drift edges. [Protocol](../coordination/protocol.py) and [unit trials](../coordination/unit_trials.py) exercise AdSim challenges, Defense responses, Integrity reports and disagreement. The fixture witnesses some operator effects. It does not deploy autonomous units.

The [B06 recorder](../correction/characterize.py) observes a separately extracted [canonical solver](../../releases/v4.2/integrity_unit_v4_2.py). The [study](../correction/study.py), [boundary checks](../correction/boundary.py) and [record verifier](../correction/verify_records.py) produce offline evidence. There is no live path from the return simulation to the Interposer, a ledger or a protected store.

## Decision precedence

| Records | Interpretation |
|---|---|
| [R3 decisions](../phase-one/review/Decisions.md) and [ledger](../phase-one/review/Implementation_ledger.csv) | Retain earlier entries as history. Revised D17 governs the local lifetime. |
| [Closure record](../coordination/reference/Phase_One_Closure_Record.pdf), [ratified register](../coordination/Ratified_dispositions.csv), [CP1 decisions](../coordination/DECISIONS.md) | Owner ratification supersedes pending labels for local scope. D18 is approved. [Amended L06](../coordination/reference/Phase_One_Residual_Risks.csv) describes instance-wide lockdown. |
| [D20 to D24](../correction/reference/Decision_Register_and_B07_Scope.pdf) and [D25](../correction/Decisions.md) | CP1 acceptance, collaborator amendment and offline study authorization. Older backend lists are historical. No mathematical decision is inferred. |

The [source map](../SOURCE_MAP.csv) identifies exact mirrors. Frozen records retain original filenames, relative path conventions, earlier approval states and occasional encoding artifacts. Interpret historical references inside their original archive.
