"""Keep explicit ILR learner and programme ownership stable after assignment."""
from django.db import migrations


GUARDS = r'''
CREATE FUNCTION public.ilr_provider_assignment_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'ILR provider assignments are permanent; use reviewed reconciliation';
END $$;
CREATE TRIGGER ilr_learner_provider_assignment_guard BEFORE UPDATE OR DELETE
  ON public.ilr_learner_provider_assignment FOR EACH ROW
  EXECUTE FUNCTION public.ilr_provider_assignment_guard();
CREATE TRIGGER ilr_programme_provider_assignment_guard BEFORE UPDATE OR DELETE
  ON public.ilr_programme_provider_assignment FOR EACH ROW
  EXECUTE FUNCTION public.ilr_provider_assignment_guard();
'''


def install(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(GUARDS)


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0045_phase8b_null_reference_insert_guard')]
    operations = [migrations.RunPython(install)]
