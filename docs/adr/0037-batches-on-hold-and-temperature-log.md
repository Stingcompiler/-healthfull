# 0037: Batches on hold and the temperature log

Date: 2026-12-24. Status: accepted (market gaps work order, G7). Builds on 0006 (stock rules),
0018 (second person, returns). Related: 0032 (cost of usable batches), 0033 (the guard on a
dispensed line).

## Context
Power cuts break the cold chain, and smuggled or spoiled medicines, insulin among them, are sold.
When a batch was in doubt the pharmacy could write it off, before anyone knew, or keep selling it.

## Decisions: holds
1. **A hold is on a batch**, in every store (the default) or in one. In every store when the
   medicine or its source is in doubt, in one when its storage there is. `BatchHold` and
   `BatchHoldRelease` are append-only: reason, note, person, time. Several holds may cover the
   same units (a recall and a warm fridge are two questions); all must be released.
2. **A held batch reaches no patient and no store that serves patients.** Refused with
   `BATCH_ON_HOLD`: suggestion, dispense (paid, perform-first, deferred rest, walk-in sale) and
   every transfer, whether the draft was made before the hold or not. There is no separate ward
   issue in the system: ward and nursing consumption are dispenses and transfers. A new exit that
   uses the `dispense` or `transfer_out` kinds is covered by the database rule without being told.
   A hold gives no override: the way past it is its release.
3. **Still allowed**: receipts, returns from patients, counts, write-offs and returns to a supplier
   (adjustments), cancelling a sent transfer (the goods come back), and a transfer to a store that
   gives nothing out (`Store.only_stores`): one of the new kind `quarantine`, which can never
   dispense (CHECK), or a main store that does not dispense. The administrator creates a quarantine
   store like any other. The hold follows the units in the first holder's name, also for units held
   while on the road, so moving a batch never frees it.
   *The main store is there because of ADR 0036*: goods go back to a supplier from the store that
   received them, so a suspect box standing in the pharmacy must be able to return there. Where the
   receiving store is itself the dispensing one, ask for the return before moving the box to
   quarantine: a held batch does not come back into a store that serves patients.
4. **A batch with nothing left may be held.** A recall often comes after the last box was given: the
   list of patients is then the point, and a later delivery of the same batch number is held on
   arrival.
5. **Placing is quick, releasing is not.** `pharmacy.hold_batch` and `pharmacy.release_hold` go to
   pharmacists, managers and admins. Holding needs a reason and one person. Releasing needs another
   person (`HOLD_RELEASE_SELF`, also in the database), reason and note.
   *A center with one pharmacist*: its manager is the second person, on the manager's own login.
   Only where one person runs everything alone is `Policy.hold_release_second_person` switched off
   (on by default; the change is in the audit trail).
6. **The prescription is not stuck without a reason.** The dispense screen keeps showing the held
   batch with who, when and why, and suggests the next good one. When there is not enough because
   units are held it says so, and the error is `BATCH_ON_HOLD`, not `STOCK_INSUFFICIENT`. The
   screen sends the batches it showed (`shown_batches`): if one was held meanwhile the dispense is
   refused, because silently recording the next batch would leave the pharmacist with the suspect
   box in the hand.

## Decisions: held stock in the numbers
7. It is still owned, and not available:
   - **Stock value** includes it; the valuation names the part on hold while there is any.
   - **Low stock and reorder** count available = on hand - held, and show the held units.
   - **Expiry lists** include it, marked: it expires all the same.
   - **Margins** (0032): the dearest *usable* batch leaves held units out; the latest purchase cost
     does not change, since a hold does not alter what the item costs to buy.
   - **Walk-in sale** shows what may be sold, and what is held beside it.
   - No ledger entry: nothing was lost yet. A write-off is, as before, an approved adjustment.

## Decisions: who received it
8. There was no such list (the stock card shows moves, not patients). The hold's page lists each
   patient once: phone, units given and brought back, dispenses. It follows merged files to the
   surviving one. A hold on one store lists what that store gave. It needs `patients.view` **and**
   `pharmacy.view`. It stays readable after a release. The system calls nobody.

## Decisions: temperature
9. **Off until used.** A place (`TemperaturePoint`: a fridge, freezer or room in a store) with limits
   typed by the pharmacy starts the log. Without one there is no alert and no dashboard line. The
   system suggests no limits: they come from the manufacturers of what is kept there.
10. **A reading is never edited** (`TemperatureReading`, append-only). It freezes the limits of its
    moment, who wrote it and when. More than 30 minutes after it was taken it is marked late; up to
    31 days late is accepted, the future is not. A wrong one is corrected by a new one that names
    it; both stay. A correction is judged by the first reading's limits, and is late only if the
    first was: correcting a typo the next day is not a late reading.
11. **Gaps are shown.** With an interval set, time without a reading longer than 1.25 times the
    interval appears in the log between its two readings, and as a daily alert while it lasts. That
    is the power cut: the system says nobody knows the temperature, not that it was fine.
12. **An excursion proposes, a person decides.** The alert goes to those who may hold a batch. The
    review lists what the store has with the place's storage type, everything ticked; the person
    holds all, some or none. Leaving anything out needs a note. Batches of other storage types are
    counted on the screen, not listed. The decision is stored (`TemperatureReview`, append-only)
    with the last reading it saw: a reading written later is a new question. A gap can be reviewed
    the same way.
13. **The system never says a medicine is spoiled.** Every such screen says that the decision is the
    pharmacist's, following the manufacturer's advice, and that the system knows only the
    temperature someone wrote down.

Permissions: `pharmacy.view_temperature` (pharmacist, manager, admin), `record_temperature`
(pharmacist, admin), `manage_temperature_points` (pharmacist, manager, admin). A center may give the
first two to a night nurse, who then sees the log and nothing else of the pharmacy.

## Concurrency
A dispense or a transfer locks the balances, then the batches, then reads the holds; placing a hold
locks the batch. Either order is possible, and in both the units given after the hold is on record
are zero. The database repeats it: `batch_not_on_hold` on the stock ledger takes a share lock on the
batch before it looks for holds, `hold_guard` an update lock before a hold is written. Tested with
two connections, in both orders.

## Not done, on purpose
- No integrity check for "given while held". It would compare clocks, and a server clock that
  jumped after a power cut would raise false alarms about honest work. The trigger is the guard.
- No device integration, no automatic hold, no message to patients.
- A hold does not split a batch: half a batch in doubt is a transfer to quarantine, or two stores.

## Consequences
- Migrations: `pharmacy` (five tables, the store kind, triggers) and `core` (the policy, two reason
  lists). Additive: no stock, price or invoice changes, and nothing is on hold afterwards.
- The policy field gets a default, so older images still write the policy row after a rollback. An
  older image does not know the holds, but the trigger still refuses the batch, with a text its
  screens cannot translate.
