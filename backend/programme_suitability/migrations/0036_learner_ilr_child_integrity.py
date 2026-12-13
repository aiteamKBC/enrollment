"""Protect confirmed child history and reject duplicate reporting codes."""
from django.db import migrations, models
from django.db.models import Q


INSTALL = r'''
CREATE FUNCTION public.ilr_confirmed_child_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state = 'confirmed' THEN
    RAISE EXCEPTION 'Confirmed ILR child history is immutable';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_confirmed_financial_guard BEFORE UPDATE OR DELETE ON public.ilr_aim_financial_record
  FOR EACH ROW EXECUTE FUNCTION public.ilr_confirmed_child_guard();
CREATE TRIGGER ilr_confirmed_hours_guard BEFORE UPDATE OR DELETE ON public.ilr_aim_hours_record
  FOR EACH ROW EXECUTE FUNCTION public.ilr_confirmed_child_guard();
CREATE TRIGGER ilr_confirmed_fam_guard BEFORE UPDATE OR DELETE ON public.ilr_aim_fam
  FOR EACH ROW EXECUTE FUNCTION public.ilr_confirmed_child_guard();
CREATE TRIGGER ilr_confirmed_provider_guard BEFORE UPDATE OR DELETE ON public.ilr_aim_provider_monitoring
  FOR EACH ROW EXECUTE FUNCTION public.ilr_confirmed_child_guard();
'''

REMOVE = r'''
DROP TRIGGER IF EXISTS ilr_confirmed_provider_guard ON public.ilr_aim_provider_monitoring;
DROP TRIGGER IF EXISTS ilr_confirmed_fam_guard ON public.ilr_aim_fam;
DROP TRIGGER IF EXISTS ilr_confirmed_hours_guard ON public.ilr_aim_hours_record;
DROP TRIGGER IF EXISTS ilr_confirmed_financial_guard ON public.ilr_aim_financial_record;
DROP FUNCTION IF EXISTS public.ilr_confirmed_child_guard();
'''


def install(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(INSTALL)


def remove(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            for table in ('ilr_aim_fam', 'ilr_aim_financial_record', 'ilr_aim_hours_record',
                          'ilr_aim_provider_monitoring'):
                cursor.execute(f'SELECT EXISTS (SELECT 1 FROM public.{table} LIMIT 1)')
                if cursor.fetchone()[0]:
                    raise RuntimeError('Refusing to remove confirmed-child protection from populated history')
            cursor.execute(REMOVE)


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0035_learner_ilr_child_records')]
    operations = [
        migrations.AddConstraint('ilraimfam', models.UniqueConstraint(fields=('aim', 'fam_type'), condition=Q(fam_type__in=('SOF','RES','EEF')), name='ilr_fam_singleton_uq')),
        migrations.AddConstraint('ilraimfam', models.UniqueConstraint(fields=('aim', 'fam_code'), condition=Q(fam_type='LDM'), name='ilr_fam_ldm_code_uq')),
        migrations.AddConstraint('ilraimfam', models.UniqueConstraint(fields=('aim', 'date_from'), condition=Q(fam_type='ACT'), name='ilr_fam_act_date_uq')),
        migrations.AddConstraint('ilraimfam', models.CheckConstraint(condition=~Q(fam_type__in=('ACT','LSF')) | Q(date_from__isnull=False), name='ilr_fam_required_from_ck')),
        migrations.AddConstraint('ilraimfam', models.CheckConstraint(condition=~Q(fam_type='LSF') | Q(date_to__isnull=False), name='ilr_fam_lsf_to_ck')),
        migrations.AddConstraint('ilraimfinancialrecord', models.UniqueConstraint(fields=('aim', 'financial_type', 'financial_code', 'record_date'), condition=Q(financial_type='TNP'), name='ilr_tnp_aim_code_date_uq')),
        migrations.RunPython(install, remove),
    ]
