# ILR Phase 2A implementation checkpoint

**Collection year:** 2026/27. **Branch:** `feature/ilr-programme-aims`. **Scope:** shared, database-free reference and preflight foundation. This checkpoint does not enable XML export, provider batch submission or storage of aim records.

## Implemented architecture

| Layer | Files | Contract |
|---|---|---|
| Pinned source build | `backend/ilr_reporting/build_catalogue.py`, `build_lars.py`, `docs/ilr-reference/2026-27/` | Verify the official XSD, validation CSV, LARS v12 and HTML snapshot archive hashes plus per-page manifests before generating deployable data. Build is explicit; imports never fetch from the network. |
| Year catalogue | `backend/ilr_reporting/data/catalogue_2026_27.json`, `catalogue.py` | `options(field, context)` returns code, official label, effective dates, source, dependent parent, selectability and reason. `code_status` uses the same filtering. `SUPPORTED_YEARS` is the release registry; 2026/27 is the only loaded release. Historical or unknown existing codes remain displayable and marked non-selectable. |
| Learning aim reference | `backend/ilr_reporting/data/lars_*_v12.csv.gz`, `lars.py` | Search and validate published LARS aims by start date and funding validity. For FM36, a standard-linked nonregulated component may be valid through the official StandardAims and ANY records. The programme aim is checked against `ZPROG001`. Other funding categories are only accepted where a LARS category mapping has been verified. |
| Rules | `backend/ilr_reporting/rules.py` | Pure validation returns field paths, issue codes, severity and conditional requiredness. Missing draft fields are warnings; invalid supplied values remain errors. `phase_2a_preflight_passed` says this subset passed. `submission_ready` is always false until full official validation and XML gates exist. |
| Staff API | `backend/ilr_reporting/views.py`, `backend/enrolment_api/urls.py` | `GET /enrolment_api/ilr-reference/options/`, `GET /enrolment_api/ilr-reference/learning-aims/`, `POST /enrolment_api/ilr-reference/validate-aim/`. Existing unscoped enrolment auth gate makes these staff-only. Validation POST is CSRF protected; endpoints use no ORM. |
| Reusable frontend | `frontend/src/features/ilr-reference/` | Typed API client, searchable official-code select using the shared `SelectField`, dependent code select, LARS search, conditional visibility and field error helper. A draft parent change clears its code; a reported value is retained and flagged for authorised correction. No route or duplicate ILR form is added. |

The catalogue includes AimType, FundModel, ProgType, CompStatus, Outcome, OutGrade, WithdrawReason, all fourteen published LearnDelFAM types and their 232 published selectable type/code pairs, AFinType and dependent AFinCode, HRSType and dependent HRSCode, and provider monitoring occurrence positions. SOF, ACT, LSF, LDM and the remaining FAM families share the FAM domains. Provider-defined monitoring values are deliberately free text, not a fabricated national list. FundModel39 and ProgType34 are included. Legacy FM35 is retained with its official end date. `ADP`, unassigned TNP/PMR codes and expired SOF117 are not offered for new 2026/27 records.

## Rules implemented in this subset

- Collection year and code effectiveness; FM36/ProgType25 AimType 1 or 3; dependent financial, hours and FAM codes; LARS aim/standard start validity.
- Programme aim reference, actual/planned dates and completion/outcome/withdrawal combinations, including pending outcome 8 and the current HE-only partial outcome restriction.
- FM36 programme financial rows (TNP, PMR, RIP), whole-pound amounts, first price effective at start, assessment-payment dependency and residual-price chronology.
- FM36 hours cardinality, unique HRS codes, whole hours, planned/actual OTJ requirements and the applicable 187-hour minimum.
- FM36 SOF is required on each aim and must be code 105, following pinned `LearnDelFAMType_01` and `LearnDelFAMType_09`; the contextual SOF dropdown applies the same restriction.
- FAM code/date checks, SOF/RES/EEF/LDM cardinality and ACT on programme or marked English/maths components: new-start ACT1, initial date, continuous transitions and closing date.
- A supplied `reported`/`original_type` pair blocks changing a reported child type without a correction revision. This is a preflight aid; only future server-side persisted history can authoritatively establish whether a row was reported.

Rule references in the pinned v5 CSV include `CompStatus_04/05/06`, `Outcome_09`, `AFinType_02/07/10/13/15/16`, `HRSType_01/08/09/18`, `HRSAmount_03` and `LearnDelFAMType_01/09`. The source pages and the Provider Support Manual are linked from [the reference manifest](ilr-reference/2026-27/README.md). The JSON option's source URL identifies its official code page. This is a targeted preflight, not an implementation of all 910 official validation rules.

**Phase 2B review corrections:** standard-linked LARS aims now check the actual `ANY` validity interval; historical and English/maths flags require JSON booleans rather than truthy strings; FM36 SOF 105 is enforced in options and preflight. These changes have synthetic regression tests.

## Remaining validation and integration gates

1. Import and test the remaining official learner, employment, provider, HE and aim-specific rules, including FAM initiative eligibility, SOF funding exceptions, qualification-specific outcome grades, detailed RPL/pricing cases, and all relevant cross-aim and cross-learner checks. Maintain rule-to-test coverage against the pinned CSV before enabling export.
2. Bind validation to authoritative server-side learner/aim records and revisions. Client-supplied `previously_reported`, `reported`, `original_type`, English/maths classification and HE status are contextual hints in this pure endpoint; they cannot be trusted for persistence, permission or release decisions.
3. Add a complete official rule validation pass, year-specific XML serialization, official XSD checks and FIS/provider reconciliation before `submission_ready` can become true. No batch or individual export is enabled in Phase 2A.
4. Programme ILR Configuration may use the reference and LARS contracts in the next phase. Its persistence models and additive migration plan still require schema ownership review. No development database has been identified or approved; none was connected to or modified here.

## Verification and safety

Synthetic unit tests cover current and legacy codes, dependent lists, LARS programme and component aims, price and hours invalid combinations, ACT transitions, draft versus preflight, lifecycle states, reported-type correction, HTTP contracts and unauthenticated denial. Frontend control tests cover historical display and draft/reported parent changes. No supplied Aptem learner XML or learner data is included in source, fixtures or defaults. No model, migration, environment or connection setting changed; no database operation, commit, push or merge was performed.
