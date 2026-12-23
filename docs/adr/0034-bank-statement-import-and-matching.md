# 0034: Bank statement import and matching

Date: 2026-12-23. Status: accepted (market gaps work order, G4). Builds on 0006 and 0008
(confirming transfers). Related: 0015, 0024, 0033.

## Context
Transfers are the main way patients pay, forged notices are common, and staff compared every
claimed transfer with the bank account by eye. FEATURES 6.10 asks for the bank's statement to be
loaded and compared with the pending transfers.

**Not tested on a real statement.** No sample of a Bankak or any other Sudanese bank's file was
available. Nothing in the code, the tests or the guide claims to know a bank's format: every
layout in the tests is invented. The first load for each bank must be checked by a person, which
the preview step forces. If a real file does not fit, extend `domain/bank_statement.py` with that
file (names removed) as a test.

## Decisions
1. **The import only proposes.** Loading writes statement rows and changes no payment. Money
   changes state only through `payments.services.confirm_transfer` (permission, second person,
   note, ledger, audit), called by `confirm_with_deposit` for one payment or by
   `confirm_selection` for the ticked exact matches, each in its own transaction with its own
   audit entry. The statement and row number are added to the note. A refusal in a selection names
   its code and leaves the others confirmed. Nothing rejects a transfer automatically.
   Services held back until the money is confirmed (0033) are released by the confirmation, never by
   loading.
2. **Columns are mapped by header text and saved per bank** (`BankStatementLayout`). The header
   may stand below a title block. Suggestions come from ordinary Arabic and English words only.
   Day-first or month-first is an explicit choice; it is filled in only when a value in the column
   proves it (a day above 12) or the bank's saved choice exists.
3. **Never guess a cell.** An amount or date that can be read two ways (`12,50`, `1.234`) makes
   its row *unread*, shown by row number and reason before loading, kept on the statement and
   repeated above the list of missing transfers, because the money may stand in that row. Totals
   and titles are normally unread too.
4. **Damaged references.** Excel turns long references into numbers: `1.23E+15`, or more than 15
   digits, has lost digits. Such a reference is shown and never used to match. Lost leading zeros
   are harmless: a reference made only of digits is compared without them.
5. **Grades** (`domain/bank_matching.py`, pure). `exact`: reference and amount agree, within 3
   days, one deposit, and no other waiting claim on that reference, even for another amount. `date_differs`, `amount_differs`, `weak` (amount and day within
   1, no reference), `several`, `none`. A reference is also searched for in the description, as a
   whole word or number of at least 6 characters. Only `exact` may be confirmed in a selection
   (`BANK_MATCH_NOT_EXACT`); the others need a person to choose the deposit.
6. **The amount must be equal** to confirm with a deposit. One transfer that pays for two recorded
   payments is confirmed by hand on the transfers screen, as before.
7. **One row confirms at most one payment.** `BankMatch` has a unique payment and a unique
   deposit, is append-only, and a trigger refuses it unless bank and amount agree and the payment is
   confirmed. The service locks the deposit row first, so of two people choosing one deposit the
   second gets `BANK_DEPOSIT_USED` and their payment stays pending. A match stays even if the
   payment is rejected later: that row is spent.
8. **Repeats.** A deposit is stored once per bank. A later file's rows are paired with the stored
   ones (day, amount, reference, details), and only the surplus is added: the same file or an
   overlapping period adds nothing, while two genuine deposits that look alike are both kept and
   numbered (`occurrence`, unique constraint). Loads of one bank wait for each other. If a bank
   rewrites a row's text between two files and the row has no reference, it is seen as new.
9. **"Missing" needs a covered day.** The person states the period printed on the statement; it
   must hold every movement and end today at the latest. A day counts as covered only if it ended
   before the file was loaded. A claim without a deposit is *missing* on a covered day (with the
   covered period, and a hint near its edges) and *not covered* otherwise. Card payments are
   matched but never listed as missing: banks settle a day's cards in one sum.
10. **Deposits nobody claimed** leave out money the center already explains: transfers confirmed by
    hand, payer transfers and cheques (`PayerPayment`) and drawer cash paid into the bank
    (`CashHandover`). Each shows payments that may be its own: a rejected one with its reference, or
    one with its amount near its day.
11. **Other people's data.** New code `payments.bank_statements` (cashier supervisor, accountant,
    admin) guards every read and load; confirming needs `payments.confirm_transfer` as well. The
    uploaded file is not kept, only its SHA-256 and counts. Outgoing rows are counted, not stored.
    Deposits are not history-tracked and not in the admin site. Database errors of a load are
    replaced (`BANK_STATEMENT_NOT_SAVED`), since PostgreSQL quotes the row. Names never go into a
    URL. The audit note carries statement and row numbers only.
12. **Files.** The existing reader (`apps/imports/reader.py`) with its size, unzip and type limits:
    5 MB, 5,000 rows, 60 columns. It now also answers `IMPORT_FILE_INVALID` for a sound zip
    with broken XML, for every import. CSV may use comma, semicolon, tab or `|`, in UTF-8 or
    Windows-1256. A cell with a formula is never evaluated: its row is unread. There is no export of
    statement rows, so no path for formula injection.
13. **Taking a statement back.** One loaded for the wrong bank or with the wrong columns is removed
    with a reason. The deposits only it brought are deleted, its record stays. Refused once a payment
    was confirmed with one of them (`BANK_STATEMENT_IN_USE`).

## Limits
- Old `.xls` files and files without a header row are not read; the screen says to save as `.xlsx`.
- Statements are loaded by hand; a direct bank connection stays FEATURES 6.11.
- Names in deposits are kept with the financial records. No automatic deletion was decided.

## Migration
Five new tables, two event tables and their triggers. No existing table or row is changed.
