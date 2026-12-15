"""Add sealed programme ILR templates; no existing rows are changed."""
import uuid

import django.db.models.deletion
import sqlparse
from django.db import migrations, models
from django.db.models import Q


POSTGRES_GUARDS = r'''
CREATE FUNCTION public.ilr_template_aim_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_version uuid; parent_type varchar(1); version_sealed timestamptz;
BEGIN
  IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Published ILR template aims are immutable'; END IF;
  SELECT sealed_at INTO version_sealed FROM public.ilr_programme_template_version
    WHERE id = NEW.version_id FOR UPDATE;
  IF NOT FOUND OR version_sealed IS NOT NULL THEN
    RAISE EXCEPTION 'Template version is absent or sealed';
  END IF;
  IF NEW.aim_type = '3' THEN
    SELECT version_id, aim_type INTO parent_version, parent_type
      FROM public.ilr_template_aim WHERE id = NEW.parent_aim_id;
    IF NOT FOUND OR parent_version <> NEW.version_id OR parent_type <> '1' THEN
      RAISE EXCEPTION 'Component parent must be the programme aim in the same version';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_template_aim_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_template_aim
  FOR EACH ROW EXECUTE FUNCTION public.ilr_template_aim_guard();

CREATE FUNCTION public.ilr_template_version_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE programme_count integer; component_count integer;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.sealed_at IS NOT NULL THEN
      RAISE EXCEPTION 'Template aims must be inserted before sealing the version';
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'DELETE' OR OLD.sealed_at IS NOT NULL THEN
    RAISE EXCEPTION 'Published ILR template versions are immutable';
  END IF;
  IF NEW.sealed_at IS NULL OR to_jsonb(NEW) - 'sealed_at' <> to_jsonb(OLD) - 'sealed_at' THEN
    RAISE EXCEPTION 'Only the initial seal of a template version is permitted';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.ilr_programme_template_draft d
                 WHERE d.id = NEW.source_draft_id
                   AND d.catalog_programme_id = NEW.catalog_programme_id
                   AND d.collection_year = NEW.collection_year) THEN
    RAISE EXCEPTION 'Published template source does not match its programme and year';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.ilr_template_event e
                 WHERE e.draft_id = NEW.source_draft_id
                   AND e.event_type = 'draft_saved'
                   AND e.revision = NEW.source_draft_revision) THEN
    RAISE EXCEPTION 'Published template must reference an audited draft revision';
  END IF;
  IF NEW.snapshot ->> 'collection_year' IS DISTINCT FROM NEW.collection_year
     OR NEW.snapshot ->> 'effective_from' IS DISTINCT FROM NEW.effective_from::text
     OR NULLIF(NEW.snapshot ->> 'effective_to', '') IS DISTINCT FROM NEW.effective_to::text
     OR jsonb_typeof(NEW.snapshot -> 'component_aims') IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'Template snapshot metadata does not match its indexed columns';
  END IF;
  SELECT count(*) FILTER (WHERE aim_type = '1'), count(*) FILTER (WHERE aim_type = '3')
    INTO programme_count, component_count FROM public.ilr_template_aim WHERE version_id = NEW.id;
  IF programme_count <> 1 OR component_count < 1
     OR component_count <> jsonb_array_length(NEW.snapshot -> 'component_aims') THEN
    RAISE EXCEPTION 'A published template needs one programme aim and its component aims';
  END IF;
  IF EXISTS (SELECT 1 FROM public.ilr_template_aim a
             WHERE a.version_id = NEW.id AND (
               (a.aim_type = '1' AND (
                 a.learn_aim_ref IS DISTINCT FROM NEW.snapshot #>> '{programme_aim,learn_aim_ref}'
                 OR NEW.snapshot #>> '{programme_aim,aim_type}' IS DISTINCT FROM '1'))
               OR (a.aim_type = '3' AND (
                 a.learn_aim_ref IS DISTINCT FROM NEW.snapshot -> 'component_aims' -> (a.display_order - 1) ->> 'learn_aim_ref'
                 OR NEW.snapshot -> 'component_aims' -> (a.display_order - 1) ->> 'aim_type' IS DISTINCT FROM '3'
                 OR a.english_maths_component IS DISTINCT FROM COALESCE(
                   (NEW.snapshot -> 'component_aims' -> (a.display_order - 1) ->> 'english_maths_component')::boolean, false)))
             )) THEN
    RAISE EXCEPTION 'Template aim index differs from its immutable snapshot';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_template_version_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_programme_template_version
  FOR EACH ROW EXECUTE FUNCTION public.ilr_template_version_guard();

CREATE FUNCTION public.ilr_template_version_committed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.ilr_programme_template_version
                 WHERE id = NEW.id AND sealed_at IS NOT NULL) THEN
    RAISE EXCEPTION 'An unsealed ILR template version cannot be committed';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.ilr_template_event
                 WHERE version_id = NEW.id AND event_type = 'published') THEN
    RAISE EXCEPTION 'A published ILR template requires an audit event';
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER ilr_template_version_committed
  AFTER INSERT ON public.ilr_programme_template_version DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION public.ilr_template_version_committed();

CREATE FUNCTION public.ilr_template_event_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'ILR template audit events are immutable'; END IF;
  IF NEW.version_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM public.ilr_programme_template_version
    WHERE id = NEW.version_id AND source_draft_id = NEW.draft_id
      AND source_draft_revision = NEW.revision AND sealed_at IS NOT NULL
      AND snapshot_sha256 = NEW.content_sha256) THEN
    RAISE EXCEPTION 'Publication event does not match its sealed version';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_template_event_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_template_event
  FOR EACH ROW EXECUTE FUNCTION public.ilr_template_event_guard();

ALTER TABLE public.ilr_programme_template_draft
  ADD CONSTRAINT ilr_draft_year_format_ck CHECK (collection_year ~ '^[0-9]{4}-[0-9]{2}$'),
  ADD CONSTRAINT ilr_draft_payload_object_ck CHECK (jsonb_typeof(payload) = 'object');
ALTER TABLE public.ilr_programme_template_version
  ADD CONSTRAINT ilr_version_year_format_ck CHECK (collection_year ~ '^[0-9]{4}-[0-9]{2}$'),
  ADD CONSTRAINT ilr_version_snapshot_object_ck CHECK (jsonb_typeof(snapshot) = 'object'),
  ADD CONSTRAINT ilr_version_sha_ck CHECK (
    snapshot_sha256 ~ '^[0-9a-f]{64}$' AND catalogue_sha256 ~ '^[0-9a-f]{64}$'
    AND schema_sha256 ~ '^[0-9a-f]{64}$' AND validation_sha256 ~ '^[0-9a-f]{64}$'
    AND lars_sha256 ~ '^[0-9a-f]{64}$');
ALTER TABLE public.ilr_template_event
  ADD CONSTRAINT ilr_event_sha_ck CHECK (content_sha256 ~ '^[0-9a-f]{64}$');
'''

POSTGRES_GUARDS_REVERSE = r'''
ALTER TABLE public.ilr_template_event DROP CONSTRAINT ilr_event_sha_ck;
ALTER TABLE public.ilr_programme_template_version DROP CONSTRAINT ilr_version_sha_ck,
  DROP CONSTRAINT ilr_version_snapshot_object_ck, DROP CONSTRAINT ilr_version_year_format_ck;
ALTER TABLE public.ilr_programme_template_draft DROP CONSTRAINT ilr_draft_payload_object_ck,
  DROP CONSTRAINT ilr_draft_year_format_ck;
DROP TRIGGER ilr_template_event_guard ON public.ilr_template_event;
DROP TRIGGER ilr_template_version_committed ON public.ilr_programme_template_version;
DROP TRIGGER ilr_template_version_guard ON public.ilr_programme_template_version;
DROP TRIGGER ilr_template_aim_guard ON public.ilr_template_aim;
DROP FUNCTION public.ilr_template_event_guard();
DROP FUNCTION public.ilr_template_version_committed();
DROP FUNCTION public.ilr_template_version_guard();
DROP FUNCTION public.ilr_template_aim_guard();
'''


def refuse_populated_reverse(apps, schema_editor):
    for model_name in ('IlrProgrammeTemplateDraft', 'IlrProgrammeTemplateVersion', 'IlrTemplateAim', 'IlrTemplateEvent'):
        model = apps.get_model('programme_suitability', model_name)
        if model.objects.using(schema_editor.connection.alias).exists():
            raise RuntimeError('Refusing to discard ILR template history during migration rollback')


def install_postgres_guards(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        for statement in sqlparse.split(POSTGRES_GUARDS):
            schema_editor.execute(statement)


def remove_postgres_guards(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        for statement in sqlparse.split(POSTGRES_GUARDS_REVERSE):
            schema_editor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0031_programme_standard_custom_fields')]
    operations = [
        migrations.CreateModel(
            name='IlrProgrammeTemplateDraft',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('collection_year', models.CharField(max_length=7)),
                ('revision', models.PositiveBigIntegerField(default=1)),
                ('payload', models.JSONField()),
                ('updated_by', models.CharField(max_length=200)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('catalog_programme', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='ilr_template_drafts', to='programme_suitability.catalogprogramme')),
            ], options={'db_table': 'ilr_programme_template_draft', 'constraints': [
                models.UniqueConstraint(fields=('catalog_programme', 'collection_year'), name='ilr_draft_programme_year_uq'),
                models.CheckConstraint(condition=Q(revision__gte=1), name='ilr_draft_revision_ck'),
            ]},
        ),
        migrations.CreateModel(
            name='IlrProgrammeTemplateVersion',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('collection_year', models.CharField(max_length=7)),
                ('number', models.PositiveBigIntegerField()),
                ('source_draft_revision', models.PositiveBigIntegerField()),
                ('effective_from', models.DateField()),
                ('effective_to', models.DateField(blank=True, null=True)),
                ('snapshot', models.JSONField()),
                ('snapshot_sha256', models.CharField(max_length=64)),
                ('catalogue_release', models.CharField(max_length=40)),
                ('catalogue_sha256', models.CharField(max_length=64)),
                ('schema_release', models.CharField(max_length=80)),
                ('schema_sha256', models.CharField(max_length=64)),
                ('validation_release', models.CharField(max_length=40)),
                ('validation_sha256', models.CharField(max_length=64)),
                ('lars_release', models.CharField(max_length=40)),
                ('lars_sha256', models.CharField(max_length=64)),
                ('publication_key', models.UUIDField(unique=True)),
                ('published_by', models.CharField(max_length=200)),
                ('published_at', models.DateTimeField(auto_now_add=True)),
                ('sealed_at', models.DateTimeField(editable=False, null=True)),
                ('catalog_programme', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='ilr_template_versions', to='programme_suitability.catalogprogramme')),
                ('source_draft', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='published_versions', to='programme_suitability.ilrprogrammetemplatedraft')),
            ], options={'db_table': 'ilr_programme_template_version',
                        'permissions': [('publish_ilr_template', 'Can publish programme ILR templates')], 'constraints': [
                models.UniqueConstraint(fields=('catalog_programme', 'collection_year', 'number'), name='ilr_version_number_uq'),
                models.UniqueConstraint(fields=('source_draft', 'source_draft_revision'), name='ilr_version_draft_revision_uq'),
                models.CheckConstraint(condition=Q(number__gte=1), name='ilr_version_number_ck'),
                models.CheckConstraint(condition=Q(source_draft_revision__gte=1), name='ilr_version_draft_rev_ck'),
                models.CheckConstraint(condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F('effective_from')), name='ilr_version_dates_ck'),
            ], 'indexes': [models.Index(fields=('catalog_programme', 'collection_year', '-effective_from', '-number'), name='ilr_version_eligible_idx')]},
        ),
        migrations.CreateModel(
            name='IlrTemplateAim',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('aim_type', models.CharField(max_length=1)),
                ('learn_aim_ref', models.CharField(max_length=8)),
                ('display_order', models.PositiveIntegerField()),
                ('english_maths_component', models.BooleanField(default=False)),
                ('parent_aim', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='components', to='programme_suitability.ilrtemplateaim')),
                ('version', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='aims', to='programme_suitability.ilrprogrammetemplateversion')),
            ], options={'db_table': 'ilr_template_aim', 'constraints': [
                models.UniqueConstraint(fields=('version', 'display_order'), name='ilr_aim_order_uq'),
                models.UniqueConstraint(fields=('version', 'learn_aim_ref'), name='ilr_aim_reference_uq'),
                models.UniqueConstraint(fields=('version',), condition=Q(aim_type='1'), name='ilr_one_programme_aim_uq'),
                models.CheckConstraint(condition=(Q(aim_type='1', parent_aim__isnull=True, display_order=0, english_maths_component=False)
                                                  | Q(aim_type='3', parent_aim__isnull=False, display_order__gte=1)), name='ilr_aim_role_parent_ck'),
            ]},
        ),
        migrations.CreateModel(
            name='IlrTemplateEvent',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('event_type', models.CharField(max_length=16)),
                ('revision', models.PositiveBigIntegerField()),
                ('actor', models.CharField(max_length=200)),
                ('content_sha256', models.CharField(max_length=64)),
                ('payload_after', models.JSONField(blank=True, null=True)),
                ('occurred_at', models.DateTimeField(auto_now_add=True)),
                ('draft', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='events', to='programme_suitability.ilrprogrammetemplatedraft')),
                ('version', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='events', to='programme_suitability.ilrprogrammetemplateversion')),
            ], options={'db_table': 'ilr_template_event', 'constraints': [
                models.UniqueConstraint(fields=('draft', 'event_type', 'revision'), name='ilr_event_revision_uq'),
                models.UniqueConstraint(fields=('version',), condition=Q(event_type='published'), name='ilr_event_publication_uq'),
                models.CheckConstraint(condition=Q(revision__gte=1), name='ilr_event_revision_ck'),
                models.CheckConstraint(condition=(Q(event_type='draft_saved', version__isnull=True, payload_after__isnull=False)
                                                  | Q(event_type='published', version__isnull=False, payload_after__isnull=True)), name='ilr_event_shape_ck'),
            ], 'indexes': [models.Index(fields=('draft', '-occurred_at'), name='ilr_event_history_idx')]},
        ),
        migrations.RunPython(install_postgres_guards, remove_postgres_guards),
        migrations.RunPython(migrations.RunPython.noop, refuse_populated_reverse),
    ]
