# Contract Builder dynamic coverage audit

Verified against the marked local PostgreSQL database on 30 November 2026. Canonical draft revision **18**, published version **12** (SHA-256 `76c38687c79e90fc3ecb7ec8738be99209f93162e2221c73b5092e0f2d1a968d`). The published version was not changed.

The draft contains **46/46 catalogue fields**, **2 custom fields** and **6 form sections**. The original Terms remain draft with missing clause 17.1 text and clauses 18-20. The separate published fixture used for testing contains conspicuously fictional legal wording; it is not the canonical template.

## Field-by-field editing capability matrix

| Form section | Field key | Type | Source / answer policy | Required | Visibility | PDF | Options |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Employer & organisation | `representative.name` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `representative.email` | email | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `representative.phone` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `representative.position` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.name` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.address_1` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.address_2` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.city` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.county` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.postcode` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.company_registration_number` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.size` | integer | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.levy_status` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Employer & organisation | `organisation.agreement_type` | text | Editable contract answer | Locked | Locked | Locked | Titles + descriptions; codes locked |
| Employer & organisation | `organisation.agreement_expires_at` | date | Editable contract answer | Locked | Locked | Locked | n/a |
| Learner details | `learner.name` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Learner details | `learner.email` | email | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Learner details | `learner.phone` | text | Prefilled if present; correction only | Locked | Locked | Locked | n/a |
| Fictional dynamic builder QA | `custom.52b8d70d81aa4eba8f35f39bfcea5b50` | radio | Custom contract answer | Editable | Editable | Editable | Titles, descriptions, choices |
| Fictional dynamic builder QA | `custom.42443777a9544df5887f4660b1ecfd06` | text | Custom contract answer; condition organisation.agreement_type = fixed | Editable | Editable | Editable | n/a |
| Programme & Funding | `programme.title` | text | Read-only derived/system | Locked | Locked | Locked | n/a |
| Programme & Funding | `programme.planned_start_date` | date | Read-only derived/system | Locked | Locked | Locked | n/a |
| Programme & Funding | `programme.planned_end_date` | date | Read-only derived/system | Locked | Locked | Locked | n/a |
| Programme & Funding | `programme.duration_months` | integer | Read-only derived/system | Locked | Locked | Locked | n/a |
| Programme & Funding | `programme.total_cost` | text | Read-only derived/system | Locked | Locked | Locked | n/a |
| Programme & Funding | `funding.option` | select | Editable funding route; checked against levy status | Locked | Locked | Locked | Titles + descriptions; codes locked |
| Programme & Funding | `programme.programme_ref` | text | Prefilled if present; correction only; hidden from employer/PDF | Locked | Locked | Locked | n/a |
| Programme & Funding | `programme.schedule` | object | Read-only derived/system; hidden from employer/PDF | Locked | Locked | Locked | n/a |
| Programme & Funding | `programme.schedule_version` | integer | Read-only derived/system; hidden from employer/PDF | Locked | Locked | Locked | n/a |
| Programme & Funding | `programme.delivery_model` | text | Editable contract answer; hidden from employer/PDF | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `functional_skills.english` | bool | Editable contract answer | Editable | Editable | Editable | n/a |
| Line Manager & preferences | `functional_skills.maths` | bool | Editable contract answer | Editable | Editable | Editable | n/a |
| Line Manager & preferences | `functional_skills.preferences` | text | Editable contract answer | Editable | Editable | Editable | n/a |
| Line Manager & preferences | `functional_skills.opt_in` | bool | Editable contract answer | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `line_manager.same_as_representative` | bool | Editable contract answer | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `line_manager.first_name` | text | Editable contract answer | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `line_manager.surname` | text | Editable contract answer | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `line_manager.name` | text | Read-only derived/system | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `line_manager.email` | email | Editable contract answer | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `line_manager.phone` | text | Editable contract answer | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `line_manager.confirmed` | bool | Editable contract answer | Locked | Locked | Locked | n/a |
| Line Manager & preferences | `line_manager.change_reviewed` | bool | Read-only derived/system | Locked | Locked | Locked | n/a |
| Declarations & terms | `representative.authority_declared` | bool | Editable contract answer | Locked | Locked | Locked | n/a |
| Declarations & terms | `declarations.employer` | bool | Editable contract answer | Locked | Locked | Locked | n/a |
| Declarations & terms | `declarations.logo_consent` | bool | Editable contract answer | Locked | Editable | Locked | n/a |
| Declarations & terms | `declarations.data_processing_consent` | bool | Inactive pending defined purpose and wording; hidden from employer/PDF | Locked | Locked | Locked | n/a |
| Declarations & terms | `declarations.terms_accepted` | bool | Editable contract answer | Locked | Locked | Locked | n/a |
| Declarations & terms | `declarations.terms_version` | text | Document metadata; never an input; hidden from employer/PDF | Locked | Locked | Locked | n/a |

All 48 field labels, descriptions and ordering are editable at presentation level. Native keys, data mappings, answer types, and mandatory validation remain fixed. Custom answer kinds: text, number, date, email, phone, checkbox, dropdown and radio. Headline, description and divider are display-only elements. Custom fields and sections support duplication/deletion; core sections cannot be removed.

## Form, Builder and PDF reconciliation

- **Employer/organisation:** representative and organisation fields are in the catalogue and PDF. A blank Company Registration Number caused the earlier `local-programme-structure-issued-a1bf5297.pdf` omission; it was not a missing field mapping. New PDFs state "Not provided / not applicable" when blank, and show the value when supplied. No master-data CRN column was added.
- **Programme/funding:** the five approved values remain sourced from Programme Structure and the assigned cohort. The published snapshot supplies exact dates, duration and indicative total cost; the form/PDF show Month YYYY and hide programme reference, schedule version, delivery model and detailed breakdown. Funding codes stay fixed while titles/descriptions are editable. Known levy status and selected route conflicts block issuance; levy transfer remains a distinct choice.
- **Line Manager/Functional Skills:** PDF shows manager name, email and phone. Self nomination uses the representative's verified contact values. English/Maths show explicit Yes/No when Functional Skills are opted into; subject fields disappear when opted out. Manager replacement still needs controlled review.
- **Declarations:** each applicable wording from `contractDeclarations` is followed immediately by its recorded answer in the PDF. Employer authority, employer declaration and terms acceptance remain mandatory. Logo permission remains optional. The undefined data-processing consent remains inactive. Funding-specific legal obligations remain in the five pinned Terms parts; there is no separate approved route-specific funding declaration in the current field catalogue.
- **Terms/signatures:** original five-part wording, per-part acceptance and both signature components are separate from custom form sections. Signature party, signatory identity, document binding and evidence remain locked. Draft legal text is still incomplete and cannot publish/sign. Signing evidence, version binding and BKSB gate are unchanged.
- **Versioning:** JSON form layout extends the existing TemplateDraft/TemplateVersion content; no new tables, backfills or connection changes. Existing published/issued versions remain pinned. The isolated fictional issued PDF used a separate synthetic version based on this form layout.

## Isolated verification

- Admin route: `http://localhost:3001/users/contracts`, Contract Builder tab. Draft revision 18 saved/reopened; original legal parts and canonical published hash unchanged.
- Fictional employer journey: custom radio and text answers auto-saved, restored in a new browser context after OTP re-verification, then issued through local HTTP APIs.
- Fictional issued contract `09f7589d-408d-4a48-993a-48fc7341aeff`, issue `791b5ad4-b360-404e-a3a0-2565f9e11db9`, PDF SHA-256 `35a77da5ef104887b7a157b76c3f1005d8a7da263b1a39cd5a009c5bba22f433`. PDF contains the versioned labels, custom answers, selected funding wording and fictional legal text.
- Screenshots: `screenshots/dynamic-builder-populated.png`, `screenshots/dynamic-builder-employer-form.png`, `screenshots/dynamic-builder-fictional-employer.png`, `screenshots/dynamic-builder-fictional-resumed.png`, `screenshots/dynamic-builder-issued-pdf-page.png`.
- The live PDF preview now renders pages inside the Builder with PDF.js, including fit-to-width, page navigation and zoom. `screenshots/dynamic-builder-pdf-preview.png` shows the actual rendered preview; `screenshots/dynamic-builder-issued-pdf-page.png` is independently rendered from the HTTP-issued PDF for content review. The full-screen action remains available in the Admin Portal.

- Regression checks: 77 backend contract tests passed; 30 targeted frontend tests passed; TypeScript and scoped ESLint passed. Isolated Phase 8 and Phase 9 PostgreSQL integration scripts both returned PASS.
