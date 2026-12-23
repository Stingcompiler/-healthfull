"""``ServiceLine.unconfirmed_money`` and its guard (ADR 0033).

Lines settled today only thanks to transfers nobody confirmed are marked here. The mark alone
changes nothing: ``Policy.confirmed_money_kinds`` is empty after the migration. It is filled now
so that switching the policy on later holds back the right lines at once. Set-based and small:
only invoices that hold money of a pending transfer are read. It runs while the table's own
triggers are off, so it leaves no history events and touches no ``updated_at`` (like 0005).
"""

import pgtrigger.compiler
import pgtrigger.migrations
from django.conf import settings
from django.db import migrations, models

#: Confirmed money fills an invoice's lines in line order
#: (``domain.invoice.unconfirmed_positions``): a settled line with a patient due is marked when
#: the dues up to and including it exceed the confirmed money.
MARK = """
WITH money AS (
    SELECT a.invoice_id,
           sum(a.amount) FILTER (WHERE p.verification <> 'pending') AS confirmed,
           sum(a.amount) FILTER (WHERE p.verification = 'pending') AS pending
      FROM payments_allocation a
      JOIN payments_payment p ON p.id = a.payment_id
     GROUP BY a.invoice_id
), due AS (
    SELECT il.invoice_id, il.line_no, il.service_line_id, m.confirmed,
           il.patient_share
           - coalesce((SELECT sum(cl.patient_share)
                         FROM billing_creditnoteline cl
                         JOIN billing_creditnote cn ON cn.id = cl.credit_note_id
                        WHERE cl.invoice_line_id = il.id AND cn.status = 'approved'), 0)
           + coalesce((SELECT sum(c.rejected_amount)
                         FROM claims_claimline c
                         JOIN claims_claim k ON k.id = c.claim_id
                        WHERE c.invoice_line_id = il.id AND c.resolution = 'rebilled'
                          AND k.status <> 'void'), 0) AS amount
      FROM billing_invoiceline il
      JOIN money m ON m.invoice_id = il.invoice_id AND m.pending > 0
     WHERE il.frozen
), filled AS (
    SELECT service_line_id, amount, coalesce(confirmed, 0) AS confirmed,
           sum(amount) OVER (PARTITION BY invoice_id ORDER BY line_no) AS up_to
      FROM due
)
UPDATE orders_serviceline sl
   SET unconfirmed_money = true
  FROM filled f
 WHERE f.service_line_id = sl.id AND sl.billing_status = 'settled'
   AND f.amount > 0 AND f.up_to > f.confirmed;
SET CONSTRAINTS ALL IMMEDIATE;
SET CONSTRAINTS ALL DEFERRED;
"""


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0004_remove_creditnote_credit_note_consistent_and_more'),
        ('catalog', '0005_price_version_start'),
        ('core', '0024_confirmed_money_policy'),
        ('claims', '0004_claim_line_second_approver'),
        ('orders', '0005_line_replaces'),
        ('payments', '0005_refund_cash_from_credit_note'),
        ('visits', '0005_online_requests_time_off_no_overlap'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        pgtrigger.migrations.RemoveTrigger(
            model_name='serviceline',
            name='line_guard',
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name='serviceline',
            name='insert_insert',
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name='serviceline',
            name='update_update',
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name='serviceline',
            name='delete_delete',
        ),
        migrations.AddField(
            model_name='serviceline',
            name='unconfirmed_money',
            field=models.BooleanField(db_default=False, default=False, help_text='Settled only by counting transfers nobody confirmed yet. It holds the line back only when Policy.confirmed_money_kinds names its kind (ADR 0033).'),
        ),
        migrations.AddField(
            model_name='servicelineevent',
            name='unconfirmed_money',
            field=models.BooleanField(db_default=False, default=False, help_text='Settled only by counting transfers nobody confirmed yet. It holds the line back only when Policy.confirmed_money_kinds names its kind (ADR 0033).'),
        ),
        migrations.RunSQL(MARK, reverse_sql=migrations.RunSQL.noop),
        migrations.AddIndex(
            model_name='serviceline',
            index=models.Index(condition=models.Q(('unconfirmed_money', True)), fields=['visit'], name='orders_line_unconfirmed_idx'),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='serviceline',
            trigger=pgtrigger.compiler.Trigger(name='line_guard', sql=pgtrigger.compiler.UpsertTriggerSql(func="\n    IF TG_OP = 'DELETE' THEN\n        RAISE EXCEPTION 'LINE_NOT_DELETABLE: service line % cannot be deleted; cancel it',\n            OLD.id;\n    END IF;\n    IF TG_OP = 'INSERT' AND NEW.billing_status <> 'unbilled' THEN\n        RAISE EXCEPTION 'LINE_BILLING_TRANSITION: service line % must start unbilled', NEW.id;\n    END IF;\n    IF TG_OP = 'UPDATE' THEN\n        IF OLD.fulfilment_status IN ('performed', 'cancelled')\n           AND NEW.fulfilment_status IS DISTINCT FROM OLD.fulfilment_status\n           AND NOT (\n               -- ADR 0018: the one exception. An unbilled bed night of an admission\n               -- cancelled in error is voided (nothing was billed: invariants 2 and 3).\n               OLD.fulfilment_status = 'performed' AND NEW.fulfilment_status = 'cancelled'\n               AND OLD.billing_status = 'unbilled' AND NEW.billing_status = 'unbilled'\n               AND OLD.order_source = 'bed_charge'\n               AND EXISTS (\n                   SELECT 1 FROM visits_bedcharge bc\n                     JOIN visits_admission a ON a.id = bc.admission_id\n                    WHERE bc.service_line_id = OLD.id AND a.status = 'cancelled'\n               )\n           ) THEN\n            RAISE EXCEPTION 'LINE_TERMINAL: service line % is already %',\n                OLD.id, OLD.fulfilment_status;\n        END IF;\n        IF NEW.billing_status IS DISTINCT FROM OLD.billing_status AND NOT (\n            (OLD.billing_status = 'unbilled' AND NEW.billing_status IN ('invoiced', 'settled'))\n            OR (OLD.billing_status = 'invoiced' AND NEW.billing_status IN ('settled', 'credited'))\n            OR (OLD.billing_status = 'settled' AND NEW.billing_status IN ('invoiced', 'credited'))\n        ) THEN\n            RAISE EXCEPTION 'LINE_BILLING_TRANSITION: service line % cannot go from % to %',\n                OLD.id, OLD.billing_status, NEW.billing_status;\n        END IF;\n        -- Billed only from a frozen line of an approved invoice (invariant 1).\n        IF OLD.billing_status = 'unbilled' AND NEW.billing_status <> 'unbilled'\n           AND NOT EXISTS (\n               SELECT 1 FROM billing_invoiceline il\n                 JOIN billing_invoice i ON i.id = il.invoice_id\n                WHERE il.service_line_id = NEW.id AND il.frozen AND i.status = 'approved'\n           ) THEN\n            RAISE EXCEPTION 'LINE_NOT_INVOICED: service line % is on no approved invoice',\n                NEW.id;\n        END IF;\n        -- What was ordered and billed never changes afterwards.\n        IF NEW.visit_id IS DISTINCT FROM OLD.visit_id\n           OR (OLD.billing_status <> 'unbilled' AND (\n               NEW.quantity IS DISTINCT FROM OLD.quantity\n               OR NEW.service_id IS DISTINCT FROM OLD.service_id\n               OR NEW.kind IS DISTINCT FROM OLD.kind\n               OR NEW.payer_id IS DISTINCT FROM OLD.payer_id)) THEN\n            RAISE EXCEPTION 'LINE_BILLED_READONLY: service line % is billed; its order is fixed',\n                OLD.id;\n        END IF;\n        IF NEW.replaces_id IS DISTINCT FROM OLD.replaces_id THEN\n            RAISE EXCEPTION 'LINE_REPLACES_FIXED: what service line % replaces never changes',\n                OLD.id;\n        END IF;\n        IF NEW.authorization_id IS DISTINCT FROM OLD.authorization_id\n           AND OLD.authorization_id IS NOT NULL THEN\n            RAISE EXCEPTION 'LINE_AUTHORIZATION_FIXED: service line % keeps its authorization',\n                OLD.id;\n        END IF;\n        -- A billed line is cancelled only by the credit note that credits it (ARCH 4.4).\n        IF NEW.fulfilment_status = 'cancelled' AND OLD.fulfilment_status <> 'cancelled'\n           AND NEW.billing_status IN ('invoiced', 'settled') THEN\n            RAISE EXCEPTION 'CREDIT_NOTE_REQUIRED: billed service line % needs a credit note',\n                OLD.id;\n        END IF;\n        -- Stock that left for a line is never cancelled away: perform the given units and\n        -- close the rest instead (invariants 1 and 5).\n        IF NEW.fulfilment_status = 'cancelled' AND OLD.fulfilment_status <> 'cancelled'\n           AND EXISTS (SELECT 1 FROM pharmacy_dispenseline d WHERE d.service_line_id = NEW.id)\n        THEN\n            RAISE EXCEPTION 'LINE_PARTLY_DISPENSED: service line % has dispensed units', OLD.id;\n        END IF;\n    END IF;\n    -- Only a settled line can be settled by unconfirmed money (ADR 0033). Kept here, not only\n    -- in the service, so a release from before the column can still run on this schema.\n    IF NEW.billing_status <> 'settled' THEN\n        NEW.unconfirmed_money := false;\n    END IF;\n    IF NEW.fulfilment_status IN ('in_progress', 'performed')\n       AND (TG_OP = 'INSERT' OR NEW.fulfilment_status IS DISTINCT FROM OLD.fulfilment_status)\n       AND (NEW.billing_status <> 'settled' OR (\n           -- ADR 0033: no work starts on a kind that needs confirmed money while its transfer\n           -- is unconfirmed. Work under way (in progress, or a consultation the doctor began\n           -- from the queue) is finished.\n           NEW.unconfirmed_money AND OLD.fulfilment_status = 'pending'\n           AND EXISTS (SELECT 1 FROM core_policy p\n                        WHERE jsonb_exists(p.confirmed_money_kinds, NEW.kind))\n           AND NOT (NEW.order_source = 'consultation_fee' AND EXISTS (\n               SELECT 1 FROM visits_queueentry q\n                WHERE q.visit_id = NEW.visit_id AND q.started_at IS NOT NULL))\n       )) THEN\n        -- FOR SHARE: a concurrent revocation (which locks the authorization FOR UPDATE)\n        -- either commits first and is seen here, or waits for this transaction.\n        PERFORM 1 FROM orders_performauthorization a\n         WHERE a.id = NEW.authorization_id AND a.revoked_at IS NULL\n           AND a.visit_id = NEW.visit_id\n           FOR SHARE;\n        IF NOT FOUND AND NEW.billing_status = 'settled' THEN\n            RAISE EXCEPTION\n                'LINE_AWAITING_CONFIRMATION: the money of service line % is not confirmed',\n                NEW.id;\n        ELSIF NOT FOUND THEN\n            RAISE EXCEPTION\n                'LINE_NOT_ELIGIBLE: service line % is neither settled nor authorized to perform',\n                NEW.id;\n        END IF;\n    END IF;\n    RETURN NEW;\n", hash='14f749e5157dacab8ec2e54a11b915a5080adb55', operation='INSERT OR UPDATE OR DELETE', pgid='pgtrigger_line_guard_6e979', table='orders_serviceline', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='serviceline',
            trigger=pgtrigger.compiler.Trigger(name='insert_insert', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "orders_servicelineevent" ("authorization_id", "billing_status", "cancel_note", "cancel_reason_id", "cancelled_at", "cancelled_by_id", "credited_at", "department_id", "fulfilment_status", "id", "invoiced_at", "kind", "order_note", "order_source", "ordered_at", "ordered_by_id", "payer_id", "performed_at", "performed_by_id", "performed_note", "performed_quantity", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "pre_approval_ref", "quantity", "replaces_id", "service_id", "settled_at", "started_at", "started_by_id", "unconfirmed_money", "updated_at", "visit_id") VALUES (NEW."authorization_id", NEW."billing_status", NEW."cancel_note", NEW."cancel_reason_id", NEW."cancelled_at", NEW."cancelled_by_id", NEW."credited_at", NEW."department_id", NEW."fulfilment_status", NEW."id", NEW."invoiced_at", NEW."kind", NEW."order_note", NEW."order_source", NEW."ordered_at", NEW."ordered_by_id", NEW."payer_id", NEW."performed_at", NEW."performed_by_id", NEW."performed_note", NEW."performed_quantity", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."pre_approval_ref", NEW."quantity", NEW."replaces_id", NEW."service_id", NEW."settled_at", NEW."started_at", NEW."started_by_id", NEW."unconfirmed_money", NEW."updated_at", NEW."visit_id"); RETURN NULL;', hash='5e23413cf5430c17db2109d570362c97a8e5add6', operation='INSERT', pgid='pgtrigger_insert_insert_d3560', table='orders_serviceline', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='serviceline',
            trigger=pgtrigger.compiler.Trigger(name='update_update', sql=pgtrigger.compiler.UpsertTriggerSql(condition='WHEN (OLD.* IS DISTINCT FROM NEW.*)', func='INSERT INTO "orders_servicelineevent" ("authorization_id", "billing_status", "cancel_note", "cancel_reason_id", "cancelled_at", "cancelled_by_id", "credited_at", "department_id", "fulfilment_status", "id", "invoiced_at", "kind", "order_note", "order_source", "ordered_at", "ordered_by_id", "payer_id", "performed_at", "performed_by_id", "performed_note", "performed_quantity", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "pre_approval_ref", "quantity", "replaces_id", "service_id", "settled_at", "started_at", "started_by_id", "unconfirmed_money", "updated_at", "visit_id") VALUES (NEW."authorization_id", NEW."billing_status", NEW."cancel_note", NEW."cancel_reason_id", NEW."cancelled_at", NEW."cancelled_by_id", NEW."credited_at", NEW."department_id", NEW."fulfilment_status", NEW."id", NEW."invoiced_at", NEW."kind", NEW."order_note", NEW."order_source", NEW."ordered_at", NEW."ordered_by_id", NEW."payer_id", NEW."performed_at", NEW."performed_by_id", NEW."performed_note", NEW."performed_quantity", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."pre_approval_ref", NEW."quantity", NEW."replaces_id", NEW."service_id", NEW."settled_at", NEW."started_at", NEW."started_by_id", NEW."unconfirmed_money", NEW."updated_at", NEW."visit_id"); RETURN NULL;', hash='5321abd49df4cb44a3035b7fd3eda486f72205ed', operation='UPDATE', pgid='pgtrigger_update_update_e8e2f', table='orders_serviceline', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='serviceline',
            trigger=pgtrigger.compiler.Trigger(name='delete_delete', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "orders_servicelineevent" ("authorization_id", "billing_status", "cancel_note", "cancel_reason_id", "cancelled_at", "cancelled_by_id", "credited_at", "department_id", "fulfilment_status", "id", "invoiced_at", "kind", "order_note", "order_source", "ordered_at", "ordered_by_id", "payer_id", "performed_at", "performed_by_id", "performed_note", "performed_quantity", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "pre_approval_ref", "quantity", "replaces_id", "service_id", "settled_at", "started_at", "started_by_id", "unconfirmed_money", "updated_at", "visit_id") VALUES (OLD."authorization_id", OLD."billing_status", OLD."cancel_note", OLD."cancel_reason_id", OLD."cancelled_at", OLD."cancelled_by_id", OLD."credited_at", OLD."department_id", OLD."fulfilment_status", OLD."id", OLD."invoiced_at", OLD."kind", OLD."order_note", OLD."order_source", OLD."ordered_at", OLD."ordered_by_id", OLD."payer_id", OLD."performed_at", OLD."performed_by_id", OLD."performed_note", OLD."performed_quantity", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."pre_approval_ref", OLD."quantity", OLD."replaces_id", OLD."service_id", OLD."settled_at", OLD."started_at", OLD."started_by_id", OLD."unconfirmed_money", OLD."updated_at", OLD."visit_id"); RETURN NULL;', hash='9380204c56d58ad9247d3e813bbbdcf2233c06bc', operation='DELETE', pgid='pgtrigger_delete_delete_61aae', table='orders_serviceline', when='AFTER')),
        ),
        migrations.AddConstraint(
            model_name='serviceline',
            constraint=models.CheckConstraint(condition=models.Q(('unconfirmed_money', False), ('billing_status', 'settled'), _connector='OR'), name='orders_line_unconfirmed_is_settled'),
        ),
    ]
