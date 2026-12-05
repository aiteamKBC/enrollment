# Contract of Services — Phase 4 review

This is a backend foundation for a preliminary agreement before Initial Assessment. The supplied [Contract Terms](reference/Contract%20Terms.md) are incomplete reference material. The personally identifying Employer Agreement PDF in `reference/` is locally reviewed and ignored by Git. No legal template has been approved or published here, and no schema was applied to the shared database.

## Reference findings

The eight-page form contains employer representative and authority details (page 1), organisation/CRN/size/levy/expiry fields (page 2), fixed or multiple programme choice (page 3), a programme schedule and delivery model (page 4), learner details and Functional Skills preference (page 5), line manager and terms acceptance (pages 6–7), and the representative signature (page 8). The PDF's completed personal information and signature are deliberately omitted from this report and fixtures.

The reference is not safe to issue as a preliminary contract. Parts 1, 2 and 4 in the Markdown are outlines, not verbatim approved clauses. Part 5 is missing the full clauses 16–20. The form's fixed price/face-value acceptance conflicts with deferring individual price and RPL decisions until after Initial Assessment. The form and Terms contain different contribution descriptions; no funding rule has been encoded from either. The reference also describes a multiple-programme agreement and up to ten learners, while the current contract foundation deliberately scopes one learner/programme. Business and legal reviewers must decide the final preliminary wording, CRN applicability, expiry policy, programme schedule and delivery commitment, Functional Skills wording, the multiple-programme path, privacy/marketing consent wording, and whether provider countersignature is mandatory.

## Field catalogue and validation

The executable catalogue is [`catalogue.py`](../../backend/enrolment_api/contracts/catalogue.py). `correction` means an approved request is required to change a sourced identity field; `confirm` means the contract value can be accepted or corrected without changing master data; `editable` means a direct contract answer; `system` means supplied by a trusted service only. A blank field stays blank in the prefill.

| Section | Fields and mode | Issue rule or condition |
| --- | --- | --- |
| Representative | `name`, `email` correction; `phone`, `position` confirm; `authority_declared` editable | Name, email, authority and verified invitation email required. Phone is retained when supplied. The representative remains an organisation contact. |
| Organisation | `name`, `company_registration_number` correction; `address_1`, `address_2`, `city`, `county`, `postcode`, `size`, `levy_status` confirm; `agreement_type`, `agreement_expires_at` editable | Name, first address line, city, postcode, size, levy, type and expiry required. `fixed` is the supported issue type. The CRN is contract-only after approval because no reviewed canonical organisation column exists; applicability needs business decision. |
| Learner | `name`, `email` correction; `phone` confirm | Name, email and phone required; no unrelated profile data is projected. |
| Programme | `programme_ref` correction; `title` confirm; `schedule`, `schedule_version` system; `delivery_model` editable | Reference and delivery model required. A schedule is prefilled only for an exact matching published cohort. A missing schedule is not guessed. Multiple programme issuance needs a separate business design. |
| Functional Skills | `opt_in`, `english`, `maths`, `preferences` editable | Explicit opt-in/out required; if opted in, at least English or Maths must be identified. No funding eligibility or exemption rule is inferred. |
| Line Manager | `same_as_representative`, `confirmed` editable; `first_name`, `surname`, `name`, `email`, `phone` confirm; `change_reviewed` system | Existing manager can be confirmed or replaced. New nominee needs first name, surname, work email and phone. Self nomination uses the verified representative. Learner email cannot be the nominee. A replacement of an existing assignment needs admin review tied to the exact draft revision. |
| Declarations | `employer`, `terms_accepted`, `logo_consent`, `data_processing_consent` editable; `terms_version` system | Employer declaration and acceptance of the exact approved terms version required. Consent wording requires legal review; optional consent is never inferred. |
| Signature configuration | `provider_signature_required` on Contract; signature evidence on ContractSignature | Employer signature requires verified invitation and authority; provider signature is configurable. Both bind to the exact issued PDF hash. |

The approval gate requires a `TemplateVersion` for `contract-of-services` with `legalStatus=approved`, nonempty full `termsText`, `termsVersion`, all five `completeParts`, legal reviewer and date, approval note, and a matching content hash. These values are a validation contract for future approved content, not a claim that the supplied text is approved. `record_terms_acceptance` binds the signatory to that version. `build_issue_snapshot` freezes the exact template content, terms/answer hashes, signatory identity and programme for the later PDF renderer. Issuance and signing check the snapshot against the approved version and draft. A later edit to the global template or draft cannot silently change an issued document. The database trigger in the Phase 3 schema prevents editing issued answers.

## Field-by-field prefill priority

| Contract field(s) | Priority, highest first |
| --- | --- |
| `organisation.name` | Linked `Organisations.name` only. |
| `organisation.address_1`, `address_2`, `city`, `county`, `postcode` | Linked `Organisations` fields, then accepted linked Eligibility employer address fields if the application's employer name matches the linked organisation. |
| `organisation.size`, `levy_status` | Linked `Organisations.approx_no_of_employees`, `levy_status` only. |
| `organisation.company_registration_number`, `agreement_type`, `agreement_expires_at` | No verified prefill; remain blank until reviewed or entered. |
| `representative.name`, `email` | Linked organisation contact fields, then accepted linked Eligibility representative fields only when employer names match. |
| `representative.phone`, `position` | Linked organisation contact telephone and role only. |
| `learner.name`, `email`, `phone` | Current learner `username`, `email`, `phone_number`, then linked accepted Eligibility applicant values. Current profile wins on conflict. |
| `programme.programme_ref` | Confirmed Programme Suitability selection, then accepted linked Eligibility `programme`, then learner `target_programme`, then learner `programme`. Display names are converted only through the project's explicit code/title catalogue; unknown names remain blank. An unconfirmed assessment never wins. |
| `programme.title` | Exact programme identifier match in the learner's published Programme Structure. |
| `programme.schedule`, `schedule_version` | Exact unique match of learner's saved cohort name to a cohort in the published programme; published layout version. Otherwise blank. |
| `programme.delivery_model` | No verified source; remain blank. |
| `line_manager.first_name`, `surname`, `name`, `email`, `phone` | Active verified ManagerAssignment's Employer record, then linked legacy `learner.employer_id` Employer only if that person is linked to the same organisation. |
| Functional Skills, declarations, self nomination | No prefill; explicit answers required. |

For each populated field, `draft_source.fields` stores field key, value, entity/field/record ID, timestamp, confirmation status and correction requirement. Conflicting sources are recorded separately. Current learner and linked organisation values win over older Eligibility values. An Eligibility employer with a different name cannot supply company or representative data; an incomplete organisation contact cannot be mixed with a different Eligibility representative. Company/contact identity conflicts require an admin review tied to the current draft revision. Saved contract edits preserve the original prefill value and do not update source tables. Approved identity corrections preserve original/proposed values, admin decision and source revision; concurrent master changes are detected. A legal-employer or scoped-programme change requires cancellation and a replacement draft after staff review, so the existing scope is never silently reassigned. The representative's source relationship is recorded as the organisation ID and, if used, accepted Eligibility application ID. Draft preparation creates no account, membership or invitation. Submission provisions only the nominated manager and reuses an existing account where safe.

## Fictional draft example

```json
{
  "answers": {
    "organisation": {"name": "Example Ltd", "address_1": "1 Example Street", "city": "London", "postcode": "E1 1AA", "size": 12, "levy_status": "Non Levy"},
    "representative": {"name": "Rita Rep", "email": "rita@example.test", "phone": "020 0000 0000"},
    "learner": {"name": "Alex Learner", "email": "alex@example.test", "phone": "07000 000000"},
    "programme": {"programme_ref": "ME_L4", "title": "Marketing Executive Level 4"},
    "line_manager": {"first_name": "Mina", "surname": "Manager", "email": "mina@example.test", "phone": "07000 000001"}
  },
  "source": {
    "fields": {
      "representative.email": {"field_key": "representative.email", "value": "rita@example.test", "source_entity": "organisation_contact", "source_field": "contact_email", "source_record_id": "31", "prefilled_at": "2026-11-29T12:00:00+00:00", "requirement": "correction", "confirmation_status": "not_applicable", "correction_required": true}
    }
  }
}
```

The example is intentionally incomplete: agreement type, expiry, delivery model, Functional Skills decision, declarations, verified invitation and approved legal text are still needed before issue.

## Verification and database plan

`backend/.venv/Scripts/python.exe tools/run_backend_checks.py enrolment_api.contracts.tests enrolment_api.contracts.test_phase4` passed 22 isolated tests. Phase 4 adds no database table, column or constraint. The Phase 3 review-only SQL no longer proposes a CRN column. No schema was applied, no backfill ran, no user endpoint or frontend was enabled, and the PDF remains ignored by Git.
