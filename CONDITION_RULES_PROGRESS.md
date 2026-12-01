# Eligibility conditional questions: implementation progress

## Goal

Replace the single-question condition control with searchable earlier questions, typed comparisons, several All/Any rules, and a preview. Keep existing published layouts readable and validate rules on the server.

## Completed

- Traced the eligibility builder, layout normalization, public form renderer, submission validation, and built-in follow-up rules.
- Added a new versioned condition shape: `{ mode: 'all' | 'any', rules: [{ field, operator, value }] }`. Previously published `{ field, values }` conditions remain readable and are evaluated as `Any` of their selected answers.
- Replaced the single-source selector for custom questions with a searchable, section-grouped earlier-question picker. Choice questions support `is` / `is not`; number and date questions support greater/less comparisons. Admins can add up to five rules, combine them with All/Any, and try sample answers before publishing.
- Made the builder's local checks and the server's publish checks enforce valid, visible sources, valid comparison values, order for new rules, and no dependency loops. Temporary question keys are remapped on publish.
- Updated public form display and submission cleaning to use the same rule semantics. Hidden conditional custom answers are omitted from the request and are not required by the server.
- Added focused backend and frontend tests for old and new conditions, new-question source order, invalid sources, and hidden answers.

## Verification

- Backend: `backend/.venv/Scripts/python.exe backend/manage.py test enrolment_api.tests_eligibility_layout enrolment_api.tests_eligibility_form --keepdb` — 106 passed.
- Frontend: `npm.cmd run type-check` — passed; ESLint on changed frontend files — passed.
- Focused frontend Vitest run for eligibility conditions and builder editing — 6 passed, 26 skipped by the name filter.
- `git diff --check` passed before the final source-order adjustment; rerun it when resuming.

## Remaining limitations

- Built-in follow-up questions continue to use their existing fixed rules. This change gives the new editor to custom eligibility questions only.
- Published layouts were not rewritten, and no live invitation or applicant submission was run against production.
- An earlier broad builder test run had four unrelated assertions failing because it expected duplicate copy on the page. The focused feature tests pass; the entire frontend suite has not been rerun after this change.

## Safety

- No database schema change or migration is required for this layout-JSON change.
- Existing published versions were not rewritten. No production database write was made.
