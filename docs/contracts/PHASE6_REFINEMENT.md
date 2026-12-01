# Phase 6 refinement and frontend baseline investigation

## Comparison method

The unchanged branch `HEAD` was exported with `git archive HEAD` into an isolated temporary directory. Its `frontend/node_modules` was linked to the same installed dependencies used by the current workspace. No tracked or untracked working file was reset. Both trees ran `node node_modules/vitest/vitest.mjs run --reporter=json` with the same default worker settings. The baseline included the complete repository; an initial frontend-only archive was discarded as a comparison because some dynamic tests use files outside `frontend`.

| Full suite | Tests | Failed |
| --- | ---: | ---: |
| Unchanged HEAD | 1,897 | 94 |
| Contract workspace, before the final extra refinement test | 1,910 | 96 |

All 94 baseline failures recur in the contract workspace. The only two additional full-suite failures are in the unchanged `src/pages/users/__tests__/programmeCatalog.test.tsx`: the temporary workflow test and the live-coach search test. They passed in the isolated focused rerun of that file (**21/21 passed**). Their full-suite durations reached the configured time limits under parallel load. This is a workload-sensitive result, not a reproducible contract regression. The contract-only suite passes independently (**14/14** after the final refinement test).

The 94 shared failures are pre-existing relative to HEAD. Examples include 29 ILR learner tests missing an `AuthProvider`, programme suitability assertions and queries, document profile tests, and wizard builder tests. The runner also reports unsupported jsdom canvas operations and timing failures. These environment/test-harness symptoms appear in the baseline. The comparison found **no reproducible frontend regression caused by the contract changes**; no unrelated feature code was modified.

Full ESLint on both HEAD and the current workspace reports the same **9 warnings at the same lines**: 3 in `CatalogEditor.tsx`, 4 in `CatalogParents.tsx`, and 2 in `catalogNavigation.ts`, all under `src/pages/users/programme-structure`. Since the project uses `--max-warnings 0`, both runs exit with failure. Targeted ESLint for the contract feature, `App.tsx`, and the modified route passes.

## Prefilled data policy

The field catalogue now treats representative, organisation, learner and programme values as correction-only when a populated source record exists. The backend `save_draft` checks the actual provenance metadata, so a direct patch cannot change a sourced value even if a client ignores the UI. A missing non-derived value has no source metadata and may be entered in the draft without updating master data. Contract-specific questions and manager nomination stay editable; system and derived fields, including the programme title, stay read-only. Line Manager replacement still requires staff review before issue/signature.

The UI uses a neutral Prefilled tag and lock icon, a correction action for each populated master value, and no technical source paths. One checkbox confirms each of the employer, learner and programme information sections. The manager nomination has its own confirmation checkbox. The backend stores section confirmations in existing `draft_source` JSON and invalidates them when that section's answers change or a correction is requested/applied. There is no schema change or individual field confirmation requirement.

Correction records keep original and proposed values, reasons, target references and the original source reference. For fields without a dedicated canonical resolver, the service re-runs prefill and checks that the exact source entity, field and record still match before accepting review. Unresolved corrections are a separate issuance blocker, including after a section is confirmed. Changes to a scoped programme reference, published schedule or schedule version require a replacement draft after staff review; the request can be recorded but is never silently applied to the current draft.

## Verification and limits

- Contract backend regression: **43/43 passed**, using in-memory and mocked records only.
- Contract frontend tests: **14/14 passed**; TypeScript and targeted ESLint passed.
- The local preview remained available at `http://127.0.0.1:5173/contract-preview` with `VITE_CONTRACT_PREVIEW=1`; the 12 desktop/mobile screenshots were refreshed. Browser capture detected no API requests, page errors or horizontal overflow.
- The full test suite and full ESLint remain red for the baseline reasons above. No unrelated tests or features were changed.
- The preview remains a fictional in-memory adapter. Real HTTP integration, complete approved Terms, and live signing are outside this phase.

No shared database access, schema change, real email, account creation, submission, commit, push or deployment was performed. Phase 7 was not started.
