# Phase 6 individual XML field mapping

**Phase 7 update:** This is the original Phase 6 checkpoint. The current serializer also emits evidenced `PriorAttain`, `NINumber`, `AgreemId`, and provider specified delivery monitoring C/D where present; it uses actual generation timestamps, a shared unique two-digit serial, and immutable stored XML bytes. The current source mapping and the unresolved Aptem contract are in [Phase 7 source map](ILR_PHASE_7_SOURCE_AND_APTEM_CONTRACT.md). The historical omission statements below describe the earlier Phase 6 state.

**Scope:** one newly created FM36 apprenticeship standard learner, 2026/27. The input is one sealed `IlrReportingRevision.canonical_snapshot`. The serializer reads no wizard or live aim row while building XML. Source reconciliation happens before seal; export checks its digest again. All XML is diagnostic.

| XML element or group | Canonical revision source | Source of the canonical fact / rule |
| --- | --- | --- |
| `Message/Header/CollectionDetails` | Collection year and revision creation date | Fixed ILR collection, 2627, sealed revision timestamp. |
| `Header/Source`, `LearningProvider/UKPRN` | Approved reporting profile provider UKPRN | Provider registry; software marking and serial number identify this individual diagnostic serializer. |
| `Learner/LearnRefNumber` | `learner.learn_ref_number` | Permanent `ilr_learner_reference` reservation equals `EnrolmentUser.reference_number`. Never regenerated. |
| `Learner/ULN` | `learner.uln` | Existing `WizardPlr.uln`, source hashed and explicitly reconciled; separate from UUID and learner reference. |
| `Ethnicity`, `Sex`, `LLDDHealthProb`, `PostcodePrior`, `Postcode` | `learner.ethnicity`, `sex`, `lldd_health_prob`, `postcode_prior`, `postcode` | Existing wizard details and learner row. Legal sex is mapped from Female/Male to F/M; disability boolean to 1/2 only when explicitly answered. Missing facts block export. |
| Optional learner name, birth, NI, address, phone and email | `learner.*` | Existing learner row / wizard details where captured. Blank optional values are omitted. No name is inferred from username. |
| `LLDDandHealthProblem` | `health_records` | Existing wizard health codes; 2026/27 LLDD consistency checks apply. |
| `LearnerFAM` | `learner_fam_records` | Evidenced learner-level reporting Admin registry; initial scope permits EHC 1. |
| `ProviderSpecLearnerMonitoring` | `provider_learner_monitoring_records` | Learner-level reporting Admin occurrences A/B. |
| `LearnerEmploymentStatus`, nested `EmploymentStatusMonitoring` | `employment_records` | Existing Extended ILR employment history projected into sealed candidate. Agreement/employer identifiers only where captured. |
| `LearningDelivery` programme and component aims | `episodes[*].aims[*]` | Stable logical episode/aim registry and reviewed source aim projection. All episodes flatten beneath **one** `Learner`; `AimSeqNumber` is unique learner-wide and `SWSupAimId` remains stable. |
| `LearnAimRef`, `AimType`, `LearnStartDate`, `LearnPlanEndDate`, `FundModel`, `ProgType`, `StdCode`, `DelLocPostCode`, completion/outcome fields | Individual aim fields | Source aim or controlled correction. Existing original planned dates require documented administrative-error evidence; previously reported originals cannot be changed. |
| `LearningDeliveryFAM` including SOF, ACT and RES | `aim.fam_records` | Evidenced aim-level records in the sealed candidate. |
| `HRSRecord` | `aim.hours_records` | Evidenced planned/actual hours where captured. |
| `AppFinRecord` | `aim.financial_records` | Evidenced apprenticeship financial amounts and dates. |
| `ProviderSpecDeliveryMonitoring` | `aim.provider_monitoring_records` | Aim-level provider monitoring A/B. |

The serializer follows the pinned January 2026/27 XSD order and cardinality. Every generated artifact is XSD checked. The source ZIP and member digests are checked at runtime; the audit event binds candidate UUID, snapshot SHA, source digest, provider configuration, local validation digest and event, rule and XSD digests, and artifact SHA-256. Local validation, XSD validity, full provider return business rules/FIS, and government acceptance are separate states.

**Deliberate omissions and unresolved applicability:** `prior_attainment.highest_qualification` is descriptive source text, not a confirmed ILR `PriorLevel` and `DateLevelApp`; no `PriorAttain` element is invented. Earlier UKPRN/reference, high education, historical and external reference data dependent fields require a separate applicability and source decision. The diagnostic file is a single learner fragment, not a complete provider return. See [rule coverage](ILR_PHASE_5_RULE_COVERAGE.csv) for the unresolved official rule inventory.

Official sources: [2026/27 ILR appendices](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/appendices), [field definitions](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/overview), and the pinned local XSD in `docs/ilr-reference/2026-27/official-schema.zip`.
