# 0032: Cost against selling price

Date: 2026-12-23. Status: accepted (market gaps work order, G2). Builds on 0031. Related: 0006
(stock), 0013 (reports), 0018 (returns).

## Context
Drug costs rose 30 to 35% within weeks while the pound fell. The system stored the cost of every
batch and every selling price, and never compared them: a center could sell below cost for a
month and see only rising revenue. There was no margin, no warning, no suggested price and no
gross margin figure.

## Decisions
1. **The words** (`domain/margin.py`, Decimal only). Margin % = (price - cost) / price. Markup % =
   (price - cost) / cost. One decimal, half up. Both are per base unit, the unit costs, prices and
   quantities are all kept in; a cost entered per box was already divided at receipt.
2. **What is missing is said, never computed.** A price has one status: `no_price`, `no_cost`,
   `zero_price`, `below_cost`, `below_target`, `ok`. Percentages are null unless both sides exist.
   A stored cost of 0 means "not recorded" (opening stock, bonus units): it is never a 100%
   margin. A price of 0 over a known cost is a loss, with a markup of -100 and no margin %.
3. **The cost that judges a price** is the higher of the latest purchase cost and the dearest
   usable batch on hand. The latest alone hides stock bought dearer; the dearest on hand alone
   hides that the next box costs more. Expired batches and empty ones do not count.
4. **A warning names its price list.** The margin list shows one list at a time and names every
   active list that sells the item below cost; the item page shows them all.
5. **Warnings never block.** They appear on the item, on a receipt (draft, confirmation and after
   posting), as a notification to the holders of `catalog.manage_prices` when a posted receipt
   holds items dearer than a list sells them for, and as a danger alert on the manager's
   dashboard while any item is sold below cost. No sale, dispense or receipt reads them.
6. **Target markup is a policy, unset by default** (`Policy.target_markup_percent`, null = no
   target; `suggested_price_step`, default 1). A suggestion is cost plus the target, rounded
   **up** to the step, so rounding for cash never falls below the target. It is offered only where
   the price is missing, below cost or below target, and never lowers a price.
7. **Prices still change one way.** Suggested prices are filled in for a person, who edits and
   reviews them. `POST /api/catalog/price-lists/{id}/reviewed-prices` makes one new version
   through `derive_version`, the service of 0031: a reason when it starts at once, the same locks,
   guards and audit. It names the version the prices were judged against
   (`seen_version_id`); if another is in effect by then it is refused (`PRICE_BASE_CHANGED`), so a
   repeated request or a colleague's change is never overwritten.
8. **Receiving the same batch again averages its cost.** `post_receipt` kept the first cost of a
   batch number, so the dearer second delivery vanished. The batch now carries the average of the
   units on hand and the units received (four decimals); units without a cost do not pull it down.
   The receipt line and its stock move keep their own cost, and what was dispensed keeps the cost
   frozen on its dispense line.
9. **Gross margin** (`gross_margin` report) compares money frozen on approved invoice lines with
   the cost frozen on the dispense lines, never today's price or cost:
   - It counts units **given**. Paid units still on the shelf are not a sale yet.
   - A credit note and a return count in the period they happened in; a past period never changes
     and periods add up exactly (Hypothesis, and a test over real documents). Units credited but
     not returned keep their cost: that is a loss.
   - A corrected bill (credit with `rebill`) replaces the line without dispensing again. The new
     line now points to the old one (`ServiceLine.replaces`), so the money of the new follows the
     units of the old. A note in words was the only link before.
   - Units given on a perform-first authorization and not billed yet are shown apart
     (`cost_not_billed`) and join the margin when they are billed.
   - Money of units without a recorded cost is shown apart and left out of the percentage.
   - Gross means billed: the payer's share is included, and is still a receivable (invariant 7).
   - The report itself, its Excel file and its print say it leaves out salaries, rent, other
     expenses, and goods lost or expired. G6 adds expenses.
10. **Who sees cost.** `pharmacy.view` with `catalog.view_prices` for the margin and warnings
    (pharmacist, accountant, manager, admin by default); both `reports.view_finance` and
    `reports.view_stock` for the report. The notification and the alert carry counts, no cost. A test
    sweeps the whole OpenAPI schema: an answer with a cost field needs a code that no doctor,
    cashier, receptionist, nurse or lab role holds, so a cost added later to a shared answer fails.
    No new permission code: both facts were already visible to these roles, apart.

## For later gaps
`apps.pharmacy.costing.cost_of_goods(start, end)` is the cost of goods for G6: units given less
units returned, at frozen cost, by stock date. Over all time it equals the report's cost plus
`cost_not_billed` (tested). `costing.item_costs(ids)` gives the costs of many items in a fixed
number of queries; `catalog.services.prices_in_effect` the prices of every active list.

## Migrations (on live data)
- `core.0023`: two policy columns with defaults and checks. No behaviour changes until a target is
  set.
- `orders.0005`: `ServiceLine.replaces` (nullable, unique) and one update that links existing
  corrections from the note the system wrote (`replaces line N`), only where line N is of the same
  visit and service, was credited before, and is claimed once. A note typed by a person is not
  trusted. No history event is written for it. The guard then refuses changing the link.
- Both alter tables that are in use, so they need the short exclusive lock every column needs;
  `infra/update.sh` runs them with the application stopped.

## Consequences
- A warning can say "below cost" while old, cheaper stock is still being sold at a profit. That is
  intended: the replacement costs more.
- The averaged cost changes the stock valuation of a batch that is received twice, to the right
  figure. Batches received twice before this change keep the cost they had.
- The report cannot know about discounts given outside the system or goods given away without a
  dispense.
