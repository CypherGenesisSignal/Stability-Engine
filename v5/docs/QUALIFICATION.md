# Proposed collaborator qualification package

**Planning inventory only · B07 inactive.** No external backend, test authorization, data transfer or qualification result is included. Use the [owner scope amendment](../correction/reference/Decision_Register_and_B07_Scope.pdf) as the controlling reference. B03 through B06 dependencies remain in force.

## Common review material

| Include after owner clearance | Purpose |
|---|---|
| Named preview ZIP, SHA-256 manifest, release notes and [replay guide](REPRODUCE.md) | Establish one reproducible baseline and record environment differences |
| [Architecture](ARCHITECTURE.md), [approved contract](../../Docs/contracts/Stability_Engine_v4_2_Consolidated_Structural_Contract.md), [dispositions](../coordination/Ratified_dispositions.csv) | Separate operator, gate, interface and backend authority |
| [Verification](../verification/README.md), [CP1 trace](../coordination/Phase_Two_Trace.csv), [B06 trace](../correction/B06_Traceability.csv), [limitations](LIMITATIONS.md) | Identify demonstrations, open decisions and unexecuted cases |
| [Advisory texts](../reviews/README.md) if distribution is cleared | Surface counterexamples and scope limits alongside successful tests |

## Separate technical annexes proposed for later review

**URIEL-3b · R40 and R41.** Include the published [solver pair and adapter documentation](../../releases/v4.2), mock exchange schema, N06 and S01 counterexamples and M1 through M6. Integrity owns the interface, URIEL owns private operators, the adapter validates, the Interposer enforces and the Control Plane coordinates. Seek versioned schemas and authorized fixtures. Require rejection evidence for malformed, non-finite, wrong-dimension, wrong-trace, late and unknown-version responses with no partial effects, bypass or raw disclosure. Track spectral admissibility, spectral residue coherence, defect descent and finite-state collapse separately. Each needs a definition, assumptions, witnesses, counterexamples and independent validation.

**Cilow · R42 memory portion only.** Include approved memory boundaries, D18, isolation controls and cleanup limitations. Before testing, define permitted operations, actor, tier, record, purpose, consent verifier, retention, deletion and receipt semantics. Proposed evidence compares actual store effects with receipts under valid input, malformed input, disconnect, delay and cross-agent canaries. Require zero unauthorized effects, alternate recall or fallback. No identity, policy, grant, overlay or continuity authority transfers.

**Retired scope.** The historic Presence Engine portion of R42 earns no pass and has no replacement target. Keep snapshot custody, relationship annotations, overlays and observation continuity questions with the owner under page 3 of the amendment. Historical mocks confer no dependency.

## Handoff gate

Exclude operator credentials, private state, real memory records, collaborator internals, local Git bundles and unpublished correspondence. Request only agreed synthetic observations, backend and schema versions, expected versus actual effects, failure records, known limits and a reviewer disposition per criterion. Record qualification separately from activation. No annex or invitation has been sent.
