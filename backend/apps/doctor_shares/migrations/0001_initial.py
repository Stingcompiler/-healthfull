"""Doctor fee share: rules, performing doctors and monthly statements (ADR 0035).

New tables only. Nothing changes and nothing is posted until a center writes a rule.
"""

import apps.core.db
import django.contrib.postgres.constraints
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.comparison
import pgtrigger.compiler
import pgtrigger.migrations
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('billing', '0004_remove_creditnote_credit_note_consistent_and_more'),
        ('catalog', '0005_price_version_start'),
        ('core', '0024_confirmed_money_policy'),
        ('orders', '0006_line_unconfirmed_money'),
        ('pghistory', '0007_auto_20250421_0444'),
        # btree_gist, for the rules' exclusion constraints.
        ('visits', '0005_online_requests_time_off_no_overlap'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='DoctorStatement',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.CharField(blank=True, help_text='Assigned at approval.', max_length=30, null=True, unique=True)),
                ('period_start', models.DateField(help_text='First day of the month.')),
                ('period_end', models.DateField(help_text='Last day of the month.')),
                ('status', models.CharField(choices=[('draft', 'Draft'), ('approved', 'Approved')], default='draft', max_length=10)),
                ('line_count', models.PositiveIntegerField(default=0)),
                ('waiting_count', models.PositiveIntegerField(default=0, help_text='Lines on a collected basis whose money had not all come in.')),
                ('lines_total', models.DecimalField(decimal_places=2, default=Decimal('0.00'), help_text='Sum of the lines; may be negative.', max_digits=14)),
                ('carried_in', models.DecimalField(decimal_places=2, default=Decimal('0.00'), help_text='Zero or negative, from ``previous``.', max_digits=14)),
                ('net', models.DecimalField(decimal_places=2, default=Decimal('0.00'), max_digits=14)),
                ('prepared_at', models.DateTimeField()),
                ('approved_at', models.DateTimeField(blank=True, null=True)),
                ('approved_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('doctor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='share_statements', to='core.doctorprofile')),
                ('prepared_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('previous', models.OneToOneField(blank=True, help_text="The doctor's approved statement before this one.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='following', to='doctor_shares.doctorstatement')),
            ],
            options={
                'verbose_name': 'doctor statement',
                'ordering': ['-period_start', 'doctor'],
            },
        ),
        migrations.CreateModel(
            name='DoctorStatementEvent',
            fields=[
                ('pgh_id', models.AutoField(primary_key=True, serialize=False)),
                ('pgh_created_at', models.DateTimeField(auto_now_add=True)),
                ('pgh_label', models.TextField(help_text='The event label.')),
                ('id', models.BigIntegerField()),
                ('number', models.CharField(blank=True, help_text='Assigned at approval.', max_length=30, null=True)),
                ('period_start', models.DateField(help_text='First day of the month.')),
                ('period_end', models.DateField(help_text='Last day of the month.')),
                ('status', models.CharField(choices=[('draft', 'Draft'), ('approved', 'Approved')], default='draft', max_length=10)),
                ('line_count', models.PositiveIntegerField(default=0)),
                ('waiting_count', models.PositiveIntegerField(default=0, help_text='Lines on a collected basis whose money had not all come in.')),
                ('lines_total', models.DecimalField(decimal_places=2, default=Decimal('0.00'), help_text='Sum of the lines; may be negative.', max_digits=14)),
                ('carried_in', models.DecimalField(decimal_places=2, default=Decimal('0.00'), help_text='Zero or negative, from ``previous``.', max_digits=14)),
                ('net', models.DecimalField(decimal_places=2, default=Decimal('0.00'), max_digits=14)),
                ('prepared_at', models.DateTimeField()),
                ('approved_at', models.DateTimeField(blank=True, null=True)),
                ('approved_by', models.ForeignKey(blank=True, db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to=settings.AUTH_USER_MODEL)),
                ('doctor', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to='core.doctorprofile')),
                ('pgh_context', models.ForeignKey(db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='pghistory.context')),
                ('pgh_obj', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='events', to='doctor_shares.doctorstatement')),
                ('prepared_by', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to=settings.AUTH_USER_MODEL)),
                ('previous', models.ForeignKey(blank=True, db_constraint=False, help_text="The doctor's approved statement before this one.", null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to='doctor_shares.doctorstatement')),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='PerformedBy',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('note', models.CharField(blank=True, max_length=300)),
                ('recorded_at', models.DateTimeField()),
                ('doctor', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.doctorprofile')),
                ('recorded_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('service_line', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='share_performer', to='orders.serviceline')),
            ],
            options={
                'verbose_name': 'performing doctor of a line',
                'verbose_name_plural': 'performing doctors of lines',
            },
        ),
        migrations.CreateModel(
            name='PerformedByEvent',
            fields=[
                ('pgh_id', models.AutoField(primary_key=True, serialize=False)),
                ('pgh_created_at', models.DateTimeField(auto_now_add=True)),
                ('pgh_label', models.TextField(help_text='The event label.')),
                ('id', models.BigIntegerField()),
                ('note', models.CharField(blank=True, max_length=300)),
                ('recorded_at', models.DateTimeField()),
                ('doctor', models.ForeignKey(blank=True, db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to='core.doctorprofile')),
                ('pgh_context', models.ForeignKey(db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='pghistory.context')),
                ('pgh_obj', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='events', to='doctor_shares.performedby')),
                ('recorded_by', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to=settings.AUTH_USER_MODEL)),
                ('service_line', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to='orders.serviceline')),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='ShareRule',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('service_kind', models.CharField(choices=[('consultation', 'Consultation'), ('lab', 'Laboratory test'), ('procedure', 'Procedure')], help_text='The kind of ``service`` when set.', max_length=20)),
                ('method', models.CharField(choices=[('percent', 'Percent of the money'), ('fixed', 'Fixed amount per unit')], max_length=10)),
                ('percent', models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True)),
                ('amount', models.DecimalField(blank=True, decimal_places=2, help_text='Per unit, for a fixed share.', max_digits=14, null=True)),
                ('basis', models.CharField(choices=[('billed', 'On what was billed'), ('collected', 'On what was collected')], max_length=10)),
                ('starts_on', models.DateField()),
                ('ends_on', models.DateField(blank=True, help_text='Last day covered.', null=True)),
                ('note', models.CharField(blank=True, max_length=300)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('ended_at', models.DateTimeField(blank=True, null=True)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('doctor', models.ForeignKey(blank=True, help_text='Empty = every doctor.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='share_rules', to='core.doctorprofile')),
                ('ended_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('service', models.ForeignKey(blank=True, help_text='Empty = every service of the kind.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='share_rules', to='catalog.service')),
            ],
            options={
                'verbose_name': 'doctor share rule',
                'ordering': ['-starts_on', '-id'],
            },
        ),
        migrations.CreateModel(
            name='ShareRuleEvent',
            fields=[
                ('pgh_id', models.AutoField(primary_key=True, serialize=False)),
                ('pgh_created_at', models.DateTimeField(auto_now_add=True)),
                ('pgh_label', models.TextField(help_text='The event label.')),
                ('id', models.BigIntegerField()),
                ('service_kind', models.CharField(choices=[('consultation', 'Consultation'), ('lab', 'Laboratory test'), ('procedure', 'Procedure')], help_text='The kind of ``service`` when set.', max_length=20)),
                ('method', models.CharField(choices=[('percent', 'Percent of the money'), ('fixed', 'Fixed amount per unit')], max_length=10)),
                ('percent', models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True)),
                ('amount', models.DecimalField(blank=True, decimal_places=2, help_text='Per unit, for a fixed share.', max_digits=14, null=True)),
                ('basis', models.CharField(choices=[('billed', 'On what was billed'), ('collected', 'On what was collected')], max_length=10)),
                ('starts_on', models.DateField()),
                ('ends_on', models.DateField(blank=True, help_text='Last day covered.', null=True)),
                ('note', models.CharField(blank=True, max_length=300)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('ended_at', models.DateTimeField(blank=True, null=True)),
                ('created_by', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to=settings.AUTH_USER_MODEL)),
                ('doctor', models.ForeignKey(blank=True, db_constraint=False, help_text='Empty = every doctor.', null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to='core.doctorprofile')),
                ('ended_by', models.ForeignKey(blank=True, db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to=settings.AUTH_USER_MODEL)),
                ('pgh_context', models.ForeignKey(db_constraint=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='pghistory.context')),
                ('pgh_obj', models.ForeignKey(db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='events', to='doctor_shares.sharerule')),
                ('service', models.ForeignKey(blank=True, db_constraint=False, help_text='Empty = every service of the kind.', null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', related_query_name='+', to='catalog.service')),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='StatementLine',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('line_no', models.PositiveIntegerField()),
                ('sequence', models.PositiveSmallIntegerField(help_text='1: the earning. Later: a change of it, linked by ``original``.')),
                ('units', models.PositiveIntegerField(help_text='Billed units, less credited ones.')),
                ('net_amount', models.DecimalField(decimal_places=2, help_text='Billed, less discount and credit notes.', max_digits=14)),
                ('base_amount', models.DecimalField(decimal_places=2, help_text='The part of it the share is taken from.', max_digits=14)),
                ('share_total', models.DecimalField(decimal_places=2, help_text='Everything the line has earned so far.', max_digits=14)),
                ('share_before', models.DecimalField(decimal_places=2, help_text='What approved statements already gave.', max_digits=14)),
                ('share', models.DecimalField(decimal_places=2, help_text="This statement's part; negative when money was taken back.", max_digits=14)),
                ('frozen', models.BooleanField(default=False)),
                ('invoice_line', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='billing.invoiceline')),
                ('original', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='changes', to='doctor_shares.statementline')),
                ('rule', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='lines', to='doctor_shares.sharerule')),
                ('service_line', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='share_lines', to='orders.serviceline')),
                ('statement', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='lines', to='doctor_shares.doctorstatement')),
            ],
            options={
                'verbose_name': 'doctor statement line',
                'ordering': ['statement', 'line_no'],
            },
        ),
        migrations.AddIndex(
            model_name='doctorstatement',
            index=models.Index(fields=['period_start', 'status'], name='doctor_shares_period_idx'),
        ),
        migrations.AddConstraint(
            model_name='doctorstatement',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ['draft', 'approved'])), name='doctor_shares_statement_status_valid'),
        ),
        migrations.AddConstraint(
            model_name='doctorstatement',
            constraint=models.UniqueConstraint(fields=('doctor', 'period_start'), name='doctor_shares_statement_once_a_month'),
        ),
        migrations.AddConstraint(
            model_name='doctorstatement',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'draft')), fields=('doctor',), name='doctor_shares_statement_one_draft'),
        ),
        migrations.AddConstraint(
            model_name='doctorstatement',
            constraint=models.UniqueConstraint(condition=models.Q(('previous__isnull', True), ('status', 'approved')), fields=('doctor',), name='doctor_shares_statement_one_first'),
        ),
        migrations.AddConstraint(
            model_name='doctorstatement',
            constraint=models.CheckConstraint(condition=models.Q(('period_start__day', 1), ('period_end__gt', models.F('period_start'))), name='doctor_shares_statement_is_a_month'),
        ),
        migrations.AddConstraint(
            model_name='doctorstatement',
            constraint=models.CheckConstraint(condition=models.Q(('carried_in__lte', 0), ('net', django.db.models.expressions.CombinedExpression(models.F('lines_total'), '+', models.F('carried_in')))), name='doctor_shares_statement_net_adds_up'),
        ),
        migrations.AddConstraint(
            model_name='doctorstatement',
            constraint=models.CheckConstraint(condition=models.Q(('status', 'draft'), models.Q(('approved_at__isnull', False), ('approved_by__isnull', False), ('line_count__gt', 0), ('number__isnull', False)), _connector='OR'), name='doctor_shares_statement_approval_documented'),
        ),
        migrations.AddConstraint(
            model_name='doctorstatement',
            constraint=models.CheckConstraint(condition=models.Q(('approved_at__isnull', True), ('period_end__lt', apps.core.db.CenterDate('approved_at')), _connector='OR'), name='doctor_shares_statement_after_its_month'),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='doctorstatement',
            trigger=pgtrigger.compiler.Trigger(name='truncate_guard', sql=pgtrigger.compiler.UpsertTriggerSql(func="\n            IF NOT pg_has_role(\n                session_user,\n                (SELECT c.relowner FROM pg_class c WHERE c.oid = TG_RELID),\n                'MEMBER'\n            ) THEN\n                RAISE EXCEPTION 'APPEND_ONLY: % cannot be truncated', TG_TABLE_NAME;\n            END IF;\n            RETURN NULL;\n        ", hash='3c04729b1d7d18f75a0dd24ea1d1229ca9f16d12', level='STATEMENT', operation='TRUNCATE', pgid='pgtrigger_truncate_guard_d0650', table='doctor_shares_doctorstatement', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='doctorstatement',
            trigger=pgtrigger.compiler.Trigger(name='statement_frozen', sql=pgtrigger.compiler.UpsertTriggerSql(condition='WHEN (OLD."status" = \'approved\')', func="RAISE EXCEPTION 'DOCTOR_STATEMENT_FROZEN: approved doctor statements never change (table %, operation %)', TG_TABLE_NAME, TG_OP; RETURN NULL;", hash='5e7adbe2283600f87eef1164ab4b8069d9d2858a', operation='UPDATE OR DELETE', pgid='pgtrigger_statement_frozen_533f4', table='doctor_shares_doctorstatement', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='doctorstatement',
            trigger=pgtrigger.compiler.Trigger(name='statement_consistent', sql=pgtrigger.compiler.UpsertTriggerSql(condition='WHEN (NEW."status" = \'approved\')', constraint='CONSTRAINT', declare='DECLARE n_lines integer; n_unfrozen integer; s_share numeric; last_id bigint; last_net numeric;', func="\n    SELECT count(*), count(*) FILTER (WHERE NOT frozen), coalesce(sum(share), 0)\n      INTO n_lines, n_unfrozen, s_share\n      FROM doctor_shares_statementline WHERE statement_id = NEW.id;\n    IF n_lines = 0 THEN\n        RAISE EXCEPTION 'DOCTOR_STATEMENT_EMPTY: statement % has no lines', NEW.id;\n    END IF;\n    IF n_unfrozen > 0 OR n_lines <> NEW.line_count OR s_share <> NEW.lines_total THEN\n        RAISE EXCEPTION 'DOCTOR_STATEMENT_MISMATCH: totals of % differ from its lines', NEW.id;\n    END IF;\n    IF EXISTS (SELECT 1 FROM core_doctorprofile d\n                WHERE d.id = NEW.doctor_id AND d.user_id = NEW.approved_by_id) THEN\n        RAISE EXCEPTION 'DOCTOR_STATEMENT_SELF_APPROVAL: % is the approver''s own', NEW.id;\n    END IF;\n    -- It follows the doctor's approved statement before it and carries its negative balance. (An\n    -- earlier month cannot slip in behind a later one: ``previous`` is unique, and only one\n    -- statement of a doctor has none.)\n    SELECT s.id, s.net INTO last_id, last_net\n      FROM doctor_shares_doctorstatement s\n     WHERE s.doctor_id = NEW.doctor_id AND s.status = 'approved'\n       AND s.period_start < NEW.period_start\n     ORDER BY s.period_start DESC LIMIT 1;\n    IF last_id IS DISTINCT FROM NEW.previous_id\n       OR NEW.carried_in <> least(coalesce(last_net, 0), 0) THEN\n        RAISE EXCEPTION 'DOCTOR_STATEMENT_MISMATCH: % does not follow the last one', NEW.id;\n    END IF;\n    -- Each line continues from what approved statements already gave for its service line.\n    IF EXISTS (\n        SELECT 1 FROM doctor_shares_statementline l\n         WHERE l.statement_id = NEW.id\n           AND (l.share_before <> coalesce((\n                    SELECT sum(p.share) FROM doctor_shares_statementline p\n                     WHERE p.service_line_id = l.service_line_id AND p.frozen\n                       AND p.sequence < l.sequence), 0)\n                OR (l.sequence > 1 AND NOT EXISTS (\n                    SELECT 1 FROM doctor_shares_statementline o\n                      JOIN doctor_shares_doctorstatement os ON os.id = o.statement_id\n                     WHERE o.id = l.original_id AND o.service_line_id = l.service_line_id\n                       AND o.sequence = 1 AND o.frozen AND os.doctor_id = NEW.doctor_id)))\n    ) THEN\n        RAISE EXCEPTION 'DOCTOR_STATEMENT_MISMATCH: a line of % does not continue its share',\n            NEW.id;\n    END IF;\n    RETURN NULL;\n", hash='eafa817f37ee805db3b72e2a735a8c7a1c3171bf', operation='INSERT OR UPDATE', pgid='pgtrigger_statement_consistent_3182a', table='doctor_shares_doctorstatement', timing='DEFERRABLE INITIALLY DEFERRED', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='doctorstatement',
            trigger=pgtrigger.compiler.Trigger(name='insert_insert', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "doctor_shares_doctorstatementevent" ("approved_at", "approved_by_id", "carried_in", "doctor_id", "id", "line_count", "lines_total", "net", "number", "period_end", "period_start", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "prepared_at", "prepared_by_id", "previous_id", "status", "waiting_count") VALUES (NEW."approved_at", NEW."approved_by_id", NEW."carried_in", NEW."doctor_id", NEW."id", NEW."line_count", NEW."lines_total", NEW."net", NEW."number", NEW."period_end", NEW."period_start", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."prepared_at", NEW."prepared_by_id", NEW."previous_id", NEW."status", NEW."waiting_count"); RETURN NULL;', hash='e75551f7354e8f4156f60c98d51f208389ff49fa', operation='INSERT', pgid='pgtrigger_insert_insert_e4cec', table='doctor_shares_doctorstatement', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='doctorstatement',
            trigger=pgtrigger.compiler.Trigger(name='update_update', sql=pgtrigger.compiler.UpsertTriggerSql(condition='WHEN (OLD.* IS DISTINCT FROM NEW.*)', func='INSERT INTO "doctor_shares_doctorstatementevent" ("approved_at", "approved_by_id", "carried_in", "doctor_id", "id", "line_count", "lines_total", "net", "number", "period_end", "period_start", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "prepared_at", "prepared_by_id", "previous_id", "status", "waiting_count") VALUES (NEW."approved_at", NEW."approved_by_id", NEW."carried_in", NEW."doctor_id", NEW."id", NEW."line_count", NEW."lines_total", NEW."net", NEW."number", NEW."period_end", NEW."period_start", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."prepared_at", NEW."prepared_by_id", NEW."previous_id", NEW."status", NEW."waiting_count"); RETURN NULL;', hash='7c11df5287a2af95bbebb153e01337addacf9227', operation='UPDATE', pgid='pgtrigger_update_update_71a98', table='doctor_shares_doctorstatement', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='doctorstatement',
            trigger=pgtrigger.compiler.Trigger(name='delete_delete', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "doctor_shares_doctorstatementevent" ("approved_at", "approved_by_id", "carried_in", "doctor_id", "id", "line_count", "lines_total", "net", "number", "period_end", "period_start", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "prepared_at", "prepared_by_id", "previous_id", "status", "waiting_count") VALUES (OLD."approved_at", OLD."approved_by_id", OLD."carried_in", OLD."doctor_id", OLD."id", OLD."line_count", OLD."lines_total", OLD."net", OLD."number", OLD."period_end", OLD."period_start", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."prepared_at", OLD."prepared_by_id", OLD."previous_id", OLD."status", OLD."waiting_count"); RETURN NULL;', hash='4847eee98aa9b436a3f69e2c0b536fb4fd6c0bda', operation='DELETE', pgid='pgtrigger_delete_delete_d0827', table='doctor_shares_doctorstatement', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='doctorstatementevent',
            trigger=pgtrigger.compiler.Trigger(name='append_only', sql=pgtrigger.compiler.UpsertTriggerSql(func="RAISE EXCEPTION 'pgtrigger: Cannot update or delete rows from % table', TG_TABLE_NAME;", hash='5d53bb88778344ba9708ab475cf99a07d390f01f', operation='UPDATE OR DELETE', pgid='pgtrigger_append_only_4faf6', table='doctor_shares_doctorstatementevent', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='performedby',
            trigger=pgtrigger.compiler.Trigger(name='truncate_guard', sql=pgtrigger.compiler.UpsertTriggerSql(func="\n            IF NOT pg_has_role(\n                session_user,\n                (SELECT c.relowner FROM pg_class c WHERE c.oid = TG_RELID),\n                'MEMBER'\n            ) THEN\n                RAISE EXCEPTION 'APPEND_ONLY: % cannot be truncated', TG_TABLE_NAME;\n            END IF;\n            RETURN NULL;\n        ", hash='37a5130d513037a70fa065ae501f271087c3e033', level='STATEMENT', operation='TRUNCATE', pgid='pgtrigger_truncate_guard_380bc', table='doctor_shares_performedby', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='performedby',
            trigger=pgtrigger.compiler.Trigger(name='performer_guard', sql=pgtrigger.compiler.UpsertTriggerSql(func="\n                    IF EXISTS (SELECT 1 FROM doctor_shares_statementline l\n                                WHERE l.service_line_id = OLD.service_line_id AND l.frozen) THEN\n                        RAISE EXCEPTION\n                            'SHARE_LINE_STATED: line % is on an approved statement',\n                            OLD.service_line_id;\n                    END IF;\n                    IF TG_OP = 'DELETE' THEN\n                        RETURN OLD;\n                    END IF;\n                    RETURN NEW;\n                ", hash='281130cc84b0fa53e4988d8c011c62e566e1641d', operation='UPDATE OR DELETE', pgid='pgtrigger_performer_guard_15682', table='doctor_shares_performedby', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='performedby',
            trigger=pgtrigger.compiler.Trigger(name='insert_insert', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "doctor_shares_performedbyevent" ("doctor_id", "id", "note", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "recorded_at", "recorded_by_id", "service_line_id") VALUES (NEW."doctor_id", NEW."id", NEW."note", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."recorded_at", NEW."recorded_by_id", NEW."service_line_id"); RETURN NULL;', hash='e14c8935f0704da17b79deab72b8662297094427', operation='INSERT', pgid='pgtrigger_insert_insert_b04a2', table='doctor_shares_performedby', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='performedby',
            trigger=pgtrigger.compiler.Trigger(name='update_update', sql=pgtrigger.compiler.UpsertTriggerSql(condition='WHEN (OLD.* IS DISTINCT FROM NEW.*)', func='INSERT INTO "doctor_shares_performedbyevent" ("doctor_id", "id", "note", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "recorded_at", "recorded_by_id", "service_line_id") VALUES (NEW."doctor_id", NEW."id", NEW."note", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."recorded_at", NEW."recorded_by_id", NEW."service_line_id"); RETURN NULL;', hash='4b50545e5e573271e6f141ca0289da2f8ca68804', operation='UPDATE', pgid='pgtrigger_update_update_a670d', table='doctor_shares_performedby', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='performedby',
            trigger=pgtrigger.compiler.Trigger(name='delete_delete', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "doctor_shares_performedbyevent" ("doctor_id", "id", "note", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "recorded_at", "recorded_by_id", "service_line_id") VALUES (OLD."doctor_id", OLD."id", OLD."note", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."recorded_at", OLD."recorded_by_id", OLD."service_line_id"); RETURN NULL;', hash='b2ba70621a83d74b4452f118e54805745fa589a3', operation='DELETE', pgid='pgtrigger_delete_delete_8d5ba', table='doctor_shares_performedby', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='performedbyevent',
            trigger=pgtrigger.compiler.Trigger(name='append_only', sql=pgtrigger.compiler.UpsertTriggerSql(func="RAISE EXCEPTION 'pgtrigger: Cannot update or delete rows from % table', TG_TABLE_NAME;", hash='cdecff0403eb8ee125919ca878cc95e2a2eb3d1c', operation='UPDATE OR DELETE', pgid='pgtrigger_append_only_59b96', table='doctor_shares_performedbyevent', when='BEFORE')),
        ),
        migrations.AddConstraint(
            model_name='sharerule',
            constraint=models.CheckConstraint(condition=models.Q(('service_kind__in', ['consultation', 'lab', 'procedure'])), name='doctor_shares_rule_kind_valid'),
        ),
        migrations.AddConstraint(
            model_name='sharerule',
            constraint=models.CheckConstraint(condition=models.Q(('basis__in', ['billed', 'collected'])), name='doctor_shares_rule_basis_valid'),
        ),
        migrations.AddConstraint(
            model_name='sharerule',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('amount__isnull', True), ('method', 'percent'), ('percent__gte', 0), ('percent__isnull', False), ('percent__lte', 100)), models.Q(('amount__gte', 0), ('amount__isnull', False), ('method', 'fixed'), ('percent__isnull', True)), _connector='OR'), name='doctor_shares_rule_terms_complete'),
        ),
        migrations.AddConstraint(
            model_name='sharerule',
            constraint=models.CheckConstraint(condition=models.Q(('ends_on__isnull', True), ('ends_on__gte', models.F('starts_on')), _connector='OR'), name='doctor_shares_rule_days_in_order'),
        ),
        migrations.AddConstraint(
            model_name='sharerule',
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(condition=models.Q(('service__isnull', False)), expressions=[(django.db.models.functions.comparison.Coalesce('doctor', models.Value(0)), '='), ('service', '='), (apps.core.db.DayRange(models.F('starts_on'), models.F('ends_on')), '&&')], name='doctor_shares_rule_service_no_overlap'),
        ),
        migrations.AddConstraint(
            model_name='sharerule',
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(condition=models.Q(('service__isnull', True)), expressions=[(django.db.models.functions.comparison.Coalesce('doctor', models.Value(0)), '='), ('service_kind', '='), (apps.core.db.DayRange(models.F('starts_on'), models.F('ends_on')), '&&')], name='doctor_shares_rule_kind_no_overlap'),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='sharerule',
            trigger=pgtrigger.compiler.Trigger(name='truncate_guard', sql=pgtrigger.compiler.UpsertTriggerSql(func="\n            IF NOT pg_has_role(\n                session_user,\n                (SELECT c.relowner FROM pg_class c WHERE c.oid = TG_RELID),\n                'MEMBER'\n            ) THEN\n                RAISE EXCEPTION 'APPEND_ONLY: % cannot be truncated', TG_TABLE_NAME;\n            END IF;\n            RETURN NULL;\n        ", hash='aa0cfee1a894252bf85e0e1e961aeb27dabe4600', level='STATEMENT', operation='TRUNCATE', pgid='pgtrigger_truncate_guard_9a695', table='doctor_shares_sharerule', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='sharerule',
            trigger=pgtrigger.compiler.Trigger(name='rule_guard', sql=pgtrigger.compiler.UpsertTriggerSql(func="\n    IF TG_OP = 'DELETE' THEN\n        IF OLD.starts_on <= (now() AT TIME ZONE 'Africa/Khartoum')::date THEN\n            RAISE EXCEPTION 'SHARE_RULE_STARTED: rule % has started', OLD.id;\n        END IF;\n        RETURN OLD;\n    END IF;\n    IF TG_OP = 'INSERT' THEN\n        IF EXISTS (\n            SELECT 1 FROM doctor_shares_doctorstatement s\n             WHERE s.status = 'approved' AND s.period_end >= NEW.starts_on\n               AND (NEW.doctor_id IS NULL OR s.doctor_id = NEW.doctor_id)\n        ) THEN\n            RAISE EXCEPTION 'SHARE_RULE_PERIOD_CLOSED: a statement after % is approved',\n                NEW.starts_on;\n        END IF;\n        RETURN NEW;\n    END IF;\n    IF NEW.doctor_id IS DISTINCT FROM OLD.doctor_id\n       OR NEW.service_id IS DISTINCT FROM OLD.service_id\n       OR NEW.service_kind IS DISTINCT FROM OLD.service_kind\n       OR NEW.method IS DISTINCT FROM OLD.method\n       OR NEW.percent IS DISTINCT FROM OLD.percent\n       OR NEW.amount IS DISTINCT FROM OLD.amount\n       OR NEW.basis IS DISTINCT FROM OLD.basis\n       OR NEW.starts_on IS DISTINCT FROM OLD.starts_on THEN\n        RAISE EXCEPTION 'SHARE_RULE_FIXED: the terms of rule % never change', OLD.id;\n    END IF;\n    IF NEW.ends_on IS DISTINCT FROM OLD.ends_on\n       AND (OLD.ends_on < (now() AT TIME ZONE 'Africa/Khartoum')::date OR NEW.ends_on < (now() AT TIME ZONE 'Africa/Khartoum')::date) THEN\n        RAISE EXCEPTION 'SHARE_RULE_FIXED: the past days of rule % never change', OLD.id;\n    END IF;\n    RETURN NEW;\n", hash='ddb36e257cd9f877c396c64da926887cd62c5bae', operation='INSERT OR UPDATE OR DELETE', pgid='pgtrigger_rule_guard_c5d14', table='doctor_shares_sharerule', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='sharerule',
            trigger=pgtrigger.compiler.Trigger(name='insert_insert', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "doctor_shares_shareruleevent" ("amount", "basis", "created_at", "created_by_id", "doctor_id", "ended_at", "ended_by_id", "ends_on", "id", "method", "note", "percent", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "service_id", "service_kind", "starts_on") VALUES (NEW."amount", NEW."basis", NEW."created_at", NEW."created_by_id", NEW."doctor_id", NEW."ended_at", NEW."ended_by_id", NEW."ends_on", NEW."id", NEW."method", NEW."note", NEW."percent", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."service_id", NEW."service_kind", NEW."starts_on"); RETURN NULL;', hash='8104cc530bc2e4ce2088aef3e5c5bc5af504f9c8', operation='INSERT', pgid='pgtrigger_insert_insert_b51c4', table='doctor_shares_sharerule', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='sharerule',
            trigger=pgtrigger.compiler.Trigger(name='update_update', sql=pgtrigger.compiler.UpsertTriggerSql(condition='WHEN (OLD.* IS DISTINCT FROM NEW.*)', func='INSERT INTO "doctor_shares_shareruleevent" ("amount", "basis", "created_at", "created_by_id", "doctor_id", "ended_at", "ended_by_id", "ends_on", "id", "method", "note", "percent", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "service_id", "service_kind", "starts_on") VALUES (NEW."amount", NEW."basis", NEW."created_at", NEW."created_by_id", NEW."doctor_id", NEW."ended_at", NEW."ended_by_id", NEW."ends_on", NEW."id", NEW."method", NEW."note", NEW."percent", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."service_id", NEW."service_kind", NEW."starts_on"); RETURN NULL;', hash='ea6d191bdf33828f4c06b4eb09612b75b205d3f4', operation='UPDATE', pgid='pgtrigger_update_update_defa1', table='doctor_shares_sharerule', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='sharerule',
            trigger=pgtrigger.compiler.Trigger(name='delete_delete', sql=pgtrigger.compiler.UpsertTriggerSql(func='INSERT INTO "doctor_shares_shareruleevent" ("amount", "basis", "created_at", "created_by_id", "doctor_id", "ended_at", "ended_by_id", "ends_on", "id", "method", "note", "percent", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "service_id", "service_kind", "starts_on") VALUES (OLD."amount", OLD."basis", OLD."created_at", OLD."created_by_id", OLD."doctor_id", OLD."ended_at", OLD."ended_by_id", OLD."ends_on", OLD."id", OLD."method", OLD."note", OLD."percent", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."service_id", OLD."service_kind", OLD."starts_on"); RETURN NULL;', hash='46e4855e8cbfdf9b4ed6faa216a1a6fa039a52fe', operation='DELETE', pgid='pgtrigger_delete_delete_3a491', table='doctor_shares_sharerule', when='AFTER')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='shareruleevent',
            trigger=pgtrigger.compiler.Trigger(name='append_only', sql=pgtrigger.compiler.UpsertTriggerSql(func="RAISE EXCEPTION 'pgtrigger: Cannot update or delete rows from % table', TG_TABLE_NAME;", hash='192b6b92b7713a03d4f3d626b6e8d83b03a59c5e', operation='UPDATE OR DELETE', pgid='pgtrigger_append_only_fadb8', table='doctor_shares_shareruleevent', when='BEFORE')),
        ),
        migrations.AddConstraint(
            model_name='statementline',
            constraint=models.UniqueConstraint(fields=('statement', 'line_no'), name='doctor_shares_line_no_unique'),
        ),
        migrations.AddConstraint(
            model_name='statementline',
            constraint=models.UniqueConstraint(fields=('statement', 'service_line'), name='doctor_shares_line_once_per_statement'),
        ),
        migrations.AddConstraint(
            model_name='statementline',
            constraint=models.UniqueConstraint(condition=models.Q(('frozen', True)), fields=('service_line', 'sequence'), name='doctor_shares_line_given_once'),
        ),
        migrations.AddConstraint(
            model_name='statementline',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('original__isnull', True), ('sequence', 1), ('share_before', 0)), models.Q(('original__isnull', False), ('sequence__gt', 1)), _connector='OR'), name='doctor_shares_line_change_has_original'),
        ),
        migrations.AddConstraint(
            model_name='statementline',
            constraint=models.CheckConstraint(condition=models.Q(('share', django.db.models.expressions.CombinedExpression(models.F('share_total'), '-', models.F('share_before'))), models.Q(('share', 0), _negated=True)), name='doctor_shares_line_share_is_the_change'),
        ),
        migrations.AddConstraint(
            model_name='statementline',
            constraint=models.CheckConstraint(condition=models.Q(('share_total__gte', 0), ('share_total__lte', models.F('base_amount')), ('base_amount__lte', models.F('net_amount')), ('share_before__gte', 0)), name='doctor_shares_line_within_the_money'),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='statementline',
            trigger=pgtrigger.compiler.Trigger(name='truncate_guard', sql=pgtrigger.compiler.UpsertTriggerSql(func="\n            IF NOT pg_has_role(\n                session_user,\n                (SELECT c.relowner FROM pg_class c WHERE c.oid = TG_RELID),\n                'MEMBER'\n            ) THEN\n                RAISE EXCEPTION 'APPEND_ONLY: % cannot be truncated', TG_TABLE_NAME;\n            END IF;\n            RETURN NULL;\n        ", hash='2d8e63ae2ab7b0758bb08051bcf4589ce17331bb', level='STATEMENT', operation='TRUNCATE', pgid='pgtrigger_truncate_guard_d6c7e', table='doctor_shares_statementline', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='statementline',
            trigger=pgtrigger.compiler.Trigger(name='line_frozen', sql=pgtrigger.compiler.UpsertTriggerSql(condition='WHEN (OLD."frozen")', func="RAISE EXCEPTION 'DOCTOR_STATEMENT_FROZEN: lines of approved doctor statements never change (table %, operation %)', TG_TABLE_NAME, TG_OP; RETURN NULL;", hash='5db68d8f96195053496f2c3caf06764ae3c31f2c', operation='UPDATE OR DELETE', pgid='pgtrigger_line_frozen_643ca', table='doctor_shares_statementline', when='BEFORE')),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name='statementline',
            trigger=pgtrigger.compiler.Trigger(name='line_needs_draft_statement', sql=pgtrigger.compiler.UpsertTriggerSql(func="\n            IF TG_OP IN ('UPDATE', 'DELETE') AND NOT EXISTS (\n                SELECT 1 FROM doctor_shares_doctorstatement p WHERE p.id = OLD.statement_id AND p.status = 'draft'\n            ) AND EXISTS (SELECT 1 FROM doctor_shares_doctorstatement p WHERE p.id = OLD.statement_id) THEN\n                RAISE EXCEPTION 'DOCTOR_STATEMENT_FROZEN: parent % of % row is locked', OLD.statement_id,\n                    TG_TABLE_NAME;\n            END IF;\n            IF TG_OP IN ('INSERT', 'UPDATE') AND NOT EXISTS (\n                SELECT 1 FROM doctor_shares_doctorstatement p WHERE p.id = NEW.statement_id AND p.status = 'draft'\n            ) THEN\n                RAISE EXCEPTION 'DOCTOR_STATEMENT_FROZEN: parent % of % row is locked', NEW.statement_id,\n                    TG_TABLE_NAME;\n            END IF;\n            IF TG_OP = 'DELETE' THEN\n                RETURN OLD;\n            END IF;\n            RETURN NEW;\n        ", hash='5cc1c9c15aa374bc49a06872f2ae99836ca9c229', operation='INSERT OR UPDATE OR DELETE', pgid='pgtrigger_line_needs_draft_statement_869bf', table='doctor_shares_statementline', when='BEFORE')),
        ),
    ]
