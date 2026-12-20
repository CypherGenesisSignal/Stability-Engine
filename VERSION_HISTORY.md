# Stability Engine Version History

## v5.0.0-preview.1 · First anniversary technical preview

Target 21 December 2026. This is a research prototype for evaluation. Phase One R3 covers B00 to B03. Phase Two Checkpoint 1 covers bounded B04 and B05 experiments. Checkpoint 2 records an offline B06 study. The [current roadmap](Roadmap.md) and [decision guide](v5/docs/ARCHITECTURE.md) govern the preview.

The material below preserves the prior repository history, including the former planned v5.0 scope, counts, status statements and collaborator terminology. Those plans are historical. The preview does not claim the entire consolidation release.


## Lineage

Stability Engine evolved from Sentinel Vector, an earlier cybersecurity-first multi-agent orchestration architecture. Sentinel Vector exposed a deeper systems problem: agents were not only failing because of hostile inputs, but because the runtime environment lacked hard structural constraints for identity, memory, capability, geometry, and continuity.

The Stability Engine line formalizes that insight as a deterministic runtime-constraint architecture.

## v4.0 — Contract Architecture and Demo Baseline

v4.0 established the core contract stack and operational hierarchy.

### Defined architecture

- Geometry Co-Processor
- Invariant Interposer
- Control Plane
- Stability Metrics
- AdSim Unit
- Defense Unit
- Integrity Unit
- Tri-Unit Coordination Protocol

### Core guarantees specified

- identity immutability
- hard-gated capability envelopes
- strict memory-tier separation
- immutable runtime geometry
- one-way Interposer authority
- authentic continuity only
- mandatory drift response
- Human Prime root authority
- deterministic safe failure

### Release posture

Contract-defined architecture with a runnable demo baseline.

## v4.1 — Hostile-Audited Structural Tightening

v4.1 was not a feature release. It was a targeted structural remediation pass following hostile architectural review and remains the hostile-audited structural baseline for v4.2.

### Audit findings

The original hostile audit identified:

- 27 total findings
- 4 critical
- 11 high
- 8 medium
- 4 low
- 7 bypass paths
- 4 contract requirements entirely unimplemented

The highest-severity contradiction was a direct orchestrator-to-geometry path that bypassed the Interposer.

### Remediation completed

- severed direct orchestrator-to-geometry access
- routed geometry evaluation through the Interposer
- moved live sanitization into the runtime path
- added automatic Tier 0 wiping
- added cross-agent guards at the Control Plane API level
- activated continuity and synergy diagnostics
- tightened adapter call sites
- expanded tests from 25 to 35

### Remaining limits

- Human Prime verification remains symbolic
- immutability remains Python-level
- memory bleed detection remains metadata-dependent
- some Phase 2 enforcement still falls back to action parsing
- collaborator backends remain mocked
- operational units remain unimplemented

### Release posture

**Structurally consistent implementation scaffold with cooperative enforcement boundaries.**

More than proof of concept. Not integration-ready. Not hardened. Not production-ready.

## v4.2 — Stability Engine v4.2: Integrity Unit Holonomic Drift Correction Prototype

Released August 1, 2026.

Published release: [Zenodo DOI 10.5281/zenodo.21752941](https://doi.org/10.5281/zenodo.21752941)

v4.2 is the first demonstrable Integrity Unit correction implementation increment. It is a focused release built on the v4.1 hostile-audited structural baseline, not a full-system rewrite.

### Released scope

- residual drift evaluation
- metric-aware bounded correction
- domain admissibility checks
- Jacobian and metric validation
- structured convergence and failure outcomes
- deterministic correction limits
- seven passing canonical prototype tests
- preserved sealed adapter boundary around collaborator-owned geometry operators

### Canonical implementation

- [`releases/v4.2/integrity_unit_v4_2.py`](releases/v4.2/integrity_unit_v4_2.py)
- [`releases/v4.2/test_integrity_unit_v4_2.py`](releases/v4.2/test_integrity_unit_v4_2.py)

### Architectural boundary

Integrity Unit owns the interface.  
URIEL owns the internal holonomy.  
Adapter mediates.  
Nothing crosses raw.

### Release posture

**Structurally consistent implementation scaffold with cooperative enforcement boundaries, now including a demonstrable Integrity Unit holonomic drift correction prototype.**

v4.2 does not claim completion of the Integrity Unit, URIEL-3b integration, spectral admissibility, defect descent, finite-state collapse enforcement, adversarial hardening, integration readiness, or production readiness.

## Approved v4.2 consolidated contract on 15 September 2026

The [final structural contract](Docs/contracts/Stability_Engine_v4_2_Consolidated_Structural_Contract.md) records Joe Kasper's approval of Clauses 15.1 through 15.6. It consolidates the architecture and resolves the stated memory, geometry, evidence, and historical-stack interpretations while retaining explicit prerequisites for numerical integration.

The approved runtime baseline was subsequently confirmed as the uploaded v4.1 scaffold. A working copy is included under `runtime/sentinel_vector_demo` with source fingerprints. It adds explicit memory direction, rejects symbolic T2 authorization, prevents geometry rebinding, separates evidence from agent memory, and protects nested audit/memory values against caller mutation. This is a bounded working implementation increment, not a new published release or a v5 reorganization.

The working scaffold passes 51 tests and its six demo scenarios. The seven canonical v4.2 solver tests also pass separately; the published correction pair remains unchanged and is not integrated into execution. The [conformance register](Docs/CONFORMANCE_v4_2.md) identifies remaining authority, audit-policy, collaborator, and numerical-integration work.

## v5.0 — Planned Consolidation Release

v5.0 remains the future consolidation release and is reserved for the larger convergence drop.

### Planned focus

- repository normalization
- canonical package structure
- reconciled naming and documentation
- broader operational-unit implementation
- clearer collaborator interfaces
- expanded runtime integration
- renewed hostile audit
- stronger evidence and release packaging

v5.0 should represent a genuine maturity transition rather than a documentation-only version change.

## Versioning Rule

The Stability Engine uses the `v4.x` and `v5.x` architecture line consistently.

The earlier `v0.4`, `v0.5`, `v0.6`, and `v1.0` roadmap labels are retired because they conflicted with the established architectural release history.

Future release notes should preserve three distinctions:

1. what is specified
2. what is implemented in the runtime path
3. what is hardened enough to support stronger deployment claims

No release should imply a higher maturity level than the artifact actually earns.
