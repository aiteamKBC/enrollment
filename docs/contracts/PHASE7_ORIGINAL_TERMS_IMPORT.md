# Phase 7 original Terms source import

The available original text in `reference/Contract Terms - Original Text.md` was imported into an **unapproved** versioned template draft in the marked local Phase 7 PostgreSQL database. The import is reproducible with `tools/import_contract_original_terms.py --save-isolated-draft`; the script refuses any target other than the marked isolated database. It also generates `frontend/src/features/contracts/originalTerms.generated.json` for the browser-only preview.

Source SHA-256: `2c4bbaa3e65fe586c3c133ccc97eae1f808bd40aa1ce15bff811fe9e21b7ff41`. Draft document version: `ORIGINAL-SOURCE-INCOMPLETE-2c4bbaa3e65f`. The five part bodies and six original form statements were copied as exact text substrings from the supplied Markdown. Editorial source notes were excluded from contractual part bodies and recorded as incomplete status. The frontend formats Markdown headings, emphasis and the supplied hyperlink for reading; the stored wording is unchanged.

Part 5 ends during clause 17.1. The remainder of 17.1, further subclauses of 17, and clauses 18–20 are missing. `completeParts` therefore contains only 1–4, and `missingClauses` records the three gaps. The template stays a draft. Both the admin publish control and the backend publication gate reject it. Final signing and submission remain disabled. Older synthetic template versions in the isolated test database were left untouched; they are test fixtures, not approval of this source draft.

The original authorised signatory declaration, employer Terms statement, acceptance statement and company logo statement are displayed from the imported draft. The acceptance statement is shown with each part and on the disabled acceptance control. The original marketing and data processing statements are preserved in template source metadata and shown in admin review as **source only**; no new marketing or data processing consent has been enabled.

Local review:

- Employer preview: `http://127.0.0.1:5173/contract-preview?scenario=original`, code `123456`.
- Admin preview: `http://127.0.0.1:5173/contract-admin-preview`, then **Templates**.
- Screenshots: `screenshots/phase7-original-terms-{desktop,mobile}.png` and `screenshots/phase7-original-admin-{desktop,mobile}.png`.

Verification included a source hash and exact-text comparison, 49 backend contract tests, 20 frontend contract tests, TypeScript, targeted ESLint, a rejected isolated publication attempt with the draft preserved, and desktop/mobile browser checks. No shared database, schema, deployment or repository history was changed.
