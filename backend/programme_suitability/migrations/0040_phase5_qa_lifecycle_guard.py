"""Permit one audited QA decision for an immutable Phase 4B candidate."""
from django.db import migrations


FORWARD = r'''
CREATE OR REPLACE FUNCTION public.ilr_4b_audit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p record; r record; latest uuid;
BEGIN
  IF nullif(btrim(NEW.actor), '') IS NULL OR nullif(btrim(NEW.reason), '') IS NULL THEN
    RAISE EXCEPTION 'Audit actor and reason required'; END IF;
  IF NEW.profile_id IS NOT NULL THEN
    SELECT * INTO p FROM public.ilr_learner_reporting_profile WHERE id = NEW.profile_id;
    IF p.provider_id IS DISTINCT FROM NEW.provider_id THEN RAISE EXCEPTION 'Audit profile/provider mismatch'; END IF;
  END IF;
  IF NEW.revision_id IS NOT NULL THEN
    SELECT * INTO r FROM public.ilr_reporting_revision WHERE id = NEW.revision_id;
    IF r.profile_id IS DISTINCT FROM NEW.profile_id OR r.snapshot_sha256 IS DISTINCT FROM NEW.snapshot_sha256 THEN
      RAISE EXCEPTION 'Audit revision scope or hash mismatch'; END IF;
    IF NEW.event_type = 'sealed' THEN
      IF NEW.revision_state <> 'sealed' OR NEW.event_seq <> 1
         OR EXISTS (SELECT 1 FROM public.ilr_reporting_audit_event WHERE revision_id = NEW.revision_id) THEN
        RAISE EXCEPTION 'First candidate event must be sealed'; END IF;
    ELSIF NEW.event_type IN ('qa_verified', 'qa_rejected') THEN
      PERFORM 1 FROM public.ilr_learner_reporting_profile WHERE id = NEW.profile_id FOR UPDATE;
      SELECT id INTO latest FROM public.ilr_reporting_revision
        WHERE profile_id = NEW.profile_id ORDER BY number DESC LIMIT 1;
      IF latest IS DISTINCT FROM NEW.revision_id OR NEW.event_seq <> 2
         OR NEW.revision_state IS DISTINCT FROM NEW.event_type
         OR NOT EXISTS (SELECT 1 FROM public.ilr_reporting_audit_event
                        WHERE revision_id = NEW.revision_id AND event_seq = 1 AND event_type = 'sealed')
         OR EXISTS (SELECT 1 FROM public.ilr_reporting_audit_event
                    WHERE revision_id = NEW.revision_id AND event_seq = 2)
         OR EXISTS (SELECT 1 FROM public.ilr_correction_draft
                    WHERE profile_id = NEW.profile_id AND status = 'open') THEN
        RAISE EXCEPTION 'QA decision requires latest sealed candidate without an open correction'; END IF;
      IF NEW.metadata->>'validation_sha256' IS DISTINCT FROM r.validation_sha256
         OR NEW.metadata->>'source_digest' IS DISTINCT FROM r.source_digest
         OR NEW.metadata->>'provider_config_id' IS DISTINCT FROM r.provider_config_id::text
         OR NEW.metadata->>'rule_sha256' IS NULL
         OR NEW.metadata->>'engine_sha256' IS NULL
         OR NEW.metadata->>'reviewed_at' IS NULL
         OR NEW.metadata->>'decision' IS DISTINCT FROM NEW.event_type
         OR (NEW.event_type = 'qa_verified' AND NOT EXISTS (
           SELECT 1 FROM public.ilr_reporting_audit_event validated
           WHERE validated.id::text = NEW.metadata->>'validation_event_id'
             AND validated.profile_id = NEW.profile_id
             AND validated.event_type = 'validation_run'
             AND validated.metadata->>'candidate_id' = NEW.revision_id::text
             AND validated.metadata->>'validation_digest' = NEW.metadata->>'validation_digest'
         )) THEN
        RAISE EXCEPTION 'QA decision is missing immutable candidate and release bindings'; END IF;
    ELSE
      RAISE EXCEPTION 'Export, submission and acceptance are not enabled';
    END IF;
  ELSIF NEW.event_seq IS NOT NULL OR NEW.revision_state IS NOT NULL THEN
    RAISE EXCEPTION 'Revision state requires revision identity';
  END IF;
  RETURN NEW;
END $$;
'''

REVERSE = r'''
CREATE OR REPLACE FUNCTION public.ilr_4b_audit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p record; r record;
BEGIN
  IF nullif(btrim(NEW.actor), '') IS NULL OR nullif(btrim(NEW.reason), '') IS NULL THEN
    RAISE EXCEPTION 'Audit actor and reason required'; END IF;
  IF NEW.profile_id IS NOT NULL THEN
    SELECT * INTO p FROM public.ilr_learner_reporting_profile WHERE id = NEW.profile_id;
    IF p.provider_id IS DISTINCT FROM NEW.provider_id THEN RAISE EXCEPTION 'Audit profile/provider mismatch'; END IF;
  END IF;
  IF NEW.revision_id IS NOT NULL THEN
    SELECT * INTO r FROM public.ilr_reporting_revision WHERE id = NEW.revision_id;
    IF r.profile_id IS DISTINCT FROM NEW.profile_id OR r.snapshot_sha256 IS DISTINCT FROM NEW.snapshot_sha256 THEN
      RAISE EXCEPTION 'Audit revision scope or hash mismatch'; END IF;
    IF NEW.event_type <> 'sealed' OR NEW.revision_state <> 'sealed' OR NEW.event_seq <> 1
       OR EXISTS (SELECT 1 FROM public.ilr_reporting_audit_event WHERE revision_id = NEW.revision_id) THEN
      RAISE EXCEPTION 'Phase 4B only permits first sealed candidate event'; END IF;
  ELSIF NEW.event_seq IS NOT NULL OR NEW.revision_state IS NOT NULL THEN
    RAISE EXCEPTION 'Revision state requires revision identity';
  END IF;
  RETURN NEW;
END $$;
'''


def refuse_qa_reverse(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT EXISTS (SELECT 1 FROM public.ilr_reporting_audit_event "
                           "WHERE event_type IN ('qa_verified','qa_rejected') LIMIT 1)")
            if cursor.fetchone()[0]:
                raise RuntimeError('Refusing to remove populated QA lifecycle protection')


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0039_phase4b_reporting_guards')]
    operations = [
        migrations.AlterModelOptions(
            name='ilrreportingrevision',
            options={'permissions': [('verify_learner_ilr', 'Can verify learner ILR reporting candidates')]},
        ),
        migrations.RunSQL(FORWARD, REVERSE),
        migrations.RunPython(migrations.RunPython.noop, refuse_qa_reverse),
    ]
