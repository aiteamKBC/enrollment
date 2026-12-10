# Wizard step completion correction

Implemented 5 December 2026.

The progress rail previously treated valid or empty answers as evidence that a
learner had completed a step. This could mark unopened and locked steps complete.

The rail and percentage now require both valid answers and a persisted learner
Next confirmation. The footer Next and header arrow save answers, save the
confirmation, then advance. Back, sidebar navigation, opening a step and autosave
do not create confirmations. Failed saves do not advance or earn a tick.

Confirmations are stored in the existing ExtendedIlr wizard_draft JSON; no
migration is needed. A separate authenticated endpoint updates only this metadata.
Ordinary draft saves preserve server confirmations, including during stale
autosaves. Staff cannot manufacture learner confirmations. Existing validation,
signature, navigation and submission checks remain authoritative.

Previously saved answers and signatures are preserved. In-progress historical
steps without a recorded Next confirmation need review and Next, not re-entry of
their saved answers. Historical submitted records keep their existing completion
display. The last step completes on submission, not merely by opening it.
Programme-dependent confirmations follow the existing programme-change revision;
unaffected confirmations remain valid.

Verification:

- Backend combined progress, programme-change and pathway regressions: 68 passed.
- Final focused progress suite, including the additional historical ILR visibility
  regression: 7 passed (six overlap the combined run).
- Final affected frontend regression suites: 10 files, 163 tests passed.
- Other 24 frontend suites passed in the preceding broader run.
- TypeScript check and production build passed.
- Browser verification used the running frontend and an isolated in-memory test
  learner backend. Unopened steps remained unticked; Next confirmations persisted
  across reload; all three pathways, Skills Radar, Your Modules and seven selected
  teaching sessions passed the existing browser checks.
- Protected RPL, assignment, Training Plan and Potential Prior Learning source
  checks passed. Final whitespace check passed.

Evidence is in private/wizard-progress-*.log and
private/wizard-progress-screenshots/{01-unopened-steps-not-complete,
02-next-confirmed-after-reload}.png. Browser checks did not change a real learner.

No migration, publication, commit, push, LMS change or calendar integration was
performed. Both updated frontend and backend must be running for the new
confirmation endpoint to be available.
