# 0031: Prices that change now, and no total the cashier did not see

Date: 2026-12-23. Status: accepted (market gaps work order, G1; the owner approved the new wording
of invariant 6 with the order). Amends 0006 (o). Related: 0014 (imports).

## Context
The pound falls within a day. A new price list version started tomorrow at the earliest, one per
date, so a center sold a day at a loss after every fall. The rule protected invariant 6 as it was
worded: "the price list effective that day". And nothing stopped a draft shown at one total from
being approved at another once its prices moved overnight; with prices that move at noon, that gap
would open every time.

Invariant 6 now reads: a line's price is frozen at invoice approval from the price list effective
**at that moment**.

## Decisions
1. **A version starts at a moment.** `PriceListVersion.starts_at` decides which version is in
   effect. `effective_from` stays: it is the day of `starts_at` at the center (check constraint),
   what reports, screens and the API already show, and the only thing a dated version is given.
   Replacing the column would have rewritten history rows and the API for no gain.
2. **Dated versions keep their rule.** A day after today, one per day, starting with that day in
   Khartoum; the first version of a list with nothing in effect may be dated today.
3. **Or at once**, with `start_now` and a `reason`. The start is the server's clock, read under
   the price list lock. No request carries a start time, so nothing can be backdated. A missing
   date never means "now" (`PRICE_VERSION_START_REQUIRED`): repricing at once is asked for.
   `start_reason` and `started_by` are stored with the version, required by a check constraint for
   every start that is not midnight, and written to the audit context.
4. **Three ways to it.** A planned version is put into effect with
   `POST /api/catalog/versions/{id}/start-now` (this is how single prices change now: prepare,
   check, start); the bulk percentage and the price import take `start_now` beside
   `effective_from`. An import starts when it is confirmed, not when it is uploaded, and builds on
   the version in effect then.
5. **A percentage is applied once.** Under the old rule a repeated request hit
   `PRICE_VERSION_DATE_TAKEN`; at once, a double click would compound it. The bulk update names the
   version it was previewed on (`base_version_id`, required with `start_now`); any other base is
   `PRICE_BASE_CHANGED`.
6. **Approval and a start at once exclude each other.** An approval locks its price lists
   `FOR SHARE`, then reads the clock: that is `approved_at`, the moment it prices from. A version
   that is created or moved locks its list `FOR NO KEY UPDATE`, then reads the clock; the
   `version_guard` trigger takes the same lock for a write around the services. Whichever is first
   commits before the other reads its moment. Proven by `apps/payments/tests/test_price_races.py`.
7. **The guard judges by the moment.** `version_guard` refuses a version starting at or before the
   `approved_at` of a frozen invoice that an earlier version of the list priced (it compared days
   before, with the day in UTC), and any new start for a version already in effect. `item_guard`
   is unchanged. So the database now refuses exactly what would reprice a frozen line, no more.
8. **No total nobody told the patient.** `approve` takes `seen_total`, the draft's patient total on
   the cashier's screen. When the approval would freeze another one it is refused with
   `INVOICE_TOTAL_CHANGED` (`seen`, `current`), the draft is repriced in its own transaction, and
   the screen shows the new total to tell the patient before approving again. Any difference
   counts, also a lower total. Only the patient's total counts: the payer's part may move behind a
   co-pay. A client that sends nothing (a tab open since before the update) is held to the total
   stored on the draft. A walk-in pharmacy sale is approved by the same call.

## Migration (`catalog.0005`, on live data)
Adds the three columns and fills `starts_at` with the first moment of `effective_from` in
`Africa/Khartoum`, which is what the day meant to every approval so far. No price, day, version or
invoice row is touched. The history table is append-only: its trigger is lifted inside the
migration's transaction to fill the new column and is put back unchanged; no history event is
added. `test_price_version_start_migration.py` runs it back and forth over real rows.
Reversing it works only until two versions share a day; a rollback restores the dump
(`infra/update.sh`), as always.

## Consequences
- A price correction no longer waits for tomorrow. Approved invoices still keep their prices, and
  a wrong price on one is still a credit note.
- A version planned for a later day still replaces the prices on that day, whatever changed at once
  in between. The screens say so; the center checks or withdraws it.
- A planned version copied from older prices would bring those back when started now. The screen
  warns; the server does not refuse, because the version is complete and was reviewed as shown.
- The server's clock matters to the minute. If it is set back, a start at once is refused
  (`PRICE_VERSION_BACKDATED`) until the clock passes the last approval.
- A price change and an approval on the same list wait for each other for the length of one short
  transaction.

## Tests that changed
Tests that encoded "tomorrow at the earliest" and "one version per date" as the only rule now
state both ways; a dated version for today, or in the past, is still refused by them. The guard
test for invariant 6 keeps every refusal it had and gains the moment (at, just before and long
before an approval). `ApiClient.post` without data now sends an empty body, as a browser does.
