"""Add learner aim child records and seal reported child history."""
import uuid

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q


GUARDS = r'''
CREATE FUNCTION public.ilr_child_write_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target_aim uuid; parent_episode uuid; parent_type text; parent_funding text;
        parent_programme text; parent_english boolean; aim_locked boolean; episode_status text;
BEGIN
  IF TG_OP = 'UPDATE' AND OLD.aim_id IS DISTINCT FROM NEW.aim_id THEN
    RAISE EXCEPTION 'ILR child records cannot be reparented';
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.state = 'reported' THEN
    RAISE EXCEPTION 'Reported ILR child records are immutable';
  END IF;
  IF TG_OP = 'DELETE' AND OLD.state = 'reported' THEN
    RAISE EXCEPTION 'Reported ILR child records cannot be deleted';
  END IF;
  target_aim := CASE WHEN TG_OP = 'DELETE' THEN OLD.aim_id ELSE NEW.aim_id END;
  SELECT a.episode_id, a.aim_type, a.funding_model, a.programme_type,
         a.english_maths_component, (a.previously_reported OR a.reported_at IS NOT NULL)
    INTO parent_episode, parent_type, parent_funding, parent_programme, parent_english, aim_locked
    FROM public.ilr_learning_delivery a WHERE a.id = target_aim FOR SHARE;
  SELECT status INTO episode_status FROM public.ilr_learner_episode
    WHERE id = parent_episode FOR SHARE;
  IF parent_episode IS NULL OR aim_locked OR episode_status IS DISTINCT FROM 'draft' THEN
    RAISE EXCEPTION 'Reported or missing ILR aim child history is read-only';
  END IF;
  IF TG_TABLE_NAME IN ('ilr_aim_financial_record', 'ilr_aim_hours_record') AND
      (parent_type <> '1' OR parent_funding <> '36' OR parent_programme <> '25') THEN
    RAISE EXCEPTION 'Financial and hours records require an FM36 standard programme aim';
  END IF;
  IF TG_TABLE_NAME = 'ilr_aim_fam' AND TG_OP <> 'DELETE' THEN
    IF NEW.fam_type = 'ACT' AND NOT (parent_funding = '36' AND parent_programme = '25' AND
           (parent_type = '1' OR (parent_type = '3' AND parent_english))) THEN
      RAISE EXCEPTION 'ACT requires an applicable apprenticeship aim';
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION public.ilr_child_financial_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'DELETE' AND NEW.financial_type = 'RIP' AND NEW.amount NOT BETWEEN 5 AND 18000 THEN
    RAISE EXCEPTION 'RIP1 must be between 5 and 18000 pounds';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER ilr_child_financial_guard BEFORE INSERT OR UPDATE OR DELETE
 ON public.ilr_aim_financial_record FOR EACH ROW EXECUTE FUNCTION public.ilr_child_write_guard();
CREATE TRIGGER ilr_child_financial_amount_guard BEFORE INSERT OR UPDATE
 ON public.ilr_aim_financial_record FOR EACH ROW EXECUTE FUNCTION public.ilr_child_financial_guard();
CREATE TRIGGER ilr_child_hours_guard BEFORE INSERT OR UPDATE OR DELETE
 ON public.ilr_aim_hours_record FOR EACH ROW EXECUTE FUNCTION public.ilr_child_write_guard();
CREATE TRIGGER ilr_child_provider_guard BEFORE INSERT OR UPDATE OR DELETE
 ON public.ilr_aim_provider_monitoring FOR EACH ROW EXECUTE FUNCTION public.ilr_child_write_guard();

-- Replace the 0034 FAM guard so all child tables lock the aim and episode in the same order.
DROP TRIGGER ilr_reported_fam_write_guard ON public.ilr_aim_fam;
CREATE TRIGGER ilr_reported_fam_write_guard BEFORE INSERT OR UPDATE OR DELETE
 ON public.ilr_aim_fam FOR EACH ROW EXECUTE FUNCTION public.ilr_child_write_guard();
'''

UNDO_GUARDS = r'''
DROP TRIGGER IF EXISTS ilr_reported_fam_write_guard ON public.ilr_aim_fam;
CREATE TRIGGER ilr_reported_fam_write_guard BEFORE INSERT OR UPDATE OR DELETE
 ON public.ilr_aim_fam FOR EACH ROW EXECUTE FUNCTION public.ilr_reported_episode_write_guard();
DROP TRIGGER IF EXISTS ilr_child_provider_guard ON public.ilr_aim_provider_monitoring;
DROP TRIGGER IF EXISTS ilr_child_hours_guard ON public.ilr_aim_hours_record;
DROP TRIGGER IF EXISTS ilr_child_financial_amount_guard ON public.ilr_aim_financial_record;
DROP TRIGGER IF EXISTS ilr_child_financial_guard ON public.ilr_aim_financial_record;
DROP FUNCTION IF EXISTS public.ilr_child_financial_guard();
DROP FUNCTION IF EXISTS public.ilr_child_write_guard();
'''


def install(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(GUARDS)


def remove(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            for table in ('ilr_aim_fam', 'ilr_aim_financial_record', 'ilr_aim_hours_record',
                          'ilr_aim_provider_monitoring'):
                cursor.execute(f'SELECT EXISTS (SELECT 1 FROM public.{table} LIMIT 1)')
                if cursor.fetchone()[0]:
                    raise RuntimeError('Refusing to remove child-record protection from populated history')
            cursor.execute(UNDO_GUARDS)


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0034_learner_ilr_reported_guard')]
    operations = [
        migrations.AddField('ilraimfam', 'source', models.CharField(default='published_template', max_length=32)),
        migrations.AddField('ilraimfam', 'updated_at', models.DateTimeField(auto_now=True, null=True)),
        migrations.CreateModel('IlrAimFinancialRecord', fields=[
            ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ('financial_type', models.CharField(max_length=3)),
            ('financial_code', models.CharField(max_length=1)),
            ('record_date', models.DateField()), ('amount', models.PositiveIntegerField()),
            ('state', models.CharField(max_length=12, default='draft')),
            ('source', models.CharField(max_length=32, default='staff_entry')),
            ('evidence', models.TextField(blank=True)),
            ('revision', models.PositiveBigIntegerField(default=1)),
            ('created_by', models.CharField(max_length=200)), ('updated_by', models.CharField(max_length=200)),
            ('created_at', models.DateTimeField(auto_now_add=True)), ('updated_at', models.DateTimeField(auto_now=True)),
            ('aim', models.ForeignKey(to='programme_suitability.ilrlearningdelivery', on_delete=django.db.models.deletion.PROTECT, related_name='financial_records')),
        ], options={'db_table': 'ilr_aim_financial_record'}),
        migrations.CreateModel('IlrAimHoursRecord', fields=[
            ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ('hours_type', models.CharField(max_length=3, default='HRS')),
            ('hours_code', models.CharField(max_length=1)), ('amount', models.PositiveIntegerField()),
            ('state', models.CharField(max_length=12, default='draft')),
            ('source', models.CharField(max_length=32, default='staff_entry')),
            ('evidence', models.TextField(blank=True)),
            ('revision', models.PositiveBigIntegerField(default=1)),
            ('created_by', models.CharField(max_length=200)), ('updated_by', models.CharField(max_length=200)),
            ('created_at', models.DateTimeField(auto_now_add=True)), ('updated_at', models.DateTimeField(auto_now=True)),
            ('aim', models.ForeignKey(to='programme_suitability.ilrlearningdelivery', on_delete=django.db.models.deletion.PROTECT, related_name='hours_records')),
        ], options={'db_table': 'ilr_aim_hours_record'}),
        migrations.CreateModel('IlrAimProviderMonitoring', fields=[
            ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ('occurrence', models.CharField(max_length=1)), ('value', models.CharField(max_length=20)),
            ('state', models.CharField(max_length=12, default='draft')),
            ('source', models.CharField(max_length=32, default='staff_entry')),
            ('evidence', models.TextField(blank=True)),
            ('revision', models.PositiveBigIntegerField(default=1)),
            ('created_by', models.CharField(max_length=200)), ('updated_by', models.CharField(max_length=200)),
            ('created_at', models.DateTimeField(auto_now_add=True)), ('updated_at', models.DateTimeField(auto_now=True)),
            ('aim', models.ForeignKey(to='programme_suitability.ilrlearningdelivery', on_delete=django.db.models.deletion.PROTECT, related_name='provider_monitoring_records')),
        ], options={'db_table': 'ilr_aim_provider_monitoring'}),
        migrations.AddConstraint('ilraimfinancialrecord', models.CheckConstraint(condition=(Q(financial_type='TNP', financial_code__in=('1','2','3','4')) | Q(financial_type='PMR', financial_code__in=('1','2','3')) | Q(financial_type='RIP', financial_code='1')), name='ilr_fin_type_code_ck')),
        migrations.AddConstraint('ilraimfinancialrecord', models.CheckConstraint(condition=Q(state__in=('draft','confirmed','reported'), revision__gte=1), name='ilr_fin_state_revision_ck')),
        migrations.AddConstraint('ilraimfinancialrecord', models.CheckConstraint(condition=Q(amount__lte=99999999), name='ilr_fin_amount_range_ck')),
        migrations.AddIndex('ilraimfinancialrecord', models.Index(fields=('aim','record_date','financial_type'), name='ilr_fin_aim_date_idx')),
        migrations.AddConstraint('ilraimhoursrecord', models.UniqueConstraint(fields=('aim','hours_type','hours_code'), name='ilr_hours_aim_code_uq')),
        migrations.AddConstraint('ilraimhoursrecord', models.CheckConstraint(condition=Q(hours_type='HRS', hours_code__in=('1','3','4')), name='ilr_hours_fm36_code_ck')),
        migrations.AddConstraint('ilraimhoursrecord', models.CheckConstraint(condition=Q(amount__lte=99999999), name='ilr_hours_amount_range_ck')),
        migrations.AddConstraint('ilraimhoursrecord', models.CheckConstraint(condition=Q(state__in=('draft','confirmed','reported'), revision__gte=1), name='ilr_hours_state_revision_ck')),
        migrations.AddConstraint('ilraimprovidermonitoring', models.UniqueConstraint(fields=('aim','occurrence'), name='ilr_provider_aim_occ_uq')),
        migrations.AddConstraint('ilraimprovidermonitoring', models.CheckConstraint(condition=Q(occurrence__in=('A','B','C','D')), name='ilr_provider_occ_ck')),
        migrations.AddConstraint('ilraimprovidermonitoring', models.CheckConstraint(condition=~Q(value=''), name='ilr_provider_value_ck')),
        migrations.AddConstraint('ilraimprovidermonitoring', models.CheckConstraint(condition=Q(state__in=('draft','confirmed','reported'), revision__gte=1), name='ilr_provider_state_revision_ck')),
        migrations.RunPython(install, remove),
    ]
