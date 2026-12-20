# Running decision register

The R3 revision of D17 below governs this checkpoint. D17 as recorded for R2 remains visible for provenance. No change to D01–D16, the mathematical invariants or §§15.1–15.6 is implied.

D01 to D03 are in B00.md. Selection is limited to the pinned repository slice. The accepted 15.1 to 15.6 decisions stand.

| ID | Authority | Requirement and disposition |
|---|---|---|
| D04 | Joe | X21. Assessed incoherence holds the request for recovery with no subsequent effect or automatic retry. Explicit refusal remains refusal. |
| D05 | Joe | X22. Synchronous QAMS to the existing local Control Plane. Require matching receipt. No retry. Enqueue, delivery, routing and gate permission are distinct. |
| D06 | Joe | X12 and X23. Explicit session end clears that session’s agent stores. Closed instances require fresh initialization. No durable audit or positive Tier 2. |
| D07 | Implementation detail | The two existing nominal mock geometry inputs were incoherent. Preserve both as negative controls. Use vectors with observed zero deviation at the same indices for positive fixtures. Keep the original assertions, thresholds, solver and mathematical claims unchanged. |
| D08 | Joe | X12 and X23. Keep full signals only during an operation. Preserve detached operator metadata, IDs, digests and outcomes afterward. No agent recall. |
| D09 | Joe | X11. A failed or malformed gate stops the affected instance until fresh initialization. Attempt existing CP cooldown, record any failure and mark Integrity unavailable. |
| D10 | Joe | X10. This build blocks every cross-tier request. Bounded T1-to-T0 copies remain a contract allowance pending proof of scope. No positive T2. |
| D11 | Joe | X10. Purple requires an explicit agent, source tier, target tier and read/write operation. No neutral-operation schema has been approved. |

## Decisions still required for broader conformance

| X references | Decision or missing evidence | Boundary in this build |
|---|---|---|
| X02 X03 X04 X24 X26 X27 | Approve observation cadence, full topology and recursion witnesses. Define the authenticated source of signal identity. | Local samples and digest consistency only. No mathematical interpretation added. |
| X05 X06 X07 | Specify a protected execution boundary, scoped identity and transaction verification, replay controls, and distinct activation procedures. | Cooperative objects and negative controls only. No external authority service or activation. |
| X08 X09 X25 | Name the effective-envelope owner, limits, composition rules and restoration authority. Approve feedback and provenance controls. | Existing pair and marker checks are heuristics. No autonomous restoration. |
| X10 X12 X13 X23 | Define evidence for scoped copies, store ownership, durable audit placement, retention, readers and authenticated agents. | D06 D08 D10 D11 govern the local subset only. Historical T2 provisions stand. |
| X11 X15 X21 X22 X28 | Define positive recovery authority, Integrity acknowledgment, handling of nonreturning calls, concurrency and tie ordering. | D04 D05 D09 govern local outcomes. No retry or external escalation success. |

The outstanding B04 through B08 items retain their original approval gates. The earlier register remains intact. These decisions are prospective. No open issue is closed wholesale.

## R1 audit decisions | 19 December 2026

| ID | Authority | Scope |
|---|---|---|
| D12 | Joe | F1 F4. Explicit local, session-bound gated writes with requester and tier declarations plus a receipt. Purple assessments stay effect-free. Reject untrusted promotion. |
| D13 | Joe | F2 F3 F6 F7. Local setup binds agents and capability evidence. Restrict destructive commands and registration to the trusted operator or enforcement path. Require operator re-registration after isolation. Scope Presence to the bound actor. |
| D14 | Joe | F8 F9 F10. Require a backend trace echo, validate drift consistency against the inherited thresholds and restrict operations to an explicit vocabulary. No geometry math or live activation changes. |
| D15 | Implementation choice | Use fresh local object handles and a per-exchange UUID. Keep CP content inspection private to test instrumentation. Reject caller evidence overrides, require trusted operator input for both tiers and roll back an unconfirmed local commit. These choices are local only. |
| D16 | Joe | R2 authorization, 19 December 2026. Remediate R1-1 (one operator authority across Purple, CP and Interposer; gate-failure steps independent so one failure cannot prevent the others, lockdown or incident recording) and R1-2 (case-normalized continuity-fault keys, semantics otherwise preserved, detector remains a heuristic). Defer R1-3 to B04. Document R1-4 as an intentional availability trade-off under D09; behavior unchanged. Defer R1-5 for separate review; operation vocabulary unchanged. Claude implements R2 under these limits. Astra verifies R2 independently before formal closure. None of the 24 Blocked requirements is resolved, deferred or reclassified. Phase Two remains unauthorized. |
| D17 (historical R2) | Implementation choice | R2 local mechanics. The Interposer exposes accepts_authority, an identity comparison that never returns the capability. ControlPlane refuses construction unless its Interposer accepts the same capability. PurpleOrchestrator refuses construction unless the Interposer accepts the capability and is the same instance the CP gates its writes through (CP.is_gate). CP.stop sets LOCKDOWN, T1 freeze and T2 block before any clearing step. Gate failure forces those restrictions first and again last, runs CP stop, gate stop and cooldown independently, then attempts the incident record; outcomes are attached to the propagated exception as notes and returned in Purple incidents. No new evidence store. A failed commit rollback no longer skips the stop. If Purple's CP stop step fails, Purple calls the operator-only CP.fail_closed, which runs the same sequence, and reports cp_fallback and cp_locked in its incident. Continuity keys compare by str.casefold, string keys and subclasses only. The same-instance binding is recorded here for owner review because it is a construction constraint rather than a behavior change. |

F5 and F11 implement existing lifecycle and evidence obligations. F12 updates entry-point documentation. F13 remains excluded. F14 remains a limitation. No broader deferral or closure is recorded.

## R1 re-audit residual dispositions (R2)

| Item | Disposition | Where |
|---|---|---|
| R1-1 | Remediated in R2 under D16 and D17. | core/interposer.py, core/control_plane.py, orchestration/purple_orchestrator.py; tests/test_r2.py |
| R1-2 | Remediated in R2 under D16 and D17. Heuristic status unchanged. | core/stability_metrics.py check_continuity_fault; tests/test_r2.py |
| R1-3 | Deferred to B04 under D16. Drift policy, thresholds and escalation table unchanged. | No code change |
| R1-4 | Documented as an intentional availability trade-off under D09. Any bound actor whose request fails a required gate stops the whole instance until fresh initialization. Behavior unchanged. | No code change |
| R1-5 | Deferred for separate review under D16. Gate operation vocabulary unchanged. | No code change |


## R3 decision record | 19 December 2026

| ID | Authority | Decision and implementation boundary |
|---|---|---|
| D17 (revised) | Joe authorized the local lifetime revision | One Interposer per local enforcement lifetime, bound to exactly one CP and at most one Purple coordinator. Use the same operator capability and the same gate throughout. Reject a second CP or Purple owner. Attempts to replace Purple’s CP or gate retain the original binding and stop the affected session. Independent sessions do not share shutdown. This is a cooperative construction rule. No process singleton or universal Python identity invariant. Verify actual effects and expose each protective outcome independently. |
| D18 | Implementation choices implementing A01–A09 | Block reads during the synchronous write window. Correlate fixture entries to transaction traces, compensate failed effects and deny further work on unconfirmed effects. Use a same-tier local_read gate request solely for the existing bound fixture recall API. It does not enable any unused R1-5 verb or a Purple commit. Preserve exact mapping-key semantics and case folding. Reject ambiguous evidence shapes. Latch cross-store overlap per actor until isolation or session termination. Revoke the binding before recovery callbacks. Separate disabled access from confirmed cleanup. A fresh operator end call may finish cleanup without reopening the session. Check the incident log, flags, gate state and cooldown evidence independently. No mathematical or policy expansion. |
| D19 | Joe’s stopping directive | This is the final planned Phase One implementation cycle. Freeze R3 for owner review. All 24 Blocked requirements remain Blocked. Future Claude or Gemini reviews are read-only and advisory. No follow-on remediation, acceptance expansion, publication, Phase Two or B04–B08 work is authorized by this checkpoint. |

See Findings_R3.csv, Closure_Matrix_R3.csv and Residual_Risks_R3.csv for evidence and limits. R2 dispositions refer to their own checkpoint. R3 replay provides implementer evidence only.
