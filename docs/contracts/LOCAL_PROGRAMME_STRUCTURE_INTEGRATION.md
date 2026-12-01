# Local Programme Structure integration

## Isolated target and schema

This verification used only the marked `contract-phase7-pg` PostgreSQL container, reached through `127.0.0.1:55477` as database `contract_phase7_isolated` and user `contract_phase7_owner`. Both Django database aliases resolved to that database. The shared connection settings were not changed.

The existing `programme_suitability` migration chain through `0019` was applied to this isolated database after reviewing the plan and dependencies. Before migration, `0001`–`0006` were applied and `0007`–`0019` were pending. The catalogue and LMS schema readiness checks now pass. Migrations `0020`–`0022` are separate Skills Radar screening changes and remain unapplied. No duplicate tables or business backfill were created. `PROGRAMME_STRUCTURE_PUBLISHING_ENABLED` is enabled only in `settings_contract_phase10.py`.

The existing wizard layout versions 1–3 remain unchanged. Version **4** is the published local layout. It contains the normal onboarding steps, `programmeModules`, `skillsRadarCatalogues`, and a `programmeStructure` snapshot for all four supported programme references. The `ME_L4` row is linked to the actual Catalogue programme UUID `8ce7d7ea-0211-43ea-92fc-7b76e7c7762a` and cohort `Feb 2027`. Publishing used the existing draft, preview, and publish HTTP endpoints.

## Test records and source rules

The fictional Catalogue programme is **Marketing Executive Level 4** (`PROG-ME-L4`, now Active), with cohort **Feb 2027** (`d01bb991-6ca0-4dc7-adb3-2220fec0fe36`). Staff entered 1 February 2027, 18 training months, and a 3 month EPA period in the normal Programme Structure page. The calculated inclusive apprenticeship end is **31 October 2028**, and the contract duration is **21 months**. The Catalogue price was initially **£12,000**, then changed through the same interface to **£12,500** for the immutability check. The EPA cost field (£1,000) is part of the Catalogue price breakdown; it does not appear as an additional contract price.

For new contracts, the pinned published `programmeStructure` snapshot supplies the programme title, assigned cohort, dates, duration, and schedule. The existing Catalogue programme supplies the total cost. The Catalogue ID in the snapshot identifies the exact programme; title comparison tolerates punctuation but rejects a different programme. The cohort lookup is scoped to that programme and requires a matching name and start date. If published and Catalogue cohort dates or month duration disagree, the draft is flagged for staff review and issuance is blocked. Missing values remain empty and require staff review. A published date or duration takes precedence over the Catalogue value when they agree; Catalogue values fill only missing published values. The selected funding option is a versioned contract answer, not a Catalogue price.

Duration is the whole apprenticeship period, **training months + EPA months** when EPA is recorded in months. The system keeps exact dates internally and shows `Month YYYY` in the employer form and PDF. For legacy EPA periods recorded in weeks or days, the contract does not infer an exact month duration from a numeric EPA count; a published exact duration or staff resolution is needed. No pricing table was added to the contract module.

The four supported references (`ME_L4`, `MM_L6`, `APM_L4`, `PCP_L6`) are resolved from the published programme identity and Catalogue ID or deterministic Catalogue code. There is no four-entry Contract pricing map. Only `ME_L4` has complete fictional cost and cohort data in this local fixture. A different programme needs its own Catalogue programme, cohort, and published identity before a complete contract can be issued.

## Verified journey

The normal Admin Portal created learner **Avery Structure 536888ee Example** (learner 322), assigned `ME_L4` and `Feb 2027`, and created contract `69863e40-a1c8-4418-afbf-861b3fb644e4` with the isolated fictional legal test template. An actual secure invitation and OTP session opened the employer form. The five read-only programme values were populated automatically, and Levy Employer, Non-Levy Employer, and Levy Transfer each persisted after reload. The last selected option was Levy Transfer. No real email was sent.

The draft PDF was retrieved through `GET /enrolment_api/contracts/admin/<id>/pdf/?kind=draft` and contained the same five values and selected funding option. After completing the remaining fictional declarations, an actual `POST /enrolment_api/contracts/admin/<id>/issue/` issued the unsigned PDF. Its SHA-256 was `94e77413699da0b5274ea9384e7f192dbe30abd7af86bb0a97dbb2e0f75dd12b`. The issued document remains awaiting employer signature; no real signature was made.

Staff then changed the Catalogue cost to £12,500. New fictional contract `39122a71-f502-4cd6-bc97-2d190497a279` automatically received £12,500. The previously issued PDF still had exactly the same bytes and SHA-256, including its original £12,000 price. The new draft PDF is separately available for comparison. The original incomplete legal draft remains unapproved. The only issued document here uses explicitly labelled synthetic legal content.

A second complete browser journey used learner **339** and contract `a1bf5297-bcc2-4757-8e2a-f546d531f7d7` at the current £12,500 price. The employer verified the invitation, confirmed all three information sections, selected all three funding options in turn, nominated themselves as manager, made the mandatory declarations and accepted the fictional approved terms **through the actual employer UI**. The real Admin issue endpoint then created unsigned issue `d59d9fd7-2a1d-42e8-910f-7355565b0dd9`. The PDF includes all five programme values and Levy Transfer; its SHA-256 is `172efa7858af8790d01cbd68732cef1037ac95921c6cbd677fc0ed465a4c3d1c`. The contract is awaiting employer signature. No representative account was created before signing.

This browser run exposed and fixed a section-confirmation defect: setting the authorised signatory declaration in Terms invalidated the previously confirmed Employer information section. A backend regression test now checks that changing the declaration preserves the information confirmation, while changing an actual employer section answer still invalidates it.

## Local run and manual review

From the repository root, first verify the named container with `docker ps --filter name=contract-phase7-pg`. If it is stopped, verify its identity before starting it. In one PowerShell terminal run:

```powershell
$env:FRONTEND_URL='http://localhost:3001'
.\backend\.venv\Scripts\python.exe backend\manage.py runserver 127.0.0.1:8000 --settings=enrollment_service.settings_contract_phase10 --noreload
```

In another terminal run:

```powershell
$env:VITE_API_TARGET='http://127.0.0.1:8000'
$env:VITE_CONTRACTS_ENABLED='1'
$env:VITE_CONTRACT_SIGNING_ENABLED='1'
Remove-Item Env:VITE_CONTRACT_PREVIEW -ErrorAction SilentlyContinue
Set-Location frontend
.\node_modules\.bin\vite.cmd --host localhost --port 3001 --strictPort
```

The normal login is `http://localhost:3001/login`. Run `.\backend\.venv\Scripts\python.exe tools\seed_contract_phase7_demo_admin.py` to create a fictional local staff login and read its one-time output privately. Review `http://localhost:3001/users/programme-structure`, then [the original issued test contract](http://localhost:3001/users/contracts?contractId=69863e40-a1c8-4418-afbf-861b3fb644e4), [the new-price draft](http://localhost:3001/users/contracts?contractId=39122a71-f502-4cd6-bc97-2d190497a279), and [the full UI issued test contract](http://localhost:3001/users/contracts?contractId=a1bf5297-bcc2-4757-8e2a-f546d531f7d7). To repeat the employer journey, create a fresh fictional learner in the normal application, assign `ME_L4` and `Feb 2027`, create a contract with the isolated fictional test template, and generate an invitation from Admin Contracts. The isolated OTP is `123456`; invitation tokens are single use and subject to rate limits. New contracts now show £12,500.

## Evidence and checks

- [Programme cost in the normal editor](screenshots/local-programme-structure-current-cost.png), [active Catalogue programme](screenshots/local-programme-structure-active.png), [cohort dates and duration](screenshots/local-programme-structure-cohort-saved.png), [published snapshot](screenshots/local-programme-structure-published-detail.png).
- [Employer form](screenshots/local-programme-structure-employer-contract.png), [funding saved](screenshots/local-programme-structure-funding-saved.png), [issued PDF programme page at £12,000](screenshots/local-programme-structure-issued-pdf.png), [issued PDF page after full UI journey at £12,500](screenshots/local-programme-structure-full-ui-issued-pdf.png), [issued Admin overview](screenshots/local-programme-structure-issued-overview.png).
- [Original issued unsigned PDF](preview/local-programme-structure-issued-unsigned.pdf), [new-price draft PDF](preview/local-programme-structure-draft-39122a71.pdf), [new-price issued PDF after full UI journey](preview/local-programme-structure-issued-a1bf5297.pdf).
- Backend contract suite: **72 passed**. Frontend targeted suite: **59 passed** across three files. TypeScript `tsc --noEmit`: passed. Isolated PostgreSQL Phase 8 and Phase 9 integration scripts: passed, including immutable PDF, signing, account provisioning, and BKSB gating. `git diff --check`: passed.

The approved fictional draft preview is now labelled `DRAFT PREVIEW - NOT ISSUED OR SIGNABLE`. The incomplete original legal source retains its separate unapproved warning and cannot be issued.

No shared database, connection string, original legal approval, real email delivery, commit, push, or deployment was changed.
