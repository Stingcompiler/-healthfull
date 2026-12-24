# Changelog

All notable changes. Format: Keep a Changelog. Versioning: SemVer.

## [Unreleased]
### Added
- Refund by bank transfer (market gaps G8, ADR 0038): a refund from an approved credit note can be sent to an account instead of leaving a drawer. The request names the recipient, and warns when it is not whoever paid; a second person approves both. One person then takes it ("being sent"), so it is never paid twice, and records the bank and a unique reference, or that nothing was sent. It needs no shift and enters no shift report or expected cash. A cash refund the drawer cannot pay is changed to a transfer by a new request.
- A transfer the bank returned is recorded with its reason today, and the money is the patient's credit again. The adjustments report shows how each refund was paid and what came back; the dashboard and a notification say which refunds wait to be sent.
- Printed refund receipt for cash and transfer refunds. Recipients' names and accounts are shown in full only to those who approve or send refunds. New permission `payments.send_refund` (cashier supervisor, accountant, admin); integrity check `refunds`.
- Supplier accounts (market gaps G6, ADR 0036): from the day a manager starts them, every posted goods receipt is owed to its supplier. Receipts posted before that day never become debts; what is still owed on them is entered as opening balances. `/payables` shows what each supplier is owed by age, payments settle one or several receipts in part or in full, the rest can be kept as an advance, and an A4 statement prints. A debt is never overpaid, also when two people pay at once.
- Goods can go back to the supplier from their receipt: approved like a stock adjustment, they lower the stock and the debt together. When posting a receipt, one switch asks for its payment in cash on delivery.
- Payment vouchers (`PV-`) for expenses, suppliers and approved doctor statements: requested, approved, and paid from an open drawer, the safe or the bank with a unique reference. A paid voucher is never edited; it is reversed today with a reason. Policy "second approval above" (empty by default) refuses a requester who approves their own voucher above the amount. Nobody decides on a payment to themselves.
- Cashiers pay approved vouchers and record drawer expenses on `/cashier/payouts`, with a manager's login at the desk or a request that waits. The money leaves the expected cash and is listed on the shift report.
- Reports: operating result (revenue less cost of goods, doctor shares, expenses, write-offs and cash shortages, by month, with what is left out written on screen, print and Excel), expenses by category, supplier debts by age.
- Ledger accounts `SUPPLIER_PAYABLE`, `STOCK_PURCHASES`, `OPENING_BALANCE` and `EXPENSE`; integrity checks `supplier_accounts` and `vouchers`; permissions `payables.view`, `.record`, `.approve`, `.manage` and `.pay_from_drawer`.
- Doctor fee share (market gaps G5, ADR 0035): dated rules give the doctor who performed a consultation, procedure or lab test a percentage or a fixed amount, on what was billed or on what was collected. One rule governs a line; overlapping rules are refused, and a rule never changes what was already earned. Off until the first rule: nothing is calculated or posted before it.
- Monthly doctor statements (`/doctor-shares`): prepared by the accountant, approved after the month by someone other than the doctor, then numbered (`DRS-`) and frozen by the database. Late payments, credit notes, rejected transfers and bounced cheques change the next statement, linked to the original line; a negative month is carried forward. A4 print, Excel with every line, and the "doctor share statements" report.
- Performed services whose record names no doctor (a nurse marked them done) are listed, never guessed: a person says which doctor did them.
- A doctor can see their own approved statements (`/my-statements`) when the center turns on `doctor_shares.view_own`, which is off by default. Clinical screens still show no price.
- Ledger accounts `DOCTOR_SHARE` (expense) and `DOCTOR_PAYABLE` (owed to doctors), posted when a statement is approved, and the integrity check `doctor_payables`.
- Batches on hold (market gaps G7, ADR 0037): `/pharmacy/holds` puts a batch on hold in every store or in one, with a reason. It is then not suggested, dispensed, sold or transferred to a store that serves patients (`BATCH_ON_HOLD`, in the services and in the database); counts, write-offs, supplier returns and a transfer to a new `quarantine` kind of store stay possible. The dispense screen shows why and offers the next batch, and refuses a batch held while it was open. Another person releases it, with a reason (policy "a second person releases a batch hold", on by default). Held units count in the stock value, not in what is available: low stock, reorder, sale and the dearest usable cost leave them out, and lists and reports mark them.
- Recall list: a hold's page names the patients who were given the batch, with phone and quantities, for staff who may see patients.
- Temperature log (`/pharmacy/temperature`): fridges, freezers and rooms with limits the pharmacy sets, readings written by hand, late ones marked, wrong ones corrected by a new reading, and time without readings shown. A reading outside the limits proposes holding what is kept there; a person decides and the decision is recorded. No place, no alerts. New permissions `pharmacy.hold_batch`, `release_hold`, `view_temperature`, `record_temperature`, `manage_temperature_points`.
- Bank statement matching (FEATURES 6.10, ADR 0034): `/cashier/bank-statement` reads a bank's Excel or CSV statement with columns a person maps once per bank, shows what was read before anything is stored, and compares the deposits with the claimed transfers. Exact matches are ticked and confirmed together; matches without a reference, with another date or with several candidates are confirmed one by one with a chosen deposit. It lists transfers the statement does not contain on days it covers, and deposits no payment records. Loading confirms and rejects nothing; the same or an overlapping file adds nothing twice; one deposit confirms at most one payment, enforced by the database. New permission `payments.bank_statements` (cashier supervisor, accountant, admin). Not yet tried on a real bank's file.
- Confirmed money before performing (market gaps G3, ADR 0033): a policy, off by default, lists the service kinds that do not start, and whose stock does not leave the pharmacy, while they are paid by a bank transfer, QR or card payment nobody confirmed. Enforced in the services and by the database (`LINE_AWAITING_CONFIRMATION`). Pharmacy, lab, sample collection, nursing, the queue and the cashier's invoice say who waits, why and whom to ask; confirming the transfer releases the line without a reload. A perform-first authorization is the only exception.
- Pending transfers a patient is waiting on come first in "Transfers" and name the waiting services; with the policy on, the pending transfers and "paid, not performed" reports and the dashboard show them too. The integrity check verifies which lines unconfirmed money settles.
- Cost against selling price (ADR 0032): the "Cost and price" screen (`/pharmacy/margins`) shows each item's latest and dearest on-hand cost, its price on a list, margin and markup, and names every list that sells it below cost; the item page shows all lists. Below-cost warnings on the item, on a goods receipt before and after posting, as a notification to whoever keeps the prices and on the manager's dashboard. None of them stops a sale or a receipt.
- Target markup policy (unset by default) with suggested prices rounded up to a chosen step. A person edits and reviews them, then applies them together as one new price list version, now with a reason or on a date (`POST /api/catalog/price-lists/{id}/reviewed-prices`).
- Gross margin report (`gross_margin`): what drugs and supplies sold for against the frozen cost of the batches given out, by price list and item, net of credit notes and returns in the period they happened. The screen, Excel file and print say what it leaves out. Needs the finance and the stock report codes.
- Prices can change now (market gaps G1, ADR 0031): a price list version starts on a future day as before, or at once at the server's time with a mandatory reason; several may start on one day, each with its time, reason and author. "Start now" on a planned version (`POST /api/catalog/versions/{id}/start-now`), and "now" as well as a date for the bulk percentage update and the Excel price import. The screens say that the prices apply at once and warn about a version planned for a later day or copied from older prices. A percentage effective now is applied only to the version that was previewed (`PRICE_BASE_CHANGED`), so a repeated request never adds it twice.
- Approving an invoice needs the patient total the cashier saw: if prices changed since, the approval is refused (`INVOICE_TOTAL_CHANGED`), the draft shows the new prices, and the cashier tells the patient and approves again. Also for walk-in pharmacy sales. The approval dialog shows what the patient pays.
- Release images built by CI and published to the GitHub Container Registry (ADR 0030): a new `publish` job in CI, after every other job passes on a push to `main` or a `v*` tag (CI now also runs on `v*` tags), builds `app`, `web` and `db` for linux/amd64 with the `docker` job's layer cache and pushes `ghcr.io/stingcompiler/healthfull/{app,web,db}` tagged `sha-<7 hex>`, `main` and the release tag (db also `16`), with OCI labels linking the repository; `GITHUB_TOKEN` only, no new secret. A server deploys with `git pull` and `infra/update.sh --tag sha-<7 hex>` (about two minutes) instead of building for 40 minutes. New runbook `docs/runbooks/registry.md`: read-only token and `docker login`, the one-time switch of a server that built its own images (running images aliased under the registry name, database image kept), routine deploy, offline archive from the registry.
- `DB_IMAGE_REGISTRY` (default `IMAGE_REGISTRY`) names the db/backup image separately, so moving app and web to a registry never renames the running database image or recreates its container. `infra/update.sh` checks in step 1 that the db/backup image is on the host and pulls it only when missing (never builds it mid-update); a failed pull names `docker login ghcr.io`.
- `infra/update.sh --local-images`: update to images built on the same host with `infra/compose.sh build`, without a registry pull or an image archive (refused together with `--image-archive`; a missing image still stops the update before anything changes).
### Changed
- A line that corrects a credited one is linked to it (`ServiceLine.replaces`); migration `orders.0005` links existing corrections from the note the system wrote on them.
- Invariant 6 reads "effective at that moment" instead of "effective that day": an invoice freezes the prices of the version in effect at its approval. An approval and a price change effective now wait for each other. Migration `catalog.0005` gives every existing version the first moment of its day in Khartoum; no price, version or approved invoice changes its meaning.
- `infra/update.sh` refuses the moving tags `main` and `latest` (a rollback must return to the same image); deploy `sha-<7 hex>` or a release tag.
- Signed-in patient booking (`/portal/appointments/new`) and reschedule (`/portal/appointments/{id}/reschedule`) in the guest booking's design (D-0024), inside the portal's own header, tab bar and footer: doctor cards, a day chip row and a time chip grid revealed as they can be chosen; a two-step stepper (doctor and time, then check and confirm); from lg a sticky summary beside the step (doctor, day, time, "fees are paid at reception", cancellation policy, and the current appointment when moving it), the screen widening from lg only; a glass action bar above the phone tab bar. Same calls, errors, notices and redirect; one new tap (Next to the review). The old `SlotChooser` is removed.
- Guest booking pages (`/portal/book`, `/portal/booking`) redesigned in the center website's style for phones, tablets and large screens (D-0023): the website's header, width and footer ("Powered by Sting Systems"); a stepper (doctor and time, your details, review, confirmation) visible at every width; from lg the step beside a sticky summary (chosen doctor, day and time, "fees are paid at reception", cancellation policy); doctors as selectable cards, days as a chip row and times as a chip grid, each revealed only once it can be chosen (no placeholder cards); a glass action bar (Next, Back, Send) floating on phones and tablets; "have a patient file?" and "booked before?" as one quiet line of links. `/portal/booking` puts the sign-in form beside a help card (where the reference and PIN are, a lost PIN and reception's phone, a new booking) and shows the opened booking as one card (status, time, doctor) with change and cancel as clear rows. Behaviour unchanged (form check in a worker, one Idempotency-Key per attempt, uniform refusal, switches); no API or backend change, no prices.
- Center website (`/` and `/portal`) redesigned task-first for phones and large screens (D-0022): the first screen answers "what can I do here" with large cards (book online, open my booking, sign in to your file) and compact ones (call, WhatsApp, directions, today's hours), each shown only with its switch or data; the hero is the identity only, with the photo as a short banner on phones and an inset panel with a glass status chip from lg. Soft cards with the theme's elevation (none in dark), subtle glass on the sticky header and a floating phone action bar (book, sign in, call) with a solid fallback for `prefers-reduced-transparency` or no `backdrop-filter`, hover/press lift on action cards, a one-time section rise on scroll and smooth FAQ/policy accordions, all still under `prefers-reduced-motion`. New site footer: name and logo, contact, an hours summary, quick links (book, my booking, sign in, policies, staff sign-in), language and theme, copyright with the current year and "Powered by Sting Systems" linking to stingdev.pro (a plain link, new tab). No API or backend change; no prices on the page.

### Fixed
- Bank statement matching on a phone: the bank's text no longer shrinks to a few letters beside the amount; the amount and the button go below it.
- An Excel file that is a sound zip with broken contents answered a server error in every import; it now says that the file cannot be opened. The "no rows" and "too many rows" import messages no longer speak of patients for other files.
- Receiving a batch number that is already in stock kept the first cost, so a dearer second delivery vanished from the stock value and from every later dispense. The batch now carries the average cost of its units.
- Pharmacy service tests used fixed batch expiry dates (from 2026-12-01) that have since passed, so three dispense tests failed on any day after them; the dates are now relative to the day of the run (tests only).
- Booking stepper words overlapped on phones (`/portal/book`, 320 to 414 wide, Arabic and English): each step now has its own column, names wrap under their marks from md, and phones show the marks with the open step's name and "Step x of n" on their own line (D-0024). New e2e check `expectStepLabelsApart` (painted text boxes never intersect or spill) in the guest and portal booking specs and the responsive matrix.
- Reduced motion started a transition on every style change: the global `prefers-reduced-motion` rule set `transition-duration: 0.01ms` on every element, whose `transition-property` defaults to `all`, so a focus ring or the FAQ chevron still transitioned for a frame (the center page e2e "reduced motion keeps everything still" failed about 19 runs in 20). Transitions now take 0s and never start (also on `::details-content`); animations keep 0.01ms so `animationend` still fires. The e2e names any running animation or transition when it fails.

## [0.9.0-rc.1] - 2026-10-30
First release candidate for the pilot center: phases 0-8 of FEATURES, the pre-trial inspection fixes and the public site work order (phases 0-6). Deployed on the vendor's OVH host as image tag `v29-041e5a5`.
### Added
- `LICENSE`: proprietary, copyright Sting Systems (stingdev.pro), all rights reserved; use only under a written agreement.
### Fixed
- `infra/update.sh` now stops the `maintenance` container with `app` before migrating and recreates it on the new tag with `app` and `web` (also on rollback). Before, it kept running the old image's jobs against the new schema until someone recreated it by hand; found on the vendor host still running v26 maintenance under v29.

### Added
- Public edge for a LAN install and the public site handover (public site work order, Phase 6; ADR 0028 "Phase 6 as built"): `infra/edge/edge.caddy`, imported by the vendor's internet-facing Caddy once per center, forwards over a WireGuard tunnel (started by the center's server: no inbound port, no public address) exactly the 39 public, patient and guest operations of the API contract plus the SPA files and public pages (`/`, `/portal*`, `/verify/*`); every other path, method or encoded path is refused at the edge (staff sign-in, `/api/visits/*`, `/administration*`, `/sign-in`, Django admin, the staff-session portal operations), `GET /api/auth/me` answers 401 there, and a down tunnel shows a self-contained fallback page with the center's name and phone (fails closed). The visitor's address survives the chain (edge overwrites `X-Forwarded-For`, the center trusts only the edge's tunnel address). WireGuard templates with placeholders and a systemd drop-in. Infra test `test_edge_allowlist.sh` sends every operation of `frontend/openapi.json` through the edge (in `make infra-test`; CI runs it with the web image's Caddy). Runbook `docs/runbooks/public-edge.md` (enable, disable, rotate keys, what is exposed, verify, and the internet-facing server without an edge); guides `docs/guides/online-bookings.md` (reception inbox) and `docs/guides/public-site.md` (administrator settings, limits, retention, content, testimonials).
- Patient tracking (public site work order, Phase 5; ADR 0029 I "Phase 5 as built"): each visit opens as a timeline in the patient's words (`/portal/visits/{id}`, listed under "Your visits" on the appointments page): the booking it came from, arrival, every service ordered (ordered, pay at reception / paid, waiting / in progress / done / result published / cancelled; no prices), the visit's invoices (the patient's share: paid, outstanding, payment under verification, nothing to pay) and the end of the visit. A portal inbox (`/portal/notices`, a bell with the unread count in the header) tells a patient with a file when a booking is requested, confirmed, declined (with the reason's label), cancelled, moved or expired, and when a lab result is approved; each notice is written in the same transaction as its event (`patients.notify`), never changes except being read, and opens the result or the appointments. Guests get no notices. Another patient's visit or notice answers 404.
- Guest booking and reception inbox screens (public site work order, Phase 4b; ADR 0029 D, F, G "Phase 4b as built"): `/portal/book` lets a visitor without a file book a doctor's free time in three steps (doctor, day and time; name and phone; review with "fees are paid at reception" and the cancellation policy) and shows the booking reference and PIN once, with a "save these now" card, a WhatsApp share of the reference (never the PIN) and print. The request carries one `Idempotency-Key` per attempt kept in the tab with its solved form check, so a retry after a lost answer or a reload gets the same booking, never a second one; the form check runs in a Web Worker with a bundled SHA-256 (works on plain-HTTP LAN installs, no outside request) and shows its progress. `/portal/booking` opens the booking with reference and PIN (one message for every refusal, a locked booking needs a new PIN from reception): status in the patient's words, time, doctor, cancel, change of time, sign-out. The center page leads with "Book online" while booking is open to the visitor (patients signed in book from their file), and hides it otherwise; `GET /api/ops/site` gains `guest_booking`. Reception inbox `/visits/online-bookings` (front desk menu, `visits.manage_online_bookings`): filters by status, day and doctor; approve, decline with a reason, cancel on behalf, decline every request of one phone, link to a patient file, issue a new PIN (shown once), WhatsApp, check-in; the two online booking notifications open it. `/administration/public-site` gains the guest switch and the abuse limits (per phone, per doctor and day, per address and day, form-check strength, retention days).
- Guest booking and the reception inbox, backend (public site work order, Phase 4a; ADR 0029 A9, C, D, F, G): people without a file book a doctor's free slot on the website with a name and phone (`POST /api/portal/guest-bookings`, `Idempotency-Key` required, an offline proof-of-work from `GET /api/portal/challenge`, no CAPTCHA and no outside service) and get a booking reference and a 6-digit PIN shown once; the booking creates no patient file, visit, order, invoice or payment. Reference and PIN open that one booking under its own cookie (view, cancel, move before the cut-off; the access follows a moved booking), with one uniform refusal, a lock after 5 wrong PINs and per-address limits; guest, patient and staff sessions never open each other's operations. Limits from the settings row: open bookings per phone (2), requests per doctor per day (10), requests per address per day (5). The doctor, day and slot reads are public while online booking is on. Reception (`visits.manage_online_bookings`) gets the inbox API: list, approve, decline, cancel on behalf, decline every open request of one phone, link a booking to a file, issue a new PIN; every row carries a `wa.me` link with a prefilled Arabic and English status message (never the PIN). Receptionists are notified of new requests and online cancellations. Maintenance anonymizes unlinked guest bookings ended more than 90 days ago (the appointment history keeps earlier copies, accepted by the owner). The screens come in Phase 4b.
- Availability hardening (public site work order, Phase 3; ADR 0029 C, E): no two bookings of a doctor that hold a slot can overlap, ever (no overbooking; urgent patients come as walk-in visits): the booking service checks under the doctor's lock and a database exclusion constraint (`btree_gist`) refuses the rest, answered `APPOINTMENT_CONFLICT`; the migration first lists any overlapping bookings and stops without changing anything. Online requests: `requested` holds its slot until reception approves or declines it (new `visits.manage_online_bookings`, Approve / Decline on the doctor's day, reason, actor and time recorded) or it lapses (`request_ttl_hours`, never later than the booking lead time; expired lazily under the doctor's lock and by the hourly maintenance). Doctor time off (a "Time off" action on the doctors' schedule list): no slot inside it is offered or booked; bookings already inside it are listed, never cancelled silently. Doctors are offered online only when marked "Offered for online booking" (center page, doctor profile). Signed-in patients can change the time of a confirmed booking before the cut-off; the portal shows what each booking means for them (awaiting approval, confirmed, moved, declined, request expired, ...). `/administration/public-site` gains the approval, request lifetime, review window and reschedule settings.
- Center website content (public site work order, Phase 2; ADR 0029 H, D-0021): hero title, sentence and image, facilities (up to 20), reasons (up to 8), service names under their departments, doctors' qualifications, short biography and photo, accepted insurers (names only), questions and answers, testimonials (typed by staff, shown only once approved under the new permission `core.approve_testimonial`; new words need a new approval), accessibility, privacy and cancellation policy, and a plain maps link, each with its switch; "fees are paid at reception" beside the hours and never a price. Images are uploaded `CenterMedia` (PNG, JPEG or WebP, at most 2 MB, checked by content) served by `GET /api/portal/center-media/{id}` only while the website is on. All new rows are tracked by history; everything is edited at `/administration/center-page`.
- Public site switches and enforcement (public site work order, Phase 1; ADR 0028, 0029): `core.PublicSiteSettings` (history with reason) holds the three administrator switches (center website, online booking, patient sign-in) and the online booking rules, edited at `/administration/public-site` under the new permission `core.manage_public_site` (which now also guards the center page and its notices; a data migration copies every role's `core.manage_settings` grant). The services enforce the switches: the center page answers 404 `SITE_DISABLED`, the booking reads and booking 409 `ONLINE_BOOKING_DISABLED`, sign-in, every patient operation and issuing access codes 409 `PORTAL_DISABLED`; switching patient sign-in off ends every portal session. New public `GET /api/portal/center-identity` (name and logo, also with the website off); `GET /api/ops/site` carries `center_site`, `online_booking`, `patient_tracking`, and `/` shows the center website ahead of the vendor sales page for a visitor without a staff session.
### Changed
- On upgrade, an install whose online booking is on keeps every doctor its patients can book today offered online; otherwise no doctor is offered until an administrator marks one (ADR 0029).
- The portal booking rules (`PORTAL_BOOKING_LEAD_MINUTES`, `PORTAL_BOOKING_HORIZON_DAYS`, `PORTAL_MAX_OPEN_APPOINTMENTS`, `PORTAL_CANCEL_CUTOFF_HOURS`) moved from the environment to the settings row; their values at upgrade become the first values. On upgrade, an install with patient files keeps patient sign-in and booking on (approval off) and the website off: the center page at `/portal` stays hidden until an administrator switches the website on. A new install starts with everything off.
### Docs
- Phase 0 of the public website, online booking and patient tracking work order (`docs/PUBLIC-SITE-PLAN.md`): ADR 0028 (one domain and one host, app-level enforcement, optional LAN edge, root `/` precedence) and ADR 0029 (guest and patient booking, approval, abuse limits, site content), impact analysis `docs/inspection/public-site-impact.md`, FEATURES 2.5 / 15.2-15.5 and a FLOW note. Accepted with the owner's decisions of 2026-10-29 (no public listener; `require_approval` seeded off for existing installs; guest history retention accepted; default limits accepted); no code changed.
### Changed
- Public center page (/portal) redesigned for phones and large screens: one identity hero with the open/closed status and the next opening, a 1200px two-column layout from lg (notices, doctor cards and departments beside today's hours, contact and a how-to-sign-in guide), quick actions and a sticky bottom bar on phones, calm sparse-data states, labelled header controls (D-0020).
### Fixed
- Client address behind a host reverse proxy (ADR 0028 decision 6): the compose Caddy now keeps the `X-Forwarded-For` of the peers in the new `CADDY_TRUSTED_PROXIES` (empty by default: a LAN install still overwrites any forged header), so on an internet-facing server every visitor is no longer one address for the per-address sign-in and booking limits and the audit log. Django reads `X-Forwarded-For` from the right, skipping `DJANGO_TRUSTED_PROXIES` (default `private_ranges`), so a forged leading entry never wins. Infra test `test_caddy_trusted_proxies.sh` (run in CI with the web image's Caddy); runbook install.md "Behind a host reverse proxy".
### Fixed (pre-trial, inspection of October 2026)
- Printed prescription and referral letter from the clinic: A4, Arabic or English paper, the center's identity and the document's print template (new template document "Referral letter"), patient, allergies and diagnoses; never a price (F03).
- An ended session no longer throws away unsaved work: the page stays (hidden) behind a sign-in dialog; the same user carries on with the draft, another user never sees it (ADR 0026, F06).
- The waiting-room kiosk can be signed out (with a confirmation); the design guide shows in the user menu of system administrators only (F12).
- The restart e2e spec kills the server before and after the payment commit on every run, at a sync point instead of a fixed sleep, and asserts no duplicate payment in both.
- One permission sweep over the whole API contract and all 12 roles: every operation classified (public, any staff, ping, portal patient, or staff with its permission), 401/403/404 checked per class; no gap found (F02).
- Arabic fuzzy search and duplicate warnings need a database locale that sees Arabic letters: compose and CI pin `initdb` to UTF-8 `en_US.utf8` (the image default); `migrate` / `manage.py check --database default` fail with `patients.E001` and `integrity_check` reports `search_locale` when two Arabic spelling variants are not similar; install runbook section "Database locale" (F01).
- The database refuses dispensing an expired batch (`dispense_batch_not_expired`, judged on the center's day of the dispense) (F04).
- Database guard errors (`LINE_TERMINAL`, `PRICE_VERSION_LOCKED`, `BATCH_EXPIRED`, ...) answer 409 with a specific translated code instead of 500; every trigger code is mapped, checked against the schema by a test; SQL text is only logged (F05).
- The dashboard's stale-transfer alert follows `Policy.pending_transfer_alert_days`, like the verifiers' notification (F07).
- Refund schema: cash only, from a credit note; the migration stops and names any row that does not fit (ADR 0024, F08).
- The accountant no longer holds `billing.apply_discount` (ADR 0025, F11).
- Runbooks: rotating `DJANGO_SECRET_KEY` breaks the QR of every earlier receipt; rotation, recovery and the receipt check by number (F10). PROGRESS brought up to date (F09).

### Changed
- Patient portal home leads with what needs action (amount to pay and how to pay, results outside the normal range), then the next appointment, latest results and balance; each result names its status; the last card no longer sits under the phone tab bar. Portal sign-in links back to the center page and shows where the file number and code are printed on the receipt. The staff sign-in side panel shows the center's identity, today's date and opening status and today's notices instead of product claims (D-0018).

### Added
- The marketing page also opens at the site root `/` for a visitor without a session (ADR 0027 addendum); signed-in staff still get the dashboard, protected routes still go to `/sign-in`, `/portal` is unchanged.
- Marketing page at `/login` (ADR 0027, D-0019): a sales showcase for hospital and clinic buyers (hero with screenshot, a clinic day, one cycle from registration to reports, the seven rules as plain promises, a screen per role, runs on your own network, patient portal, FAQ), with one repeated "Sign in to the system" action (sticky header, after each section, sticky phone bar) to the staff sign-in, now at `/sign-in` (`/login` is its alias). A deployment setting, off by default: `MARKETING_SITE=1` (optional `MARKETING_CONTACT_EMAIL`, `MARKETING_CONTACT_WHATSAPP`), read by the SPA from the new public `GET /api/ops/site`, so no rebuild per deployment; every sign-in redirect follows it. No invented customers, numbers, prices or ratings; screenshots are WebP copies of the demo system (hero 40 KB); no outside request. Arabic and English, 3 themes, e2e `@marketing`.
- Public center page at the patient portal's door (`/portal`, ADR 0023): center identity, today's status and opening hours, doctors with clinic days (read from their weekly schedules), departments, active notices, contact (tel, WhatsApp, e-mail as plain links) and address, with one repeated "Sign in to your file" action; patient sign-in moved to `/portal/sign-in`. Kept from "Center page" (`/administration/center-page`, `core.manage_settings`) with fixed sections, visibility switches, hidden departments or doctors, and notices; `GET /api/portal/center-page` and `/center-logo` need no session, return only public fields and are limited per address. The staff sign-in and the portal header show the center's logo and name.
- Design tokens single source: DTCG JSON in `frontend/src/design/tokens/` generates `tokens.css` via `scripts/build_tokens.py` (`make tokens`, `make tokens-check` in `make check` and CI); contrast pairs shared between `scripts/check_contrast.py` and vitest; `docs/DECISIONS.md` records deviations from Design Reference v2.2. Generated CSS is byte-identical to the previous hand-written declarations (no visual change).
- Design tokens `chart-1..5`; neutral dashed `pending` and amber `attention` roles; `.num` utility on money, quantities, phones, barcodes and IDs; lint-ui `rtl-icon` rule (mirror whitelist from Design Reference 2.2 section 11).
- Density modes as tokens (`compact` on cashier and pharmacy, `comfortable` on the portal and the queue display), a status bar (operator, shift, time, connection) and F10 returns shortcut on the cashier and pharmacy desks, a shared documented shortcuts dialog, and a connection banner with two states (server unreachable, restored) driven by a health probe. Decisions D-0013 to D-0016.
- Project decision documents, architecture conventions, agent rules, ship-feature skill.
- Phase 0 backend foundation: Django 5.2 + django-ninja, env-driven settings, pure `domain/` package
  (money, splits, lockout, numbering, permissions; Hypothesis-tested), custom User with 11 roles,
  permission registry and override matrix, CenterProfile and Policy singletons, gap-free document
  numbering, reason codes, departments, rooms, doctor profiles, notifications, append-only auth events,
  pghistory audit on config models.
- Auth API: `/api/auth/{csrf,login,logout,me,me/preferences,change-password}` with session + CSRF,
  5-failure / 15-minute lockout (ADR 0004), forced password change; `/api/ops/health`.
- `manage.py export_openapi` and `seed_e2e`; OpenAPI committed at `frontend/openapi.json`.
- Phase 0 frontend foundation: React 19, Vite, TypeScript strict, Tailwind v4 with semantic tokens for
  three themes (light, dark, warm), bundled fonts, Arabic/English with RTL, typed API client generated
  from OpenAPI, shared component library, app shell, login, forced password change, dashboard,
  `/design` style guide, module placeholders, portal and 404 pages.
- Infrastructure: Makefile entry points, per-worktree ports and DB names (`scripts/`), Dockerfiles,
  compose, Caddyfile, backup/restore and update scripts, CI workflow, runbooks, local device agent.
- E2E harness (`e2e/`, `make e2e`): per-worktree e2e database, Playwright starting both servers, auth,
  offline (no non-local requests) and responsive specs (every route x 3 viewports x 3 themes x 2
  languages, screenshots to `artifacts/screens/`).
- ADRs 0002 (SPA administration at `/administration`), 0003 (light-theme primary foreground),
  0004 (sign-in, lockout and session semantics).
- Contract test that every navigation permission code is registered by the backend or listed as pending
  for a later phase.
- Short phone tab bar labels (`nav:short`) so no label is cut at 360px; e2e test for it.
- Phase 1 domain core: pure, Hypothesis-tested rules for the service-line state machine (credited
  units and `open_quantity`, replacement lines), dated price-list versions, coverage splits, invoice
  and credit-note positions, allocation and pooled patient credit, shifts, transfer verification,
  double-entry ledger postings, payer claims, stock (units, FEFO, moves) and lab results.
- Phase 1 schema for every app, with pghistory audit and database guards: `line_guard`,
  `dispense_line_eligible`, `claim_line_guard`, `version_guard`, frozen and append-only tables,
  open-shift checks, a commit-time journal balance check and `truncate_guard`.
- Phase 1 services: ordering and perform-first authorizations, invoicing and credit notes with
  re-billing, payments with allocation, transfer confirmation and rejection, refunds, cash handovers,
  shift close with a frozen report, payer claims and payer payments (transfer, cheque, cash),
  dispensing with partial dispense and returns, lab samples, results, approval and amendments.
- Ledger account `CASH_SAFE` for cash in the safe, with a supervisor or between shifts; opening
  floats, handovers and the close sweep post through it, so a drawer's ledger cash is its expected
  cash.
- ADR 0006 (Phase 1 money and stock rules) with the differences found against the code.
- Arabic and English text for every error code the backend raises (`errors` namespace); a contract
  test checks that every backend code is translated and that each placeholder is sent by every
  raise of its code.
- `infra/db/`: database roles `hospital_owner` (owns the schema; migrations only) and `hospital_app`
  (DML only), created on the db image's first start; `infra/db-roles.sh` creates or repairs them on
  an existing install and `--verify` reports any stray grant. A one-off compose `migrate` service
  runs migrations as the owner before `app` and `maintenance` start.
- E2E base catalog in `seed_e2e` (idempotent): departments, clinic rooms, wards and beds, three
  more doctor accounts and weekly schedules, services of every kind in Arabic and English, a cash
  price list and one list per payer with a version effective from the seed day (plus a scheduled
  +10% cash version), payers `AMAN` (70%, one pre-approval rule, one exclusion), `NAKHEEL` (fixed
  copay) and `RAHMA` (ceiling), drugs and consumables with unit hierarchies and two batches each in
  the main store and the pharmacy, lab tests with reference ranges, tills and reason codes.
- `manage.py e2e_fixture <name> --json`: named data builders over the services (patient, coverage,
  visit, order, invoice, approve_invoice, open_shift, pay, close_shift, paid_visit, catalog) that
  act as a seed user with that user's permission; test databases only. Apps can add their own in
  `apps/<app>/e2e_fixtures.py`.
- `e2e/helpers/api.ts`: logged-in, CSRF-aware API clients per seed user (`apiAs`), calls by
  OpenAPI operation id, and typed factories (`createPatient`, `createVisit`, `orderLines`,
  `approveInvoice`, `pay`, `openShift`, `closeShift`, `paidVisit`, ...) that use real endpoints
  through per-module adapters when they exist and the fixture command otherwise; documented in
  `e2e/README.md`, covered by `e2e/tests/helpers.spec.ts` (`@helpers`).
- E2E route registry split per module: `e2e/module-routes/<module>.ts` lists a module's screens
  for the responsive matrix (loaded automatically), and a route with path parameters builds its
  data with `resolve`.
- Wave a, patients and visits (FEATURES 0.9, 1.1-1.6, 1.8, 2.1-2.7): patient list, registration with
  duplicate detection, profile, coverage, merge with a reason code, Excel/CSV patient import with
  preview and validation (`/patients/import`), patient results in the global quick search, visits,
  queue board, token slips, the kiosk waiting-room display `/display/queue`, and appointments with
  free slots and a doctor's day agenda.
- Wave a, administration (FEATURES 0.1-0.3, 5.2, 5.5, 11.1, 13.1-13.3): users with role guards,
  the role permission matrix, center profile and policies, departments, rooms, doctors and weekly
  schedules, reason codes, the service catalog, dated price-list versions with bulk updates and
  withdrawal of scheduled versions, payers with contracts, coverage rules and exclusions.
- Wave a, doctor and orders (FEATURES 3.1-3.9, 4.1, 4.2): doctor queue and visit workspace with
  vitals, allergies (with recorded overrides), conditions, diagnoses, referrals, favorites,
  prescriptions and the order builder; withdrawing an unstarted line and removing a diagnosis
  record a reason; doctors see no prices and hold no billing permission.
- Wave a, billing, payments and shifts (FEATURES 0.10, 4.4, 5.3, 5.4, 5.6, 5.8-5.11, 6.1-6.9,
  7.1-7.6): the cashier desk (patient lookup, visit billing, draft invoices with per-line payer,
  pre-approval references, line cancellation and discounts approved by a supervisor at the desk,
  approval with frozen prices), payments by cash, transfer, QR, card and patient credit with
  allocation, unique transfer references with a supervised override, the transfers queue with
  confirmation and late rejection, credit notes, refunds, perform-first authorizations, shifts
  with opening float, close with variance, frozen report and manager review, cash handovers to a
  named receiver or the safe, receipts with a QR check screen and A4/80 mm printing of receipts,
  invoices and the shift report (ADRs 0008, 0009).
- Wave b, pharmacy (FEATURES 8.1-8.10, 5.12): `/api/pharmacy` (46 operations) and the pharmacy
  screens: dispense queue of paid or authorized lines with a scanner-friendly search, dispense
  dialog with FEFO batches, other batches with a reason, pack units, item barcode scan and partial
  dispense (rest kept open, or cancelled and refunded with a supervisor at the counter); item
  master with pack units, barcodes and stock card; goods receipts with batches and suppliers;
  stock adjustments with approval; count sessions with variances posted by a manager; transfers
  with send, receive, shortage approval and cancel; expiry (30/60/90 days) and low-stock reports;
  walk-in sale draft invoice for the cashier. Adjustment requests and transfer drafts refuse more
  than the batch holds when made. Stock batches are "التشغيلة" in Arabic.
- Wave b, laboratory (FEATURES 9.1-9.8): `/api/lab` (25 operations) and the lab screens: the
  work list of paid or authorized tests with collect, receive and reject (a rejected sample's
  draft values are discarded), a 50 x 30 mm tube label, result entry per parameter with
  high/low/critical flags from sex- and age-specific ranges, the supervisor approval queue
  (approval names the draft revision it read, `RESULT_CHANGED`), amendments as new versions
  with the history kept, A4 result print in Arabic or English, "test cannot be performed" with
  a billing approver's credentials at the bench for a paid test (credit note, refund at the
  cashier), the test catalog editor and the turnaround report (median and 90th percentile).
  New permissions `lab.cancel_test` and `lab.view_reports` (ADR 0010).
- Wave b, nursing (FEATURES 3.4 for nurses, 10.1-10.3, 10.5): the procedure desk at `/nursing`
  (paid or authorized procedures as large tablet cards, one-tap done with a five-second undo
  window or with a note, done today), `/nursing/visits` (inpatients and today's visits) leading
  to the nursing chart (vitals, nursing notes, the visit's procedures and admission), and the
  bed board `/nursing/beds` (wards and beds with occupants, admit on an open or a new inpatient
  visit, transfer, discharge, bed out of service, posting the nights due as lines for the
  cashier); `/api/orders/procedures`, `/api/clinical/nursing`, `/api/visits/inpatient`,
  `manage.py charge_bed_nights` (ADR 0011).
- Wave b, insurance claims (FEATURES 11.2-11.7): `/api/claims` and the claim screens. Payer
  receivables by stage (accrued, claimed, accepted unpaid, rejected unresolved, collected), the
  batch builder per payer and period, Excel export (Arabic or English) and A4 print in the payer
  layout, the payer's answer per line (accepted, partial, rejected with reason), rejected parts
  rebilled to the patient or written off with a reason, short-paid amounts written off, payer
  payments by transfer, cheque (cleared later) or cash into the recorder's shift, allocated per
  claim or oldest first, reversal of a bounced payment, and aging by payer (0-30, 31-60, 61-90,
  over 90 days). Only `claims.*` holders reach any of it (ADR 0012).
- Wave c, reports and the manager dashboard (FEATURES 4.5, 12.1-12.11): `/api/reports` with
  fourteen reports, each as JSON and as an Excel workbook (Arabic or English, formula-safe):
  daily revenue by department, doctor and payment method with pending transfers apart, shift
  variances, pending transfers by age (with uncleared payer cheques), discounts, credit notes,
  cancellations and refunds by user and reason, payer receivables by stage and age,
  requested-not-invoiced, paid-not-performed, performed-by-authorization, stock valuation,
  movement, count variance and expiry, visits by day, department and doctor (new against
  follow-up), lab turnaround and volume. Report figures are tested against the ledger. Screens:
  `/reports` (catalog by area), `/reports/<key>` (filters, figures, sections with totals and
  row search, cards on phones, Excel), `/reports/<key>/print` (A4, the browser saves PDF), and
  the home page for managers: today's confirmed collection, pending transfers, queue, alerts and
  two charts (recharts, theme colors). `DataTable` gains a totals row (ADR 0013).
- Wave c, operations (FEATURES 1.8, 8.13, 0.13, 13.8, 13.9, 13.10, 0.4 viewer; ADR 0014):
  Excel imports of patients, stock items with batches and opening stock (posted as a goods
  receipt from the `OPENING` supplier) and prices (into a version that starts after today) with
  preview, row errors, duplicate hints and templates at `/administration/imports`; in-app
  notifications with a top-bar bell and `manage.py notify_scan` (overdue transfers, shifts
  awaiting review, low stock, stale backup); the system status page (database, disks, version,
  migrations, backups and restore tests from the status logs, update history) with a manual
  backup request picked up by `infra/backup/backup-requests.sh`; the full CSV data export;
  the audit trail viewer. The maintenance loop now also runs `notify_scan` and
  `charge_bed_nights` as `BED_CHARGE_USER`, hourly.
- Wave c, patient portal (FEATURES 15.1, 15.2): `/api/portal` and the mobile-first screens under
  `/portal` (sign-in, home cards, appointments with online booking and cancellation, approved lab
  results with print, prescriptions and lab preparation, invoices and receipts), the public receipt
  check `/verify/<token>` behind the receipt QR, and a portal access code the cashier prints on the
  receipt. Web manifest and bundled icons, no service worker (ADR 0016).
- Phase 8, demo dataset: `manage.py seed_demo` and `make demo` (ADR 0017,
  `docs/runbooks/demo.md`). A demo center (five clinical departments, ten doctors with
  schedules, dated SDG price lists, three payers with different rules, 219 drugs and 14 supplies
  with batches and expiries, 50 lab tests with ranges, 500 synthetic Sudanese patients) and a
  month of activity played day by day through the services under a simulated clock: visits,
  orders, insurance splits, cash and transfers (pending, confirmed, rejected after close),
  credit notes and refunds, dispenses, approved results, procedures, admissions, reviewed shifts
  with variances, claims at every stage. Deterministic per seed, idempotent, demo databases only.
- Phase 8, e2e: the full FLOW cycle across every role through the UI with every non-localhost
  request aborted and asserted absent (`e2e/tests/cycle/full-cycle.spec.ts`, `@cycle`), and a
  backend hard-kill and restart mid-flow proving no money or stock is lost or doubled
  (`e2e/tests/cycle/restart.spec.ts`, `@restart`).
- E2E fast path: `manage.py e2e_fixture --serve` keeps one Django process per Playwright worker
  (JSON lines over stdin/stdout, single fixtures and batches); `fixtureBatch()` and
  `paidVisits()`; `E2E_FIXTURE_MODE=process` keeps the old one-process-per-call behaviour.
- Phase 8 follow-ups (ADRs 0018, 0019): an admission made in error is cancelled from the bed
  board with a reason and a second person's credentials, unbilled bed nights are voided and
  invoiced nights send the nurse to the cashier's credit note; dispense returns screen
  (`/pharmacy/returns`) putting units back into their batch, with a second approver for paid
  lines; the `display` role for the waiting-room kiosk (only the queue feed); portal access
  codes issued from the patient's file with a printable slip, and an explicit revoke; a second
  person approves claims rebills and write-offs behind the `claims_second_approver` policy
  switch (default on); items carry an Arabic generic name, used by the Arabic stock lists and
  the item import template.
- Phase 8 handover, documentation and operations (ADR 0020):
  - `README.md`: what the system is, architecture overview, developer quick start, deployment
    summary, feature map with FEATURES numbers, screenshot names, security model.
  - User guides in Arabic with English summaries (`docs/guides/`): one per role (the 12 roles,
    including the waiting-room display), shared basics, and a plain-language patient portal guide.
  - Runbooks: new `operations.md` (daily to quarterly checks, users and passwords, break-glass
    account, internet down, power cut, dead server, integrity check, troubleshooting); the
    restore-from-scratch drill, post-restore checks, update history and first-run steps in the
    existing runbooks; a runbooks index.
  - `manage.py integrity_check`: read-only check that the trial balance is zero and every entry
    balanced, AR_PATIENT per invoice and AR_PAYER per payer match the documents, shift cash
    matches, stock is never negative and equals its moves, and no allocation is orphaned.
  - `infra/backup/restore-drill.sh`: rebuilds a dump into a new database with the owner/app role
    setup, runs `migrate --check` (owner) and `integrity_check` (app role), counts key tables and
    records the result with the restore tests; tested end to end by `make infra-test`.
  - `infra/update.sh` records every run in `ops.UpdateRun` (from/to tag, result, start/end,
    migration plan, migrations applied, database restored, pre-update dump, reason, log tail,
    optional `--release-notes`) through `manage.py record_update`; an interrupted run is
    recorded as failed by the next one.
- Phase 8 polish (`feat/8-polish`, ADRs 0021, 0022):
  - Navigation reach per role with permission-filtered shortcuts (`NavItem.unless`): the
    cashier's walk-in sale, reception's bed board and approved lab results (new
    `/lab/approved-results`, `GET /api/lab/approved`), the nurse's sample collection (new
    `/lab/collect`, `GET /api/lab/collection`) and allergy editing from the nursing chart; the
    clinic entry is the doctor's (`clinical.write_note`).
  - The doctor closes a visit («ختم الزيارة», `POST /api/visits/{id}/close`, `visits.close`):
    only out of the queue (`VISIT_IN_QUEUE`) and not admitted (`VISIT_ADMITTED`).
  - Banks screen at `/administration/banks` (`payments.manage_banks`; list, add, rename,
    reorder, deactivate).
  - Notification kinds in one table (`apps/core/notification_kinds.py`) with recipients and
    permitted links; the bell opens only screens the reader may open.
  - Daily `integrity_check --daily` from the maintenance loop, recorded in `ops.IntegrityRun`,
    `integrity_failed` alert to administrators and managers, newest run and `INTEGRITY_FAILED`
    on the status page.
  - The update history shows every `UpdateRun` column (`/api/ops/updates`, status page).
  - One shared approver field set for every desk approval (`SecondApproverFields`,
    `ApproverFieldset`).

### Removed
- Unused permission codes `ledger.view` and `ledger.manage_accounts` (core migration 0016 deletes
  their matrix rows).

### Security
- Imports refuse formula cells and text starting with `=`, check the xlsx zip signature and
  unpacked size before parsing; the data export defuses CSV formula injection and records
  every export; the audit viewer hides secret-looking fields.
- Patient portal (ADR 0016): its own session cookie (HttpOnly, SameSite=Strict, path `/api/portal`,
  hashed token, 15-minute idle and 4-hour limit) that opens no staff endpoint; receipt access codes
  stored hashed, expiring, revoked by a newer code and locked after wrong attempts; uniform refusals
  with equal hashing work, per-file-number lockout and per-address throttle; every other patient's
  row answers 404; the public receipt check needs an HMAC token, shows initials at most and is
  rate-limited; portal answers are `Cache-Control: no-store`.
- Django admin login uses the same credential check as the API (lockout, audit, session idle policy)
  and refuses accounts that must change their password; unlocking an account is an audited admin action
  with a reason (ADR 0005).
- Per-address login limit (429 `RATE_LIMITED`); unknown usernames lock like real ones (no 401/423
  enumeration oracle); wrong current passwords on change-password count toward the lockout.
- Request ids in audit rows are always generated by the server; forged `X-Forwarded-For` values are ignored.
- Password policy rejects the user's own name, the center name and common local words.
- `seed_e2e` refuses databases that are not `e2e_*` / `test_*`; `admin` is a normal admin-role user and
  the superuser is a separate break-glass account. e2e reads `E2E_DB_NAME` only.
- Web container runs Caddy as a non-root user; published ports bind to `BIND_IP`.
- Protected tables refuse `TRUNCATE` from any role that does not own them, and `pgtrigger`'s
  session switch can no longer turn the guards off. A table owner or superuser can still bypass
  triggers, so production must run the app as a non-owner role (ADR 0006, `infra/db/`).
- The app and the maintenance job connect as `hospital_app`, which cannot `TRUNCATE`, alter or drop
  tables, disable triggers or turn on `pgtrigger`'s ignore switch; the superuser is left to the db
  container and the backup sidecar, and each service blanks the passwords it must not hold.
  `PUBLIC` loses `CONNECT`/`TEMP` on the database and `CREATE` on schema `public`.

### Changed
- UI: dashboard charts use the categorical chart tokens (hatched pending series); claim and receipt waiting states are neutral `pending` while states needing staff action stay amber; one font family (IBM Plex Sans Arabic + IBM Plex Sans) replaces Inter.
- Report permissions are one `reports.view_<area>` code per area (finance, exceptions, stock,
  visits, lab, dashboard); the unused Phase 0 codes (`reports.view`, `reports.financial`,
  `reports.operational`, `reports.stock`, `reports.lab`, `reports.dashboard`,
  `reports.export`) are gone (ADR 0013). `orders.services.report_*` take an optional department.
- The home page no longer shows placeholder zeros: managers get the dashboard, everyone else a
  list of their modules.
- Wave c integration (`wave/c`): reports, operations and the patient portal merged together
  with `main`'s transfer rejection fix. The top bar of every signed-in screen, the manager
  dashboard included, carries the notification bell; the administration area has no
  placeholder sections left (imports, system status, data export and audit are real pages;
  `AdminSectionPage` removed). The clinic doctor-states e2e setup gets the test timeout
  instead of the 30 s hook default.
- Phase 8 integration (`phase/8`): wave c from `main`, the phase 8 follow-ups (ADRs 0018, 0019)
  and the docs and operations work (ADR 0020) merged together; the user guides and runbooks now
  describe screens that exist on the same branch, and the restore drill's `integrity_check`
  passes on data from the new returns, admission-in-error and claims second-approver flows.
- Nurses hold `visits.admit` by default (they record the admission on the doctor's decision);
  the Nursing menu entry shows to holders of any nursing permission. A cancelled visit takes no
  nursing notes (`VISIT_CANCELLED`).
- `MeOut.language` / `MeOut.theme` are `null` until the user chooses; the SPA keeps the device's choice.
- `money()` accepts only plain positional decimals (Arabic-Indic digits normalised).
- Phone touch targets are 44px and phone text inputs 16px; menus, selects and the command palette show a
  solid highlight bar; focus is a solid outline everywhere.
- DataTable opens rows with a real button (table and cards) and switches to cards by container width.
- Tablet rail can expand to labels; phone tab bar sizes to the modules a role has.
- Backups: kernel (`flock`) locks, catch-up of missed backups and restore tests, media failures give a
  `partial` run that keeps the dump, stale partial files and scratch databases cleaned up, atomic restore
  swap. `update.sh` writes `.env` atomically, records its state and checks the web container.
- `make check` and CI fail on missing migrations; CI uploads e2e server logs.
- ARCHITECTURE 4.4-4.9 rewritten to match the Phase 1 implementation: `in_progress` and credited
  units, price-list version dates, claim withdrawal on credit, refunds, handovers, the chart with
  `CASH_SAFE`, the frozen shift report, the database guard list and the non-owner database role.
- `update.sh` refuses to run (exit 2, naming `infra/db-roles.sh`) until the role passwords exist,
  reads the migration plan and migrates as the owner, and re-applies the role grants after the
  backup. `restore-dump.sh` hands a restored database to the owner and re-grants the app role
  before the swap. Role passwords: 16-128 characters of `A-Z a-z 0-9 . _ - ~`.

### Fixed
- Phase 8 polish: the dispense override never offers an expired batch; the manager's
  "transfer rejected" link opens the patient file instead of a refused queue; error and help
  texts name every role that can act (shift review, refund approval, duplicate override,
  handovers, portal codes); `claims.shortfall.description` no longer calls the recorder the
  approver; every import column has a label; the `display` role is held alone
  (`DEVICE_ROLE_ALONE`); a short transfer receipt without an allowed approver answers
  `SECOND_APPROVER_REQUIRED` / `APPROVER_NOT_PERMITTED` instead of a bare 403.
- Rejecting a transfer no longer uses pending transfer money: a confirmed bounce takes back
  every credit-funded allocation that confirmed credit cannot cover, and rejecting a pending
  transfer recovers nothing and reports nothing uncovered (ADR 0015).
- OpenAPI components no longer collide between apps: visits publishes `VisitDepartmentOut`,
  `VisitDoctorOut` and `VisitRoomOut`, patients `PatientPayerOut`, so the admin screens type
  against the core and catalog shapes; a test fails on any repeated schema class name.
- The reason-code API and admin screen accept the `patient_merge` and `appointment_cancel`
  categories, with Arabic and English labels.
- The doctor billing access sweep (e2e) checks every billing and payments operation for a 403
  instead of reporting `fixme`.
- An empty credit note shows "Enter at least one unit to credit" under its lines (the message
  was filed under `qty.root` and never displayed).
- The helpers e2e spec no longer fails when a cashier spec has already added its `CSH70` payer.
- Billing `PatientSummaryOut` is published as `BillingPatientSummaryOut` so it no longer
  overwrites the clinic's patient summary in the OpenAPI contract.
- Cashier review (ADR 0008): a credit note is approved by someone other than its drafter
  (`CREDIT_NOTE_SELF_APPROVAL`) and a transfer confirmed by someone other than its taker
  (`SELF_CONFIRMATION_NOT_ALLOWED`); the transfers queue says when a closed shift's transfer needs
  the viewer's own open shift; the shift report lists desk line cancellations and voided drafts;
  money inputs refuse a third decimal; perform-first records who asked; one pager with the true
  total on the cashier queues; the payment method shows as selected; 80 mm print page rule fixed;
  credit-note quantities accept Arabic-Indic digits; 44px tabs on phones; Arabic wording fixes.
- Patient names are never truncated (four-part Sudanese names wrap instead of losing the family name).
- Error messages with placeholders (amounts, dates, bed codes, units) show their values:
  `translateError` passes the error's `details` to i18next for interpolation only.
- Arabic initials skip the article "ال" and stay separate letters; KPI trend values are read by screen
  readers; IDs inside translated text keep their order (`bidi` formatter); Arabic role and length
  messages corrected.
- Unknown `/api/` paths answer JSON 404 even without a CSRF token; `DoesNotExist`, Django
  `ValidationError` and `IntegrityError` map to 404 / 422 / 409.
- Transactional tests no longer wipe the migration seed for later runs (`--reuse-db`).
- Generic `DEBUG` / `SECRET_KEY` variables (e.g. Playwright's `DEBUG=pw:api`) no longer reconfigure Django.
- Patient names in the other script (an English name in the Arabic UI and the reverse) were cut at their
  beginning when too long; each name line now takes its own direction and stays aligned with the card.
