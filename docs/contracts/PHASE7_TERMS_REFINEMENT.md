# Phase 7 Terms and declarations refinement

## Employer experience

- The Declarations & Terms section reads the five numbered parts, their headings and full text from the contract's immutable published template version. Each part is expandable. The document version appears in the Terms header and is not an editable form field.
- The published authorised signatory, employer and Terms declarations are displayed before their respective mandatory checkboxes. Optional company logo marketing permission appears in a separate panel only when the published template includes its wording.
- Progress and Continue remain incomplete until the three mandatory declarations are made and the accepted version matches the document version. The signing and final submission controls remain disabled.
- Incomplete or unapproved wording displays an unavailable warning and disables all contractual declaration checkboxes. No optional permission wording is shown without a published template.

## Template and legal gate

- An authorised contract admin can edit the document version, all five part headings and texts, declaration wording and the existing review checklist in a draft. Saved drafts can be previewed, then published as immutable versions after the explicit legal review confirmation and written approval note. Version history displays the exact published parts and declarations.
- Publication rejects a missing/empty part, absent mandatory declaration, unchecked part review, empty version or optional logo permission with empty wording. The existing issue gate also validates the part structure, canonical combined text, approval record and content hash. A former single-text template without five separately stored parts fails closed; its text is displayed to the admin for manual placement into the parts, without inventing missing clauses.
- Contractual acceptance through the isolated HTTP API requires the email-verified invitation and records the accepted template version. A direct draft patch cannot set `terms_accepted=true`. No live signing or submission was enabled.

## Optional data processing consent

The former generic optional data processing consent had no separate specified purpose or approved wording. It is hidden from the employer form, unavailable in new template drafts and rejected on new draft writes. Existing saved answer data is retained for compatibility. Processing needed to administer the contract should be explained through a reviewed privacy notice; any future genuinely optional use needs its own stated purpose and approved wording. Optional logo marketing permission remains separate from contractual acceptance.

## Local review and verification

- Fictional employer Terms UI: `http://127.0.0.1:5173/contract-preview?scenario=approved` (preview OTP `123456`).
- Fictional admin editor: `http://127.0.0.1:5173/contract-admin-preview`, then **Templates**.
- The fictional text is labelled throughout as a UI preview. It is not taken from the incomplete Contract Terms reference or presented as an approved legal template. The browser-only preview has no email, database or signature.
- Screenshots: `screenshots/phase7-terms-{desktop,mobile}.png` and `screenshots/phase7-terms-admin-{desktop,mobile}.png`.
- Verification: 48 contract backend tests, 19 frontend tests, TypeScript type check, targeted ESLint with zero warnings, and isolated PostgreSQL HTTP integration all passed. Browser screenshots were checked at desktop and mobile widths with no page errors or horizontal overflow.

Shared database connections and schema were not changed. No commit, push or deployment was made.
