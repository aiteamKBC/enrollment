# Contract of Services — unapproved Revision 4 integration

Revision 4 is an append-only successor to the seven-section Revision 3 draft. It remains unapproved and unpublished. Historical draft revisions and issued documents retain their immutable content. The Contract Builder compares revisions independently of published versions and rejects stale saves.

## Employer form and PDF

The seven steps remain: Agreement & Parties; Apprenticeship Programme & Modules; Funding Arrangement & Eligibility; Line Manager & Functional Skills; Employer Responsibilities; Terms, Privacy & Declarations; Review & Sign.

The employer agreement introduction is retained. Programme level remains mapped but is not repeated when the programme title already includes it. Content, duration and price are presented as indicative until Initial Assessment and Recognition of Prior Learning. A distinct mandatory answer records that the Apprenticeship Standard content and proposed training sequence were shared; it does not replace programme acceptance.

Levy, Non-Levy and Levy Transfer remain distinct funding arrangements. Levy Transfer alone asks for the sending employer and subsidy declaration. All seven eligibility criteria and their collective confirmation remain visible. Line Manager details stay together in the PDF. The original Functional Skills explanation is retained for review. Mandatory declarations, each applicable Terms Part acceptance and optional marketing and logo consents are separate. Employer and KBC signatures produce separate evidence; KBC countersigning does not change the employer-signing prerequisite for Initial Assessment.

## Legal approval remains blocked

The draft contains recovered source wording that requires legal transcription and cross-reference review. Its `legalStatus` stays `draft`, and Part 5 is not marked complete. No legal terms are approved or published by this code integration. The two agreement expiry choices require review against the existing commencement, duration and termination clauses. Historical funding rates, thresholds, privacy wording and a possible typo in the marketing withdrawal address also require verification by the authorised legal or funding owner. Do not infer approval from an available source PDF, a fictional preview or an uploaded external PDF.

## Data ownership and freeze

Learner details come from the learner record; Organisation and designated representative details come from their master records; programme and cohort data come from Programme Structure and Your Modules. Eligibility Application linkage is optional. Line Manager answers are supplied in the employer workflow. Unissued drafts refresh from verified master data; issued snapshots and signed artifacts remain frozen. Missing master data is reported as actionable readiness information and blocks invitation or issuance as appropriate.

## Integration order

The additive `backend/enrolment_api/contracts/draft_revision_schema.sql` is required before the revision-history backend is started in an environment without it. Apply it through that environment's separately approved schema rollout with a verified recovery point and Contract Builder writes paused. The guarded baseline backfill command preserves the pre-existing draft revision. Do not run unrelated migrations or infer that this Git commit applies a database change.

Automated contract, revision-history, readiness, BKSB and React form tests cover the new fields and gates. Fictional PDFs, screenshots, live database snapshots, original legal reference files and one-off database scripts are deliberately excluded from the repository commit.
