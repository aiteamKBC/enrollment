# Phase 7 source map and future Aptem reconciliation contract

## Current diagnostic source of truth

The 2026/27 FM36 diagnostic serializer consumes the latest sealed, whole-learner `IlrReportingRevision.canonical_snapshot`. Sealing records a source manifest and SHA-256; preview and generation recheck the current source and validation digests. A controlled correction creates a new revision. The ordinary reporting view shows the effective revision and places the original base aim draft in a historical section. Earlier revisions and batch memberships remain immutable.

| Reporting fact | Authoritative source and reconciliation |
| --- | --- |
| `LearnRefNumber` | Permanent `ilr_learner_reference` reservation, equal to `EnrolmentUser.reference_number`. UUID and ULN remain separate. Existing Aptem references are untouched. |
| Provider and year | Approved `IlrProviderIdentity`, `IlrProviderReportingConfig`, reporting profile and sealed revision. One batch has one provider and year. |
| ULN and learner identity | Existing `WizardPlr` ULN, wizard learner details and `EnrolmentUser` fields, source hashed at seal. NI comes from the recorded wizard NI or learner NI; a missing NI on an ACT 1 apprenticeship blocks local validation. No identity is invented. |
| Prior attainment | Descriptive `WizardIlrLearnerDetails.highest_qualification` is source context only. Staff must record evidenced official `PriorLevel` and `DateLevelApp` in a controlled correction. No code or date is inferred from prose. |
| Employment and Agreement ID | Existing Extended ILR employment status history is projected into the learner revision; corrections require source evidence. `AgreemId` is emitted only when captured. Missing agreement evidence is surfaced for review; applicability beyond the currently supported FM36 scope remains under rule/FIS review. |
| Learner FAM and monitoring | Existing learner-level reporting Admin records. Provider specified learner monitoring allows occurrences A/B. These are emitted once per learner. |
| Episodes and aims | Stable `IlrLogicalEpisode` and `IlrLogicalAim` identities, original learner aim rows and controlled correction drafts. Every episode's applicable aims become `LearningDelivery` children under one unique `Learner`. Learner-wide `AimSeqNumber` and `SWSupAimId` are preserved. |
| Delivery FAM, financial, hours and monitoring | Reviewed aim child records and controlled corrections. Provider specified delivery monitoring allows A/B/C/D. Financial amounts and actual hours require evidence where applicable. |
| Programme and cohort in management | Confirmed reporting episode catalogue programme/cohort when a profile exists; legacy learner text fields are displayed otherwise. Search and filters use the displayed values. |
| Batch and XML | `IlrBatch` identifies period, scope and request; `IlrBatchMembership` fixes exact revision/reference/digests; `IlrXmlArtifact` stores exact bytes, filename, hash and release pins. These are distinct from QA decisions, future submission attempts and future government receipts. |

The header uses the actual generation date/time, `Own Software`, package `KBC Enrolment ILR`, release `Phase 7 diagnostic`, and a unique provider/second serial `01`–`99`. The official-shaped filename is prefixed `DIAGNOSTIC-` so these files are unmistakably local subsets. The entire multi-learner `Message` is checked against the pinned January 2026/27 XSD. Local validation and XSD acceptance do not establish FIS or government acceptance.

## Aptem coexistence and future import gate

No historical Aptem rows are read, imported, copied or modified in Phase 7. A future controlled reconciliation must provide an independently reviewed source inventory for every provider and collection year, including continuing learners, all funding scopes, required year-to-date records and accepted return history. The import contract must retain each original learner reference, ULN, provider identity and historical aim sequence/identity, with a traceable Aptem origin and version.

Before any combined return, the future process must compare learner references, ULNs, aim sequences, provider/year identities, continuing obligations and accepted records across both systems. Duplicate or conflicting records require an explicit resolution record and reviewer decision; absence from one source cannot be treated as permission to omit a mandatory record. The merged year-to-date projection must be checked independently of management table filters or selected pages, then run through the official FIS and submission review. A separate submission attempt and government receipt ledger must link to the exact immutable artifact; diagnostic batches never advance those states.

Until that contract and evidence exist, `full_provider` preview is blocked and generation is refused. The diagnostic new-learner subset cannot be presented as a complete provider return, and separate uploads are not assumed to compose one safe return.

Official references: [2026/27 ILR overview](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/overview), [PriorAttain](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/PriorAttain), [NINumber](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/Learner/field/NINumber), [AgreemId](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearnerEmploymentStatus/field/AgreemId), [collection timetable](https://guidance.submit-learner-data.service.gov.uk/26-27/data-collection-timetable).
