# Progress

Source of truth for build status. Update at the end of every task. Phases from `docs/PROMPT.md`.

| Phase | Status | Notes |
|---|---|---|
| 0. Foundation | done (merged PR #1); Docker run pending in CI | `make check` and `make e2e` green locally; Docker exit gate (`docker compose up` shows a working login) not run: no Docker on the build machine, first run is the CI `docker` job |
| 1. Domain core + schema | done; merged to main (PR #3) | backend 1290 tests (396 domain), all passing; ADR 0006; follow-ups below |
| 2. Patients and visits | done on `wave/a` (merged from `feat/a-patients`); merged to main (PR #4) | FEATURES 0.9, 1.1-1.6, 1.8, 2.1-2.7 |
| 3. Doctor and orders | done on `wave/a` (merged from `feat/a-clinic`); merged to main (PR #4) | FEATURES 3.1-3.9, 4.1, 4.2 (4.3, 4.5 as services); follow-ups below |
| 4. Billing, payments, shifts | done on `wave/a` (merged from `feat/a-cashier`); merged to main (PR #4) | FEATURES 0.10 (invoice, receipt, shift report), 4.4, 5.3, 5.4, 5.6, 5.8-5.11, 6.1-6.9, 7.1-7.6; follow-ups below |
| 5. Pharmacy, lab, procedures | done on `wave/b` (merged from `feat/b-pharmacy`, `feat/b-lab`, `feat/b-nursing`); merged to main (PR #5) | FEATURES 5.12, 8.1-8.10 (pharmacy); 9.1-9.8 (lab, ADR 0010); 3.4 for nurses, 10.1-10.3, 10.5 (nursing and procedures, ADR 0011); follow-ups below |
| 6. Claims, reports, admin, ops | done: admin on `wave/a` (from `feat/a-admin`) and claims on `wave/b` (from `feat/b-claims`), both on main; reports and ops on `wave/c` (from `feat/c-reports`, `feat/c-ops`), merged to main (PR #7) | FEATURES 0.1-0.3, 5.2, 5.5, 11.1, 13.1-13.3 (admin); 11.2-11.7 (claims, ADR 0012); 4.5, 12.1-12.11 (reports and dashboard, ADR 0013); 1.8 wizard, 8.13, 0.13, 13.8-13.10, audit viewer (ops, ADR 0014); follow-ups below |
| 7. Patient portal | done on `wave/c` (merged from `feat/c-portal`); merged to main (PR #7) | FEATURES 15.1, 15.2, 9.4 visible to the patient (ADR 0016); follow-ups below |
| 8. Hardening and handover | done; merged to main (PR #8, `9cc3e6d`), then UI and portal PRs #9-#15 | follow-ups (ADRs 0018, 0019), docs and operations (ADR 0020), cycle (ADR 0017: demo dataset, full-cycle and restart e2e, e2e fixture server) and polish (ADRs 0021, 0022) all on main; pre-trial fixes from the October 2026 inspection in progress (below) |
| Public site work order (`docs/PUBLIC-SITE-PLAN.md`) | **complete**: Phases 0-6 merged (PRs #24-#31 and the Phase 6 PR) | center website, online and guest booking with reception approval, patient tracking, LAN edge and handover docs; as built in ADRs 0028 and 0029 |
| Market gaps work order (`docs/MARKET-GAPS-PLAN.md`) | **complete**: G1 to G8 done (PRs #40-#48 and the G8 PR) | G1 price change effective now, stale totals refused at approval (ADR 0031). G2 cost against price, below-cost warnings, target markup and suggested prices, gross margin report (ADR 0032); G6 reuses `pharmacy.costing.cost_of_goods`. G3 confirmed money before performing, per service kind, off by default (ADR 0033). G4 bank statement import and matching (ADR 0034), confirming through `payments.services.confirm_transfer`; not yet tried on a real bank's file. G5 doctor fee share and monthly statements, off until a rule exists (ADR 0035). G6 supplier accounts, expenses and payment vouchers, paying doctor statements, operating result (ADR 0036): supplier accounts are off until a manager starts them and never count earlier receipts. G7 batches on hold with a recall list, and the temperature log (ADR 0037). G8 refund by bank transfer (ADR 0038): `payments.refund_transfers`, sent through `payments.money_out`, a named recipient, one sender at a time, returned transfers reversed today |

## Phase 0 checklist

- [x] Repo layout per ARCHITECTURE 1; Makefile targets per ARCHITECTURE 2; per-worktree DB names and ports (`scripts/`)
- [x] Backend: settings from env, `domain/` (money, splits, lockout, numbering, permissions) with Hypothesis tests
- [x] Backend: custom User, 11 roles, permission registry + override matrix, CenterProfile/Policy, numbering, audit (pghistory)
- [x] Auth API (csrf, login with lockout, logout, me, preferences, change-password) and `/api/ops/health` (ADR 0004)
- [x] `export_openapi` (committed `frontend/openapi.json`), `seed_e2e`
- [x] Frontend: tokens and three themes (AA contrast test), bundled fonts, ar/en + RTL, typed API client from OpenAPI
- [x] Frontend: shared components (ARCHITECTURE 5.4), app shell, login, forced password change, dashboard, `/design`,
      module placeholders, portal, 404; SPA administration at `/administration` (ADR 0002)
- [x] E2E harness: `make e2e` resets `e2e_hospital_<hash>`, seeds, starts both servers, runs auth, offline and the
      responsive matrix (every route x 3 viewports x 3 themes x 2 languages) with screenshots
- [x] Infra: Dockerfiles, compose, Caddyfile, backup/restore, update with rollback, CI workflow, runbooks, device agent
- [ ] Docker images built and compose stack run (CI `docker` job; not possible on the build machine)
- [ ] shellcheck run (CI `infra` job; not installed on the build machine)

## Phase 1 checklist

- [x] `backend/domain/`: service-line state machine, pricing versions, coverage splits, invoice and
      credit-note positions, allocation and patient credit, shifts, payment verification, ledger
      postings (11 accounts incl. `CASH_SAFE`), claims, stock (units, FEFO, moves), lab ranges and
      result versions; Hypothesis property tests for the seven invariants
- [x] Full schema for every app with migrations, pghistory audit and database guards (`line_guard`,
      `dispense_line_eligible`, `claim_line_guard`, `version_guard`, frozen/append-only triggers,
      `shift_must_be_open`, deferred journal balance, `truncate_guard` on 22 tables)
- [x] Services: orders, billing, payments (shifts, handovers, refunds, frozen shift report), ledger,
      claims, pharmacy, lab, catalog, patients, visits, clinical; one router per module
- [x] Adversarial review: 54 reported issues, 49 confirmed and fixed with regression tests
- [x] ADR 0006 (Phase 1 money and stock rules); ARCHITECTURE 4.4-4.9 updated to the implementation
- [x] Merged to main (PR #3)

## Follow-ups (from ADR 0006 "Differences found")

- [x] Infra: the app and maintenance run as `hospital_app` (DML only), migrations as
  `hospital_owner` through the one-off `migrate` service (`infra/db/`, `infra/db-roles.sh` for
  existing installs). Proven on local PostgreSQL 16; the compose stack, the db image's first-start
  role script and the new CI steps are first run by the CI `docker` job (no Docker here).
- [x] Frontend: every backend error code has ar and en text in `errors.json` (259 codes);
  `translateError` passes `details` so the 23 messages with placeholders show their values.
- [x] Errors: database trigger codes (`CREDIT_NOTE_FROZEN`, `APPEND_ONLY`, `LINE_TERMINAL`, ...) are
  not mapped to API error codes and reach the user as `INTERNAL_ERROR`. Fixed by the pre-trial
  PR 1 (inspection F05): `api.errors.DB_GUARD_CODES`, 409 with a translated code.
- [x] Terminology: `الدفعة` means both a stock batch and a payment; settle on `التشغيلة` for batches
  in the pharmacy screens.
- Errors: amounts in error placeholders are raw backend strings (`15000.00`); format them with
  the money formatter when the billing screens land.
- Schema: drop or forbid `RefundMethod.bank_transfer` and refunds without a credit note
  (`payments_refund_has_source`); services already create cash refunds from credit notes only.
- Pharmacy: a `Policy` setting for `min_days_left` (domain only today); consider a DB backstop
  against dispensing from an expired batch.
- Cash: a safe count / opening balance for `CASH_SAFE` (relative balance today).
- [x] Segregation of duties for confirming one's own transfer and approving one's own credit
  note (ADR 0008, `SELF_CONFIRMATION_NOT_ALLOWED`, `CREDIT_NOTE_SELF_APPROVAL`).
- Admin: show `Policy.default_pay_first` read-only.

## Follow-ups (clinic, wave a review)

- [x] Print: referral letters and prescriptions have no print view yet. Done in pre-trial PR 4
  (F03): `/clinic/visits/$visitId/prescription/print`, `/clinic/referrals/$referralId/print`,
  the center header from `/api/clinical/.../print` (clinical.view), the print stylesheet reused
  from the cashier module. Original note: The A4/80 mm templates of
  FEATURES 0.10 landed with the cashier module but live in `features/cashier`
  (`components/PrintFrame.tsx`, `components/print.css`, `DocHeader` in `pages/ReceiptPage.tsx`),
  and the document header reads the center profile from billing endpoints a doctor cannot
  call. Wiring the clinic needs: move the frame, stylesheet and header to `src/components/print/`,
  a center header the doctor may read (core), two print routes (`/clinic/visits/$visitId/
  referrals/$id/print`, `.../prescription/print`) with ar/en strings, responsive-matrix entries in
  `e2e/module-routes/clinic.ts` and a print e2e. Not done in the wave a integration.
- Results tab screenshots show the empty state only: approved results need the lab module's
  endpoints (FEATURES 4.x lab); add a populated capture to `e2e/tests/clinic/states.spec.ts`
  then.
- [x] Nurses: vitals (FEATURES 3.4) are entered from the doctor's workspace; a nurse has no list
  of visits to reach it until the nursing screens of FEATURES 10.3. Done on `feat/b-nursing`:
  `/nursing/visits` leads to the nursing chart.
- [x] Work lists and exception reports (FEATURES 4.3, 4.5) exist as tested services
  (`orders.services.worklist_lines`, `report_*`). The lab, pharmacy and procedure work lists
  have their endpoints and screens since wave b; the exception reports are reports screens
  since wave c (`/reports/requested-not-invoiced` and the two others).
- [x] Billing access sweep for doctors (`e2e/tests/clinic/access.spec.ts`): runs against every
  billing and payments operation of the contract now that the cashier module publishes them,
  and fails (never passes empty) if the contract has none.
- Schema names (fixed on `wave/a`): django-ninja publishes one OpenAPI component per class
  name, so equal names in two apps collide. Visits now uses `VisitDepartmentOut`,
  `VisitDoctorOut`, `VisitRoomOut` and patients `PatientPayerOut`;
  `api/tests/test_main.py::test_schema_class_names_are_unique_across_apps` fails on any clash.

## Follow-ups (wave a integration)

- [x] Billing, payments and shifts (Phase 4, `feat/a-cashier`): merged in the second wave a
  integration (see the log).
- [x] Kiosk: `/display/queue` runs in a signed-in session of a user with `visits.view_queue`; a
  display-only role needs a core role change. Done on `feat/8-followups`: the `display` role
  holds only `visits.view_display` (ADR 0019).
- Paid-visit cancellation: reception sees the `billed` flag and a supervisor
  (`cashier_supervisor`) cancels directly; there is no in-app request for supervisor approval.
- [x] `/administration/imports` is the import wizard since wave c (ops follow-ups).
- Admin: a role with `core.manage_departments` but no `catalog.view` sees an empty consultation
  fee picker in the doctor dialog (it reads `/api/catalog/services`).
- Allergy `resolved` needs no reason (entered-in-error does); referral cancellation has no
  supervisor exception (ADR 0007).
- shellcheck is not installed on the build machine; `lint-shell` ran `bash -n` only, CI runs
  shellcheck.

## Follow-ups (cashier, wave a)

- FEATURES 0.10: invoice, receipt (QR, 6.9) and shift report print on A4 and 80 mm; the
  prescription, lab result and claim export templates come with the clinic print views (above),
  the lab module and claims. The lab result (A4) and tube label prints landed with the lab
  module (wave b); the prescription (and the referral letter) since pre-trial PR 4; the claim
  export print is still open.
- [x] FEATURES 5.12 (walk-in pharmacy sale) exists as a tested service
  (`billing.services` walk-in sale) with its permission; the screen comes with the pharmacy
  module. Done on `feat/b-pharmacy` (`/pharmacy/sale`).
- FEATURES 7.7 (multi-till, V1?): a shift may name its till when it opens; several cashiers on
  one till per shift is not built.
- Errors: amounts in error placeholders are still raw backend strings (see the Phase 1
  follow-up); the cashier screens format their own amounts with `MoneyText`.
- The Phase 1 schema follow-up on `RefundMethod.bank_transfer` was closed by ADR 0024 and then ADR
  0038: refunds come from a credit note only, in cash or by bank transfer.

## Follow-ups (pharmacy, wave b)

- [x] FEATURES 8.13 (Excel import of items, batches and opening stock) built in wave c (ops,
  ADR 0014).
- [x] Dispense returns (`pharmacy.services.return_dispense`) have no endpoint or screen yet.
  Done on `feat/8-followups`: `/pharmacy/returns`, a second approver for paid lines (ADR 0018).
- [x] Stock lists show the item's generic name and strength (Latin, as printed on packs); the item
  has no Arabic generic name. The queue, dispense dialog and sale use the bilingual service name.
  Done on `feat/8-followups`: `Item.generic_name_ar` (item screens, admin, import template); the
  Arabic stock lists show it, the Latin name when it is empty.
- A new walk-in customer gets a patient file without the duplicate check (the sale screen offers
  "existing file" search first); reception merges duplicates later (FEATURES 1.4).
- The walk-in sale screen sits under the pharmacy nav entry (pharmacy codes); a cashier, who
  also holds `billing.pharmacy_sale`, reaches it by URL only.
- An adjustment's batch picker lists batches with stock in the store; raising a batch that has
  none there (found stock of an empty batch) needs a goods receipt or a transfer.
- No dispense label or prescription print (FEATURES 0.10/0.11 with the device agent).
- The Phase 1 `min_days_left` policy follow-up is unchanged (FEFO uses expiry >= today).

## Follow-ups (nursing, wave b)

- [x] Bed nights reach the cashier when a nurse posts them on the bed board, at discharge, or when
  `manage.py charge_bed_nights --as <user>` runs; since wave c the compose `maintenance` loop
  runs it hourly as `BED_CHARGE_USER` (ops follow-ups).
- [x] No "admission in error" action: `AdmissionStatus.CANCELLED` exists but has no reason, approver
  and time columns (invariant 4). Today the nurse discharges and the cashier credits the night.
  Done on `feat/8-followups` (ADR 0018): cancel with a reason and a second person; unbilled
  nights voided, invoiced nights credited at the cashier first.
- The doctor's workspace shows the vitals a nurse records, but not the nursing notes (they are on
  the nursing chart, which doctors can open).
- Consumables used per procedure (FEATURES 10.4, P2) and the medication administration record
  (10.6, Later) are not built.

## Follow-ups (lab, wave b)

- The clinic's results tab can now show approved results; its screenshot in
  `e2e/tests/clinic/states.spec.ts` still captures the empty state (clinic follow-up above).
- [x] Results reach the patient with the portal (Phase 7): FEATURES 9.4 "visible to the
  patient" is wired since wave c (approved versions only, `/portal/results`).
- Lab prints (`LabPrintFrame`) import the cashier's `features/cashier/components/print.css`
  across features; moving the print frame and stylesheet to `src/components/print/` (clinic
  follow-up) should take the lab with it.
- Result PDF is the browser's print to PDF of the A4 report; tube labels print 50 x 30 mm from
  the browser, not through the device agent (FEATURES 0.11).
- A paid test that cannot be performed needs a billing approver (cashier supervisor or
  accountant) at the bench; the refund itself is approved by a second person at the cashier
  (ADR 0010, ADR 0008).
- A lab supervisor may approve a result they entered (ADR 0010); revisit if centers want a
  second-person check.
- Outsourced tests, analyzer integration and radiology (FEATURES 9.9-9.11, P2) are not built.

## Follow-ups (claims, wave b)

- [x] FEATURES 11.5 asks for approval of rebills and write-offs: today the recording user with
  `claims.resolve_rejection` is the approver (reason and time recorded, no second person;
  ADR 0012). Add a second-person check if centers want one. Done on `feat/8-followups`: a
  second person by default, `Policy.claims_second_approver` (ADR 0018 amends ADR 0012).
- One export layout (Excel and A4 print, Arabic or English) for every payer; a payer that wants
  its own column order or codes needs a per-payer export template (ADR 0012).
- A payer cash payment goes into the recorder's own open shift; an accountant has no till, so a
  supervisor with an open shift records it.
- Electronic claim submission (FEATURES 11.8, Later) is not built; claim export templates of
  FEATURES 0.10 are the claims print above.

## Follow-ups (wave b integration)

- ADR numbers: lab took 0010, nursing's ADR was renumbered 0011 at the merge and claims uses
  0012; the next ADR is 0013.
- E2E across midnight: specs that build "today's" data once in `beforeAll` (the clinic doctor
  states spec) fail when a full run crosses midnight, and the seed's scheduled +10% cash price
  version (starting the day after the seed) takes effect mid-run. Pin the date or build per test
  if CI runs at night.

## Follow-ups (reports, wave c)

- PDF is the browser's print of `/reports/<key>/print` (A4 landscape); server-side PDF needs
  WeasyPrint and system libraries (pango) that are not installed (ADR 0013).
- The report print view imports the cashier's `features/cashier/components/print.css` like
  the claims and lab prints do; it moves with them to `src/components/print/` (clinic
  follow-up).
- Collections are reported by the day a payment was taken at its current verification: a
  transfer confirmed or rejected later changes that earlier day's split (ADR 0013). A
  "by confirmation day" view is not built.
- Payer receivables read per payer through `claims.queries` (query count grows with payers).
- The dashboard's low-stock alert has no report to open (no low-stock report screen beyond the
  pharmacy's own list); 12.13-12.14 (P2) are not built.
- [x] Pre-existing, outside reports: `domain/tests/test_visit_machine.py::TestVisitMachine` fails
  with a Hypothesis example (saved in this worktree's `backend/.hypothesis`): after a bank
  transfer with `allow_partial=False` and an opening float of 0.01, rejecting a still-pending
  transfer plans `uncovered` 10.14 (and in a second example a recovery row of -1205.00), which
  the model says is impossible for pending money. Needs a look in `domain/allocation.py`
  (`plan_rejection`) or the model. Fixed on `main` by PR #6 (`plan_rejection` takes the
  pending and spendable amounts, ADR 0015), merged into `wave/c`.
- Detail sections stop at 2,000 rows (the screen and the workbook say so); a paged export for
  very long periods is not built.

## Follow-ups (ops, wave c)

- [x] `/administration/imports` is the import wizard (patients, items with opening stock,
  prices); `/patients/import` keeps working on the same service.
- [x] FEATURES 8.13 built (ADR 0014): opening stock is a goods receipt from the `OPENING`
  supplier per store.
- [x] Bed nights are charged by the maintenance loop as `BED_CHARGE_USER` (empty skips it).
- Manual backups need the backup service: in development and e2e a request stays pending.
- [x] `UpdateRun` rows are written by `infra/update.sh` since phase 8 (`manage.py
  record_update`, ADR 0020): every run with its plan, outcome, rollback and `--release-notes`.
  The API (`/api/ops/updates`) and status page do not show the new columns yet (13.10 "update
  trigger" stays the runbook's `infra/update.sh`).
- Notifications are polled every minute (no push); the bell lists the latest 15.
- Model names in the audit viewer are translated for the main records; the rest show Django's
  English verbose name. Field names are shown as database columns.
- The full export reads every row of nine tables in one request (streamed); very large
  installations may prefer a scheduled export to the backup disk.

## Follow-ups (portal, wave c)

- [x] Lab results reach the patient (FEATURES 9.4 "visible to the patient"): approved versions
  only, on `/portal/results` (lab follow-up above).
- No self-service code request: a lost receipt means asking the cashier for a new code (which
  ends the old code's sessions). SMS delivery is FEATURES 15.5 (Later; renumbered from 15.3 on 2026-10-29).
- [x] Codes are issued from the cashier's receipt screen only; reception (which also holds
  `portal.issue_access_code`) has no screen for it, and `portal.revoke_access_code` has no
  endpoint yet (a new code revokes the old ones). Done on `feat/8-followups`: the portal card
  on the patient's file, the slip page `/patients/$patientId/portal-code`, and
  `POST /api/portal/access-codes/{id}/revoke`.
- Rotating `SECRET_KEY` invalidates the QR of every printed receipt (ADR 0016); the staff check
  by receipt number keeps working.
- The portal shows no clinical notes, referrals or allergies; instructions are the dosing
  instructions and the lab tests' preparation texts.
- `/api/portal/ping` still uses the staff session (the module ping contract of `api/tests`).

## Follow-ups (wave c integration)

- ADR numbers: reports took 0013, ops 0014, the transfer rejection fix on `main` 0015 and the
  portal 0016; the next ADR is 0017.
- [x] The payment-engine bug found by `test_visit_machine.py` (reports follow-ups): fixed on
  `main` (PR #6, ADR 0015) and merged into `wave/c` with `origin/main`.
- [x] E2E under load: the fixture side is fixed on `feat/8-cycle` (one `e2e_fixture --serve`
  per worker, `fixtureBatch`, `paidVisits`): `nursing-desk` set-up 18.7 s to 2.9 s,
  `patient-file` 11.5 s to 3.1 s. The original note follows. Setup-heavy responsive cases (`nursing-desk` builds a paid procedure through
  several `e2e_fixture` calls; `patient-file` waits until no region of the file is still
  loading) exceed the 30 s test timeout when the machine is loaded (other agents' runs pushed
  the load to 50-70) or wakes from sleep. After a timeout the worker restarts and builds its
  data again, so failures come in runs. Building this data once in a global setup, or a
  longer timeout for these cases, would remove it. Each `e2e_fixture` call is a `manage.py`
  process (about 9 s for a paid visit under load); a long-running fixture server would cut
  the full run time.
- E2E and the host network: when the machine's network changes (Wi-Fi or VPN), Chromium
  aborts in-flight requests even to 127.0.0.1 (`net::ERR_NETWORK_CHANGED`) and a case whose
  module loads were cut shows a blank page. Seen on 9 claims cases across three runs, each
  passing in another run.
- The full e2e was 1844 tests then (1.7 h on one worker here) on four CI shards. Now (2026-10-26,
  `playwright test --list`): 1998 tests in 55 files; CI runs eight shards since PR #15.

## FEATURES 14 (data protection and operations) status

- 14.1: nightly verified `pg_dump` with media archive, optional pgBackRest WAL archiving (repo1
  local, repo2 S3 when online), monthly `restore-test.sh`; since wave c the status page
  (`/administration/system`) shows backups and restore tests from the status logs and takes
  manual backup requests. Scripts tested by `make infra-test`; the containers run first in the
  CI `docker` job.
- 14.2: database triggers on approved invoices, closed shifts and the other frozen tables
  (Phase 1, ARCHITECTURE 4.9).
- 14.3: role-based permission codes on every router; doctors hold no billing codes.
- 14.4: sign-in audit (`AuthEvent`), lockout and throttling (Phase 0, ADR 0004); the audit trail
  viewer since wave c.
- 14.5: pgBackRest repositories are always encrypted (`aes-256-cbc`, `infra/backup/`).
- 14.6: `docs/runbooks/backup-restore.md`, `install.md` and `operations.md`; the
  restore-from-scratch drill (`infra/backup/restore-drill.sh`: new database, owner/app roles,
  `migrate --check`, `integrity_check`, row counts, recorded) runs end to end in
  `make infra-test` on local PostgreSQL. A timed replace-the-server drill with the Docker images
  on real hardware has not been run (no Docker on the build machine).

## Follow-ups (docs and operations, phase 8)

Found while writing the user guides against the code (`feat/8-docs`); fixed on `feat/8-polish`
where ticked (ADRs 0021, 0022):

- [x] Nav reach: a cashier holds `billing.pharmacy_sale` but the pharmacy nav entry needs
  `pharmacy.dispense`/`pharmacy.view` (URL only, `/pharmacy/sale`); a receptionist holds
  `visits.admit` and `lab.print_results` but cannot reach the bed board or a lab result from the
  nav; a nurse holds `lab.collect_sample` (no lab work list without `lab.view_worklist`) and
  `clinical.manage_allergies` (allergy editing lives only in the doctor's workspace); a nurse sees
  «العيادة» with an empty "My patients" and «نداء التالي» answers `DOCTOR_PROFILE_REQUIRED`.
  Polish: role shortcuts (`NavItem.unless`) to `/pharmacy/sale`, `/nursing/beds`, the new
  `/lab/approved-results` and `/lab/collect`; allergy editing in the nursing chart; the clinic
  entry needs `clinical.write_note`. No permission was granted.
- [x] Managers get `transfer_rejected` notifications linking to `/cashier/transfers`, whose API
  needs `payments.confirm_transfer` (PERMISSION_DENIED). Polish: one table of kinds with
  recipients and permitted links, tested per recipient role; managers open the patient file.
- [x] Registered but unused codes: `payments.manage_banks`, `ledger.view`, `ledger.manage_accounts`.
  Polish: banks screen at `/administration/banks`; the ledger codes removed (core migration 0016).
- [x] The accountant holds `billing.apply_discount` without `billing.create_invoice` (discount
  actions on drafts they cannot otherwise edit) and cannot approve a desk discount
  (`billing.override_discount_limit`). Pre-trial PR 1 (F11): removed from the accountant, ADR 0025.
- [x] The dashboard's stale-transfer alert uses a fixed 2 days; the notification uses
  `Policy.pending_transfer_alert_days` (3). Pre-trial PR 1 (F07): one source,
  `payments.overdue_pending_transfers`.
- [x] Wording names fewer roles than can act: the shift review form «اعتماد المدير» and
  `SELF_REVIEW_NOT_ALLOWED` (supervisors and accountants review too), `SELF_APPROVAL_NOT_ALLOWED`
  (accountants approve refunds), `OVERRIDE_NOT_PERMITTED` (admin may override); `portal.login.help`
  names only the cashier (reception and lab supervisors issue codes too).
- [x] Approver UI: pharmacy uses a switch «يعتمد المشرف الآن», `SecondApproverFields` shows its fields
  always, lab cancel spells «المعتمد» without the shadda; a short transfer receipt without the
  switch answers a bare `PERMISSION_DENIED`. Polish: one shared field set (ADR 0022); the short
  receipt answers `SECOND_APPROVER_REQUIRED` / `APPROVER_NOT_PERMITTED`.
- [x] The dispense dialog lists expired batches and lets override mode fill them (the server refuses
  with `BATCH_EXPIRED`).
- [x] On `feat/8-followups`: `claims.shortfall.description` still says the recorder is the approver;
  the item import's `generic_name_ar` column has no `imports.field.generic_name_ar` label; the
  `display` role can be combined with person roles on the users screen (ADR 0019 says alone).
  Polish: `DEVICE_ROLE_ALONE` in the API and an exclusive checkbox on the users screen.
- [x] No screen closes a visit (`visits.close`, «ختم الزيارة») although FLOW.md has the doctor close
  it. Polish: «ختم الزيارة» in the clinic workspace, `POST /api/visits/{id}/close`.
- [x] The kiosk page has no sign-out; «دليل التصميم» shows in every user's menu. Pre-trial PR 3
  (F12): a sign-out with confirmation on the kiosk; the design guide for `core.manage_settings`.
- [x] Operations: the new `UpdateRun` columns are not in `/api/ops/updates` or on the status page;
  no scheduled `integrity_check` with an in-app alert. Polish: both done (ADR 0021).
- [ ] The production drill runs in two parts (backup container, then the app containers) because
  no image has both `pg_restore` and Django.

## Follow-ups (cycle, demo and e2e speed, `feat/8-cycle`)

- `seed_demo` default month (30 visits on a working day, about 820 visits) took 772 s here
  with the machine swapping (2.6 GB swap in use, load 10-40); a small month runs about twice as
  fast as before the per-day transactions and per-event audit contexts. It is above the 10
  minute aim on this machine; `--visits-per-day` trims it. Most of the time is the services'
  own invoice approval and payment work (about 500 queries per visit).
- [x] The restart spec's "kill lands after the commit" branch is coded and asserted but every run
  so far killed the server before the commit (the payment was then taken once, again).
  Pre-trial PR 3: both branches run every time at a sync point (`apps.core.e2e.pause`).
- The full-cycle spec cleans both cashiers' shifts and filters claims and reports by its own
  file number; in the full run it passed at its place in file order.
- Demo audit rows carry the seed's database time, not the simulated day (ADR 0017).
- e2e has no Prettier config of its own; specs were formatted with `frontend/.prettierrc.json`
  only where touched.

## UI: Design Reference v2.2 adoption (`docs/DECISIONS.md` is the register)

Three sequential PRs. Frontend only: the seven invariants, money rules and the API are untouched.

- [x] PR 1 (#10): tokens single source (DTCG JSON in `frontend/src/design/tokens/`, `scripts/build_tokens.py`, `make tokens` / `make tokens-check`, CI step), shared contrast pairs, `docs/DECISIONS.md` (D-0001 to D-0007). No visual change (declarations byte-identical).
- [x] PR 2 (#11): chart tokens, neutral `pending` vs amber `attention`, `.num`, lint-ui `rtl-icon`, one Plex font family (D-0008 to D-0012).
- [x] PR 3 (#12): density modes (D-0013), cashier/pharmacy status bar and F2/F10 shortcuts (D-0015), connection banner with two states (D-0014), forms and charts review (D-0016).

- [x] PR A: public center page in the patient portal (ADR 0023, D-0017): `CenterPage` and `Announcement` (core), public `/api/portal/center-page` and `/center-logo`, settings screen `/administration/center-page`, `/portal` is the center page and sign-in is `/portal/sign-in`; center logo and name on the staff sign-in and the portal header.
- [x] PR B: staff sign-in side panel (center identity, date, opening status, notices) and patient portal redesign per v2.2 (action-first home, result status words, tab-bar safe area, sign-in guide) (D-0018).

Follow-ups from the adoption (none are blocking): per-user density switch; one required/optional marker style across every form (visible text, not star only); `useForm({ mode: "onTouched" })` everywhere (validate on blur, section 15.3); zod messages that say how to fix; amount formatting on blur; task-named save buttons; chart titles that carry the takeaway, `.num` on chart axes, "try another period" and retry on chart empty/error states, last-updated time; F4/F8/F9 meaning differs from the reference (D-0015); offline sync states are deliberately not built (D-0014, needs its own ADR).

## Next: pre-trial fixes (inspection of October 2026)

`docs/inspection/REPORT-2026-10.md` (Arabic) lists findings F01-F12. Owner decisions: F08 narrow
the refund schema (ADR 0024), F11 remove the accountant's discount code (ADR 0025). Four
sequential PRs, each merged before the next:

- [x] PR 1 (#16, `b256dad`), pre-trial correctness: F01 database locale pinned and checked (Arabic trigram
  similarity, `patients.E001`, `integrity_check search_locale`); F04 expiry guard on dispense;
  F05 database guard codes as 409; F07 one late-transfer policy; F08 refund schema (ADR 0024);
  F09 this file; F10 SECRET_KEY rotation runbook; F11 accountant discount (ADR 0025).
- [x] PR 2 (#17), F02: one permission sweep over every OpenAPI operation and all 12 roles
  (`api/tests/test_permission_sweep.py`). It found no gap: every staff operation refuses every
  role lacking its code (2,968 refusals checked), 401 for anonymous and across portal/staff
  sessions, 404 for another patient's invoice, receipt, result and appointment.
- [x] PR 3 (#18), F06 session expiry keeps dirty forms (re-authentication dialog); F12 kiosk
  sign-out and design-guide link by role; deterministic restart spec branches.
- [x] Center page redesign (D-0020): two-column wide layout, single hero identity, phone quick actions and sticky bar, sparse states; e2e (full/sparse/empty variants, screenshots `center-*` in artifacts/screens).
- [x] PR 4, F03: printed prescription and referral letter (A4, ar/en, center identity and the
  print template, a new `referral` template document; no prices).

Not code (field work in the report, sections 7 and 8): installation on the center's machine,
printers, power-cut and disaster drills, role acceptance. Licence: proprietary, Sting Systems (LICENSE, 2026-10-30). Release: `0.9.0-rc.1`
cut on 2026-10-30 (CHANGELOG, git tag `v0.9.0-rc.1`); the demo deployment was removed the same day.

## Log
- 2026-10-06: repo initialized; docs moved to docs/; ARCHITECTURE.md, CLAUDE.md, ship-feature skill, ADR 0001 written.
- 2026-10-06: Phase 0 built by backend, frontend and infra agents, then integrated: e2e harness and `make e2e`,
  ADRs 0002-0004, nav permission contract test, phone tab bar short labels, patient name truncation in mixed
  scripts. Results: `make check` green (backend 370 tests, frontend 335 tests, lint, typecheck, API drift);
  `make e2e` see the latest run in this log entry's PR.
- 2026-10-07: Phase 0 review fixes (design, backend, infra lenses). Backend: one credential check for
  API, Django admin and `authenticate()` (lockout, per-address throttle 429, unknown usernames lock
  like real ones, audit via login/logout signals, admin refuses pending password changes, audited
  unlock action), change-password counts toward lockout, strict `money()` parsing, password
  validators see full names and local words, server-side request ids, JSON 404/CSRF/DoesNotExist/
  ValidationError/IntegrityError mapping, `next_number` requires a transaction, `seed_e2e` guarded
  by DB name with a separate break-glass superuser, nullable language/theme ("never chose"),
  `manage.py maintenance` (sessions, throttles). Frontend: solid focus outlines, visible menu
  highlight, full-strength control borders, 44px phone targets, 16px phone inputs, accessible
  DataTable row opening (table and cards) with container-width switching, wrapping patient names,
  tablet rail toggle, adaptive tab bar, per-page titles, bidi formatter, Arabic plural/labels fixes.
  Infra: flock locks, backup catch-up, media readable by the backup user, partial (not failed)
  backups on media errors, atomic restore swap, crash-safe `update.sh`, non-root Caddy with health
  check, `BIND_IP`, migrations check in `make check` and CI.
- 2026-10-07: Phase 0 review found 50 issues, all fixed (ADR 0005). make check green (backend 436, frontend 394 tests); make e2e 482 passed. Added TEST_DB_NAME override (must start with test_) for parallel agents. Next: Phase 1 via workflow-drafts/phase1.js on branch feat/1-domain-core.
- 2026-10-07: Phase 1 documented (ADR 0006: 16 money and stock decisions checked against the code,
  8 differences recorded as follow-ups; ARCHITECTURE 4.4-4.9 rewritten to match). Backend
  `uv run pytest -q`: 1290 passed (396 domain, 749 apps, 115 api, 30 config). Next: merge
  `feat/1-domain-core`, then wave a (Phases 2-4).
- 2026-10-07: Phase 1 integration check. Error texts for all 259 backend codes (ar, en);
  `translateError` now fills placeholders from `details`. Database role split in `infra/db/`
  (app and maintenance as `hospital_app`, migrations as `hospital_owner`). `make check` green:
  backend 1290 passed, frontend 399 passed, api-check no drift (shellcheck not installed here).
  `make e2e` 482 passed. `make infra-test` 48 checks passed. Docker steps still first run in CI.
- 2026-10-07: Wave a preparation on `wave/a` (from `feat/1-domain-core`): `seed_e2e` now seeds a
  realistic base catalog (9 departments, 4 doctors with schedules, 34 services of every kind, cash +
  3 payer price lists with effective versions, payers with percentage/copay/ceiling rules and one
  exclusion, 12 stock items with units and two batches in two stores, 6 lab tests with ranges,
  wards and 9 beds, tills, reason codes). `manage.py e2e_fixture` builds patients, visits, orders,
  invoices, payments and shifts through the services as the acting seed user;
  `e2e/helpers/api.ts` gives per-role CSRF-aware API clients and typed factories that switch to
  real endpoints through `e2e/helpers/adapters/<module>.ts` (see `e2e/README.md`); screens are
  listed per module in `e2e/module-routes/<module>.ts`. Module builders of wave a need no edits
  to these shared files (still shared: `errors.json` and the generated OpenAPI files).
  `make check` green (backend 1321 passed, frontend 399 passed, no API drift; shellcheck not
  installed here); `make e2e` 491 passed (9 new `@helpers` tests).
- 2026-10-08: Patients and visits review fixes on `feat/a-patients` (wave a). Built FEATURES 1.8
  (Excel/CSV patient import: `domain/patient_import.py`, `apps/imports/services.py`,
  `/api/imports`, screen `/patients/import`) and patient results in the global quick search
  (0.9). Finishing a consultation needs `visits.finish_consultation` (doctor, admin); visits
  and board rows carry `billed` so reception sees that a supervisor must cancel a paid visit;
  doctors read the appointment day; token slips count only paid tokens ahead; list rows show
  only a coverage valid today; merge and appointment-cancel reasons are ReasonCode rows
  (`patient_merge`, `appointment_cancel`, core migration 0009). `require_perm` now refuses a
  caller without the permission before the body is validated (403, never 422), with per-module
  route contract tests. Waiting-room screen is the kiosk route `/display/queue` (no shell, no
  exit, offline screen). Every patients/visits query shows a failure with a retry. UI review
  fixes (emergency badge, no-show confirmation, sex not preselected, 80 mm print page, compact
  free slots, focus management, Arabic copy). E2E API clients start with an empty cookie jar.
  Results: `make check` green (backend 1430 passed, frontend 405 passed, mypy and eslint clean,
  no API drift; shellcheck not installed here); `make e2e` with `@patients` plus the responsive
  matrix of patients, patient-new, patient-import, patient-file, queue, queue-display and
  appointments: 151 passed. Full `make e2e`: 586 passed, 1 failed (768px queue-display light en:
  the browser session closed while the feed loaded; the 18 queue-display cases then passed on a
  rerun).
  Integration notes: core migration `0009_reason_categories_merge_appointment` and
  `feat/a-admin`'s `0009_authevent_password_reset` need a merge migration; the admin reason-code
  screens need labels for the two new categories; `/administration/imports` can link to
  `/patients/import`; a display-only role for the kiosk needs a core role change.
- 2026-10-08: Clinic (doctor and orders) on `feat/a-clinic`, merged with `wave/a` (admin and
  patients). Clinic schemas renamed where they shared an OpenAPI component name with patients
  and visits (`PatientAllergyOut`, `ClinicPatientOut`, `ClinicUserRefOut`, `ClinicPayerRefOut`,
  `WithdrawReasonOut`); the doctor billing sweep switches on with the cashier module; clinic
  dialog screenshots are viewport captures. Results: backend 1578 passed, frontend 421 passed,
  mypy clean, ruff and prettier clean, no API drift; `make e2e E2E_GREP=@clinic` plus the
  clinic and clinic-visit responsive matrix: 50 passed, 1 skipped (billing sweep, no money
  operations yet). `make check` stops at the frontend lint/typecheck of the admin screens
  because of the wave a `DoctorOut` collision (see clinic follow-ups).
- 2026-10-09: Clinic second review fixed on `feat/a-clinic`: withdrawal needs `clinical.view` and
  refuses started lines (`LINE_IN_PROGRESS`); clinic completion needs
  `visits.finish_consultation`; referral cancellation, diagnosis removal and allergy/condition
  entered-in-error carry a reason (migration `clinical.0006`); favorites keep route, dose
  quantity and as-needed; early allergy warnings (`/api/clinical/patients/{id}/allergy-alerts`);
  unsaved-changes guard on the workspace; UI, a11y and Arabic wording fixes (ADR 0007
  addendum). Results: backend 1588 passed, frontend 424 passed, mypy and ruff clean, API
  contract in sync, no missing migrations; `make e2e E2E_GREP=@clinic` 14 passed, 1 skipped
  (billing sweep); clinic responsive matrix 36 passed. Frontend lint/typecheck still stop at
  the admin screens' wave a `DoctorOut` collision (unchanged, see clinic follow-ups).
- 2026-10-09: Wave a integration on `wave/a`: merged `feat/a-patients` (FEATURES 0.9, 1.1-1.6,
  1.8, 2.1-2.7), `feat/a-admin` (0.1-0.3, 5.2, 5.5, 11.1, 13.1-13.3; merged twice, the second
  time for its review fixes) and `feat/a-clinic` (3.1-3.9, 4.1, 4.2; this round's review covered
  3.2, 3.5-3.7, 3.9, 4.2). Core merge migration `0010_merge_wave_a_admin_patients`; generated API
  files regenerated with `make api` at each merge. Integration fixes: OpenAPI component names
  made unique across apps (visits `Visit*Out`, patients `PatientPayerOut`; guard test in
  `api/tests/test_main.py`), which unblocks the admin screens' lint and typecheck; the
  `patient_merge` and `appointment_cancel` reason categories on the reason-code API and admin
  screen (ar and en labels); the helpers e2e spec expects `ALLERGY_CONFLICT`. Results:
  `make check` green (backend 1597 passed, frontend 427 passed, ruff, mypy, eslint, prettier and
  tsc clean, no missing migrations, API contract in sync; shellcheck not installed here). Full
  `make e2e`: 725 passed, 2 failed, 1 skipped (37.5 min). The failures were the helpers spec
  (fixed above) and `@admin users` create-and-sign-in (`ECONNRESET` from the dev server on
  `/api/auth/me`). The rerun of `@helpers|@admin users` passed 11 of 11. The skip is the doctor
  billing sweep, which waits for the cashier module. `feat/a-cashier` (Phase 4) is not part of
  this merge.
- 2026-10-09: Wave a complete on `wave/a`: merged `feat/a-cashier` (Phase 4; FEATURES 0.10 for
  invoice, receipt and shift report, 4.4, 5.3, 5.4, 5.6, 5.8-5.11, 6.1-6.9, 7.1-7.6; its review
  found 22 issues, all fixed on the branch, ADR 0008). Conflicts: `orders/api.py` (clinic order
  endpoints kept, perform-first router mounted at `/api/orders/perform-first`), `ui/tabs.tsx`
  (cashier's 44px phone tabs), `CHANGELOG.md` (both entries); generated API files regenerated
  with `make api`. Integration fixes: billing `PatientSummaryOut` renamed
  `BillingPatientSummaryOut` (collided with clinical's); the cashier's ADR 0007 (desk approvals)
  renumbered 0009; the doctor billing sweep runs (no `fixme`) and fails on an empty contract;
  an empty credit note shows its "at least one unit" message (`qty.root`); the helpers spec
  accepts module fixture payers. No migration clashes (cashier added none). Clinic print views
  not wired to the cashier print frame (see clinic follow-ups). Results: `make check` green
  (backend 1678 passed, frontend 440 passed, ruff, mypy, eslint, prettier and tsc clean, no
  missing migrations, API contract in sync; shellcheck not installed here). Full `make e2e`:
  977 passed, 0 failed, 0 skipped (43.8 min). The first full run had 975 passed, 2 failed
  (the credit note message and the helpers payer set, both fixed above, then 7 of 7 passed in a
  rerun of `@cashier refund|@helpers factories`).
- 2026-10-09: Pharmacy (wave b) on `feat/b-pharmacy` from `wave/b`: FEATURES 5.12, 8.1-8.10.
  `/api/pharmacy` (46 operations: queries.py reads, desk.py commands, one `require_perm` each),
  services extended (item edits and barcodes, suppliers, stock card, adjustment and transfer
  requests refuse more than on hand); pharmacy screens under `src/features/pharmacy` (dispense
  queue and dialog, items and item page, receipts, adjustments, counts and count sheet,
  transfers, expiry, low stock, walk-in sale); batches are "التشغيلة" (also the batch-override
  reason, core 0007 copy plus pharmacy migration 0004). Self-review fixed the item search
  multiplying on-hand by pack units. Results: backend 1708 passed, ruff, mypy, eslint, prettier
  and tsc clean, no missing migrations, API contract in sync; frontend 447 passed (run with
  `--testTimeout=30000`: under a machine load of 30-45 the default 5 s timeout failed 1-6 tests
  of the untouched shared DataTable/AppShell/KpiCard/radio-group suites, a different set each
  run). `make e2e E2E_GREP=@pharmacy`: 7 passed; responsive matrix of the 12 pharmacy routes
  plus the route registry: 217 passed.
- 2026-10-09: Nursing (wave b) on `feat/b-nursing` from `wave/b`: FEATURES 3.4 for nurses,
  10.1-10.3 and 10.5 (ADR 0011). Backend: `/api/orders/procedures` (work list of paid or
  authorized procedures, done today, one-tap done with who, when and note), `/api/clinical/
  nursing` (inpatients and today's visits, nursing chart, notes), `/api/visits/inpatient` (bed
  board, admit on an open or new inpatient visit, transfer, discharge, bed status, nightly charge
  run) and `manage.py charge_bed_nights`; nurses hold `visits.admit`; race tests for two taps,
  two admissions and two transfers into one bed; 403 sweeps per router. Frontend: `/nursing`
  (tablet cards, five-second undo window), `/nursing/visits`, `/nursing/visits/$visitId`,
  `/nursing/beds` with admit, transfer and discharge dialogs. Results: `make check` green
  (backend 1735 passed, frontend 445 passed, ruff, mypy, eslint, prettier and tsc clean, no
  missing migrations, API contract in sync; shellcheck not installed here). `make e2e
  E2E_GREP="@nursing|@responsive.*nursing|route registry|@helpers"`: 104 passed (4 nursing
  flows, the 5 nursing screens x 3 viewports x 3 themes x 2 languages, route registry, helpers).
  Shared files touched: `errors.json` (5 codes), generated OpenAPI files, the three app routers
  (one `add_router` line each), `visits/permissions.py`, `visits/tests/test_contract.py`.
- 2026-10-09: Insurance claims on `feat/b-claims` (wave b, from `wave/b`): FEATURES 11.2-11.7.
  `/api/claims` (21 operations, every one behind a `claims.*` code: receivables by stage, aging,
  accrued lines, batches, per-line answers, rebill/write-off, short-pay write-off, Excel export
  and print data, payer payments with cheque clearing and reversal); screens `/claims`,
  `/claims/batches`, `/claims/new`, `/claims/$claimId`, `/claims/$claimId/print`,
  `/claims/payments`, `/claims/aging`. New domain rules `response_amount` and
  `allocate_to_claims` (Hypothesis), `record_payer_payment(claim_amounts=...)`, error codes
  `CLAIM_PARTIAL_INVALID` and `PAYER_ALLOCATION_CONFLICT` (ADR 0012). The export writes text
  starting with `=` as text (formula injection). Results: `make check` green (backend 1702
  passed, frontend 440 passed, lint, typecheck, no missing migrations, API contract in sync);
  `make e2e E2E_GREP="@claims|@responsive.*claims|route registry"`: 165 passed, 1 failed (the
  payment spec's amount locator, fixed), then `@claims` 3 of 3 passed.
  Follow-ups: per-payer export templates; a payer cash payment needs the recorder's own open
  shift (an accountant has none); rebill and write-off approval is the recording user with
  `claims.resolve_rejection` (no second person, ADR 0012).
- 2026-10-10: Wave b integration on `wave/b`: merged `feat/b-pharmacy` (FEATURES 5.12,
  8.1-8.10), `feat/b-lab` (9.1-9.8, ADR 0010), `feat/b-nursing` (3.4 for nurses, 10.1-10.3,
  10.5) and `feat/b-claims` (11.2-11.7, ADR 0012), in that order, `--no-ff`. Conflicts:
  `CHANGELOG.md` and `PROGRESS.md` (both sides kept at each merge), `errors.json` ar/en at the
  claims merge (pharmacy's 7 codes and claims' 2 kept; 385 codes, ar/en in parity). Pharmacy and
  lab merged without conflicts. Nursing's ADR renumbered 0011 (lab took 0010); claims already
  used 0012. Generated API files regenerated with `make api` after each conflicting merge (no
  drift); no migration clashes (only pharmacy added one, `pharmacy.0004`); OpenAPI schema
  class names stay unique. No integration fixes were needed. Results: `make check` green
  (backend 1820 passed, frontend 460 passed, ruff, mypy, eslint, prettier and tsc clean, no
  missing migrations, API contract in sync; shellcheck not installed here). Full `make e2e`:
  1548 passed, 2 failed, 3 did not run of 1553 (1.2 h). Both failures were flakes and passed
  in a rerun of `@clinic @responsive doctor states|patient-file` (27 of 27): the clinic doctor
  states case at 768 warm ar ran at midnight, when the visits its `beforeAll` made the day
  before left the doctor's queue (an empty queue; the three 1280 cases after it did not run
  because the file is serial); the patient-file 768 warm en case did not find the merge
  history, while the other 11 cases of the same route passed in the same run.
- 2026-10-10: Reports and the manager dashboard on `feat/c-reports` (wave c, from `wave/c`):
  FEATURES 4.5, 12.1-12.11 (ADR 0013). `/api/reports`: 14 reports, each `GET /<key>` and
  `GET /<key>/export` (.xlsx, formula-safe) behind one `reports.view_<area>` code, plus
  `/dashboard`; read-only queries in `apps/reports/queries.py` reusing the orders, claims, lab
  and pharmacy report queries; pure arithmetic in `domain/reports.py` (Hypothesis). Every money
  report is tested against `ledger.services` balances and postings; query counts do not grow
  with rows; reports never write. Screens `/reports`, `/reports/$reportKey`,
  `/reports/$reportKey/print`, and the manager dashboard at `/` (recharts, theme tokens).
  e2e fixture `reports_day`; specs `e2e/tests/reports/*.spec.ts` (@reports). Shared files
  touched: `apps/orders/services.py` (optional department on `report_*`, row cap 5,000),
  `apps/core/tests/test_permissions.py` (new code names), `components/DataTable.tsx` (totals
  row) and its test, `common.json` (`table.total`), `errors.json` (`REPORT_RANGE_TOO_LONG`),
  `frontend/package.json` (recharts 3.10.1), generated OpenAPI files. Results: lint (ruff,
  format, migrations, eslint, prettier), mypy and tsc (frontend, e2e) clean; frontend 474
  passed; API contract in sync; backend 1890 passed, 1 failed: `domain/tests/test_visit_machine.py`
  (Hypothesis stateful test of the payment engine found a pending-transfer rejection with
  `uncovered` 10.14 / a recovery row; domain code untouched by this branch, see follow-ups);
  71 report tests passed. `make e2e E2E_GREP="@reports|@responsive.*(reports|dashboard)|route
  registry|@auth sign in"`: 112 passed (twice, before and after the review fixes).
- 2026-10-10: Ops (wave c) on `feat/c-ops` from `wave/c`: FEATURES 1.8 (wizard), 8.13, 0.13,
  13.8, 13.9, 13.10 and the audit viewer (ADR 0014). Imports of patients, items with opening
  stock (goods receipt from `OPENING`) and prices (future version only); notifications with the
  bell and `manage.py notify_scan`; `/api/ops/status`, manual backup requests picked up by
  `infra/backup/backup-requests.sh`, the CSV data export, `/api/core/audit`; the maintenance loop
  runs `notify_scan` and `charge_bed_nights` as `BED_CHARGE_USER`. Results: `make check` green
  (backend 1895 passed, frontend 471 passed, lint, typecheck, no missing migrations, API contract
  in sync; shellcheck not installed here); `make infra-test` 55 checks passed; `make e2e
  E2E_GREP=@ops` 7 passed; the 4 admin system routes x 3 viewports x 3 themes x 2 languages plus
  the route registry 73 passed; the whole phone matrix with the bell in the top bar
  (`@responsive 375x812|@ops|route registry|shell`) 499 passed.
- 2026-10-10: Patient portal (wave c) on `feat/c-portal` from `wave/c`: FEATURES 15.1, 15.2
  (ADR 0016). Backend `/api/portal`: sign-in with file number, phone and the receipt code
  (hashed, 30-day, newest revokes older, locked after 5 wrong codes), per-file lockout and
  per-address throttle with uniform 401s, its own session cookie (path `/api/portal`, hashed
  token, 15-minute idle, 4-hour limit), own-data endpoints answering 404 for anyone else's row,
  online booking and cancellation, the public receipt check by number and HMAC token;
  `domain/portal.py` (Hypothesis). Frontend `src/portal` (sign-in, home, appointments, booking,
  results with print, prescriptions, bills, `/verify/$token`), manifest and icons, no service
  worker. Other modules touched: `api/errors.py` (2 statuses), `api/tests/test_main.py` (portal
  allowlists), `core/tests/test_schema.py` (2 untracked portal models), core `maintenance`
  (portal housekeeping), payments receipt payload (`verify_token`) and `domain/payments.py`
  (staff check reads the new QR URL), cashier `ReceiptPage.tsx` (QR URL and the portal code),
  `errors.json` (7 codes), `e2e/route-kit.ts` and `responsive.spec.ts` (`prepare` hook),
  `e2e/README.md`. Results: `make check` green (backend 1958 passed, frontend 460 passed, ruff,
  mypy, eslint, prettier and tsc clean, no missing migrations, API contract in sync). `make e2e
  E2E_GREP="@portal|@cashier|@responsive.*(portal|route registry|cashier-receipt)"`: 256 passed,
  2 failed of 258; both failures were cashier specs running while the machine slept (3.7 h test
  time) and passed on a rerun of `@cashier (money flow|review fixes)` (5 of 5). Portal matrix
  alone earlier: 200 of 200.
- 2026-10-10: Wave c integration on `wave/c` (PR #7): merged `feat/c-reports` (FEATURES 4.5,
  12.1-12.11, ADR 0013), `feat/c-ops` (1.8 wizard, 8.13, 0.13, 13.8-13.10, audit viewer,
  ADR 0014), `origin/main` (transfer rejection fix, PR #6, ADR 0015) and `feat/c-portal`
  (15.1, 15.2, 9.4 visible to the patient, ADR 0016), in that order, `--no-ff`. Conflicts:
  reports merged without any; ops: `CHANGELOG.md` and `PROGRESS.md` only (both sides kept;
  `resources.ts`, `nav.json` and the generated API files merged cleanly and `make api`
  reproduced them byte for byte); `origin/main` without any; portal: `CHANGELOG.md`,
  `PROGRESS.md`, `errors.json` ar/en (ops' 14 codes and the portal's 7 kept; 407 codes, ar/en
  in parity) and the generated API files (regenerated with `make api`). `maintenance.py`
  (portal housekeeping) and `api/tests/test_main.py` (portal allowlists) merged cleanly; no
  migration clashes; OpenAPI class names stay unique. Integration fix: the clinic
  doctor-states e2e `beforeAll` gets a 120 s timeout (it hit the 30 s hook default).
  Results after reports and ops: `make check` green (backend 1966 passed, frontend 485
  passed); `make infra-test` 55 checks passed; full `make e2e` 1652 passed, 5 failed of 1657
  (5.3 h: the machine hibernated on a 1% battery from 04:47 to 08:30; the 5 failures,
  `nursing-desk` 1280 x4 and `patient-file` 1280 light ar, ran across the sleep and wake).
  Results after `origin/main` and the portal: `make check` green (backend 2109 passed,
  including `test_visit_machine.py` and the new allocation tests; frontend 485 passed; ruff,
  mypy, eslint, prettier and tsc clean, no missing migrations, API contract in sync;
  shellcheck not installed here); `make infra-test` 55 checks passed; full `make e2e` 1834
  passed, 2 failed, 8 did not run of 1844 (1.7 h). Failures: the clinic doctor-states
  `beforeAll` timeout (fixed above; its 8 serial cases did not run), then
  `make e2e E2E_GREP="doctor states"` 9 of 9 passed; `claims` 768 dark ar a blank page from
  `net::ERR_NETWORK_CHANGED`, then the claims screens (`@responsive.*claims`, 162 cases)
  passed 155 and 161 in two reruns, every failure again `ERR_NETWORK_CHANGED`, and the last
  one (`claims-build` 1280 warm ar) passed alone. Every route passed at 375, 768 and 1280 in
  at least one run with the bell in the shell.
- 2026-10-10: Phase 8 follow-ups on `feat/8-followups` (from `phase/8`, ADRs 0018, 0019): admission
  in error (cancel with an `admission_cancel` reason and a second person's credentials; unbilled
  bed nights voided through the one documented exception to "performed is terminal",
  `line_guard` allows it only for a bed night of a cancelled admission; invoiced nights block
  until the cashier credits them); dispense returns (`/pharmacy/returns`, stock back into the
  original batch through the stock engine, reason required, second approver for billed lines,
  refunds stay with the cashier's credit note); the `display` kiosk role (12th role, only
  `visits.view_display`, 403 sweep over the whole contract); portal codes from the patient's
  file with a printable slip and `POST /api/portal/access-codes/{id}/revoke`; a second person
  for claims rebills and write-offs behind `Policy.claims_second_approver` (default on,
  amends ADR 0012); `Item.generic_name_ar` (item screens, admin, import template, Arabic stock
  lists). Migrations: core 0012-0015, visits 0004, orders 0004, pharmacy 0005-0006, claims
  0004, portal 0004. Results: `make check` green (backend 2201 passed, frontend 486 passed,
  ruff, mypy, eslint, prettier and tsc clean, no missing migrations, API contract in sync;
  shellcheck not installed here). e2e: `@followups` 12 specs passed; with `@admin`, the
  admin-policies, claims-detail, nursing-beds and pharmacy-returns matrices and the route
  registry 121 of 121 passed; earlier runs on the branch: `@nursing|@pharmacy|@followups` with
  the nursing-beds and pharmacy-returns matrices 50 passed (2 console-filter failures fixed,
  then `@followups` 5 of 5); display role, `@patients`, `@admin`, `@auth`, queue-display 71
  of 73 (the 2 failures were e2e_fixture processes hitting a half-edited admin file of this
  branch, both passed in the next run); `@followups|@claims|@portal|@pharmacy` with the
  patient-portal-code and pharmacy list matrices 121 of 121. ADR numbers: 0017 is reserved for
  `feat/8-cycle`; the next free one is 0020.
- 2026-10-10: Phase 8 docs and operations on `feat/8-docs` (from `phase/8`): `README.md`; Arabic
  user guides with English summaries in `docs/guides/` (12 roles including the waiting-room
  display, basics, patient portal; labels and routes checked against the ar locale files and
  route files, phase 8 follow-up screens documented as they will exist); runbooks reviewed and
  completed (new `operations.md` and index; restore drill, post-restore checks, update history
  and first-run steps; commands checked against the scripts, Makefile and compose file);
  `infra/update.sh` writes `ops.UpdateRun` through `manage.py record_update` (ops migration
  0004, columns with database defaults for rollbacks); `manage.py integrity_check`
  (`apps/ops/integrity.py`, `domain/integrity.py`); `infra/backup/restore-drill.sh` and
  `infra/tests/test_restore_drill.sh`; the CI infra job gets the backend environment
  (`REQUIRE_DJANGO=1`); ADR 0020. Results: `make check` green (backend 2136 passed, frontend 485
  passed, ruff, mypy, eslint, prettier and tsc clean, no missing migrations, API contract in
  sync; shellcheck not installed here). `make infra-test` 67 checks passed (pgbackrest conf 6,
  update.sh 26, app entrypoint 4, db roles 14, backup/restore 11, restore drill 6). No e2e run:
  no screen changed.
- 2026-10-10: Phase 8 integration on `phase/8`: merged `origin/main` (wave c, PR #7, `39dd731`;
  same tree as `phase/8`, no file changes), `feat/8-followups` and `feat/8-docs`, in that
  order, `--no-ff`. Conflicts: followups merged without any; docs: `CHANGELOG.md` and
  `PROGRESS.md` only (both entries kept). `docs/ARCHITECTURE.md` merged cleanly: the docs
  branch's layout, `make infra-test`, ops app, integrity-check and infra-test rows sit beside the
  followups' 4.4 rule 6 exception and the 12-role line in 4.10. No migration clashes (core
  0012-0015, visits 0004, orders 0004, pharmacy 0005-0006, claims 0004, portal 0004 from
  followups; ops 0004 from docs), so no merge migration; `errors.json` and the generated API
  files were touched by followups only, and `make api` reproduced them byte for byte (api-check
  in sync). ADRs 0018, 0019, 0020 present; 0017 stays reserved for `feat/8-cycle`. Results with
  `DB_NAME=dev_hospital_merge8`, `TEST_DB_NAME=test_hospital_merge8`: `make check` green
  (backend 2228 passed in 19 min, frontend 486 passed; ruff, ruff format, mypy, eslint,
  prettier, tsc for frontend and e2e clean; no missing migrations; API contract in sync;
  shellcheck not installed here); a fresh `migrate` of `dev_hospital_merge8` applied every
  migration; `make infra-test` with `REQUIRE_DJANGO=1` 67 checks passed (pgbackrest conf 6,
  update.sh 26, app entrypoint 4, db roles 14, backup/restore 11, restore drill 6);
  `make e2e E2E_GREP="@followups|@nursing|@pharmacy|@claims|@portal|@patients|@admin|route
  registry"` 76 of 76 passed (20.9 min), no flakes; `manage.py integrity_check` on the e2e
  database afterwards (returns, cancelled admissions, claims, portal data) passed every check.
  The full e2e runs after `feat/8-cycle` is merged.
- 2026-10-26: pre-trial PR 1 on `fix/9-pre-trial-correctness` (inspection F01, F04, F05, F07,
  F08, F09, F10, F11; ADRs 0024, 0025). F01 root cause confirmed here: on a database created
  with `LC_CTYPE=C`, `similarity('فاطمة إبراهيم', 'فاطمة إبراهيم')` is 0 (no trigrams for
  Arabic letters), on `en_US.UTF-8` the inspection's spelling pair scores 0.47 raw and 1.0
  after folding. Migrations: pharmacy 0007 (expiry trigger), payments 0005 (refund schema,
  stops on rows that do not fit; proven on a scratch database with an old-shaped row).
  Results: `make check` green (backend 2403 passed in 13.8 min, frontend 579 passed; ruff,
  ruff format, mypy, eslint, prettier, tsc for frontend and e2e clean; no missing migrations;
  API contract in sync; shellcheck not installed here). `make e2e
  E2E_GREP="@pharmacy|@reports|@cashier|@ops|@admin|@patients"` 84 of 84 passed (10.3 min).
  `REQUIRE_PG=1 REQUIRE_DJANGO=1 make infra-test` 68 checks passed (pgbackrest conf 6,
  update.sh 26, app entrypoint 5, db roles 14, backup/restore 11, restore drill 6; the drill's
  `integrity_check` now includes `search_locale`). Playwright inventory: 1998 tests in 55 files.
- 2026-10-26: pre-trial PR 3 on `feat/9-session-reauth` (F06, F12, restart spec; ADR 0026).
  Results: `make check` green (backend 2412 passed, frontend 585 passed; lint, types,
  migrations, API contract clean). `make e2e
  E2E_GREP="@pretrial|@restart|@followups|@auth|@clinic|display"` 62 of 62 passed (6.7 min); the
  restart spec reached both sync points (before and after the payment commit) and recorded each
  payment exactly once.
- 2026-10-26: pre-trial PR 4 on `feat/9-clinic-prints` (F03). Core migration 0018 (template
  document `referral`). Results: `make check` green (backend 2416 passed, frontend 585 passed;
  lint, types, migrations, API contract clean). `make e2e E2E_GREP="@prints|@admin|@clinic|
  clinic-prescription-print|clinic-referral-print|route registry"` 71 of 71 passed (7.6 min),
  including both print routes in the responsive matrix (3 viewports x 3 themes x 2 languages).
- 2026-10-27: marketing page at `/login` on `feat/marketing-login-page` (ADR 0027, D-0019). `/sign-in`
  is the staff sign-in; `MARKETING_SITE` (default off) is read from the new public
  `GET /api/ops/site`. Results: backend 2431 tests (3 fixed after adding the public operation to
  the allowlists), frontend 625 passed (lint, types, lint-ui, tokens, API contract clean);
  `make e2e E2E_GREP="@marketing|@auth|route registry|..."` 28 `@marketing` tests (matrix 3x3x2,
  CTA count, real sign-in, weight, contact) and `@auth`, sign-in/login responsive all passed.
- 2026-10-29: public site work order, Phase 0 (docs only) on `docs/public-site-phase0`: ADRs 0028 and 0029
  (proposed), `docs/inspection/public-site-impact.md`, FEATURES 15.3-15.5 (SMS renumbered to 15.5), FLOW
  step 1 subsection. Release trains A: phases 1-3, B: phase 4, C: phase 5, phase 6 for LAN installs only.
  No application code, migration or server touched. Owner review the same day: one domain and one host
  (no public listener), `require_approval` seeded off for existing installs (any `patients.Patient` row),
  guest history retention accepted, default limits accepted; ADRs 0028 and 0029 accepted.
- 2026-10-29: public site work order, Phase 1 (switches and enforcement) on `feat/public-site-phase1-switches`
  (ADR 0028, 0029): `core.PublicSiteSettings` (three switches, booking rules moved from env, accepted abuse
  defaults stored), `core.manage_public_site` with the grant-copying migration, service guards
  (`SITE_DISABLED` 404, `ONLINE_BOOKING_DISABLED`, `PORTAL_DISABLED`), sessions ended when tracking turns off,
  `GET /api/portal/center-identity`, `center_site`/`online_booking`/`patient_tracking` in `GET /api/ops/site`,
  root `/` precedence, `/administration/public-site`. Results: `make check` green (backend 2478 passed,
  frontend 646 passed, lint/types/api drift clean); `make e2e` for `@public-site|@marketing|@portal|@auth`,
  login/sign-in/portal/dashboard/admin-public-site routes: 401 passed, 19 failed on the first run (center-page
  spec reading the name from the page answer, two label/state bugs in the new spec), all 28 re-run passed after
  the fixes. Not yet built (later phases): approval, guest booking, the abuse limits' enforcement.
- [x] Public site Phase 1: switches and enforcement.
- 2026-10-29: client address behind a host reverse proxy (ADR 0028 decision 6, implementation note) on
  `fix/trusted-proxies`: the compose Caddy trusts `CADDY_TRUSTED_PROXIES` (empty default = LAN edge overwrites
  forged headers), `client_ip` reads X-Forwarded-For from the right past `DJANGO_TRUSTED_PROXIES` (default
  `private_ranges`), runbook install.md "Behind a host reverse proxy". Results: `make check` green (backend 2483
  passed, frontend 646 passed, lint/types/api drift clean); `make infra-test` all suites passed incl. the new
  `test_caddy_trusted_proxies.sh` (6 checks, Caddy 2.11.7; CI docker job runs it with the web image's Caddy).
  Owner action on OVH (prod and demo): `CADDY_TRUSTED_PROXIES=private_ranges` in `.env`, recreate `web`.
- [x] Trusted proxies: real client address behind the host Caddy.
- 2026-10-29: public site work order, Phase 2 (website content) on `feat/public-site-phase2-content`
  (ADR 0029 H, D-0021): `CenterPage` hero/facilities/reasons/accessibility/policies/maps link and six
  switches; `CenterMedia` (PNG/JPEG/WebP <= 2 MB, checked by content in `domain.images`), `CenterFaq`,
  `Testimonial` (approval under new `core.approve_testimonial`), doctor qualifications/bio/photo,
  `Payer`/`Service.show_on_site`; all tracked by pghistory; `GET /api/portal/center-media/{id}`;
  public answer extended (pinned fields, never prices); admin sections at `/administration/center-page`;
  `CenterPage.tsx` sections in the fixed order. Results: `make check` green (backend 2560 passed,
  frontend 646 passed, lint/types/lint-ui/api drift clean); `make e2e` for
  `@portal|@marketing|@public-site|admin-payers|admin-price-lists` 152 passed (center page: full/sparse/
  empty x 375/768/1280 x 3 themes x ar/en with axe, 65 tests). A first broader run beside `make check`
  timed out on four `@responsive` admin routes under machine load; they passed alone.
- [x] Public site Phase 2: website content.
- 2026-10-29: public site work order, Phase 3 (availability hardening) on `feat/public-site-phase3-availability`
  (ADR 0029 C, E; owner decisions of 2026-10-29: no overbooking ever, WireGuard to the OVH host for LAN edges):
  `AppointmentStatus.REQUESTED`, `source`, `expires_at`, `approved_by/at`, `btree_gist` exclusion constraint with a
  pre-check that lists overlapping pairs, `domain.appointments` (state machine, expiry, review window),
  `domain.availability` (free slots), lazy expiry under the doctor lock plus the hourly maintenance sweep,
  approve/reject endpoints (`visits.manage_online_bookings`) with Approve/Decline on the doctor's day,
  `DoctorTimeOff` (+ dialog on the doctors' schedule list), `DoctorProfile.online_bookable` (kept for current
  portal-bookable doctors where online booking is already on), portal reschedule, patient-facing booking
  statuses, the new rules on `/administration/public-site`. Results: `make check` green (backend 2657 passed,
  frontend 646 passed, lint/types/lint-ui/api drift clean); `infra/tests/test_db_roles.sh` 14 checks passed
  (owner creates `btree_gist`); `make e2e` for `@availability|@portal booking|@patients|route registry` and the
  responsive matrix of appointments, admin departments/public-site/center-page, portal book/reschedule: 139 passed,
  4 failed on the first run (two spec mistakes: the decline dialog needs a chosen reason, an inexact text match),
  all 8 re-run passed after the fixes. A first `make check` run failed only because a second pytest run on the
  same test database overlapped it, plus one real finding (DoctorTimeOff missing from the admin), fixed.
- [x] Public site Phase 3: availability hardening.
- 2026-10-30: public site work order, Phase 4a (guest booking and reception inbox, backend only) on
  `feat/public-site-phase4a-guest-backend` (ADR 0029 A9, C, D, F, G; "Phase 4a as built" in the ADR):
  public doctor/day/slot reads, `GET /api/portal/challenge` (offline proof-of-work, `domain.proof_of_work`),
  `POST /api/portal/guest-bookings` (Idempotency-Key, `portal.IdempotentRequest`, reference + PIN once,
  per-phone / per-doctor-day / per-address caps, no patient, visit, line, invoice or payment), guest sign-in and
  cookie session (`portal.GuestBookingAccess` follows the reschedule chain, `GuestSession`, uniform 401, lock
  after 5, 429), guest view/cancel/reschedule/sign-out, staff inbox API under `/api/visits/online-bookings*`
  (list, approve, reject, cancel on behalf, reject-phone, link-patient, reissue-pin; wa.me links,
  `domain.guest_booking`), notification kinds `online_booking_requested` / `online_booking_cancelled_by_patient`,
  `PortalEvent.kind` / `PortalThrottle.scope` widened (`portal/0006`), maintenance purge and 90-day retention.
  Results: `make check` green (backend 2709 passed, frontend 646 passed, lint/types/lint-ui/tokens/api drift
  clean); e2e not run locally (no screens in 4a), CI runs the suite. A first `make check` failed on one sweep
  (`test_display_role`) that needed the new public operations listed; fixed.
- [x] Public site Phase 4a: guest booking and reception inbox backend.
- 2026-10-30: public site work order, Phase 4b (guest booking and reception inbox screens) on
  `feat/public-site-phase4b-guest-ui` (ADR 0029 "Phase 4b as built"): `/portal/book` (doctor/day/slot, name +
  phone, review with fees at reception and the cancellation policy, confirmation with reference + PIN once,
  wa.me share, print), Idempotency-Key per attempt in sessionStorage with its solved challenge, proof-of-work in
  a Web Worker with a bundled SHA-256 (`src/portal/guest/`), `/portal/booking` (guest sign-in, view, cancel,
  reschedule, sign-out), "Book online" calls on the center page / off page / patient sign-in gated by the new
  `guest_booking` of `GET /api/ops/site`, reception inbox `/visits/online-bookings` (nav, filters, approve,
  decline, cancel on behalf, decline-all-from-phone, link to file, reissue PIN shown once, WhatsApp, check-in),
  notifications now open the inbox, guest and abuse limits on `/administration/public-site`. Results: vitest
  guest suite 36 (SHA-256 and PoW vectors from `domain.proof_of_work`, attempt/key reuse, form validation);
  e2e locally for the touched specs and responsive rows (`@guest-booking`, `@online-inbox`, `@public-site
  switches`, `@portal center page|booking|sign-in`, new routes x 3 widths x 3 themes x 2 languages): 147 + 5
  passed after fixing three spec mistakes (console 401 before login, picker selector, plural key).
- [x] Public site Phase 4b: guest booking screens and the reception inbox screen.
- 2026-10-30: public site work order, Phase 5 (patient tracking) on `feat/public-site-phase5-tracking` (ADR 0029 I,
  "Phase 5 as built"): `domain.portal_status` visit / order / payment families and `booking_notice` (Hypothesis
  totality over every enum product), `GET /api/portal/visits`, `GET /api/portal/visits/{id}/timeline` (no prices
  beyond the patient's share, no staff notes, results only once approved), `portal.PatientNotice` (fixed by
  triggers except one `read_at`) written through `patients.notify` inside the event's transaction from the visits
  booking transitions (create, approve, decline, cancel, expire, move) and `lab.approve_results`; inbox
  `GET /api/portal/notices`, `POST .../{id}/read`, `POST .../read-all`; screens `/portal/visits/$visitId` (from
  "Your visits" on the appointments page), `/portal/notices` and the header bell with the unread badge. Results:
  `make check` green (backend 2761 passed, frontend 683 passed, lint/types/lint-ui/tokens/api drift clean); e2e
  locally `@tracking` and the responsive rows of portal-visit / portal-notices / portal-appointments / portal-home:
  77 passed. A first `make check` failed on two classification tables that must name every new model / patient
  operation (admin registration, patient-session table); fixed.
- [x] Public site Phase 5: patient tracking.
- 2026-10-30: public site work order, Phase 6 (edge deployment and handover) on `feat/public-site-phase6-edge`
  (ADR 0028 and 0029 "Phase 6 as built"): `infra/edge/edge.caddy` (imported per center by the vendor host's
  Caddy; exact path and method allowlist derived from the contract: 39 API operations, the SPA files and `/`,
  `/portal*`, `/verify/*`; everything else refused, `GET /api/auth/me` answered 401 at the edge, raw `%`, dot
  segments, `//` and `\` refused, 256 KB body limit, HSTS, `X-Forwarded-For` overwritten), fallback page (503
  with the tunnel or center down, 404 for refused pages), WireGuard templates for the host and the center
  (placeholders only, firewall rules: only the web port through the tunnel, no center-to-center) and a systemd
  drop-in; `infra/tests/test_edge_allowlist.sh` (every operation of `frontend/openapi.json` through the edge,
  the staff surface by name, traversal, XFF, fallback, tunnel down, example configs) in `infra/tests/run.sh` and
  the CI docker step with the web image's Caddy; runbook `docs/runbooks/public-edge.md`; guides
  `online-bookings.md` (reception) and `public-site.md` (administrator). Deviations: static fallback (not a
  cached center page), no edge rate limit (stock Caddy), `/api/auth/me` synthesized. Results: `make check`
  green (backend 2761 passed, frontend 683 passed, lint/types/lint-ui/tokens/api drift clean); `infra/tests/run.sh`
  all 8 scripts passed locally (edge 17 checks; mutations adding a staff path or dropping a public one fail it).
- [x] Public site Phase 6: edge deployment and handover. The public site work order is complete.
- 2026-10-30: center website redesign on `feat/center-site-redesign` (owner request; D-0022): task-first first
  screen (book online, open my booking, sign in; call, WhatsApp, directions, today's hours, each only with its
  switch or data, `portal/lib/center-tasks.ts`), identity-only hero with a short photo banner on phones, soft
  `site-card` surfaces, subtle glass (header, floating phone bar with book/sign-in/call, hero status chip) with
  solid fallbacks, hover/press lift, one-time section rise and smooth accordions (all off under reduced motion),
  and a site footer (`CenterFooter`: contact, hours summary, quick links, language/theme, copyright, "Powered by
  Sting Systems" → stingdev.pro). No API change. Results: `make check` steps green (backend 2761 passed,
  frontend 691 passed, lint/types/lint-ui/tokens/api drift clean); e2e `@portal center page`, `@public-site
  switches`, `@guest-booking` 86 tests, all passing after one test expectation fix.
- [x] Center website redesign (task-first, soft UI, footer).
- 2026-10-30: release images built in CI and published to ghcr.io (ADR 0030, `feat/ghcr-images`): CI `publish`
  job (after all jobs, push to main or `v*` tag) pushes `ghcr.io/stingcompiler/healthfull/{app,web,db}` tagged
  `sha-<7>`, `main`, the release tag (db also `16`); `DB_IMAGE_REGISTRY` keeps a running server's db image;
  `update.sh` checks/pulls the db/backup image in step 1 and refuses `main`/`latest`; runbook
  `docs/runbooks/registry.md` (token, login, one-time switch, routine deploy).
- [x] CI-built images in ghcr.io; deploy = `git pull` + `update.sh --tag sha-<7>`.
- 2026-10-30: guest booking pages redesign on `feat/guest-booking-redesign` (owner request; D-0023): `/portal/book`
  and `/portal/booking` take the center website's header, width and footer (`sitePage()`); a four-step stepper
  (`guest/steps.ts`) at every width; from lg the step beside a sticky summary (choice, fees at reception,
  cancellation policy); `SiteSlotChooser` (doctor cards, a day chip row with page buttons, a time chip grid, each
  revealed only when choosable); a glass action bar sticky inside the step on phones and tablets; the entry
  alternatives as one line of links; `/portal/booking` with a help card beside the form and the opened booking as
  one card with change/cancel rows. Behaviour and test ids kept; no API change. Results: `make check` green
  (backend 2761 passed, frontend 698 passed, lint/types/lint-ui/tokens/api drift clean); e2e `guest-booking`,
  `switches`, `center-page` 88 passed; responsive rows `portal-guest-book*` 36 passed.
- [x] Guest booking pages redesign (stepper, summary, website frame).
- 2026-10-31: patient booking unified with the guest booking on `feat/patient-booking-unify` (owner requests; D-0024):
  (1) fix: the stepper's words overlapped on phones (`/portal/book`, 320-414, ar and en; the open step's name was
  `nowrap` in a squeezed flex item). One `Stepper` (`components/BookingParts.tsx`, was `GuestParts.tsx`): a column
  per step, names wrap under their marks from md, phones show marks plus the open step's name and "Step x of n" on
  their own line. New e2e check `expectStepLabelsApart` (painted text never intersects or spills; verified to fail
  on the old stepper) in `guest-booking` (320/375/390/414/768, ar/en, 150% text), `booking` and the responsive
  matrix. (2) `/portal/appointments/new` and `/portal/appointments/{id}/reschedule` use `SiteSlotChooser`, a
  two-step stepper (doctor and time, check and confirm), a sticky summary beside the step from lg (screen widens
  from lg only, `patientBookingPage()`), and the glass action bar above the phone tab bar; still in the portal's
  signed-in shell. Old `SlotChooser` removed. Same calls, errors, notice and redirect. Results: `make check` green
  (backend 2761 passed, frontend 702 passed, lint/types/lint-ui/tokens/api drift clean); e2e `guest-booking`,
  `portal booking` and responsive rows `portal-book*`, `portal-reschedule`, `portal-guest-book*`,
  `portal-appointments` 101 passed; `public-site switches` 12 passed.
- [x] Patient booking in the guest booking's design; stepper overlap fixed.
- 2026-10-31: flaky center page e2e fixed on `fix/center-faq-flaky`: "the FAQ opens like an accordion, and reduced
  motion keeps everything still" failed 19 of 20 runs on main. Cause: not a spinner but CSS transitions (FAQ chevron,
  summary focus ring): the global reduced-motion rule set `transition-duration: 0.01ms` on every element, and the
  default `transition-property: all` turned that into a transition on every style change, still `running` in the
  frame the test sampled. Product fix in `design/index.css`: transitions 0s (and on `::details-content`), animations
  keep 0.01ms. Assertion unchanged in intent; it now lists what runs. Results: spec `--repeat-each=20` 1/20 before,
  20/20 after, `--repeat-each=50` 50/50; `make check` green (backend 2761 passed, frontend 702 passed);
  `@portal center page` e2e 68 passed.
