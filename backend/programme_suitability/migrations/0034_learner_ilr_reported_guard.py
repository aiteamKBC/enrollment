"""Keep reported learner episodes read-only even for direct SQL writers."""
from django.db import migrations


INSTALL = r'''
CREATE FUNCTION public.ilr_reported_episode_write_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE episode_key uuid; episode_status text; aim_reported boolean;
BEGIN
  IF TG_TABLE_NAME = 'ilr_aim_fam' THEN
    SELECT episode_id, (previously_reported OR reported_at IS NOT NULL)
      INTO episode_key, aim_reported FROM public.ilr_learning_delivery
      WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.aim_id ELSE NEW.aim_id END;
    IF aim_reported THEN
      RAISE EXCEPTION 'Reported learner aim child records are read-only';
    END IF;
  ELSE
    episode_key := CASE WHEN TG_OP = 'DELETE' THEN OLD.episode_id ELSE NEW.episode_id END;
  END IF;
  SELECT status INTO episode_status FROM public.ilr_learner_episode
    WHERE id = episode_key FOR SHARE;
  IF episode_status IS DISTINCT FROM 'draft' THEN
    RAISE EXCEPTION 'Reported or missing learner episode is read-only';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_reported_aim_write_guard BEFORE INSERT OR UPDATE OR DELETE
  ON public.ilr_learning_delivery FOR EACH ROW EXECUTE FUNCTION public.ilr_reported_episode_write_guard();
CREATE TRIGGER ilr_reported_fam_write_guard BEFORE INSERT OR UPDATE OR DELETE
  ON public.ilr_aim_fam FOR EACH ROW EXECUTE FUNCTION public.ilr_reported_episode_write_guard();
'''

REMOVE = r'''
DROP TRIGGER IF EXISTS ilr_reported_fam_write_guard ON public.ilr_aim_fam;
DROP TRIGGER IF EXISTS ilr_reported_aim_write_guard ON public.ilr_learning_delivery;
DROP FUNCTION IF EXISTS public.ilr_reported_episode_write_guard();
'''


def install(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(INSTALL)


def remove(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            for name in ('ilr_learner_event', 'ilr_aim_fam', 'ilr_learning_delivery',
                         'ilr_learner_episode'):
                cursor.execute(f'SELECT EXISTS (SELECT 1 FROM {name} LIMIT 1)')
                if cursor.fetchone()[0]:
                    raise RuntimeError('Refusing to remove reported-episode protection from populated history')
            cursor.execute(REMOVE)


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0033_learner_ilr_phase3a')]
    operations = [migrations.RunPython(install, remove)]
