"""Permit only audited, bound diagnostic XML; submission remains forbidden."""
from importlib import import_module

from django.db import migrations


PREVIOUS = import_module('programme_suitability.migrations.0040_phase5_qa_lifecycle_guard').FORWARD
ANCHOR = "    ELSE\n      RAISE EXCEPTION 'Export, submission and acceptance are not enabled';"
if PREVIOUS.count(ANCHOR) != 1:
    raise RuntimeError('Phase 5 audit guard changed; review the Phase 6 migration')

FORWARD = PREVIOUS.replace(ANCHOR, r'''
    ELSIF NEW.event_type = 'diagnostic_xml' THEN
      PERFORM 1 FROM public.ilr_learner_reporting_profile WHERE id = NEW.profile_id FOR UPDATE;
      SELECT id INTO latest FROM public.ilr_reporting_revision
        WHERE profile_id = NEW.profile_id ORDER BY number DESC LIMIT 1;
      IF latest IS DISTINCT FROM NEW.revision_id OR NEW.event_seq IS NOT NULL
         OR NEW.revision_state IS NOT NULL OR NEW.external_return_ref IS NOT NULL
         OR coalesce(NEW.artifact_sha256, '') !~ '^[0-9a-f]{64}$'
         OR NEW.request_key IS NULL OR NEW.request_sha256 IS NULL
         OR EXISTS (SELECT 1 FROM public.ilr_correction_draft
                    WHERE profile_id = NEW.profile_id AND status = 'open')
         OR EXISTS (SELECT 1 FROM public.ilr_reporting_audit_event
                    WHERE revision_id = NEW.revision_id AND event_type = 'qa_rejected')
         OR NEW.metadata->>'candidate_id' IS DISTINCT FROM NEW.revision_id::text
         OR NEW.metadata->>'diagnostic_only' IS DISTINCT FROM 'true'
         OR NEW.metadata->>'source_digest' IS DISTINCT FROM r.source_digest
         OR NEW.metadata->>'provider_config_id' IS DISTINCT FROM r.provider_config_id::text
         OR NEW.metadata->>'validation_sha256' IS DISTINCT FROM r.validation_sha256
         OR coalesce(NEW.metadata->>'xsd_sha256', '') !~ '^[0-9a-f]{64}$'
         OR coalesce(NEW.metadata->>'rule_sha256', '') !~ '^[0-9a-f]{64}$'
         OR NOT EXISTS (
           SELECT 1 FROM public.ilr_reporting_audit_event validated
           WHERE validated.id::text = NEW.metadata->>'validation_event_id'
             AND validated.profile_id = NEW.profile_id
             AND validated.event_type = 'validation_run'
             AND validated.metadata->>'candidate_id' = NEW.revision_id::text
             AND validated.metadata->>'validation_digest' = NEW.metadata->>'validation_digest'
         ) THEN
        RAISE EXCEPTION 'Diagnostic XML requires latest sealed, validated candidate and artifact bindings'; END IF;
''' + ANCHOR)


def refuse_populated_reverse(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT EXISTS (SELECT 1 FROM public.ilr_reporting_audit_event "
                           "WHERE event_type = 'diagnostic_xml' LIMIT 1)")
            if cursor.fetchone()[0]:
                raise RuntimeError('Refusing to remove populated diagnostic XML audit protection')


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0040_phase5_qa_lifecycle_guard')]
    operations = [
        migrations.AlterModelOptions(
            name='ilrreportingrevision',
            options={'permissions': [
                ('verify_learner_ilr', 'Can verify learner ILR reporting candidates'),
                ('export_learner_ilr', 'Can generate individual diagnostic ILR XML'),
            ]},
        ),
        migrations.RunSQL(FORWARD, PREVIOUS),
        migrations.RunPython(migrations.RunPython.noop, refuse_populated_reverse),
    ]
