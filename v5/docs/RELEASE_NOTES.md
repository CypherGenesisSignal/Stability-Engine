# Stability Engine v5.0.0-preview.1 | First Anniversary Technical Preview

**Research Prototype · Target 21 December 2026**

This preview brings the accepted R3 runtime, Phase Two coordination fixtures and the B06 offline study together for independent evaluation. It preserves the original checkpoints and the v4.2 numerical implementation.

## Reproduce it

Download `Stability-Engine-v5.0.0-preview.1.zip` and `SHA256SUMS.txt`. Check the ZIP digest, extract it and follow `v5/docs/REPRODUCE.md`. Use CPython 3.11.9 with the listed dependencies. After setup the default study runs offline. The named ZIP contains the frozen inputs, browsable source, tests, demonstrations, decision records and advisory text.

## Local verification

- 137 Phase One tests, 23 Phase Two CP1 tests and seven canonical v4.2 tests passed.
- Six demonstrations passed and seven observation cases matched.
- 40 of 44 B06 groups matched their recorded expectations, including 14 simulated returns. S05 to S08 were withheld pending domain and callback decisions.

## Read before evaluating

A reproduced failure mode counts as a matching observation. N06 demonstrates a zero seminorm despite a nonzero raw residual. Convergence grants no permission. M1 through M6 remain open. All 24 full Phase One requirements marked Blocked retain that classification.

This cooperative prototype has no live correction, protected solver commit, positive Tier 2 access or qualified external backend. Cilow is scoped to persistent memory. URIEL-3b remains subject to architectural and mathematical qualification. Presence Engine survives only in historical material and inherited fixtures.

Use `v5/verification/README.md` for evidence and `v5/docs/LIMITATIONS.md` for the limits of the claims. The legacy root runtime and router are historical. The preview makes no production or independent certification claim.
