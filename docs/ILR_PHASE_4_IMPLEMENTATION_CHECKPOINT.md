# Phase 4 — ILR source integration checkpoint

**Branch:** `feature/ilr-programme-aims`  
**Rehearsal:** 11 December 2026, synthetic data only  
**Status:** Controlled integration prepared for review. Normal learner persistence remains disabled. XML and batch work have not begun.

## Phase 3B final verification

Financial, Hours and ACT records now use compact desktop tables and mobile cards. Code descriptions come from the pinned 2026/27 catalogue. Dates display in UK format and money in GBP; stored dates and amounts remain in their reporting formats. The price summary uses the latest TNP1 and TNP2 only where no TNP3 or TNP4 residual price is present, avoiding a sum of superseded prices. Source/evidence details can expand without making every row tall. Dialogs identify required evidence and reason fields, long choices wrap, and the ACT dialog uses the same field alignment as the other child dialogs. Required, optional, applicability-pending and non-applicable labels remain distinct.

The child repository and PostgreSQL tests cover real save, edit and reload of financial, hours, FAM/ACT and provider monitoring records. Migration `0035` guards all four child tables against direct writes to reported aims or episodes; `0036` additionally blocks direct update/delete of confirmed rows and constrains singleton FAM and financial rows. Tests use direct SQL and separate connections, including a competing report-status transition. The existing three Edit ILR tabs and ILR/Extended ILR forms remain in place.

## Implemented Phase 4 integration

The Admin programme aim has a collapsed **Review source suggestions** panel. Its GET preview returns current and proposed hours, source ID/revision, explanation, status, validation issues, and a deterministic review hash. An authorised staff member can select eligible proposals and provide a reason. POST checks the quoted aim revision, re-reads and locks the sources, verifies the reviewed hash, writes only missing or draft HRS rows, increments aim and episode revisions, and appends a before/after event. A persisted request key makes retries idempotent. Confirmed and reported rows cannot be replaced by this path.

The source adapter reads the existing approved `Assessment.review.trainingPlanApproval`, finalised suitability RPL report and reduction rows, and an active fully signed Training Plan. It proposes **HRS4** from approved reduced hours, rounded to whole hours, and **HRS1** from a signed planned OTJ total only when its module IDs and hours match the applied approved plan. Proposals pass the shared aim rules before selection and again inside the apply transaction. HRS3 is never inferred from planned hours. A signed Written Agreement is detected, but its existing price section is catalogue derived; it is **review required**, not a TNP proposal. PMR needs real receipt evidence and RIP1 is not inferred from an RPL reduction. The source adapter never modifies RPL, Training Plan, agreement or learner records outside the ILR reporting domain.

The existing `EducationLevelDateCard` and `EmploymentStatusCard` are available from a collapsed **Existing learner Admin records** section for authorised Admin users. They retain their original APIs and storage. This is navigation to the existing prior-attainment-date and dated employment/monitoring workflows, not a second copy of those values.

## Field and source-of-truth matrix

| ILR field or record | Existing authoritative source | Reporting decision |
| --- | --- | --- |
| Collection year, FM36/PT25, aim type, default SOF/ACT/LDM | Published programme ILR template and pinned reference catalogue | Pin the published version on episode creation. Later template changes never refresh an episode. Learner aim values and overrides remain explicit. |
| Programme/component LearnAimRef and initial structure | Published template, LARS reference catalogue, confirmed programme allocation | Instantiate once with stable aim IDs/sequence. Confirm programme/cohort selection before creating; do not overwrite existing aims. |
| Learner reference number | Existing `EnrolmentUser.reference_number` plus historical provider return reconciliation | Keep the previously reported number. Never replace from Aptem ID, email or a newly generated default. |
| ULN | Existing PLR/wizard learner identity | Reconcile and validate before reporting. No change to the existing ILR form. |
| Training provider UKPRN | No approved provider-level source in this implementation | Review required. `Organisation.ukprn` may identify an **employer** and must not populate provider UKPRN. |
| Employer identifiers and Agreement ID | Existing organisation and dated employment-status APIs | Reuse employer organisation and employment monitoring records; distinguish ERN, employer UKPRN and Agreement ID. |
| Learner-level ILR and Extended ILR fields | Existing wizard ILR and Extended ILR APIs/storage, including signed snapshots | Reuse unchanged; do not introduce a second reporting form or replace approved/signed values. |
| Prior attainment and effective date | Existing education-level-date card and learner ILR values | Reuse existing dated workflow; verify official prior-attainment code and effective-date rule at submission. |
| Qualification delivery postcode and learner-level monitoring | Existing ILR form where populated; remaining Admin records not yet modelled | Review required for missing fields. No fabricated postcode, learner FAM or provider monitoring. |
| LearnStartDate and LearnPlanEndDate | Confirmed learner episode and staff-approved reporting date | Do not take a cohort, practical training or assessment date as the official planned end. The planned end is subject to the [2026/27 field rule](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/LearnPlanEndDate). |
| HRS1 planned OTJ hours | Fully signed Training Plan matching the approved applied learner plan | Eligible draft proposal after shared rule validation. Curriculum hours and practical-period duration are not substituted. |
| HRS4 prior-learning reduction | Finalised, currently approved RPL report and relational reduction rows | Eligible draft proposal; no independent RPL recalculation. Follow the [hours guidance](https://guidance.submit-learner-data.service.gov.uk/provider-support-manual/article/completing-the-hours-record) and [HRS code definition](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/HRSRecord/field/HRSCode). |
| HRS3 actual delivered hours | No trusted delivered-hours source yet | Manual evidenced value only; never derive from planned OTJ. |
| TNP training and assessment prices | No independent approved learner-specific price source yet | Review required. Signed agreement currently freezes catalogue pricing; it does not establish individual negotiated prices. |
| TNP amendments, PMR and RIP | Dated ILR child records with staff reason/evidence | Preserve old dated rows. PMR requires nonempty receipt/transaction evidence; external payment verification is still absent. RIP needs its own approved evidence. |
| Assessment organisation, prior attainment, LLDD/health | Existing learner/onboarding/ILR data and organisation records where captured | Reuse; verify context and codes. No inferred assessment organisation from a catalogue value. |
| Historical LearnRefNumber, AimSeqNumber, SWSupAimId and prior exports | Existing provider return and export archive, not available in this isolated rehearsal | Production reconciliation gate. No automatic reassignment. |

The existing `LearnerEmploymentStatus` workflow supports dated employment status, Agreement ID and monitoring; see the official [Agreement ID field](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearnerEmploymentStatus/field/AgreemId). Learner FAM types such as [NLM](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearnerFAM/field/LearnFAMType/attribute/NLM) and [EHC](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearnerFAM/field/LearnFAMType/attribute/EHC), plus [provider specified learner monitoring](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/ProviderSpecLearnerMonitoring), still require their own learner-level persistence and applicability work. They are not silently mapped to learning-delivery FAM.

## API, database and permissions

- `GET /enrolment_api/learners/{learner_id}/ilr/episodes/{episode_id}/aims/{aim_id}/reconciliation/`: view permission, preview only.
- `POST` to the same route: edit permission, CSRF, `If-Match` aim revision, reviewed hash, selected codes, UUID request key and required reason. Actor comes from the server session.
- No new table or migration was added in Phase 4. HRS rows use `ilr_aim_hours_record`; events use append-only `ilr_learner_event`. Existing migrations `0032`–`0036` and their triggers remain intact. Normal settings do not enable the learner persistence gate.
- A signed plan or approved report change creates a new proposal and invalidates the prior review hash. The UI does not auto-apply it. Overrides use the existing staff edit path with a reason; reported/confirmed corrections require a separate workflow.

## Historical correction design and production gates

Keep stable learner identifiers, episode IDs, `AimSeqNumber` and `SWSupAimId`. An authorised correction should create a new effective-dated reporting revision/superseding child record, reference the prior exported snapshot and return identifier, run official rule validation, invalidate QA approval, require a correction reason and separate permission, and append an audit event. Never UPDATE/DELETE protected reported rows or disable the `0034`–`0036` guards for ordinary editing. Continuing, completed, withdrawn, break and restarted episodes need sequence-aware comparisons to prior provider returns. Build and rehearse this correction workflow before production reporting.

Full learner Admin coverage is **not complete**: provider UKPRN and provider return identity approval, qualification delivery location provenance, learner FAM, provider specified learner monitoring, learner batch include/exclude, confirmed individual price/payment sources, actual delivered OTJ integration, and historical return reconciliation remain. HE applicability is still separate. The shared rules engine is a subset preflight and does not certify a complete official 2026/27 provider return. QA verification, compliance validation and production deployment are **not ready**. XML generation and batch export were not started.

## Isolated verification

The dedicated `enrollment-ilr-phase4-rehearsal-pg` container was checked by exact ID, `purpose=ilr-phase4-disposable` label, no mounts and `127.0.0.1:55550` binding. The only target was `ilr_phase2b_disposable` under user `ilr_phase2b`; PostgreSQL reported **18.6**. The isolated Django settings expose one fail-closed `default` alias, load no shared `.env`, and check database name/user/version and a private marker on connection. The actual managed migration chain `0001`–`0036` ran without faking history. Minimal unmanaged tables and all learner data were synthetic. No existing application database was contacted.

- PostgreSQL: **24 populated persistence, API, concurrency, source reconciliation and direct SQL tests passed**. An initially combined run attempted the empty rollback test after the synthetic browser seed; `0036` correctly refused to remove confirmed-child protection. The database was then recreated inside the same verified disposable container, the full real migration chain replayed, and **2 empty reversal/reapply tests passed** (`0036` back through `0032`, and `0032` back to `0031`). Reapplication through `0036`, Django system check and migration model check passed. The populated refusal was expected protection, not a migration failure.
- Backend database-free checks completed during this phase: **43** catalogue/rules/API tests, **25** employment/ILR content tests, **64** RPL/approved-plan tests, **21** organisation/health/effective-date tests and **18** contract-status/refinement tests passed. Two pre-existing unmanaged-table suites could not run under the in-memory SQLite settings because their document tables are absent there; they are not counted as passing.
- Frontend: **61 targeted tests passed** after the final refinements. TypeScript, targeted ESLint and `git diff --check` passed. Existing BoardPage tests cover the three tab controls; the isolated browser shell did not exercise the full production profile route.
- Actual browser: the isolated localhost shell rendered the real Admin component against the synthetic Django API. It displayed proposed HRS1/HRS4, applied HRS1 with a reason, reloaded, and showed the persisted hours row. The [final desktop](ilr-phase4-final-desktop.png), [final mobile](ilr-phase4-final-mobile.png) and [applied desktop](ilr-phase4-applied-desktop.png) captures were inspected. This verifies the Admin flow, not end-to-end operation of the full Learner Profile ILR and Extended ILR tabs.

The verified disposable container, temporary local servers, browser harness and rehearsal credential file were removed after the checkpoint. Ports 55550, 8018 and 3002 have no listeners; the exact container name is absent from Docker. No commit, push or merge was made.
