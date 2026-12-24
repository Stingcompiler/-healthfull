# Market gaps work order (December 2026)

Owner request of 2026-12-23: close the gaps found by the market review, in this order, without
waiting for input. One PR per gap, merged in order, each with green CI. Independent gaps may be
built side by side, each from main in its own worktree, but they merge in order: the later one is
rebased onto main once the earlier one is merged.
Every gap gets its own ADR. The seven invariants stay; G1 changes the wording of invariant 6
only (from "effective that day" to "effective at that moment"), approved with this order.

Rules for every gap: additive migrations that run on live data; nothing an existing center does
today changes silently (new restrictions are policy switches, off by default); frozen documents
stay frozen; DB guards back every money and stock rule; ledger postings balance; reports, exports,
guides (ar), CHANGELOG, FEATURES and PROGRESS updated in the same PR.

- [x] **G1 Price change effective now** (ADR 0031). A price list version may start at the current server time
  as well as on a future date; never backdated. Several versions may start on one day, each with
  its start time, creator and a mandatory reason when it starts immediately. The approval of an
  invoice prices from the version effective at the approval moment and freezes it. If the total
  changed since the cashier saw the draft, approval is refused with a specific code and the new
  prices are shown, so a patient is never charged a total nobody told them.
- [x] **G2 Cost against selling price** (ADR 0032). Item margin view (latest and highest on-hand cost, current
  price, margin), below-cost warning on the item, at goods receipt posting and to the manager;
  target markup policy with suggested prices that can be applied as one new version (G1); gross
  margin report from dispensed batches' cost. Warnings never block a sale.
- [x] **G3 Confirmed money before performing** (ADR 0033). Policy: service kinds (e.g. drugs) whose lines need
  confirmed money, not a pending transfer. The line stays paid-pending and visible with its
  reason; it is released on confirmation, or by the existing perform-first authorization.
- [x] **G4 Bank statement import** (ADR 0034). CSV and Excel, column mapping saved per bank, matching by bank,
  normalized reference, amount and date. The import only proposes; a `payments.confirm_transfer`
  holder confirms. Lists what the statement lacks (possible forged notices) and what it holds
  that no payment claims. Re-importing the same rows is harmless.
- [x] **G5 Doctor fee share (5.14, 12.12)** (ADR 0035). Dated rules (percent or fixed; by doctor, then category
  or service), share earned on performed lines, basis billed or collected per rule; credit notes
  and rejected money reverse it in the current period; monthly statement, approved and frozen.
  Doctors still see no prices in the clinical screens.
- [x] **G6 Supplier debts and expenses (6.13, 8.16, 12.16)** (ADR 0036). Posted receipts owe the supplier; supplier opening
  balances, payments, aging. Expense categories and vouchers with approver and reason. Money out
  comes from the open shift, the safe or the bank, and enters expected cash and the shift report.
  Doctor statements of G5 are paid here. Operating result report (revenue, cost of goods, doctor
  shares, expenses).
- [x] **G7 Batch hold and temperature log.** (ADR 0037) Hold and release a batch with reason and approver; a held
  batch is never suggested, dispensed or transferred to a dispensing store, and the database
  refuses it. Temperature readings per store with limits; an excursion proposes holding the
  affected cold items.
- [x] **G8 Refund by bank transfer** (ADR 0038). Supersedes ADR 0024's cash-only rule: still from a credit note
  only, with approval; bank and unique reference recorded; posted to BANK, never to drawer cash.
  The request names the recipient, with a warning when it is not the payer; one person at a time
  sends it; a transfer the bank returned is reversed today with a reason.

Not built, on purpose: tax and electronic invoicing. Published reports oblige only dealings with
government; none mentions clinics or sales to patients, and no technical specification was found.
Revisit when the Taxation Chamber publishes one or a center is told to comply.
