"""Add permanent learner references without touching existing learner values.

The remaining Phase 4B reporting aggregate follows in later additive migrations.
This migration must only be applied to the approved disposable database until
the unmanaged enrolment schema and alias colocation have been reviewed.
"""
import uuid

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q


GUARDS = r'''
CREATE UNIQUE INDEX ilr_reference_value_normalized_uq
  ON public.ilr_learner_reference (upper(btrim(value)));
CREATE FUNCTION public.ilr_reference_reservation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION 'ILR learner-reference reservations are permanent';
  END IF;
  IF NEW.value !~ '^[A-Za-z0-9 ]{1,12}$' OR nullif(btrim(NEW.value), '') IS NULL THEN
    RAISE EXCEPTION 'Learner reference has an invalid ILR value';
  END IF;
  IF NEW.source = 'generated' AND NEW.value !~ '^KBC[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{9}$' THEN
    RAISE EXCEPTION 'Generated learner reference has an invalid format';
  END IF;
  IF NEW.source = 'generated' AND (NEW.provider_id IS NOT NULL OR NEW.first_collection_year IS NOT NULL) THEN
    RAISE EXCEPTION 'New learner reference is reserved before provider and year assignment';
  END IF;
  IF NEW.source = 'generated' AND
     (to_regclass('enrolment."Created_users"') IS NULL OR NOT EXISTS (
       SELECT 1 FROM enrolment."Created_users" u
       WHERE u.id = NEW.learner_id AND u.uuid = NEW.learner_uuid
         AND u."Reference_number" = NEW.value FOR KEY SHARE
     )) THEN
    RAISE EXCEPTION 'Generated reference does not match its new learner';
  END IF;
  -- The unmanaged learner column predates this registry. A historical import
  -- must not reserve another learner's still-unregistered legacy reference.
  IF to_regclass('enrolment."Created_users"') IS NOT NULL AND EXISTS (
    SELECT 1 FROM enrolment."Created_users" u
    WHERE upper(btrim(u."Reference_number")) = upper(btrim(NEW.value))
      AND (u.id <> NEW.learner_id OR u.uuid <> NEW.learner_uuid)
  ) THEN
    RAISE EXCEPTION 'Learner reference is already assigned to another learner';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_reference_reservation_guard BEFORE INSERT OR UPDATE OR DELETE
  ON public.ilr_learner_reference FOR EACH ROW EXECUTE FUNCTION public.ilr_reference_reservation_guard();

CREATE FUNCTION public.ilr_created_user_reference_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' AND NEW."Reference_number" !~ '^KBC[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{9}$' THEN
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

CREATE FUNCTION public.ilr_created_user_reference_reservation_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NULLIF(btrim(NEW."Reference_number"), '') IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM public.ilr_learner_reference r
    WHERE r.learner_id = NEW.id AND r.learner_uuid = NEW.uuid
      AND r.value = NEW."Reference_number"
  ) THEN
    RAISE EXCEPTION 'New learner reference lacks a permanent reservation';
  END IF;
  RETURN NEW;
END $$;

DO $block$ BEGIN
  IF to_regclass('enrolment."Created_users"') IS NOT NULL THEN
    CREATE UNIQUE INDEX created_users_ilr_reference_unique
      ON enrolment."Created_users" (upper(btrim("Reference_number")))
      WHERE nullif(btrim("Reference_number"), '') IS NOT NULL;
    CREATE TRIGGER ilr_created_user_reference_guard BEFORE INSERT OR UPDATE
      ON enrolment."Created_users" FOR EACH ROW
      EXECUTE FUNCTION public.ilr_created_user_reference_guard();
    CREATE CONSTRAINT TRIGGER ilr_created_user_reference_reservation_check
      AFTER INSERT ON enrolment."Created_users" DEFERRABLE INITIALLY DEFERRED
      FOR EACH ROW EXECUTE FUNCTION public.ilr_created_user_reference_reservation_check();
  END IF;
END $block$;
'''

UNDO_GUARDS = r'''
DO $block$ BEGIN
  IF to_regclass('enrolment."Created_users"') IS NOT NULL THEN
    DROP TRIGGER IF EXISTS ilr_created_user_reference_reservation_check ON enrolment."Created_users";
    DROP TRIGGER IF EXISTS ilr_created_user_reference_guard ON enrolment."Created_users";
    DROP INDEX IF EXISTS enrolment.created_users_ilr_reference_unique;
  END IF;
END $block$;
DROP FUNCTION IF EXISTS public.ilr_created_user_reference_guard();
DROP FUNCTION IF EXISTS public.ilr_created_user_reference_reservation_check();
DROP TRIGGER IF EXISTS ilr_reference_reservation_guard ON public.ilr_learner_reference;
DROP FUNCTION IF EXISTS public.ilr_reference_reservation_guard();
DROP INDEX IF EXISTS public.ilr_reference_value_normalized_uq;
'''


def install(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(GUARDS)


def remove(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(UNDO_GUARDS)


def refuse_populated_reverse(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ('ilr_learner_reference', 'ilr_provider_identity'):
            cursor.execute(f'SELECT EXISTS (SELECT 1 FROM public.{table} LIMIT 1)')
            if cursor.fetchone()[0]:
                raise RuntimeError('Refusing to remove permanent learner-reference history')


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0036_learner_ilr_child_integrity')]
    operations = [
        migrations.CreateModel(
            name='IlrProviderIdentity',
            fields=[
                ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ('ukprn', models.PositiveIntegerField(null=True, blank=True, unique=True)),
                ('legal_name', models.CharField(max_length=200, blank=True)),
                ('status', models.CharField(max_length=12, default='draft')),
                ('created_by', models.CharField(max_length=200)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('approved_by', models.CharField(max_length=200, null=True, blank=True)),
                ('approved_at', models.DateTimeField(null=True, blank=True)),
            ],
            options={'db_table': 'ilr_provider_identity'},
        ),
        migrations.CreateModel(
            name='IlrLearnerReference',
            fields=[
                ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ('learner_id', models.PositiveBigIntegerField()),
                ('learner_uuid', models.UUIDField()),
                ('value', models.CharField(max_length=12, unique=True)),
                ('first_collection_year', models.CharField(max_length=7, null=True, blank=True)),
                ('source', models.CharField(max_length=32)),
                ('evidence', models.TextField(blank=True)),
                ('created_by', models.CharField(max_length=200)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('provider', models.ForeignKey(to='programme_suitability.ilrprovideridentity',
                                               on_delete=django.db.models.deletion.PROTECT,
                                               null=True, blank=True)),
            ],
            options={'db_table': 'ilr_learner_reference'},
        ),
        migrations.AddConstraint('ilrprovideridentity', models.CheckConstraint(
            condition=Q(status__in=('draft', 'approved')), name='ilr_provider_identity_status_ck')),
        migrations.AddConstraint('ilrprovideridentity', models.CheckConstraint(
            condition=Q(ukprn__isnull=True) | Q(ukprn__gte=10000000, ukprn__lte=99999999),
            name='ilr_provider_identity_ukprn_ck')),
        migrations.AddConstraint('ilrlearnerreference', models.UniqueConstraint(
            fields=('learner_uuid',), condition=Q(source='generated'), name='ilr_generated_ref_learner_uq')),
        migrations.AddConstraint('ilrlearnerreference', models.UniqueConstraint(
            fields=('learner_id',), condition=Q(source='generated'), name='ilr_generated_ref_learner_id_uq')),
        migrations.AddConstraint('ilrlearnerreference', models.CheckConstraint(
            condition=Q(learner_id__gte=1), name='ilr_reference_learner_ck')),
        migrations.RunPython(install, remove),
        migrations.RunPython(migrations.RunPython.noop, refuse_populated_reverse),
    ]
