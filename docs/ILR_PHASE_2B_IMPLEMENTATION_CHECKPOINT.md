# ILR Phase 2B implementation checkpoint

**Subsequent Phase 2B rehearsal:** The executable migration, guarded persistence and actual UI flow passed in the approved disposable PostgreSQL environment. See [the isolated rehearsal report](ILR_PHASE_2B_ISOLATED_REHEARSAL.md). The text below is the earlier database-free checkpoint.

**Branch:** `feature/ilr-programme-aims`. **Collection year implemented:** 2026/27. **Initial operational scope:** FM36 / ProgType25. The user approved the [Programme Structure layout](ILR_PHASE_2B_LAYOUT_REVIEW.md) during this phase. At this earlier checkpoint no application database had been connected to or changed.

## Phase 2A review

The actual Phase 2A implementation was compared with the approved architecture and its checkpoint criteria. Three material preflight gaps were corrected:

1. Standard-linked component aims now check the effective interval of LARS `ANY` validity, rather than accepting mere presence of an `ANY` row.
2. `previously_reported`, `prescribed_he` and English/maths indicators require JSON booleans; a string such as `"false"` cannot bypass new-start rules.
3. The pinned v5 rules `LearnDelFAMType_01` and `_09` require SOF on FM36 aims and code 105. The option API, learner preflight and template preflight now agree. The publication validator also restricts template LDM defaults to code 356 on the programme aim, with staff eligibility evidence, following `LearnDelFAMType_68`. Other LDM codes remain in the year catalogue for future contextual rules.

The Phase 2A service remains a preflight subset. `submission_ready` remains false until full official validation and XML/XSD checks are implemented.

## Implemented Phase 2B work

| Area | Implementation | Status |
|---|---|---|
| Programme template contract | `backend/ilr_reporting/template_rules.py`; typed frontend contract in `frontend/src/features/ilr-reference/template.ts` | Database-free draft/publish validation. FM36/25, year/effective dates, official code and LARS applicability, one programme aim, one or more component aims, duplicate prevention, SOF 105, ACT defaults and tightly scoped LDM defaults. Learner dates, transactions, outcomes, personalised hours and employment fields are rejected as template data. |
| Version transition plan | `backend/ilr_reporting/template_workflow.py` | Optimistic draft revision, incomplete draft allowance, publication rejection on invalid content, deterministic snapshot SHA-256 and incrementing immutable version plan. This is pure logic, not a datastore or active publication route. |
| API | `GET /enrolment_api/ilr-reference/releases/`, `GET /enrolment_api/ilr-reference/standards/`, `POST /enrolment_api/programme-structure/catalog/ilr-template/preflight/` | Authenticated staff only; standard search uses LARS v12; preflight is CSRF protected, has a request-size limit and makes no ORM query. Publish-stage preflight returns the snapshot hash when valid, but does not publish. Existing Phase 2A aim/options APIs remain. |
| Programme Structure UI | `frontend/src/pages/users/programme-structure/IlrConfiguration.tsx`, `catalogNavigation.ts`, `catalogPage.tsx` | Integrated tab beside Overview. Reporting defaults, programme aim, component list, Add/Edit Aim dialog, LARS search, contextual official-code fields, draft validation, publish review result and version-history empty state. The unsaved state and unavailable persistence controls are explicit. No standalone route or duplicate catalogue data. |
| Migration proposal | [Draft 0032](ilr-migration-drafts/0032_programme_ilr_templates.md) | Four proposed additive tables: draft, immutable published version, relational template aim, audit event. Existing `CatalogProgramme` is referenced by FK. Draft only; no executable migration or schema change. |

### API contract for the later persistence gate

After approved development-schema inspection and migration review, add programme-scoped `GET /programmes/{id}/ilr-template/?year=...`, revision-checked `PUT /programmes/{id}/ilr-template/draft/`, `POST /programmes/{id}/ilr-template/publish/` with reviewed hash and idempotency key, and read-only version/history endpoints. Bind actor and programme permissions on the server, lock the programme and draft during publication, insert version and aim rows in one transaction, and pin the exact published version ID on any later learner episode. These write endpoints are **not active** in this checkpoint. A new version never updates an existing learner record.

## Verification

- Synthetic, database-free backend tests cover reference/LARS corrections, valid and incomplete templates, invalid code combinations, year and date applicability, programme and component roles, duplicate prevention, ACT/LDM/SOF conditions, protected learner-specific fields, revision conflicts, immutable snapshot planning, API shape and staff denial.
- Frontend tests cover reference controls, the new Programme Structure tab route and UI, server preflight behaviour, and existing Programme Details behaviour. TypeScript and targeted lint pass. The design detector reports no findings.
- A local browser harness with mocked API responses was used only for visual inspection at 1280 px and 390 px. Neither width overflowed. The Programme Aim dialog was inspected. The temporary harness was removed. This does not verify the real catalogue against an application database.

Final commands: 59 backend tests passed (Phase 2A/2B plus existing pure Programme Structure tests); 9 targeted frontend tests passed; `npm run type-check` passed; targeted ESLint and `git diff --check` passed. Repository-wide `npm run lint` still fails with 2 errors and 14 warnings in existing, unrelated files. Those files were left untouched as requested.

## Remaining gates

1. **Database:** name and approve a development database; perform read-only ownership/migration/schema preflight. Review the [migration draft](ilr-migration-drafts/0032_programme_ilr_templates.md), then create the executable model/migration and rehearse it only in an approved disposable or development environment. No existing DB was queried or written in this phase.
2. **Persistence:** implement and integration-test real draft save, immutable publish, history and programme-scoped permissions. Current UI is an explicitly unsaved working copy. It cannot yet instantiate learner aims or serve as a source of truth.
3. **Rules:** verify the eligibility of any future LDM defaults and non-FM36 templates against complete official rules. Template preflight does not establish a valid learner return. Full learner-level cross-aim/child rules, QA, historical reconciliation and XSD/FIS validation remain later phases.
4. **Learner-level readiness:** do not start Learner Profile — Edit ILR until published template persistence and pinning are reviewable. No learner ILR, signed document, programme suitability/RPL, contract, organisation or employment record was modified here.

No migration was applied, and no commit, push or merge was made.
