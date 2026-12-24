# 0036: Supplier debts, expenses, paying doctors, and the operating result

Date: 2026-12-24. Status: accepted (market gaps work order, G6; FEATURES 6.13, 8.16, 12.16). Builds on
0006 (shifts, drawer cash, guards), 0008 (second person), 0024 (refunds), 0032 (cost) and 0035
(doctor statements).

## Context
The system knew what patients and payers owe the center, and nothing about what the center owes or
spends. A posted goods receipt moved stock and wrote nothing in the ledger. An owner could not see
what each supplier is owed or for how long, money left the drawer without a record ("over/short"),
and no report said whether the center makes money.

## Decisions
### Supplier accounts
1. **They start on a day a person chooses.** Production already holds posted receipts; most were
   paid long ago, and the system cannot know which. So the migration creates no debt. A holder of
   `payables.manage` starts the accounts once (`SupplierAccountsStart`, one row, never undone).
   Every receipt posted after that moment owes its supplier its total; no earlier one ever does.
   A start and a posting cannot cross each other (advisory lock).
2. **What was owed before is typed in** as opening balances, one per old invoice with its own date,
   so its age is right; a sum already paid to the supplier in advance is entered the same way. The
   same supplier, date, amount and note twice is refused.
3. **A supplier's account is append-only** (`SupplierEntry`: opening, receipt, return, payment,
   reversal). A plus is owed, a minus is held by the supplier. `SupplierMatch` rows say which minus
   settles which debt. What is open on a debt is its amount less its matches. The database refuses a
   change, a match across suppliers, and matches above either side.
4. **A debt's day** is the supplier's invoice date, or the day of receipt when none was written or
   it lies ahead. Ages are counted in days of the center's calendar (Khartoum): up to 30, 31 to 60,
   61 to 90, over 90.
5. **Payments** settle the oldest debts first or the receipts a person picks, in part or in full. The
   rest is an advance, only when the person says so; an advance settles the next receipt by itself.
   A voucher that waits reserves its debts, so two requests never pay one receipt. The supplier row
   is locked at request, at payment and at posting; the database caps the total. If the debt shrank
   before payment (goods went back), the payment is refused and asked for again.
6. **Goods that go back** are a stock adjustment tied to the receipt, approved by the same people as
   any adjustment. Stock goes down by the units and the debt by their value at the receipt's price,
   never more than was received. A posted receipt is not cancelled; returning all of it is the
   cancellation. If it was already paid, the supplier holds the value as an advance.
7. **Cash on delivery**: one switch when posting asks for a drawer voucher for the whole receipt. It
   is approved and paid like any other. The receipt itself never moves money.

### Money out
8. **One document**, the payment voucher (`PaymentVoucher`, `PV-`), for an expense, a supplier payment
   and a doctor's statement: requested, approved, paid; or refused, with a reason. It names the
   payee, what it is for, where the money comes from, and who asked, approved and paid, and when.
   Its terms never change; to change them, refuse it and ask again.
9. **One helper moves the money**: `apps/payments/money_out.py`. `pay` takes it from the drawer, the safe or
   the bank and writes a `MoneyOut` row; `take_back` reverses it. Refund by bank transfer (G8) uses
   the same helper.
   - *Drawer*: the paying cashier's own open shift, under the same locks as a refund, and at most its
     expected cash. It enters the expected cash, and the shift report has its own lines.
   - *Safe*: Cr `CASH_SAFE`. The system does not know what the safe physically holds (the owner's
     deposits and withdrawals are not recorded), so it does not refuse for lack of funds.
   - *Bank*: bank and reference, unique per bank after the same normalization as incoming transfers.
10. **Reversal, never an edit.** A paid voucher is reversed with a reason by a holder of
    `payables.approve`. Money returns to its bank, to the safe, or to a drawer: the shift that paid if it
    is still open, else the open shift of the person who reverses. The expense is undone on the day
    of the reversal; the debt is owed again. A closed shift is untouched (invariant 3).

### Who may do what
| Code | Default roles |
|---|---|
| `payables.view` | accountant, manager, admin |
| `payables.record` (ask, pay from safe or bank, opening balances) | accountant, manager, admin |
| `payables.approve` (approve, refuse, reverse) | manager, admin |
| `payables.manage` (start the accounts, categories) | manager, admin |
| `payables.pay_from_drawer` | cashier, cashier supervisor, admin |

11. A cashier sees only `/cashier/payouts`: approved drawer vouchers, their own requests and what they paid.
    A manager can approve at the desk with their own login. Doctors have no code here.
12. **The second person.** `Policy.voucher_second_approval_above` is empty by default: a holder of
    `payables.approve` may approve their own request, and the voucher says "requested and approved by
    the same person". A center run by one person is not blocked, and a center that wants two sets an
    amount; above it the service and the database refuse the requester. An accountant, who cannot
    approve, always needs a second person. Whatever the policy says, nobody approves or reverses a payment
    on their own doctor statement.

### Ledger
13. New accounts: `SUPPLIER_PAYABLE` (liability, by supplier), `STOCK_PURCHASES` (goods bought),
    `OPENING_BALANCE` and `EXPENSE` (by category).

| Event | Debit | Credit |
|---|---|---|
| Receipt posted (accounts started) | STOCK_PURCHASES | SUPPLIER_PAYABLE |
| Goods returned | SUPPLIER_PAYABLE | STOCK_PURCHASES |
| Opening debt (an advance is the opposite) | OPENING_BALANCE | SUPPLIER_PAYABLE |
| Supplier paid | SUPPLIER_PAYABLE | CASH, CASH_SAFE or BANK |
| Expense paid | EXPENSE | CASH, CASH_SAFE or BANK |
| Doctor paid | DOCTOR_PAYABLE | CASH, CASH_SAFE or BANK |
| Voucher reversed | the opposite, today | |

14. **Cost is counted once.** The ledger posted nothing at receipt, dispense, adjustment or write-off, and
    still posts nothing at the last three: stock value lives in the stock ledger. `STOCK_PURCHASES`
    is what was bought, on credit or paid, and is never an expense in any report. Cost of goods comes
    only from `pharmacy.costing.cost_of_goods`. Paying a supplier is therefore not an expense either.
15. Integrity checks: `supplier_accounts` (every account equals the ledger and its receipts, no debt or
    advance over-matched), `vouchers` (every paid voucher has its money and its posting, and
    expenses agree by category), and `shift_cash` and `doctor_payables` now count money out.

### Operating result
16. Revenue (as billed and net of discounts and credit notes, **the same figure as the revenue
    report**, payer shares included) less the cost of goods given out, less doctor shares, less
    expenses, less payer rejections written off and the net cash shortage of closed shifts. It needs the finance, stock, payables and doctor share view codes together.
    - *Doctor shares* are the approved statements of the months that end inside the period. A month
      worked but not approved is named in a warning: the result is too high until then.
    - *Expenses* count on the day they are paid, and a reversal on its own day.
    - *Shown beside it, not deducted*: the cost of goods damaged, expired or lost, which the ledger
      never carried, and what was bought from and paid to suppliers in the period.
    - Screen, print and Excel say what is left out: salaries nobody entered, depreciation, tax,
      loans, drugs whose cost was never recorded; that it is a management guide and not a statutory
      financial statement.

## Alternatives
- *Create debts for old receipts*, or for those without a payment: wrong for goods paid in cash, and
  nobody would notice which. *A date in the past to start from*: the same guess, one step removed.
- *Expense at goods receipt*: counts the goods a second time when they are sold.
- *Value stock in the ledger*: a perpetual inventory account needs the opening value of every batch
  and postings on every dispense. It would add nothing the stock ledger does not already say.
- *A separate document per kind of payment*: three approval paths and three print forms.
- *Editing an unpaid voucher*: the approver would have approved something else.

## Consequences
- Until a manager starts the accounts and somebody enters expenses, nothing changes for a center, and
  the operating result shows revenue less cost of goods and doctor shares only.
- Money put into or taken out of the center by its owner is not recorded; `CASH_SAFE` and `BANK` may not
  match the real safe and bank.
- Supplier credit terms and purchase orders (8.12) are not built.
