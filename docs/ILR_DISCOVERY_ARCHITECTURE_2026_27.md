# ILR management: discovery and architecture proposal

Status: **Phase 1 architecture proposal, 11 December 2026**. Scope: repository inspection, official-reference reconciliation and a structural, value-free parse of the supplied Aptem 2026/27 XML. No application code, schema, database record, branch, or configuration was changed. The supplied file remains outside this repository. The checked-out branch is `feature/ilr-programme-aims`. This document and public official reference artifacts are untracked working-tree additions.

## Executive decision

Keep the existing learner ILR and Extended ILR flows. Add an administrative reporting layer around them: programme ILR templates, learner programme episodes, one shared `LearningDelivery` model for programme and component aims, typed child records, review/QA history, and a year-versioned provider XML exporter. The signed `ILR_Documents` PDF data is evidence, **not** the official XML return. Never turn curriculum modules, KSBs, or the commercial price quote into ILR aims or financial records automatically.

The repository has no ILR XML serializer, individual XML endpoint, batch XML endpoint, ILR XSD bundle, or schema-rule test fixture identifiable in its Python/TypeScript/SQL source. Consequently no existing ILR XML output can be compared byte for byte or declared XSD-valid. The supplied Aptem file is one learner, one programme aim and one component aim, not evidence of a complete provider return or of all possible fields.

## Current system audit and reuse classification

| Classification | Current implementation and source | Decision |
|---|---|---|
| Reuse unchanged | `EnrolmentUser` in `enrolment."Created_users"` contains provider-assigned `Reference_number` separate from Aptem ID, learner identity, contact, employer and dates ([model](../backend/learner_api/models.py#L215), [schema](../database/schema.sql#L705)). `ilr_learner_record` serves existing identity fields to the ILR step ([API](../backend/enrolment_api/ilr_learner_record.py#L29), [route](../backend/enrolment_api/urls.py#L101)). | Read canonical identity. Reconcile name parsing before export; never silently infer legal family name from a display-name split. |
| Reuse unchanged | `WizardIlrLearnerDetails` in `enrolment."Wizard_Ilr_Learner_Details"` holds ethnicity, sex, NI, LLDD, prior postcode, prior level and learner employment answers; finalisation retains a signed snapshot ([model](../backend/enrolment_api/models.py#L114), [schema](../database/schema.sql#L2419), [finalisation](../backend/enrolment_api/ilr_finalisation.py#L14)). The existing React form is [IlrLearnerDetails.tsx](../frontend/src/pages/users/wizard/steps/IlrLearnerDetails.tsx). | Embed this existing form as the **User** section and expose an explicit read-only reporting projection after signing. |
| Reuse unchanged | `ExtendedIlr` in `enrolment."Extended_ILR"` holds answers and wizard draft; [API](../backend/enrolment_api/extended_ilr.py#L229), [client](../frontend/src/api/extendedIlr.ts), [form](../frontend/src/pages/users/wizard/steps/Ilr.tsx). `IlrDocument` in `enrolment."ILR_Documents"` freezes the compliance declaration and signatures ([model](../backend/learner_api/models.py#L1800), [API](../backend/learner_api/ilr_document.py#L296), [client](../frontend/src/api/ilrDocument.ts)). | Embed existing Extended ILR form and preserve signatures/revisions. Do not use its free-form answers as a catch-all XML store. |
| Integrate | `WizardPlr.ULN` and `plr_uln_storage.py` own ULN; ordinary draft saves preserve it, admin update uses `ulnUpdate` and reservation/uniqueness checks ([model](../backend/enrolment_api/models.py#L185), [API](../backend/enrolment_api/extended_ilr.py#L268)). | Read ULN through existing storage and permissions. Add official export validation, including allowed exception codes, rather than inventing a second ULN. |
| Integrate/extend | Staff-owned, dated employment history is currently inside `Extended_ILR.Wizard_draft.ilrEmploymentStatusHistory`, with organisation/Agreement ID snapshots and previous values in per-item audit ([history](../backend/enrolment_api/employment_status_history.py#L1), [API](../backend/enrolment_api/employment_status_records.py#L77), [organisation](../backend/learner_api/models.py#L1610)). | Preserve and migrate/reconcile history into relational employment rows for repeatable queries, constraints and export. Keep the current API compatible. Check that changes in employer/Agreement ID create new effective rows. |
| Integrate/extend | `CatalogProgramme`, `CatalogCohort`, `CatalogGroup`, `CatalogModule` and allocation APIs in [catalog_models.py](../backend/programme_suitability/catalog_models.py#L74), [programme_catalog.py](../backend/enrolment_api/programme_catalog.py#L347), [routes](../backend/enrolment_api/urls.py#L37); current UI [catalogPage.tsx](../frontend/src/pages/users/programme-structure/catalogPage.tsx) and learner profile [BoardPage.tsx](../frontend/src/pages/users/BoardPage.tsx). | Put ILR template configuration beside the catalogue, tied to its stable programme ID/version. Create learner-specific aims only through a controlled instantiate action. Existing learner placement fields represent current state, not a complete episode history. |
| Integrate/extend | Approved suitability/RPL report and reductions ([models](../backend/programme_suitability/models.py#L127), [application](../backend/programme_suitability/approved_plan.py#L108)); learner plan/hours ([profile](../backend/learner_api/models.py#L519)); agreement and training-plan snapshots ([models](../backend/learner_api/models.py#L1713)). | Offer approved planned hours, RPL reduction, and dates as **candidates** with source version and review. Practical training end and ILR planned end need an explicit rule. Preserve signed values and approved plan reconciliation gates. |
| Integrate/extend | Contract of Services and scopes, signatures, corrections and event ledger ([models](../backend/enrolment_api/contracts/models.py#L6), [URLs](../backend/enrolment_api/contracts/urls.py#L5)); catalogue cost and EPA cost ([catalog](../backend/programme_suitability/catalog_models.py#L74), [pricing](../backend/programme_suitability/catalog_pricing.py#L37)). | Show negotiated training and assessment price as proposed values, verify against the latest agreed signed contract, and create dated ILR `AppFinRecord` rows only after authorised confirmation. Programme catalogue `total_cost` is not itself an ILR financial record. |
| Reuse/integrate | Login role/permission decorators ([permissions](../backend/login/permissions.py#L65)), enrolment auth, document revisions, and audit APIs. | Add dedicated `ilr.view`, `ilr.edit_admin`, `ilr.qa`, `ilr.export_test`, `ilr.export_provider`, `ilr.mark_submitted` capabilities; enforce server-side and audit changes. Current admin-only employment endpoint is narrower than the proposed role split. |
| Correct/extend | Current `employment_status_history.ilr_records()` can project status, employer, Agreement ID and selected monitoring codes. `Extended_ILR` and wizard contain potentially overlapping values. | Establish explicit precedence and historical cut-off per export year. Do not derive an official employment status by taking only the latest wizard answer. Add reconciliation for signed/previously exported values. |
| Missing | Relational learner episodes and aims; official ILR template; LARS reference/effective-date data; learner FAM and provider monitoring; aim FAM, HRS, financial, HE and provider monitoring rows; QA workflow; XML export and batch history. | New reporting domain and APIs, gated by phased approval. |

The checked-in `database/schema.sql` is a useful snapshot, not proof of the live database. No live schema or data was queried in this discovery. The Django code also has out-of-band SQL scripts and unmanaged tables; a later read-only migration inventory and environment-specific preflight are required before any schema design is finalised.

## Aptem functional reference: confirmed versus proposed

**Confirmed by screenshots and published Aptem help:** the learner ILR page separates User, Admin and Extended ILR; programme templates prepopulate learner ILRs but individual aims can be amended; the Admin area contains learner monitoring, qualification aims and child records; aims can be added and edited; QA Verified status restricts edits; batch export offers schema year, UKPRN, programme status/type, funding model, group and dates, plus an option to include non-QA learners. A 2026/27 aim can have HRS records and dated Agreement ID in employment status. See [template guide](https://support.aptem.co.uk/hc/en-gb/articles/360018910999-A-How-to-guide-for-completing-the-ILR-Template), [statuses](https://support.aptem.co.uk/hc/en-gb/articles/40018566833042-ILR-statuses-and-signatures), [hours/Agreement ID](https://support.aptem.co.uk/hc/en-gb/articles/37252405463314-ILR-2026-27-hours-and-employment-status), [batch guide](https://support.aptem.co.uk/hc/en-gb/articles/4407009492370-Generate-an-ILR-batch-file-for-upload-to-DfE).

**Visible in the supplied screenshots but not independently verified as Aptem rules:** force include/exclude per aim, Notes, Show history, individual Export to XML, child-row removal/edit icons, QA reject, and the precise eligibility of every panel. Copy these as functional requirements to validate with users, not as compliance rules. Aptem's [aim migration article](https://support.aptem.co.uk/hc/en-gb/articles/12053719314834-ILR-aims-migration) describes a destructive replacement of target aims in one workflow; **do not copy that behaviour**. The proposed migration is previewed, additive where appropriate, and history preserving.

## Structural inventory of the supplied XML

Parsed locally using Python's standard XML parser. Only element names, nesting and counts were recorded. No learner values or original file contents were written to this repository. There is one `Message`, one `Header`, one `LearningProvider`, one `Learner`, two `LearningDelivery` nodes (`AimType` 1 and 3), one PriorAttain, one LLDDandHealthProblem, one LearnerEmploymentStatus with two EmploymentStatusMonitoring rows, three LearningDeliveryFAM rows, one HRSRecord and two AppFinRecord rows. The programme aim has SOF and ACT FAM, HRS code 1 and both financial records; the component aim has SOF only. An empty `LearnerHE` element is present; it must be assessed against the official XSD and applicability rules, not assumed valid or copied. `SWSupAimId` appears on both aims, but its values are intentionally not recorded here.

### Every observed XML element mapped to screen and our system

`P` means present in the reference, `P×2`/`P×3` means repeated. `E` is empty. `Existing` describes a source candidate, **not** proof of an existing ILR XML mapping (there is no current serializer). `New` is proposed reporting storage. XML field order must follow the official entity specification.

| XML path / element | Reference | Aptem section | Current source or proposed source |
|---|---:|---|---|
| `Message` | P | Export envelope | New versioned serializer root; no current ILR XML equivalent |
| `Message/@schemaLocation` | P | Batch export | New year-versioned exporter/XSD registry |
| `Header`, `CollectionDetails`, `Source` | P each | Get ILR Batch | New batch envelope/metadata; no current ILR XML equivalent |
| `Header/CollectionDetails/{Collection,Year,FilePreparationDate}` | P each | Get ILR Batch | New batch parameters and server clock; collection/year per official schema |
| `Header/Source/{ProtectiveMarking,UKPRN,SoftwareSupplier,SoftwarePackage,Release,SerialNo,DateTime}` | P each | Get ILR Batch | New batch metadata; provider UKPRN candidate `Organisations.UKPRN`; use our own software identity, never Aptem's |
| `LearningProvider`, `Learner` | P each | Batch/provider and User/Admin | Existing learner and organisation rows projected into new XML entity nodes |
| `LearningProvider/UKPRN` | P | Batch/provider | Existing `Organisation.ukprn`; validate against chosen provider and header |
| `Learner/{LearnRefNumber,ULN}` | P each | User/Admin | Existing `Created_users.Reference_number`; `Wizard_Plr.ULN` |
| `Learner/{FamilyName,GivenNames,DateOfBirth}` | P each | User | Existing `Created_users`/verified application; legal-name mapping needs confirmation |
| `Learner/{Ethnicity,Sex,LLDDHealthProb,NINumber,PostcodePrior}` | P each | User | Existing `Wizard_Ilr_Learner_Details` and `Created_users`; code conversion/validation required |
| `Learner/{Postcode,AddLine1,AddLine3,AddLine4,TelNo,Email}` | P each | User | Existing `Created_users`; `AddLine2` omitted in sample |
| `PriorAttain/{PriorLevel,DateLevelApp}` | P each | User/Admin | Existing highest qualification + staff-managed effective date candidate; versioned prior-attainment row proposed |
| `LLDDandHealthProblem/{LLDDCat,PrimaryLLDD}` | P each | User/Admin | Existing health code list and primary code; child record projection proposed |
| `LearnerEmploymentStatus/{EmpStat,DateEmpStatApp,EmpId,AgreemId}` | P each | Admin / employment | Existing dated draft JSON and organisation snapshot; relational effective-dated row proposed |
| `PriorAttain`, `LLDDandHealthProblem`, `LearnerEmploymentStatus` | P each | User/Admin | Conditional XML child entities from existing wizard data plus reviewed reporting rows |
| `EmploymentStatusMonitoring/{ESMType,ESMCode}` | P×2 | Admin / employment monitoring | Existing limited mapping in `ilr_records`; relational child rows and code validation proposed |
| `EmploymentStatusMonitoring` | P×2 | Admin / employment monitoring | Conditional child entity on the dated employment record |
| `LearnerHE` | E | Admin / Learner HE | No evidenced source; conditional future entity only if provider/aim applicability requires it |
| `LearningDelivery` | P×2 | Admin / programme and component aims | New shared relational aim projection; one observed programme and one component |
| `LearningDelivery/{LearnAimRef,AimType,AimSeqNumber}` | P×2 | Admin / programme and component aims | New learner aim rows; template codes are only defaults |
| `LearningDelivery/{LearnStartDate,LearnPlanEndDate,FundModel,ProgType,StdCode,DelLocPostCode,CompStatus}` | P×2 | Admin / aim start, funding, end | Existing dates/catalogue/RPL/organisation are candidates; new learner aim values are authoritative after review |
| `LearningDelivery/EPAOrgID` | P on programme | Admin / programme aim | Existing catalogue EPAO registration is a candidate; new confirmed learner aim field |
| `LearningDelivery/SWSupAimId` | P×2 | Admin / aim identity | New stable UUID per aim; do not copy the reference UUID |
| `LearningDeliveryFAM/{LearnDelFAMType,LearnDelFAMCode}` | P×3 | Admin / funding and monitoring | New dated aim FAM rows; programme SOF+ACT, component SOF observed |
| `LearningDeliveryFAM` | P×3 | Admin / funding and monitoring | New typed aim FAM child entity |
| `LearningDeliveryFAM/LearnDelFAMDateFrom` | P once | Admin / contract type | New effective date on applicable FAM row; paired date-to omitted in sample |
| `HRSRecord`, `AppFinRecord` | P and P×2 | Admin / Hours and Financial Records | New typed aim children, attached to the programme aim in this sample |
| `HRSRecord/{HRSType,HRSCode,HRSAmount}` | P on programme | Admin / Hours | New aim hours row, sourced from reviewed approved plan; integer whole hours |
| `AppFinRecord/{AFinType,AFinCode,AFinDate,AFinAmount}` | P×2 on programme | Admin / Financial Records | New dated, immutable financial events after contract reconciliation |

The sample **does not** show `PrevLearnRefNumber`, previous/pre-merger UKPRNs, learner FAM, learner provider monitoring, HE child values, `OrigLearnStartDate`, actual end/outcome/withdrawal/achievement, FAM date-to, LSF/EEF/RES/LDM/DAM, HRS 3/4, RIP price reduction, learning delivery HE, provider delivery monitoring, work placement, or multiple episodes. Their absence is sample-specific, not a licence to omit them when applicable. Screenshots show several of these as blank or available controls.

### Structural comparison to current application output

| Concern | Aptem reference | Current repository |
|---|---|
| ILR XML document | `Message/Header`, `LearningProvider`, `Learner`, `LearningDelivery` hierarchy | No ILR XML generator or endpoint found. Current ILR export is a signed compliance document/PDF, not official XML. |
| Schema year | 2026/27 shape with HRS and AgreemId | No official XML schema version registry found. The word `schemaVersion` elsewhere refers to internal programme/document JSON, not an ILR XSD. |
| Learner fields | Official XML tags and conditional children | Fields exist in wizard/enrolment tables, but no XML projection. |
| Programme/component aims | AimType 1 and 3 with distinct sequence and supplier IDs | No learner ILR aim model or ILR aim endpoint found. |
| Child rows | FAM, HRS and AppFin records | No corresponding ILR tables, endpoints or serializer found. |
| Individual/batch exports | One-learner sample; Aptem batch UI documented | Neither export type found. Current CSV exports in BoardPage are unrelated. |
| XSD/business validation | Unknown validity of this particular reference | Not runnable for our own ILR XML because no generator exists; future build must validate against the official 26/27 XSD and rule set. |

## Official rules and 2025/26 → 2026/27 changes

The [2026/27 overview](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/overview) and [apprenticeship Provider Support Manual](https://guidance.submit-learner-data.service.gov.uk/provider-support-manual/article/guidancefor-apprenticeship-programmes) govern this design. For an apprenticeship standard, the programme aim uses `AimType=1`, `LearnAimRef=ZPROG001`, `ProgType=25` and the correct `StdCode`; the funded apprenticeship model is `FundModel=36`. It needs at least one `AimType=3` component with a valid, effective LARS reference. Component starts and ends may differ from the programme aim. Internal curriculum modules/KSBs are not themselves LARS aims.

`AimSeqNumber` is mandatory on every aim, integer 1–98, and aims should be numbered consecutively; the exporter must retain the assigned number for a continuing aim across versions and exports, allocating the next unused number to a truly new aim. If imported historical data already uses a sequence, reconcile it before allocation. `SWSupAimId` is optional, but if used must be a stable unique UUID (32 hex or 36 characters with hyphens); use our UUID, never the reference's. See [AimSeqNumber](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/AimSeqNumber) and [SWSupAimId](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/SWSupAimId). The official wording does not itself state that an `AimSeqNumber` may **never** be corrected, so the system should require a controlled correction with history rather than assert an absolute rule.

Main 26/27 changes relevant here: `PHours`, `OTJActHours`, `AddHours` leave `LearningDelivery` and map to `HRSRecord`; apprenticeship HRS 1 planned hours is mandatory and HRS 3 actual hours is due at the practical-period end/early leaving, with HRS 4 for approved prior-learning reduction. `AgreemId` is new on each relevant employment status record and must be dated. `EPAOrgID` label changes to Assessment Organisation ID and accepts eight characters, while the XML tag stays `EPAOrgID`. `FUNDCOMP` is removed from delivery HE. `RIP` financial price-reduction type/code is introduced. FM39 and ProgType 34 apply only to the respective Growth and Skills provision, **not** as apprenticeship defaults. Historical 25/26 values must be preserved in their original year view. See [summary of changes](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/summaryofchanges), [migration specification](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/appendixbmigrationspec), [Hours Record](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/HRSRecord).

The DfE specifies one learner record containing all reportable aims for that learner. Migration into 26/27 is the provider's job; continuing programme aims require associated component aims, including closed components in applicable cases. A full year-to-date return therefore needs migration rules and prior submitted history, not just currently active learner profiles. Blank fields should be omitted from XML rather than emitted as empty tags. `LearnerHE` and `LearningDeliveryHE` require provider/aim applicability checks; do not render all HE fields merely because Aptem shows an Add control. See [overview](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/overview), [migration](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/appendixbmigrationspec), [delivery HE](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryHE).

## Proposed field mapping matrix (apprenticeship scope)

Types are XML type families for design; exact lengths, code lists, and conditional rules must be generated/checked against the pinned 26/27 XSD and field pages before implementation. `M` = schema mandatory, `C` = conditional, `O` = optional; mandatory in the XSD is not the same as collected for every apprenticeship. UI/API shorthand: `U` existing ILR wizard, `E` existing Extended ILR/API, `S` existing staff employment API, `P` existing programme catalogue API, `N` new Admin/ILR API. `Override` means an authorised staff correction with reason, old/new values and source, not a silent overwrite. For every new or changed field: field-level server validation, version and actor audit, signed-data conflict checks, and export snapshot provenance are required.

| XML element(s) | Type / collection | Current table/model.field, UI/API | Proposed storage, default, override and gap |
|---|---|---|
| `Header.CollectionDetails.*`, `Header.Source.*` | Strings, dates, integers; M/C by header XSD | None | `IlrBatch` metadata; provider/year/schema/release inputs, own software identity; export-authorised changes only. |
| `LearningProvider.UKPRN`, `Header.Source.UKPRN` | 8-digit code; M | `Organisations.UKPRN`, organisation API | Batch provider selected from verified organisation; no learner override. |
| `LearnRefNumber` | RestrictedString ≤12; M | `Created_users.Reference_number`, U read | Existing ID; uniqueness, allowed chars, immutability/reconciliation after first export; admin correction only. |
| `PrevLearnRefNumber`, `PrevUKPRN`, `PMUKPRN`, `CampId` | Code/string; C | No dedicated current fields | New learner reporting attributes with evidence; never infer from current value. |
| `ULN` | 10-digit code; M with permitted exceptions | `Wizard_Plr.ULN`, E and admin update | Reuse storage/ownership; export validator checks official code/rules. |
| `FamilyName`, `GivenNames`, `DateOfBirth` | Restricted strings/date; C | `Created_users` identity/DOB; U | Canonical source + verified application; avoid naive last-word split; controlled correction. |
| `Ethnicity`, `Sex`, `LLDDHealthProb` | Code; M | `Wizard_Ilr_Learner_Details`, U | Code mapping and year validity; learner answer protected by signature; staff correction workflow. |
| `NINumber`, `PostcodePrior`, `Postcode`, `AddLine1`–`AddLine4`, `TelNo`, `Email` | Restricted strings; C except postcode fields mandated by schema | `Created_users` and `Wizard_Ilr_Learner_Details`, U | Existing source with effective-date snapshot; validate format/conditional applicability. |
| `Accom`, `ALSCost`, `PlanLearnHours`, `PlanEEPHours`, `MathGrade`, `EngGrade` | Code/integer; C | Some current plan hours, no dedicated ILR-year values | Annual learner reporting values when applicable; do not map apprenticeship HRS 1 from `PlanLearnHours`. |
| `PriorAttain.PriorLevel`, `DateLevelApp` | Code/date; C entity | Highest qualification in wizard; staff date in draft, U/S | New dated prior-attainment row linked to learner; review source and effective date. |
| `LLDDandHealthProblem.LLDDCat`, `PrimaryLLDD` | Code/indicator; C entity | Health codes/primary code in wizard, U | New child projection or relational rows preserving multiple categories; reconcile signed answers. |
| `LearnerFAM.LearnFAMType`, `LearnFAMCode` | Type string/code; C | No dedicated records; screenshot Admin only | New learner FAM rows with annual applicability and max occurrence rules. |
| `ProviderSpecLearnerMonitoring.*` | Code/occurrence; O | None | New provider-scoped rows; not automatically emitted. |
| `LearnerEmploymentStatus.EmpStat`, `DateEmpStatApp`, `EmpId`, `AgreemId` | Code/date/identifier; C entity | `Extended_ILR.Wizard_draft.ilrEmploymentStatusHistory`, `Organisations`, S | Relational effective-dated status snapshots, bridge/import existing history; Agreement ID 1–7 alphanumeric; change of employer creates new row. |
| `EmploymentStatusMonitoring.ESMType`, `ESMCode` | Type/code; C | `employment_status_history.ilr_records`, S | Explicit child rows or reviewed generated projection; validate each status and year; preserve overrides. |
| `LearnerHE.UCASPERID`, `TTACCOM`, `LearnerHEFinancialSupport.*` | String/code; C (HE provider applicability) | None | Separate conditional HE extension only after provider decision. |
| `LearningDelivery.LearnAimRef`, `AimType`, `AimSeqNumber`, `SWSupAimId` | String ≤8, int, int 1–98, UUID; M/M/M/O | No ILR aim table or API | `IlrLearningDelivery`; instantiate from approved template; immutable aim UUID, protected sequence and LARS effective-date check. |
| `LearnStartDate`, `OrigLearnStartDate`, `LearnPlanEndDate` | Dates; M/C/M | Learner/cohort dates, approved plan and documents, P | Learner aim dates own reporting truth; proposed defaults shown with provenance; admin override with reason. |
| `FundModel`, `ProgType`, `StdCode` | Code/int; M/C/C | Programme catalogue `standard`, pricing, P | Template defaults, learner snapshot; validate programme/component consistency and start-date rules. |
| `PartnerUKPRN`, `DelLocPostCode`, `LSDPostcode` | Code/postcode; C/M/C | Organisation and learner locations, P/U | Snapshot actual delivery location and partner; no guessed postcode. |
| `PriorLearnFundAdj`, `OtherFundAdj`, `ConRefNumber` | Numeric/code/string; C | RPL report, contracts are candidates | Explicit review; do not conflate contract reference and `AgreemId`. |
| `EPAOrgID` | RestrictedString ≤8; C programme aim | `CatalogProgramme.epao_registration_number`, P | Confirmed learner programme aim value only when organisation selected. |
| `CompStatus`, `LearnActEndDate`, `WithdrawReason`, `Outcome`, `AchDate`, `OutGrade` | Code/dates; M/C | Learner lifecycle/current programme status but no aim history | Aim-specific lifecycle events and terminal state checks; never close all components because programme changed. |
| `LearningDeliveryFAM.LearnDelFAMType`, `LearnDelFAMCode`, `LearnDelFAMDateFrom`, `LearnDelFAMDateTo` | String/code/dates; C | No aim FAM table | Typed rows; SOF reviewed source, ACT on programme and English/maths components when applicable, LSF/RES/etc conditional; effective periods non-overlapping. |
| `HRSRecord.HRSType`, `HRSCode`, `HRSAmount` | Type/code/int 0–9999; C; HRS 1 mandatory FM36 | Approved plan and RPL hours candidates, P | Programme-aim hours rows; HRS1 after RPL, HRS4 reduction, HRS3 actual at exit; review rounding and evidence. |
| `AppFinRecord.AFinType`, `AFinCode`, `AFinDate`, `AFinAmount` | Type/code/date/int £0–999999; C | Contract/quote and EPA cost candidates | Dated financial event rows; protect signed price and historical records; RIP support only if eligible. |
| `ProviderSpecDeliveryMonitoring.*`, `LearningDeliveryHE.*`, `LearningDeliveryWorkPlacement.*` | Conditional entity fields | No ILR model; HE Add visible in Aptem | Separate conditional child models and rules; defer unused HE/work placement until applicability is approved. |

The full official per-field reference for this scope is the [26/27 apprenticeship collection list](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/fieldcollectionrequirements/apprenticeships), [Learner entity](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/Learner), [Learning Delivery entity](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery), [FAM entity](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryFAM), [financial entity](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord) and [Hours entity](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/HRSRecord). Each field's full conditional collection rule is an implementation input, not something to infer from the reference XML.

## Relational design

```mermaid
erDiagram
  EnrolmentUser ||--o{ IlrProgrammeEpisode : has
  CatalogProgramme ||--o{ IlrProgrammeTemplateVersion : configures
  IlrProgrammeTemplateVersion ||--o{ IlrTemplateAim : defaults
  IlrProgrammeEpisode ||--|{ IlrLearningDelivery : contains
  IlrLearningDelivery ||--o{ IlrLearningDelivery : parent_of
  IlrLearningDelivery ||--o{ IlrAimFAM : has
  IlrLearningDelivery ||--o{ IlrHoursRecord : has
  IlrLearningDelivery ||--o{ IlrFinancialRecord : has
  IlrLearningDelivery ||--o{ IlrDeliveryMonitoring : has
  IlrLearningDelivery ||--o| IlrDeliveryHE : may_have
  EnrolmentUser ||--o{ IlrEmploymentStatus : has
  IlrEmploymentStatus ||--o{ IlrEmploymentMonitoring : has
  EnrolmentUser ||--o{ IlrLearnerFAM : has
  EnrolmentUser ||--o{ IlrPriorAttainment : has
  EnrolmentUser ||--o{ IlrBatchLearner : included_in
  IlrBatch ||--o{ IlrBatchLearner : freezes
  IlrProgrammeEpisode ||--o{ IlrQaEvent : reviewed_by
  IlrProgrammeEpisode ||--o{ IlrChangeEvent : audited_by
```

`IlrLearningDelivery` is shared by AimType 1 and 3, with a nullable self-parent relationship for components. Unique `(learner, aim_seq_number)` across all reportable aims, not merely within an episode; UUID is stable across years. A new programme episode may have a new programme aim, while historical aims remain linked to their original episode. One reportable programme aim per apprenticeship episode; at least one component before QA/export. `IlrProgrammeTemplateVersion` stores published defaults and effective dates, never live learner financial transactions. An instance records `template_version_id`, creation source, each overridden field's reason and current revision. Child records use stable IDs, effective dates where defined, and soft retirement/correction events rather than deletion after export. `IlrBatch` stores provider/year/schema hash, filters, classification (individual/test/full), created/validated/submitted actors and times, XML hash, immutable encrypted artifact reference, record counts and validation reports. `IlrBatchLearner` stores the exact source revision/serialized learner snapshot. PII storage, retention and encryption must follow existing project practice.

## Proposed unified interface and API

Use existing `BoardPage` learner route and shared components/tokens. Preserve current wizard routes and save contracts. For learner self-service, the existing ILR and Extended ILR forms remain available according to their current signature rules. Staff see a coherent **Edit ILR** surface with three main tabs: **ILR · Admin · Extended ILR**. Overview and history are summaries/panels within that surface, not competing forms. Admin has learner identifiers/monitoring, dated employment, programme episodes, nested aims and child records. Show a persistent QA status, source/provenance, unsaved changes, validation summary and year switch. Avoid reproducing Aptem's small type/blue bars; use the current catalogue/admin typography, spacing, form and focus patterns. On narrow screens, use stacked sections and a horizontal tab list with visible focus, not clipped grids.

```text
Programme Structure > Programme > ILR configuration
  [Collection year] [Provider] [Template status/version]
  Programme aim ZPROG001  [standard/funding defaults] [Review]
  Component aims       [LARS search] [Add] [ordered list]
  Hours / FAM defaults [conditional]   [Preview learner instantiation]

Learner Profile > Edit ILR
  Learner and provider | Year | Episode | QA status | Validation count
  [ILR] [Admin] [Extended ILR]
  Admin > Learner records: identity, prior attainment, LLDD, employment, FAM
       > Episode > Programme aim > component aims
       > Aim detail: Start/Delivery/End | FAM | Hours | Financial | HE
  [Save draft] [Validate] [Request QA] [Compare changes]

ILR Management
  Provider/year/status/QA/episode filters + learner/aim search
  [Get ILR Batch] -> [Individual | Filtered test | Full provider return]
    scope preview: included, excluded, historical, warnings, reasons
    [Validate] -> [XSD + rules report] -> [Export]
  Batch History -> immutable XML/download, validation, submission tracking
```

Suggested endpoints (names to review): `GET/PATCH /ilr/programme-templates/{programme}/{year}/`; `GET /ilr/learners/{id}/overview/`; `GET/PATCH /ilr/learners/{id}/reporting/`; `POST /ilr/episodes/{id}/instantiate/`; `GET/POST/PATCH /ilr/episodes/{id}/aims/`; nested typed child routes for FAM/HRS/financial/HE; `POST /ilr/episodes/{id}/validate/`, `/request-qa/`, `/verify/`, `/reject/`; `GET /ilr/management/`; `POST /ilr/batches/preview/`, `/validate/`, `/generate/`; `GET /ilr/batches/{id}/report/` and `/download/`; `POST /ilr/batches/{id}/submission-event/`. Use optimistic revision preconditions, idempotency keys on create/generate, typed errors and server-side permission checks. Keep existing `extended-ilr`, `employment-status`, and `ilr-document` routes stable during integration.

QA is a separate server-owned review of a specific episode revision and field snapshot. Any material edit after verification marks that revision stale and requires another QA event. Rejection needs a reason and tracked resolution. Export authorization is distinct from edit and QA permission. Exclude/force-include controls require reason, actor and expiry/year; they cannot override mandatory XSD errors or suppress previously reported aims without a reconciliation decision.

## Export and validation architecture

1. Use the pinned official 2026/27 XSD, field/code pages, validation CSV and LARS release in [the reference manifest](ilr-reference/2026-27/README.md). Add a synthetic sample generated by our serializer during implementation; no third-party learner sample is required in the repository. Use the 25/26 schema only for historical 25/26 output, never as a serializer fallback.
2. Build a pure, typed reporting projection from canonical learner data and versioned ILR rows. Resolve provider/year and required historical aims first. Emit one Learner node per provider-assigned learner reference and all reportable aims. No empty tags; official element ordering and XML escaping. Header uses current provider and our software identity.
3. Classify output explicitly: **individual diagnostic** (one learner), **filtered test** (subset) or **complete provider year-to-date**. Only the last can be marked submission candidate. A filtered scope always states omissions; exporting cannot quietly change a full-return classification.
4. Validate locally: identity/uniqueness, LARS effective dates, episode/aim cardinality, programme/component consistency, dated child records, financial and hours evidence, mandatory year rules, no duplicate learner/aim, no unintended removal against the most recent accepted full batch. Then XSD-validate exact generated bytes. Run the current official rule set where implementable. Use 2026/27 FIS for external verification; FIS omits some online-only checks, so successful FIS validation is not proof of SLD acceptance. See [DfE submission guidance](https://guidance.submit-learner-data.service.gov.uk/provider-support-manual/article/collectingand-submitting-data) and [FIS download](https://submit-learner-data.service.gov.uk/publicdownloads/Desktop).
5. Freeze XML bytes and the projection, hashes, rule/schema versions, counts, inclusion decisions, errors/warnings, creator and time. A corrected return creates a **new** batch; never mutate an exported artifact. Record manual upload, SLD receipt/rejection and reconciliation to next return separately. No automatic upload is proposed.

Tests: synthetic learner/episode fixtures for a programme plus component, mixed-year migration, breaks/restarts, withdrawal/achievement, change of employer/AgreemId, RPL hours, price amendments, HE applicability, and empty/invalid values. Round-trip structural comparison with a **sanitised synthetic** reference XML, XSD validation of full and diagnostic exports, FIS sample runs, permission/concurrency tests, and regression tests for existing ILR/Extended ILR/signature flows. Never put the original Aptem XML or its learner identifiers/values in fixtures, logs or commits.

## Phased plan and approval decisions

1. **Specification and reconciliation design.** Pin current official 26/27 artifacts, define field/rule catalogue and source ownership, and plan a synthetic reference. Provider UKPRN, live-schema inventory, verified legal names and prior-return baseline are later connected/production gates as classified in the final readiness table.
2. **Template and reporting data.** Add versioned programme template and learner episodes/aims, child records and audit events behind feature flags. Backfill only after dry-run count/conflict report and approval; no replacement of approved plans or signed documents.
3. **Unified learner interface.** Embed existing User/Extended ILR components, build Admin/aim/child record forms and source comparison. Add server-side permissions and QA revision workflow.
4. **Export engine.** Build typed projection, 26/27 serializer, XSD and rule validation, diagnostic export and immutable history. Validate synthetic scenarios and a controlled real-data dry run with values masked in reports.
5. **Full provider return.** Historical inclusion reconciliation and omission safeguards, full-return preview, FIS run, manual SLD pilot, upload tracking and release approval.

Only approval of the **final Phase 1 assessment** blocks initial synthetic-data implementation. Provider configuration, confirmed development database, source integration and prior-return decisions are classified by the later gates below. FM36/ProgType25 is the approved initial operational scope; other funding models remain catalogue-ready but require separate workflow approval.

Primary limitations of this audit: no live database inspection, no authenticated Aptem UI access, no current output XML to validate, and no attempt to assert the reference file passes XSD/FIS/SLD. These are explicit gates, not evidence that existing learner data is absent or invalid.

## Phase 1 reconciliation: pinned specification and code catalogue

The official snapshot and its checksums are in [the 2026/27 reference manifest](ilr-reference/2026-27/README.md): January XSD, validation rules **version 5 (22 October 2026)**, LARS **version 12 (uploaded 10 December 2026)**, 23 aim-editor field pages and eight supplementary child-record/manual pages captured on 11 December 2026. The XSD parsed successfully; the validation CSV has 910 rows; the LARS ZIP has 92 CSV tables. These files are public reference artifacts with no learner data. Each release must be checked for replacement before implementation and before production deployment. Pin a new release beside, rather than overwriting, this snapshot. A schema-valid file can still fail a DfE validation rule or the live Submit Learner Data service.

**Reference Catalogue architecture.** Store collection year and release metadata separately from codes. The backend imports official field pages/code tables and relevant LARS tables into immutable versioned catalogue rows; each code has the official description, source URL/hash, applicability, code-specific effective dates where published, LARS aim/funding validity, dependencies, cardinality, XML path and validation-rule links. A release is activated explicitly. The API returns eligible options and the reason an existing value is historical or out of scope. React renders those options and rule metadata through shared select/search components. The backend evaluates the same versioned rules on save, QA and export; a frontend hide/show rule is never the sole validator. Do not silently coerce a code on collection-year, funding-model or catalogue-release changes. The existing value stays visible, marked historical, until an authorised correction or an explicit continuation rule applies.

The Aptem transcription is an observation, not the code source. Official differences verified: `FundModel=39` is new for starts from 1 August 2026, `FundModel=35` is continuing-only, and Aptem's `70` is absent from the [official 26/27 FundModel list](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/FundModel). `ProgType=34` is official; Aptem's 2, 3 and 20–23 are absent from the [current ProgType list](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/ProgType). [SOF](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryFAM/field/LearnDelFAMType/attribute/SOF) includes 124–130 beyond the observed list; 117 is historical, and 131–150 are unassigned. [Withdrawal Reason](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/WithdrawReason) also includes 97/98. [AFinType](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord/field/AFinType) lists TNP, PMR and RIP only; observed `ADP` is not a valid new 26/27 financial type on current evidence. It may be an Aptem internal or legacy control, but that origin is **unverified**. Historical or imported ADP values require investigation and must not be silently mapped to another type.

### Aim editor field dependency and validation matrix

`R` = required for the stated context; `C` = conditional; `O` = optional; `NA` = not applicable. This is an application/collection decision for FM36/25, not merely XSD `minOccurs`. The source field pages and validation-rule CSV are authoritative for edge conditions; the rules below are the planned implementation contract.

| Control and XML path | Programme aim FM36/25 | Component aim FM36/25 | Depends on / server rule | Existing value handling |
|---|---|---|---|---|
| Collection year, provider | R context, no aim XML | R context | Select before options; provider verified UKPRN; no mixing providers in batch | Keep reported year/provider snapshot |
| `AimType` | R = 1 | R = 3 | Setting selects form and parent; component must link to one programme episode | Never auto-convert 1↔3 |
| `LearnAimRef` | R = official `ZPROG001` | R = effective LARS aim | Search LARS at learner start date; category/standard compatibility; curriculum module title is not a code | Keep prior code/validity evidence |
| `AimSeqNumber`, `SWSupAimId` | R sequence, O stable UUID | R sequence, O stable UUID | Unique learner-wide sequence 1–98, consecutive assignment; reconcile previous returns before first assignment | Preserve reported sequence/UUID; corrections need audit |
| `FundModel`, `ProgType`, `StdCode` | R 36/25/valid standard | R 36/25/same standard | Year, aim type, standard validity and start date; common programme type/standard across aims | No automatic funding-model change |
| `LearnStartDate`, `OrigLearnStartDate` | R / C | R / C | Real aim start; original start only when relevant to restart/transfer rules | Preserve initial reported start and provenance |
| `LearnPlanEndDate` | R | R | Set at start, stable across years. For new apprenticeship standard starts since 1 Aug 2019 it covers **training/practical learning only**, not EPA. A continuing pre-Aug-2019 start may include EPA. | Do not roll forward when delivery overruns; controlled mistake correction only |
| `DelLocPostCode`, partner/location fields | R/C per official field collection | R/C | Actual learner-specific delivery; provider location defaults only if confirmed | Snapshot prior exported value |
| `CompStatus` | R 1/2/3/6 | R 1/2/3/6 | Programme 2 only after training and EPA complete; status transitions tied to dated evidence | Keep prior lifecycle events, no mass-close |
| `LearnActEndDate` | C when leaving continuing | C when leaving continuing | For FM36 programme, end of **practical learning**, excluding EPA; component date may differ | Do not infer from planned or EPA date |
| `Outcome` | C with actual end | C with actual end | Code 8 while EPA outcome pending; update after EPA. Code 2 restricted to prescribed HE aims. | Preserve previous outcome in revision history |
| `AchDate` | C for programme at EPA conclusion | NA in initial FM36 component workflow | [Official AchDate](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/AchDate) records conclusion of EPA period, including an unsuccessful conclusion; outcome/status then updated | Never use practical end date as achievement date |
| `OutGrade` | C where meaningful | C where meaningful | Official grade list, qualification/aim type and outcome; programme grade for certification where applicable | Preserve original grade and catalogue release |
| `WithdrawReason` | C when status 3 | C when status 3 | Official code constraints; 42/45 HE only, 7 written DfE authority | Require reason and supporting correction event |
| `LearningDeliveryFAM`: SOF | C, generally direct funder | C | FundModel and direct funder; max one; do not infer SOF from employer identifier | Retain historical code and dates |
| FAM: ACT | R dated programme record | R only for English/maths components | Codes 1/2; dated `LearnDelFAMDateFrom`, optional `DateTo` per change; time slices must reconcile | New dated row for changes, no overwrite |
| FAM: RES | C | C | Code 1 only on evidenced restart; max one | Keep prior break/restart history |
| FAM: EEF | C | C per official applicability | Code 2/3/4 only when eligibility evidenced | Keep evidence/review source |
| Other FAM and provider monitoring | C by full 26/27 catalogue | C by full catalogue | Use official field/attribute pages and validation rules; not a generic free-text list | Unknown imports quarantined pending review |
| `HRSRecord` | R `HRS1` for new 26/27 starts; C `HRS3/4` | NA in initial FM36 workflow | HRS1 = approved learner planned off-the-job hours **after RPL**; HRS3 at practical end/early exit; HRS4 = hours removed due to approved RPL. Whole hours, max 3 HRS rows. Continuing historical starts use the start-date rules. | Amend through reviewed event with prior snapshot |
| `AppFinRecord` | R agreed initial TNP training/assessment price records under applicable official rules; C PMR/RIP/TNP3/4 | NA | `AFinCode` depends on selected `AFinType`; date and amount required; actual agreed prices/payments only; no VAT in TNP. Verify timing of any later agreed EPA price against the official guidance and validation rules. | Add new dated TNP for price change; retain all PMR and prior records |
| `LearningDeliveryHE` | C only after HE applicability decision | C only on prescribed HE aim | Check LARS `EnglPrscID`, provider HEI/HESA route and official collection page | Never create empty HE XML from UI visibility |

[Planned end](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/LearnPlanEndDate), [actual end](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/LearnActEndDate), [achievement date](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/AchDate), [completion status](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/CompStatus) and [outcome](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDelivery/field/Outcome) explicitly distinguish the practical period from EPA. The provider support manual confirms that programme and component start/end dates can differ and that the programme needs at least one component ([recording apprenticeship programmes](https://guidance.submit-learner-data.service.gov.uk/provider-support-manual/article/Recordingapprenticeship-programmes)). Do not copy a training-plan completion date into `AchDate` or use the planned assessment end as the post-2019 ILR planned end.

The pinned validation CSV is the rule inventory, with individual pages as interpretation references. Examples that shape the first implementation: [HRSType_01](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/HRSType_01) requires HRS1 for FM36 programme starts from 1 August 2019; [HRSAmount_02](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/HRSAmount_02) uses a 278-hour minimum **only** for starts from 1 August 2022 through 31 July 2025, excluding restarts, while [HRSAmount_03](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/HRSAmount_03) uses 187 hours for starts from 1 August 2025, also excluding restarts. [HRSType_08](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/HRSType_08) requires HRS3 on completed FM36 programme aims under its stated start-date/restart conditions. [AFinType_13](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/AFinType_13) requires a TNP record effective at programme start; [AFinType_15](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/AFinType_15) and [AFinType_16](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/AFinType_16) bound RIP1 to £5–£18,000 in this release. [AgreemId_01](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/AgreemId_01) is a **FM39** condition in its detailed description, despite broader wording in its summary; do not apply that rule indiscriminately to FM36. Record the exact rule version and condition, not just the rule name. Rule coverage and any CSV/page discrepancy must be reviewed before enabling production export.

### Definitive source-of-truth decisions

| Field domain | Owner of current application value | ILR reporting authority and reconciliation rule |
|---|---|---|
| Provider UKPRN | Verified training-provider `Organisation.ukprn` | Selected provider for Header, Source and LearningProvider; only export administrator changes provider selection. Employer organisation's EDRS/ERN `EmpId` and apprenticeship `AgreemId` are separate identifiers, never UKPRN substitutes. Partner UKPRN is a separate confirmed partner value. |
| Learner reference | `Created_users.Reference_number` candidate | For a previously reported learner, the last accepted provider return's `LearnRefNumber` wins until reviewed; retain `PrevLearnRefNumber`/`PrevUKPRN` where required. New learners may use the existing reference after uniqueness/format check. Conflicts block export, not auto-replace. |
| Legal identity, address, ethnicity, LLDD, prior level | Existing User ILR wizard and verified enrolment identity; signed ILR document is an immutable evidence snapshot | Reuse existing form/storage and API. Reporting projection records exact source revision, effective date and staff correction event. Legal family/given-name split needs verified source, not display-name parsing. |
| ULN | Existing `WizardPlr.ULN` and controlled update API | Read through current owner; existing reservation/uniqueness controls continue. ILR validator adds official rules. |
| Extended ILR and employment history | `ExtendedIlr` form/draft and staff employment-status API | Reuse form/API and preserve signed revisions. Introduce relational dated reporting rows through an explicit, idempotent reconciliation of existing history; source API remains supported and writes through one domain service. No dual independent edit path. |
| Programme structure, standard, suggested aims | Published `CatalogProgramme` version, cohort and selected LARS records | Template supplies candidates only; a learner aim becomes authoritative after instantiation/review. Curriculum modules, KSBs and course display names never become `LearnAimRef` without a valid LARS mapping. |
| Learner dates and status | Actual learner-specific plan, delivery and EPA events with signed/source evidence | Aim row owns ILR dates/status after review; template/cohort dates only propose. Planned end remains stable; practical actual end and EPA conclusion are independent events. |
| Off-the-job hours and RPL | Approved suitability RPL report/reduction and approved training plan | Learner-specific reviewed `HRS1 = post-RPL planned hours`, `HRS4 = removed hours`, `HRS3 = evidenced actual hours`. Store report/revision IDs and arithmetic; reapproval creates a correction, not a silent sync. |
| Financial prices and payments | Signed employer agreement/contract and amendments provide price evidence. No existing PMR cash-receipt ledger was identified in the inspected application code; confirm an external accounting source or use authorised evidence-backed manual entry. | Learner-specific reviewed TNP1/2 (and residual/new price rows when applicable), PMR per actual cash receipt/reimbursement, RIP1 for an approved price reduction due to RPL. Catalogue price and EPA estimate are proposals only. Preserve signed values and all previously exported rows. |
| FAM, monitoring, QA and export | New reporting domain | Authorised staff chooses official code with evidence/dated applicability. QA reviews a specific revision; export freezes the exact projection/rule release. |

### Final relational shape, integrity and migration ownership

The ERD above is the target relationship graph. `EnrolmentUser`, `WizardIlrLearnerDetails`, `ExtendedIlr`, `WizardPlr`, `Organisation`, signed document tables, `CatalogProgramme` and approved RPL/contract tables are **reused**. Existing employment history requires **integration and a reviewed relational projection**. The proposed `IlrReferenceRelease`, `IlrReferenceOption`, `IlrLarsAimValidity`, `IlrProgrammeTemplateVersion`, `IlrTemplateAim`, `IlrProgrammeEpisode`, `IlrLearningDelivery`, `IlrLearnerFAM`, `IlrPriorAttainment`, `IlrLLDDRecord`, `IlrEmploymentStatus`, `IlrEmploymentMonitoring`, `IlrAimFAM`, `IlrHoursRecord`, `IlrFinancialRecord`, conditional provider-monitoring/HE entities, `IlrChangeEvent`, `IlrQaEvent`, `IlrBatch`, `IlrBatchLearner` and `IlrSubmissionEvent` are **new** unless read-only live-schema inventory reveals an existing equivalent. No new table duplicates existing User/Extended ILR answer storage.

Foreign keys: template version → catalogue programme; template aim → template version and optional parent template aim; episode → learner, provider and source template version; learning delivery → learner and episode with optional parent programme aim; child records → one aim; employment monitoring → one dated employment record; batch learner → batch and learner plus frozen revision/hash. Require one programme aim per episode and at least one component at QA/export, with unique `(learner, AimSeqNumber)` across episodes and unique supplier UUID where present. Use conditional uniqueness on active template aim keys and learner instantiation keys. Because aim sequence is learner-wide, a new episode does not reset it. Keep older year rows and closed components; exported values cannot be physically deleted. Dates and codes are value objects validated by active collection-year rules, not loose JSON. Add `IlrQaEvent` scope (`episode` or `aim`), `aim_id` where scoped, reviewed revision/content hash and dependency fingerprint. A change to an aim or child invalidates that aim's QA and the enclosing episode/export readiness; learner-level identity or employment changes invalidate all affected episode reviews. Record actor, timestamp, source revision, old/new value, reason and evidence link in `IlrChangeEvent`.

| Proposed table group | Key columns and relationship | Constraint / ownership |
|---|---|---|
| `ilr_reference_release`, `ilr_reference_option`, `ilr_lars_aim_validity` | Year, release ID/hash, field path, code, effective dates, rule metadata; LARS aim/standard/funding validity | Immutable published releases; unique `(release, field, code, validity interval)` after normalisation; backend catalogue service owns changes. |
| `ilr_programme_template_version`, `ilr_template_aim` | `catalog_programme_id`, provider/year/version, publish state; parent template aim, code and candidate defaults | Published versions immutable; one programme template aim and unique component keys per version; no learner financial transactions. |
| `ilr_programme_episode`, `ilr_learning_delivery` | Learner/provider/template source; programme/component parent; code, seq, UUID, dates, status, revision | Learner-wide seq uniqueness; exactly one programme aim per episode, component parent in same episode/provider; reporting service owns ILR values. |
| `ilr_prior_attainment`, `ilr_lldd_record`, `ilr_learner_fam`, `ilr_provider_learner_monitoring` | Learner, date/code, source revision, audit links | Reconciled reporting children; signed User ILR answer remains canonical evidence. |
| `ilr_employment_status`, `ilr_employment_monitoring` | Learner, date applied, employer identifier, Agreement ID, child codes, source draft/history ID | Unique effective row identity; preserve status history; existing staff API uses one write service. |
| `ilr_aim_fam`, `ilr_hours_record`, `ilr_financial_record`, `ilr_provider_delivery_monitoring` | Aim FK, type/code, from/to or transaction date, amount, source/evidence and revision | Typed contextual constraints; financial rows are dated events; no physical deletion after export. |
| `ilr_learner_he`, `ilr_delivery_he`, other conditional children | Learner/aim FK and official HE fields | Only instantiate after HE applicability determination; no empty placeholder XML. |
| `ilr_change_event`, `ilr_qa_event` | Entity/scope, actor, reason, before/after, reviewed revision/hash and time | Append-only audit; aim and episode QA invalidation derived from dependencies. |
| `ilr_batch`, `ilr_batch_learner`, `ilr_submission_event` | Provider/year/release/hash/classification, immutable artifact, included learner/revision, manual SLD event | Full-provider classification requires reconciled scope; new batch per correction; access controlled and encrypted artifact storage. |

**Template instantiation:** publish a version before use; preflight finds existing learner aims by provider, year, episode and stable template-aim ID. Show a diff: create, already-linked, learner-overridden, conflict, historically reported. The operation uses a transaction, revision precondition and idempotency key. It creates only missing aims, assigns stable sequence after historical reconciliation, and copies candidate defaults with source/version. It never changes a learner override, signed plan, exported aim or financial record. Reinstantiation returns the same aim IDs; a published template update creates a new version and an explicit proposed change set for each learner, never a background overwrite.

**Migration plan:** (1) read-only preflight of the explicitly confirmed development database: `information_schema`/`pg_catalog` tables, columns, constraints, indexes, triggers and migration ledger; compare with unmanaged `enrolment`/`Learner` models, checked-in `database/schema.sql`, and Django migration graph. There is **no explicitly confirmed development DB in this session**, so no connection or live-schema query was made and no claim of live-schema parity is possible. (2) Add new managed reporting tables in a dedicated Django app and keep existing unmanaged tables untouched. Use explicit `db_table`/schema names and reversible additive migrations; verify migration SQL in CI/dev before apply. (3) Backfill via dry-run inventory with counts, duplicates, identifier conflicts, signed/exported value conflicts and unresolved prior returns; approve mapping before any real write. (4) Reconcile employee history/aims and stage historical return import behind a provider-specific gate. (5) Enable templates and learner UI before full export; retain rollback by disabling feature flags while preserving created records and audit events. No migration or data backfill is part of this Phase 1 work.

### Proposed interface wireframes

Use the existing programme catalogue and learner profile shell, shared React controls, spacing, typography and accessible form patterns; the current `frontend/src/index.css` uses DM Sans and existing action tokens. Desktop uses a content column with a persistent validation sidebar; narrow screens stack panels and keep tab names, status and validation visible. Every code control includes code, official label, relevant date and disabled/retired reason. Each section shows source, last revision, reviewer and inline errors. These are functional wireframes, not Aptem styling.

```text
PROGRAMME STRUCTURE / [Programme] / ILR Configuration
Programme header                         [Collection year 2026/27] [Template v3 · Draft]
Provider UKPRN [verified provider]        Funding route [36 · Apprenticeships]
Programme type [25 · Standard]            Standard [LARS search + validity]
Programme aim  ZPROG001  [1 · Programme] [Expand] [Review changes]
  Start/planned-end proposals | SOF/ACT proposals | HRS proposal rules
Default component aims                               [Add from LARS]
  [LARS code + title] [validity] [default dates] [English/maths?] [Expand] [Remove draft]
  [LARS code + title] [validity] [default dates] [Expand]
Instantiation preview: existing aims / new aims / conflicts / learner overrides
                                      [Save draft] [Publish version] [Preview]

LEARNER PROFILE / Edit ILR
Learner reference [reconciled] · Provider · Collection year · Episode · QA state
[ILR] [Admin] [Extended ILR]                         [Validation 3 errors, 2 warnings]
ILR: existing User ILR component and signature state
Admin: Learner identifiers | Prior attainment | LLDD | Employment timeline
       Learner FAM and monitoring | Programme episodes and aims | Audit
Extended ILR: existing component and signature state
No second copy of an existing signed answer; a staff correction is a dated event.

ADMIN / EPISODE AND AIM DETAIL
Episode [standard, dates, employer]       [Instantiate from template] [Compare]
Programme aim  #1 · ZPROG001 · 36/25 · status 1     [Expand] [Edit] [Validate]
  Identity & start   Funding/delivery   End/assessment   FAM   Hours   Financial   History
Component aim #2 · [LARS code] · status 1             [Expand] [Edit]
Component aim #3 · [LARS code] · status 1             [Expand] [Edit]
                                                [Add component aim] [Request QA]

ADD / EDIT AIM (wide dialog or full page on small screens)
Step 1 Identity: [Year] [Aim type] [Parent episode] [LARS code search]
                 [Aim sequence read-only after first report] [Supplier UUID]
Step 2 Start/delivery: [Start] [Original start if relevant] [Planned end]
                 [Funding model] [Programme type] [Standard] [Location/partner]
Step 3 End: [Completion status] [Practical actual end] [Outcome] [Grade]
            [Withdrawal reason] [EPA conclusion/achievement date]
Step 4 Children: [FAM] [Hours] [Financial] [HE when applicable]
Right side: official rule explanation, source/evidence, historical-value notice,
            validation and impact on signed/QA/exported snapshots
                                              [Cancel] [Save draft] [Validate]

FAM / HOURS / FINANCIAL RECORD MANAGEMENT
[Add record] table: Type | Code and official description | From/date | To | Amount | Source | State
Type choice filters code choice: TNP→1/2/3/4; PMR→1/2/3; RIP→1.
FAM ACT shows from/to and overlap check; HRS shows whole-hour arithmetic and RPL evidence;
financial dialog shows signed-price or receipt evidence and old dated records read-only.
Each row: [View history] [Correct] [Retire draft] with permission and reason.

CENTRAL ILR MANAGEMENT / Get ILR Batch
Provider + year | learner/aim search | filters | QA/reconciliation counts
[Records] [Validation queue] [QA queue] [Batch history]
Get ILR Batch > [Individual diagnostic] [Filtered test] [Full provider year-to-date]
Scope preview: included learners/aims, continuing/closed/historical, omissions,
               identifier conflicts, stale QA, rule release and schema checksum
[Validate] → errors/warnings grouped by learner and aim → [Generate XML]
Batch history: created/validated/exported/submitted times, hashes, actor, counts,
               immutable download, SLD receipt/rejection and superseding return.
```

### Permissions, historical returns and release gates

Roles/capabilities are additive to current authentication: learner may edit existing self-service drafts under current signature rules; staff `ilr.view` sees authorised learners; `ilr.edit_admin` edits learner or aim reporting fields with reason and evidence; `ilr.qa` verifies or rejects a **specific revision** and cannot self-approve where separation of duties is configured; `ilr.export_test` generates diagnostic XML; `ilr.export_provider` creates a full provider return; `ilr.mark_submitted` records manual upload evidence. Enforce provider/learner scope and aim parent ownership in every endpoint. Signing, signed document correction and existing Extended ILR permissions remain intact. A previously approved or exported value is corrected by a new revision/event, and the old batch/document remains immutable.

Historical return reconciliation is required before a first production **full provider return**: obtain the provider's accepted 2025/26 and any 2026/27 ILR files plus validation/SLD receipts, extract prior `LearnRefNumber`, ULN, AimSeqNumber, `SWSupAimId`, continuing and closed aims, employment status/monitoring, FAM, financial payment history and year migration obligations. Import to a reviewed baseline or compare read-only against the new projection; record explicit omissions/corrections. If the provider has no prior returns, document that as the baseline. Synthetic learners can exercise templates, aim forms, rules and diagnostic XML without that production data. A full-return button stays disabled until provider baseline, live schema and rule coverage are signed off. A one-learner XML is a diagnostic artifact, not a complete year-to-date return.

### Implementation file plan after approval

| Phase | Candidate files or locations | Acceptance criteria |
|---|---|---|
| 1. Specification and DB reconciliation | This report; `docs/ilr-reference/2026-27/`; read-only schema/migration inventory | Official artifacts hashed and versioned; owner for each applicable field and code documented; confirmed development DB inventory completed or explicitly deferred; historical baseline source identified. **No app code or DB writes in this phase.** |
| 2. Programme ILR Configuration | New `backend/ilr_reporting/{models,reference_catalogue,template_service,api}.py`, additive migrations; extend `backend/enrolment_api/urls.py`; extend `frontend/src/pages/users/programme-structure/catalogPage.tsx` with an ILR configuration panel and new focused components | Published template has one programme aim and one or more valid LARS component defaults; year/provider/FM/ProgType restrictions enforced on backend and frontend; publish/version/preview/instantiate idempotent; existing catalogue and signed plans unchanged. |
| 3. Learner Admin and aims | New reporting episode, aim, FAM, HRS, financial, employment projection, audit and QA services/routes; integrate `BoardPage.tsx`, existing `IlrLearnerDetails.tsx`, `Ilr.tsx`, `extendedIlr.ts`, employment-status API; new `frontend/src/pages/users/ilr/` focused components | Existing ILR and Extended ILR answers/signatures remain authoritative; one editable reporting projection; Add/Edit Aim and child rows work for FM36/25; contextual options and backend rules agree; staff corrections invalidate affected QA; learner/aim permissions tested. |
| 4. XML and validation | New `backend/ilr_reporting/{projection,serializer,validators,batch_service}.py`; XSD/release registry; synthetic test fixtures/tests | Individual and full XML use official element order, valid codes/date logic and pinned XSD; programme plus multiple components; complete child history; validation CSV coverage mapped by rule; synthetic XSD/FIS verification; immutable artifact/hash/revision. |
| 5. Provider batch release | Management UI and batch APIs/history; submission-event audit; runbook | Full year-to-date scope reconciles all required prior/closed aims; provider UKPRN and learner refs verified; production-like read-only preview, FIS and manual SLD pilot passed; authorised release approval and response evidence recorded. |

The exact app/module placement can be refined after the read-only development-schema inventory. Avoid adding managed migrations for existing unmanaged `enrolment`/`Learner` tables without explicit schema ownership review. CI should compare model state, migration graph and generated SQL; tests must use synthetic identities, prices and standard codes selected from current LARS rather than the supplied learner export.

**Business decisions at later gates:** provider UKPRN(s) and whether this provider is an HEI reporting prescribed HE via HESA; verified source for legal given/family names; custodians/source files for prior accepted ILR returns; staff role assignment and separation of QA from edit/export; sign-off authority for learner-specific TNP/PMR/RIP and RPL hours; whether provider-specific monitoring fields are used. Their timing is classified in the final readiness table below. The official post-2019 planned/practical/EPA date mapping, FM36/25 initial scope, programme/component model, and lack of `ADP` in current 26/27 AFinType are specification findings, not open business choices.

## Final child-record reconciliation and Phase 1 readiness

The additional Aptem dialog transcription is a **functional observation**, not a code list. The official 2026/27 child-record pages and Provider Support Manual have now been pinned in [the reference manifest](ilr-reference/2026-27/README.md) and reviewed with the validation CSV. The shared `IlrLearningDelivery` has one-to-many `IlrFinancialRecord` and `IlrHoursRecord` children and one-to-many `IlrAimFAM` children. **ACT, LSF and LDM are typed uses of `IlrAimFAM` that serialize to `LearningDeliveryFAM`; a dedicated ACT screen does not require a duplicate ACT reporting table.** Provider monitoring and applicable HE are separate official child entities. Source/evidence links, row revision, correction/retirement status and export membership attach to each reporting child row. This creates learner-specific reporting records without creating a second price or OTJ calculation engine.

| Section and data relationship | Save/export behaviour | Official checks and lifecycle |
|---|---|
| Financial: programme aim → many `AppFinRecord` | Type drives code list; change of type clears incompatible **unsaved** code and requires explicit reselection. A saved/exported record is corrected through audited revision, with prior XML snapshot retained. TNP1/2 are agreed total price records; TNP3/4 are residual price records after relevant change; PMR1/2 are cash payments actually received, PMR3 a reimbursement; RIP1 is an agreed price reduction due to RPL. No ADP record or subsystem. | Official [AFinType](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord/field/AFinType), [TNP](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord/field/AFinType/attribute/TNP), [PMR](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord/field/AFinType/attribute/PMR), [RIP](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord/field/AFinType/attribute/RIP). Reject unassigned TNP5–10/PMR4–10 and invalid type/code pairs ([AFinType_02](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/AFinType_02)). Initial/effective date and amount required; whole pounds excluding VAT. The [manual](https://guidance.submit-learner-data.service.gov.uk/provider-support-manual/article/Recordingapprenticeship-programmes) requires all historical PMRs to remain in the return, new dated TNP rows for renegotiation, and residual-only future prices once residual pricing begins. Current price is derived from latest applicable price state, **not the sum of all historical TNP rows**. |
| Hours: programme aim → up to three `HRSRecord` | FM36 editor offers HRS1, HRS3 and HRS4. Reuse approved RPL and personalised learning-plan calculations as **candidates**, show the calculation/source revision and require authorised confirmation of learner-specific whole hours. HRS1 is post-RPL planned OTJ; HRS4 is removed OTJ hours; HRS3 is delivered OTJ at practical end/early departure. | [HRS entity](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/HRSRecord), [HRSType_18](https://guidance.submit-learner-data.service.gov.uk/26-27/validation-rules/rule/HRSType_18) (one row per hours code), start/status-specific HRS1/HRS3 rules and annual minimum-hours rules. No independent OTJ calculator or modification of approved learning plans. HRS4 does **not** imply RIP1; money reduction needs separate approved price evidence. |
| ACT: programme and applicable English/maths aims → dated `IlrAimFAM` rows | Admin shows a dedicated **Apprenticeship Contract Type Records** panel. Save `LearnDelFAMType=ACT`, `LearnDelFAMCode=1` or `2` and effective dates; one current period per applicable aim, history retained. New FM36 starts follow ACT1; ACT2 remains valid where official historical/change circumstances apply. | [ACT](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryFAM/field/LearnDelFAMType/attribute/ACT) and [manual](https://guidance.submit-learner-data.service.gov.uk/provider-support-manual/article/Recordingapprenticeship-programmes): first date-from equals the aim's learning start; date-to only on a later ACT transition or closed aim with actual end. Prior period ends the day before the next begins; programme and related English/maths ACT codes/periods must reconcile. Do not silently replace an earlier ACT or edit the aim to express a contract transition. |
| Learning Support Funding and Delivery Monitoring → `IlrAimFAM` | Use the same child-row editor pattern, filtered by FAM type. LSF1 has both dates and evidence of support; for FM36 it normally attaches to programme aim, with a controlled transfer to a continuing component after programme closure. LDM allows only published valid codes and at most six per aim. | [LSF](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryFAM/field/LearnDelFAMType/attribute/LSF), [LDM](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryFAM/field/LearnDelFAMType/attribute/LDM), [FAM dates](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryFAM). No duplicate simultaneous LSF claim; LDM code validity and initiative eligibility are year/date contextual. |
| Provider Specified Delivery Monitoring and HE | Provider monitoring is its own optional entity with occurrence and value, max four rows per aim, enabled only for a confirmed provider use. HE is a conditional at-most-one entity on applicable component aims; no empty placeholder. | [Provider monitoring](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/ProviderSpecDeliveryMonitoring), [Delivery HE](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryHE). HE applicability depends on OfS/HESA route, level and LARS; do not attach to a programme aim. |

The [Provider Support Manual](https://guidance.submit-learner-data.service.gov.uk/provider-support-manual/article/Recordingapprenticeship-programmes) explicitly says additional apprenticeship payments are calculated from ILR records and must not appear in `AppFinRecord`. Aptem's observed ADP options and unassigned financial codes are therefore excluded from new 2026/27 records. The manual also distinguishes a renegotiated **total** price from a **residual** price. At implementation, review the official TNP page's opening-price instruction together with the manual's later EPA price example and the applicable AFin validation rules; the exact date/price evidence must drive the learner row. Do not synthesize an assessment price from a catalogue estimate to satisfy a form requirement.

### Shared Add/Edit child-record pattern

```text
Programme aim / Child records                           [Validation] [History]
[Financial] [Hours] [Contract type] [Support] [Monitoring] [Provider] [HE if applicable]

Financial records      [Add]   Empty state: No agreed financial records yet
Type [TNP ▼]  Code [filtered 1/2/3/4 ▼]  Effective/payment date [date]
Amount [whole pounds]  Evidence [agreed contract/receipt]  Source [revision]
Inline: type/code/date/amount rule, prior price context and QA impact

Hours records          [Add]   Empty state: No confirmed hours record yet
Type [HRS]  Code [1/3/4 ▼]  Whole hours [number]
Source [approved plan/RPL revision]  Reconciliation [calculation preview]

Apprenticeship Contract Type Records            [Add]
Code [ACT1/ACT2 ▼]  Date from [date]  Date to [conditional date]
Related programme/English/maths periods [comparison]  Transition warning [inline]

Each saved row: [Edit] [View history] [Remove draft or Correct/Retire reported row]
```

The design uses existing form typography, spacing, modal/table components and focus styles. On small screens, each row becomes a labelled card with its actions visible. Error text is associated with the field; a code reset caused by changing type is announced and requires an explicit choice before save. The API returns the same contextual options and rule errors used by the frontend. Draft rows may be removed with permission. A signed, QA-approved, historically reported or exported row is retired/corrected through an auditable event and replacement where applicable; the original export remains immutable. All child changes invalidate the aim QA revision and enclosing episode readiness.

### Decision gates and exact readiness status

| Gate | Remaining decision or evidence | Blocks |
|---|---|---|
| **Initial synthetic-data implementation** | Explicit approval of this final Phase 1 assessment. FM36/ProgType25, shared aim/child model, official catalogue and reuse boundaries are otherwise settled. | Application implementation only. No provider identity, historical files or live database decision is needed to code and test against synthetic fixtures. |
| **Database migration or connected integration test** | Explicitly identify and approve a **development** database; complete read-only schema/migration inventory and resolve ownership/collisions with unmanaged `enrolment`/`Learner` tables. Confirm whether an existing finance/receipt source exists outside the inspected code, or approve evidence-backed authorised PMR entry. Confirm the signed contract/amendment fields that supply learner training/EPA prices and the approved RPL/plan revision used for HRS proposals. | Applying migrations, backfills, or integration testing against a connected database. Model/API work with isolated synthetic tests can proceed after Phase 1 approval. |
| **Production activation / first complete provider return** | Confirm reporting UKPRN(s), HEI/OfS/HESA route, legal-name authority, provider-specific monitoring use, staff edit/QA/export/submission roles and separation of duties, financial/RPL sign-off owners, and prior accepted 25/26 and any 26/27 returns plus SLD receipts (or documented no-prior-return baseline). Reconcile learner references, aim sequences, continuing/closed aims, payments and year migration. Complete rule-coverage/XSD/FIS checks and controlled manual SLD pilot. | Production provider configuration, live export, and the first full provider return. **Does not block synthetic development.** |

**Readiness assessment:** Phase 1 is ready for approval as an implementation design for Programme ILR Configuration and subsequent synthetic-data development. It is **not** an assertion of live database compatibility or production-return readiness. No development database has been explicitly confirmed, so none was queried. No current ILR XML exporter was found, so there is no application XML to XSD-test yet. No real Aptem learner data has been imported or stored in this repository.

**Sequence after approval:** (1) build the versioned reference-catalogue service and Programme ILR Configuration with published template versions; (2) build idempotent learner episode/aim instantiation and the Admin aim editor around existing ILR/Extended ILR; (3) add FAM/ACT/LSF/LDM, HRS and financial child rows with source review, corrections, QA invalidation and consistent backend/UI rules; (4) add the typed XML projection, individual diagnostic and batch outputs, official XSD/rule validation and immutable batch history; (5) perform confirmed-development-DB integration, historical reconciliation and provider release gates before the first full return. Additive migration files can be prepared during implementation, but **no migration may be applied** until the development database is explicitly confirmed and its read-only preflight is complete.
