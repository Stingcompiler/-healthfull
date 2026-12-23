# 0033: Confirmed money before performing

Date: 2026-12-23. Status: accepted (market gaps work order, G3). Builds on 0006 (settlement),
0008 (who confirms), 0015 (patient credit). Related: 0018 (bed nights), 0024 (refunds in cash).

## Context
A fake banking app shows a forged "approved" notice. A bank transfer, QR or card payment starts
`pending`, and pending money settles service lines (0006), so a pharmacy could hand over drugs
against a picture on a phone and learn a day later that no money came.

## Decisions
1. **A policy, off by default.** `Policy.confirmed_money_kinds` lists the service kinds whose lines
   need confirmed money: consultation, lab, procedure, drug, consumable. Empty (the default, and
   what the migration gives an existing center) changes nothing. Bed nights cannot be chosen: a
   night is charged after it was given, under the stay's own authorization (0018), so there is
   nothing left to hold back.
2. **Stricter only.** Invariant 1 stays as it was; for the chosen kinds a line settled only by
   unconfirmed money is not enough to start. Nothing becomes performable that was not before.
3. **The fact is stored on the line, whatever the policy says.** `ServiceLine.unconfirmed_money` is
   true while the line is `settled` and would not be if every pending transfer on its invoice were
   rejected. Settlement writes it in the same transaction as `billing_status`. The policy is read
   when work starts, so switching a kind on or off takes effect at once, for old lines too, and
   the work lists stay one query.
4. **Which line of an invoice waits.** Confirmed money fills the lines in line order, the order
   settlement already uses; what it does not cover waits.
   - A line paid partly in cash and partly by a pending transfer waits until its whole patient
     share is confirmed.
   - A line fully covered by cash does not wait because of a transfer on a later line.
   - Payer-covered lines and lines with no patient share never wait: the payer's share is a
     receivable (invariant 7), not money anyone claims to have sent.
   - Patient credit is confirmed by construction: the unallocated part of a pending transfer is not
     spendable (0015). Money of a pending transfer allocated to an invoice later is still that
     pending transfer.
5. **Which payments.** Cash is always confirmed. Bank transfer, QR **and card** start `pending` in
   this system (there is no link to a card terminal), so all three wait. A center that trusts its
   terminal can have a second person confirm card payments at once from the slip; there is no
   per-method exception, because the exception would be the hole.
6. **Where it is enforced.** At the start of work and at every exit of stock: dispensing (queue,
   deferred rest, walk-in sale), sample collection (no result is entered without a sample), "done"
   on a procedure, calling and starting a consultation. In the services (`orders.require_workable`,
   `orders.require_dispensable`) and in the database, beside the guard that already existed: the
   `line_guard` trigger for a line, `dispense_line_eligible` for a dispensed line.
7. **Work under way is not trapped.** A test whose sample was taken is resulted and approved, and
   a consultation that began is finished, whatever happens to the policy or the transfer. Stock is
   different: the rest of a partly dispensed line waits, since handing it over is a new gift.
   Work performed before the policy was switched on is not touched.
8. **A transfer rejected after its confirmation** behaves as before: the line returns to `invoiced`;
   if it was performed, the patient owes it. The policy narrows the window, it cannot undo a bank's
   own reversal.
9. **One way past it**: the existing perform-first authorization (who, why, when, which lines),
   which may now also name a settled line that waits. No second override. Nobody confirms a
   transfer they took (0008), so a supervisor who takes a transfer needs a colleague, or records
   an authorization.
10. **Its own error**: `LINE_AWAITING_CONFIRMATION` from services and both guards. Unpaid stays
    `LINE_NOT_ELIGIBLE` or `QUEUE_NOT_READY`: the patient who paid is not sent to pay again.
11. **The screens say why.** The line's `state` stays `paid`; the API adds `awaiting_confirmation`.
    Pharmacy, lab, sample collection and nursing show who waits, for what and whom to ask, above
    their work list; the reception queue and the cashier's invoice show it on the row. The waiting
    panel is asked for every 10 seconds while someone waits (30 otherwise), and a released line
    refreshes the work list at once. Doctors see the status and no amount, the patient's portal
    says "your payment is being checked".
12. **For the person who confirms**: pending transfers a patient waits on come first, each naming
    the waiting services; the pending transfers report gets a column with them, "paid, not
    performed" says that the money is unconfirmed, and the dashboard has an alert. All of it only
    while the policy is on.

## Concurrency
Confirming locks the payment and its invoices and lines; dispensing locks the line and reads the
policy and the flag under that lock, and the database guard checks again on write. A confirmation
or a rejection racing a dispense therefore gives either order, never a dispense on refused money
(tested with two connections in both directions).

## For later gaps
- G4 confirms through `payments.services.confirm_transfer`, which releases the lines; it must never
  write `verification` itself. `payments.queries.waiting_lines_by_payment()` says which pending
  payments hold patients.
- New work lists use `orders.money_accepted()`; new starts of work call `orders.require_workable`, new
  stock exits `orders.require_dispensable`; badges use `orders.awaiting_ids`.
- `manage.py integrity_check` re-derives `unconfirmed_money` from the payments (`unconfirmed_money`).

## Migrations (on live data)
- `core.0024`: one policy column, empty list. No behaviour changes until a kind is chosen.
- `orders.0006`: a boolean on `ServiceLine` with a database default, its check, a partial index, and one
  update that marks the lines pending transfers settle today. No history event is written for it.
  The guard clears the flag whenever a line stops being settled, so the previous release can run
  on this schema.
- `pharmacy.0008`: replaces the function of the dispense guard.
- `ServiceLine` and its triggers are in use: `infra/update.sh` runs these with the application stopped.

## Consequences
- With a kind on, the counter depends on somebody confirming quickly. A center without a second
  person on shift should leave it off, or take cash for those services.
- One authorization per line, as before: once revoked, the line cannot be authorized again and
  waits for the confirmation.
