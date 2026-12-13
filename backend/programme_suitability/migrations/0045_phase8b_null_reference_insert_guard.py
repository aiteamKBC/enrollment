"""Close 0037's SQL NULL loophole without altering that reviewed migration.

PL/pgSQL IF treats NULL as false. The original regex guard therefore allowed
an allocator-disabled INSERT with a NULL reference. Existing rows are untouched.
"""
from django.db import migrations


GUARD = r'''
CREATE OR REPLACE FUNCTION public.ilr_created_user_reference_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' AND (NEW."Reference_number" IS NULL OR
      NEW."Reference_number" !~ '^KBC[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{9}$') THEN
    RAISE EXCEPTION 'New learner reference must be backend allocated in KBC format';
  END IF;
  IF TG_OP = 'UPDATE' AND NEW."Reference_number" IS DISTINCT FROM OLD."Reference_number" THEN
    RAISE EXCEPTION 'Assigned learner reference is permanent';
  END IF;
  IF TG_OP = 'UPDATE' AND NULLIF(btrim(OLD."Reference_number"), '') IS NOT NULL
     AND (NEW.id IS DISTINCT FROM OLD.id OR NEW.uuid IS DISTINCT FROM OLD.uuid) THEN
    RAISE EXCEPTION 'Assigned learner identity is permanent';
  END IF;
  RETURN NEW;
END $$;
'''


def install(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(GUARD)


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0044_phase8b_provider_access')]
    operations = [migrations.RunPython(install)]
