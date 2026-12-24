# 0038: Refund by bank transfer

Date: 2026-12-24. Status: accepted (market gaps work order, G8; FEATURES 6.14). Supersedes the
cash-only rule of 0024; its other half, a refund only from a credit note, stands. Builds on 0006
(credit, guards), 0008 (second person), 0015 (rejected transfers), 0034 (bank matching), 0035
(doctor shares) and 0036 (money out).

## Context
Most patients pay by bank transfer and cash is short, yet every refund had to come out of a drawer.
Centers therefore sent refunds from the bank app and recorded them nowhere, or as cash. A transfer
differs from cash in three ways that matter: somebody makes it outside the system, it goes to an
account that may not be the payer's, and it can come back days later.

## Decisions
### The way of a refund
1. **One document, two ways out.** A refund is `cash` or `bank_transfer`. Both come only from an
   approved credit note, for at most what it released less its other refunds, need a second person's
   approval, and are paid from confirmed, unspent credit. Cash works exactly as before.
2. **A transfer has one more state.** `requested`, `approved`, `sending`, `paid`. Approving says the
   refund is right. Taking it to `sending` says "I am opening the bank app now". Completing it
   records what the bank showed. Without `sending`, two people who both see "approved" could both
   send it, and the unique reference would not notice: two transfers have two references.
3. **While it is being sent**, nobody else can send, refuse, replace or pay it in cash, and its
   amount is held back from the patient's spendable credit, since the money may already have left.
   It ends as `paid`, or returns to `approved` with a reason when nothing was sent. Any holder of
   `payments.send_refund` may end it, so a refund is not stuck when its sender goes home.
4. **Credit is checked at approval and again at the start, not at completion.** At completion the
   money has left, and refusing to record it would make the books wrong. If a payment behind the
   credit bounces in between, the credit goes below zero and managers are told, as today (0015).
5. **The method is part of the request.** Changing it (the drawer is short, the patient changed their
   mind) closes the request as replaced and opens a new one for the same amount, which needs its own
   approval: nobody approved that account. A credit note still opens a cash request by itself.
6. **Money never confirmed is never sent back.** Spendable credit already leaves out pending
   transfers (0006, 0015), so such a refund cannot be approved, nor started if its payment bounced
   after the approval. Tests prove both.

### Money and books
7. **It never touches a drawer**: Dr `PATIENT_CREDIT` / Cr `BANK`, with no shift on the refund, the
   money row or the journal entry. No open shift is needed. It is in no shift report and no expected
   cash; a closed shift is untouched.
8. **The money row is `MoneyOut`** (0036), kind `refund`: bank, reference, day, and one reference per
   bank among all payouts that stand. `Refund.bank` and `.reference` stay empty. Its payee is the
   patient's file number, because that table is widely readable.
9. **A transfer that comes back** is a `RefundReversal`: reason, approver (`payments.approve_refund`),
   time, and a `MoneyOut` of the opposite amount, posted today (Dr `BANK` / Cr `PATIENT_CREDIT`,
   source `refund_reversal`). The paid refund never changes. The credit note can be refunded again,
   by a new request with its own approval. Cash refunds are not reversible, as before.
10. **Reports.** "Discounts, cancellations, refunds" shows the method of each refund, and a returned
    transfer as a negative row on the day it came back. The dashboard counts refunds waiting to be
    sent or being sent. Doctor shares follow credit notes and allocations, not refunds (0035), so
    they do not change. The integrity check `refunds` compares every refund with its posting.
11. **The bank statement import is unchanged.** It counts outgoing rows and matches none. A returned
    transfer arrives as a deposit and is listed as unclaimed, which is a useful reminder to record
    the return; nothing can claim it by itself.

### The recipient
12. **Name, bank and account or phone are typed in the request**, so the approver, who is never the
    requester, approves the account too. They never change afterwards.
13. **A warning when it is somebody else.** The name is compared with the senders recorded on the
    payments the credit note released (as typed by the cashier, and as in the matched bank deposit),
    or with the patient's names when no sender is known. Names are folded as in search, and a shorter
    name matches a longer one that contains its parts in order, since bank apps cut names. A
    different name is refused (`REFUND_RECIPIENT_DIFFERS`) until the requester writes whose account it
    is and why; the approver and the sender see the note. It is a warning, not a proof.
14. **It is personal data, often of a stranger.** It lives in its own append-only table, without a
    history copy, outside the admin site, notifications, error details and logs. Only holders of
    `payments.approve_refund` or `payments.send_refund` see it in full; others see the bank and the
    last digits, and so does the printed receipt.

### Permissions
15. New: `payments.send_refund`, by default the accountant, the cashier supervisor and the admin.
    Requesting, approving and viewing keep their codes. The sender may be the approver or the
    requester; requester and approver are always two people. There is no policy switch: a center that
    never uses it sees one more choice in the request.

## The database refuses
A paid cash refund without a shift; a transfer with a shift, or paid without its own `MoneyOut` of the
same amount; skipping `sending`; sending a cash refund; approving a transfer that names no recipient;
any change to a paid or refused refund, a recipient or a reversal; a reversal whose money does not
undo the refund.

## Migration
`payments 0008`, `ledger 0010`: additive. Existing refunds are cash; no row is rewritten, and the new
constraints accept every row the old ones did. Paid and refused refunds stay frozen, and approved ones
are paid in cash as before.

## Not done
- No link from an outgoing statement row to a refund: the import keeps no outgoing rows.
- No second approval at sending, and no limit on how long a refund may stay in `sending`; the
  dashboard shows it.
