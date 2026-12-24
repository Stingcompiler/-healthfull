# 0035: Doctor fee share and monthly statements

Date: 2026-12-24. Status: accepted (market gaps work order, G5; FEATURES 5.14, 12.12). Builds on
0006 (settlement, frozen lines), 0008 and 0012 (claims), 0015 (rejected transfers), 0018
(replaced lines), 0024 (refunds). G6 pays the statements this ADR approves.

## Context
Many centers give the doctor part of each consultation or procedure. The accountant works it out by
hand from the invoices, and argues at the end of the month about refunds, insurance and who did the
work. The amounts move after the work: a patient pays late, a payer rejects, a transfer turns out
to be forged, a credit note comes the month after.

## Decisions
1. **Off until a rule exists.** With no rule nothing is calculated, stored or posted, and no other
   screen changes. There is no switch besides the rules.
2. **A rule** (`ShareRule`) says who (one doctor, or every doctor), for what (one service, or every
   service of a kind: consultation, procedure, lab), how much (a percentage, or a fixed amount per
   unit), on what money (billed or collected), from which day and until when. "Category" in the
   plan is the service kind: the catalog's display category can be renamed or emptied any day,
   and an amount must not depend on that. Drugs, supplies and bed nights carry no share.
3. **Precedence is one order**, closest first: the doctor's rule for the service, the doctor's rule
   for the kind, everybody's rule for the service, everybody's rule for the kind. Two rules of the
   same doctor and services may not share a day: refused by the service and by two exclusion
   constraints. So exactly one rule, or none, governs a line on the day it was performed. A rule
   of 0% leaves a doctor out of a general rule.
4. **Rules never change** (`rule_guard`). "Change" ends the old rule and starts another, from
   tomorrow at the earliest. Only a rule that has not started can be cancelled. A new rule may
   start in the past, for a center that begins mid-month, if nothing it reaches was earned under
   another rule and no approved statement covers those days.
5. **Who earned it is the doctor who performed the line**, read from the records:
   - consultation fee: who finished the consultation; if a nurse pressed "finish", the doctor whose
     queue entry was finished;
   - procedure: who pressed "done";
   - lab test: who approved the result;

   and only if that person has a doctor profile. The requesting doctor is never used. Otherwise the
   line is **unassigned**: listed by month, earning nobody anything, until a person names the doctor
   or says that no doctor did it (`PerformedBy`). Nobody names themselves, the answer cannot
   overrule a record that already names a doctor, and it is final once the line is on an approved
   statement. The list shows who requested the service as a hint only.
6. **Basis.** Everything is counted in the frozen amounts of the invoice line (invariant 6).
   - *Billed*: the net after discount and approved credit notes, patient and payer shares together,
     whether or not it is ever paid. A write-off does not lower it: the center chose to pay on what
     it billed.
   - *Collected*: the part of that net actually received, in the same proportion. Cash and patient
     credit count at once; a transfer, QR or card payment when it is confirmed; the payer share when
     a payer payment covers it, and a cheque when it clears (invariant 7). A partly paid
     invoice fills its lines in line order, as settlement does. What is written off is never
     collected; what is rebilled counts when the patient pays.
   - A free follow-up, or a line discounted to zero, earns nothing under either basis, and a fixed
     amount never exceeds the net of the line. On the collected basis a fixed amount is earned in
     proportion to the money that came in.
   - The share is rounded once by `domain.money`; the center's part is the rest by subtraction.
7. **A statement is one doctor's month** (`DoctorStatement`, lines `StatementLine`). For each line
   it gives *what was earned by the end of the month* less *what approved statements already gave*.
   That one difference covers the new work of the month, money that came late, a credit note, a
   rejected transfer, a payer's cheque that bounced: the later effect is a new line in the current
   statement, linked to the original one, under the rule and the doctor of the original. A frozen
   statement is never touched (compare invariant 3).
8. **A statement can be negative.** Then nothing is due (`amount_due` is 0), the balance is carried
   into the next statement (`carried_in`), and the screen and the paper say so.
9. **Draft, then approved.** A draft is recalculated as often as wanted and may be discarded; one
   draft per doctor. Months go forward: once a later month is approved an earlier one cannot be,
   and what was left of it is picked up by the next statement. Approval:
   - only after the month is over;
   - never by the doctor concerned (`DOCTOR_STATEMENT_SELF_APPROVAL`, also in the database). The
     accountant prepares and by default cannot approve; a manager may do both;
   - recalculates under lock and is refused if the net differs from what the approver saw
     (`DOCTOR_STATEMENT_CHANGED`), with the draft brought up to date;
   - numbers the statement (`DRS-<year>-<n>`), freezes it and posts it.
10. **Database guards.** Approved statements and their lines are frozen; a line's sequence is unique
    per service line, so two approvals at once cannot both give the same share; a deferred trigger
    checks at commit that the totals equal the lines, that each line continues what was given
    before, and that the statement follows the doctor's previous one; one first statement and one
    draft per doctor; `TRUNCATE` is refused.
11. **Ledger.** Approval posts the month's shares, dated the day of approval: Dr `DOCTOR_SHARE`
    (expense) / Cr `DOCTOR_PAYABLE` (liability), both by doctor; a negative month posts the opposite.
    Two new accounts, nothing posted before the first approval. A draft posts nothing: until someone
    approves it, it is a calculation. The integrity check `doctor_payables` compares the payable of
    each doctor with the statements.
12. **Permissions.** `doctor_shares.view` and `.prepare`: accountant, manager. `.manage_rules` and
    `.approve`: manager. `.view_own`, a doctor's own approved statements and nobody else's: **off
    for the doctor role**; a center that wants it turns it on in the permission matrix. Another
    doctor's statement answers 404. Clinical screens and APIs still carry no price or share.
    Whoever gets `view_own` does see the amounts of the lines they performed: that is what a
    statement is.
13. **Export.** The month's screen, an A4 print, an Excel file with every line, and the finance
    report "doctor share statements" (`doctor_statements`) over a range of months, which also needs `doctor_shares.view`: a cashier
    supervisor reads finance reports and not what each doctor earns.

## For G6 (paying)
Pay `DoctorStatement.amount_due`, never `net` or the sum of the lines: a carried balance is already
netted in it. Post Dr `DOCTOR_PAYABLE` (doctor) / Cr `CASH` (shift), `CASH_SAFE` or `BANK`, in a table
of its own that links to the statement; the statement stays frozen, so "paid" lives with the
payment. `doctor_shares.services.payable_balance(doctor)` is what the center owes now. Subtract the
payments in `apps/ops/integrity.py` (`doctor_payables`). The operating result reads `DOCTOR_SHARE`.

## Consequences
- Performance: a statement is worked out in a fixed number of queries whatever its size; a test
  counts them. Measured on a developer machine with 20,000 lines of one doctor in one month, on the
  collected basis: 2.1 s to prepare, 2.4 s to approve with the checks at commit.
- A wrong answer to "who performed it" cannot be corrected after approval. The way out is a rule or
  a payment agreed between people, not an edit of a frozen document.
- A nurse who presses "done" is not asked for the doctor at that moment; the accountant sees the line
  in the list. Asking at the bedside would slow the ward for an accounting need.
- A line replaced after a credit note with rebilling keeps its doctor.
- A doctor's own view has no Excel file: screen and paper only.
