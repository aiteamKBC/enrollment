"""Database boundary for the isolated Phase 4B reporting aggregate."""
from django.db import migrations


INSTALL = r'''
CREATE UNIQUE INDEX ilr_logical_aim_software_uq ON public.ilr_logical_aim
  (lower(replace(swsup_aim_id, '-', ''))) WHERE swsup_aim_id IS NOT NULL;

CREATE FUNCTION public.ilr_4b_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'ILR reporting identity and history are append-only';
END $$;
CREATE TRIGGER ilr_logical_episode_immutable BEFORE UPDATE OR DELETE ON public.ilr_logical_episode
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_immutable();
CREATE TRIGGER ilr_logical_aim_immutable BEFORE UPDATE OR DELETE ON public.ilr_logical_aim
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_immutable();
CREATE TRIGGER ilr_reporting_revision_immutable BEFORE UPDATE OR DELETE ON public.ilr_reporting_revision
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_immutable();
CREATE TRIGGER ilr_batch_decision_immutable BEFORE UPDATE OR DELETE ON public.ilr_batch_decision
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_immutable();
CREATE TRIGGER ilr_reporting_audit_immutable BEFORE UPDATE OR DELETE ON public.ilr_reporting_audit_event
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_immutable();

CREATE FUNCTION public.ilr_4b_provider_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' OR (TG_OP = 'UPDATE' AND OLD.status = 'approved') THEN
    RAISE EXCEPTION 'Approved provider identity is immutable';
  END IF;
  IF NEW.status = 'approved' AND (NEW.ukprn IS NULL OR NEW.approved_by IS NULL OR NEW.approved_at IS NULL) THEN
    RAISE EXCEPTION 'Provider approval requires UKPRN, actor and time';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_provider_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_provider_identity
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_provider_guard();

CREATE FUNCTION public.ilr_4b_config_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE latest_start date;
BEGIN
  IF TG_OP = 'DELETE' OR (TG_OP = 'UPDATE' AND OLD.status = 'approved') THEN
    RAISE EXCEPTION 'Approved provider configuration is immutable';
  END IF;
  IF NEW.effective_to IS NOT NULL AND NEW.effective_to < NEW.effective_from THEN
    RAISE EXCEPTION 'Configuration effective dates are invalid';
  END IF;
  IF NEW.status = 'approved' THEN
    IF NEW.approved_by IS NULL OR NEW.approved_at IS NULL OR
       NOT EXISTS (SELECT 1 FROM public.ilr_provider_identity WHERE id = NEW.provider_id AND status = 'approved') THEN
      RAISE EXCEPTION 'Configuration approval requires approved provider and actor';
    END IF;
    SELECT max(effective_from) INTO latest_start FROM public.ilr_provider_reporting_config
      WHERE provider_id = NEW.provider_id AND collection_year = NEW.collection_year
        AND status = 'approved' AND id <> NEW.id;
    IF latest_start IS NOT NULL AND NEW.effective_from <= latest_start THEN
      RAISE EXCEPTION 'New provider configuration must start after approved version';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_config_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_provider_reporting_config
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_config_guard();

CREATE FUNCTION public.ilr_4b_profile_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ref record; cfg record; prior record;
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Learner reporting profile cannot be deleted'; END IF;
  IF TG_OP = 'UPDATE' THEN
    IF ROW(NEW.provider_id, NEW.learner_id, NEW.learner_uuid, NEW.collection_year,
           NEW.initial_config_id, NEW.initial_reference_id, NEW.prior_profile_id)
       IS DISTINCT FROM ROW(OLD.provider_id, OLD.learner_id, OLD.learner_uuid, OLD.collection_year,
                            OLD.initial_config_id, OLD.initial_reference_id, OLD.prior_profile_id) THEN
      RAISE EXCEPTION 'Learner reporting profile identity is permanent';
    END IF;
    IF EXISTS (SELECT 1 FROM public.ilr_reporting_revision WHERE profile_id = OLD.id) THEN
      RAISE EXCEPTION 'Sealed learner reporting profile is immutable';
    END IF;
  END IF;
  SELECT provider_id, learner_id, learner_uuid INTO ref FROM public.ilr_learner_reference
    WHERE id = NEW.initial_reference_id;
  SELECT provider_id, collection_year, status INTO cfg FROM public.ilr_provider_reporting_config
    WHERE id = NEW.initial_config_id;
  IF ref.learner_id IS DISTINCT FROM NEW.learner_id OR ref.learner_uuid IS DISTINCT FROM NEW.learner_uuid
     OR (ref.provider_id IS NOT NULL AND ref.provider_id <> NEW.provider_id)
     OR cfg.provider_id IS DISTINCT FROM NEW.provider_id OR cfg.collection_year IS DISTINCT FROM NEW.collection_year
     OR cfg.status IS DISTINCT FROM 'approved' THEN
    RAISE EXCEPTION 'Profile configuration or reference identity mismatch';
  END IF;
  IF EXISTS (SELECT 1 FROM public.ilr_learner_reporting_profile p WHERE p.learner_id = NEW.learner_id
     AND (p.learner_uuid <> NEW.learner_uuid OR p.provider_id <> NEW.provider_id)) THEN
    RAISE EXCEPTION 'Learner reporting identity conflicts with another profile';
  END IF;
  IF to_regclass('enrolment."Created_users"') IS NULL OR NOT EXISTS (
    SELECT 1 FROM enrolment."Created_users" u WHERE u.id = NEW.learner_id AND u.uuid = NEW.learner_uuid
      AND u."Reference_number" = (SELECT value FROM public.ilr_learner_reference WHERE id = NEW.initial_reference_id)
  ) THEN RAISE EXCEPTION 'Current learner identity or reference differs from profile'; END IF;
  IF NEW.prior_profile_id IS NOT NULL THEN
    SELECT provider_id, learner_id, learner_uuid, collection_year INTO prior
      FROM public.ilr_learner_reporting_profile WHERE id = NEW.prior_profile_id;
    IF prior.learner_id IS DISTINCT FROM NEW.learner_id OR prior.learner_uuid IS DISTINCT FROM NEW.learner_uuid
       OR prior.provider_id IS DISTINCT FROM NEW.provider_id OR prior.collection_year >= NEW.collection_year THEN
      RAISE EXCEPTION 'Prior profile is not an earlier year for this learner';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_profile_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_learner_reporting_profile
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_profile_guard();

CREATE FUNCTION public.ilr_4b_logical_episode_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE linked record; base record;
BEGIN
  IF NEW.restart_of_id IS NOT NULL OR NEW.transfer_of_id IS NOT NULL THEN
    SELECT provider_id, learner_id, learner_uuid, episode_number INTO linked FROM public.ilr_logical_episode
      WHERE id = coalesce(NEW.restart_of_id, NEW.transfer_of_id);
    IF linked.provider_id IS DISTINCT FROM NEW.provider_id OR linked.learner_id IS DISTINCT FROM NEW.learner_id
       OR linked.learner_uuid IS DISTINCT FROM NEW.learner_uuid OR linked.episode_number >= NEW.episode_number THEN
      RAISE EXCEPTION 'Logical episode predecessor identity is invalid';
    END IF;
  END IF;
  IF NEW.base_episode_id IS NOT NULL THEN
    SELECT learner_id, learner_uuid, episode_number, collection_year INTO base FROM public.ilr_learner_episode
      WHERE id = NEW.base_episode_id;
    IF base.learner_id IS DISTINCT FROM NEW.learner_id OR base.learner_uuid IS DISTINCT FROM NEW.learner_uuid
       OR base.episode_number IS DISTINCT FROM NEW.episode_number OR base.collection_year IS DISTINCT FROM NEW.first_collection_year
       OR NEW.origin <> 'base' THEN RAISE EXCEPTION 'Logical episode base identity mismatch'; END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_logical_episode_guard BEFORE INSERT ON public.ilr_logical_episode
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_logical_episode_guard();

CREATE FUNCTION public.ilr_4b_logical_aim_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ep record; base record; parent record;
BEGIN
  IF NEW.swsup_aim_id IS NOT NULL AND NEW.swsup_aim_id !~* '^([0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$' THEN
    RAISE EXCEPTION 'Invalid software aim ID';
  END IF;
  SELECT provider_id, learner_id, learner_uuid INTO ep FROM public.ilr_logical_episode WHERE id = NEW.origin_episode_id;
  IF ep.provider_id IS DISTINCT FROM NEW.provider_id OR ep.learner_id IS DISTINCT FROM NEW.learner_id
     OR ep.learner_uuid IS DISTINCT FROM NEW.learner_uuid THEN RAISE EXCEPTION 'Aim origin episode mismatch'; END IF;
  IF NEW.origin_parent_id IS NOT NULL OR NEW.restart_of_id IS NOT NULL THEN
    SELECT provider_id, learner_id, learner_uuid, aim_seq_number INTO parent FROM public.ilr_logical_aim
      WHERE id = coalesce(NEW.origin_parent_id, NEW.restart_of_id);
    IF parent.provider_id IS DISTINCT FROM NEW.provider_id OR parent.learner_id IS DISTINCT FROM NEW.learner_id
       OR parent.learner_uuid IS DISTINCT FROM NEW.learner_uuid OR parent.aim_seq_number >= NEW.aim_seq_number THEN
      RAISE EXCEPTION 'Aim parent or restart identity mismatch';
    END IF;
  END IF;
  IF NEW.base_aim_id IS NOT NULL THEN
    SELECT learner_id, aim_seq_number, aim_type INTO base FROM public.ilr_learning_delivery WHERE id = NEW.base_aim_id;
    IF base.learner_id IS DISTINCT FROM NEW.learner_id OR base.aim_seq_number IS DISTINCT FROM NEW.aim_seq_number
       OR base.aim_type IS DISTINCT FROM NEW.aim_type OR NEW.origin <> 'base' THEN
      RAISE EXCEPTION 'Logical aim base identity mismatch';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_logical_aim_guard BEFORE INSERT ON public.ilr_logical_aim
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_logical_aim_guard();

CREATE FUNCTION public.ilr_4b_learner_child_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE root uuid; sealed boolean; count_rows integer;
BEGIN
  IF TG_OP = 'UPDATE' AND OLD.state <> 'draft' THEN RAISE EXCEPTION 'Confirmed learner child is immutable'; END IF;
  IF TG_OP = 'DELETE' AND OLD.state <> 'draft' THEN RAISE EXCEPTION 'Confirmed learner child cannot be deleted'; END IF;
  root := CASE WHEN TG_OP = 'DELETE' THEN OLD.profile_id ELSE NEW.profile_id END;
  PERFORM 1 FROM public.ilr_learner_reporting_profile WHERE id = root FOR UPDATE;
  SELECT EXISTS(SELECT 1 FROM public.ilr_reporting_revision WHERE profile_id = root) INTO sealed;
  IF sealed THEN RAISE EXCEPTION 'Sealed learner child must use a correction draft'; END IF;
  IF TG_OP = 'UPDATE' AND NEW.profile_id <> OLD.profile_id THEN RAISE EXCEPTION 'Learner child cannot be reparented'; END IF;
  IF TG_OP <> 'DELETE' THEN
    IF nullif(btrim(NEW.source), '') IS NULL THEN
      RAISE EXCEPTION 'Learner child needs a source';
    END IF;
    IF TG_TABLE_NAME = 'ilr_learner_fam' THEN
      IF nullif(btrim(NEW.fam_type), '') IS NULL OR nullif(btrim(NEW.fam_code), '') IS NULL THEN
        RAISE EXCEPTION 'Learner FAM needs a nonempty type and code';
      END IF;
    ELSE
      IF nullif(btrim(NEW.value), '') IS NULL THEN
        RAISE EXCEPTION 'Learner monitoring needs a nonempty value';
      END IF;
    END IF;
  END IF;
  IF TG_TABLE_NAME = 'ilr_learner_fam' AND TG_OP = 'INSERT' THEN
    SELECT count(*) INTO count_rows FROM public.ilr_learner_fam WHERE profile_id = root;
    IF count_rows >= 17 THEN RAISE EXCEPTION 'Learner FAM maximum is 17'; END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_learner_fam_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_learner_fam
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_learner_child_guard();
CREATE TRIGGER ilr_4b_learner_monitor_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_provider_spec_learner_monitoring
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_learner_child_guard();

CREATE FUNCTION public.ilr_4b_canonical_json(value jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE rendered text;
BEGIN
  CASE jsonb_typeof(value)
    WHEN 'object' THEN
      SELECT string_agg(to_json(k)::text || ':' || public.ilr_4b_canonical_json(v), ',' ORDER BY k COLLATE "C")
        INTO rendered FROM jsonb_each(value) AS fields(k, v);
      RETURN '{' || coalesce(rendered, '') || '}';
    WHEN 'array' THEN
      SELECT string_agg(public.ilr_4b_canonical_json(v), ',' ORDER BY ord)
        INTO rendered FROM jsonb_array_elements(value) WITH ORDINALITY AS items(v, ord);
      RETURN '[' || coalesce(rendered, '') || ']';
    WHEN 'string' THEN RETURN to_json(value #>> '{}')::text;
    WHEN 'number' THEN
      IF value::text !~ '^-?(0|[1-9][0-9]*)$' THEN
        RAISE EXCEPTION 'Reporting snapshot numbers must be whole integers';
      END IF;
      RETURN value::text;
    WHEN 'boolean' THEN RETURN value::text;
    WHEN 'null' THEN RETURN 'null';
  END CASE;
  RAISE EXCEPTION 'Unsupported reporting JSON value';
END $$;

CREATE FUNCTION public.ilr_4b_revision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p record; r record; cfg record; snap jsonb; ep jsonb; aim jsonb;
        last_number integer; seen_ids uuid[] := ARRAY[]::uuid[]; seen_seq integer[] := ARRAY[]::integer[];
        seen_episodes uuid[] := ARRAY[]::uuid[]; seen_episode_numbers integer[] := ARRAY[]::integer[];
        registry record; ep_registry record;
BEGIN
  IF NEW.snapshot_sha256 <> encode(sha256(convert_to(NEW.canonical_snapshot, 'UTF8')), 'hex') THEN
    RAISE EXCEPTION 'Reporting snapshot hash mismatch';
  END IF;
  BEGIN snap := NEW.canonical_snapshot::jsonb;
  EXCEPTION WHEN others THEN RAISE EXCEPTION 'Reporting snapshot is not JSON'; END;
  IF NEW.canonical_snapshot <> public.ilr_4b_canonical_json(snap) THEN
    RAISE EXCEPTION 'Reporting snapshot JSON is not canonical';
  END IF;
  IF jsonb_typeof(snap) <> 'object' OR jsonb_typeof(snap->'episodes') <> 'array'
     OR jsonb_typeof(snap->'learner') <> 'object'
     OR jsonb_typeof(snap->'learner_fam_records') <> 'array'
     OR jsonb_typeof(snap->'provider_learner_monitoring_records') <> 'array'
     OR jsonb_typeof(snap->'employment_records') <> 'array'
     OR jsonb_typeof(snap->'health_records') <> 'array'
     OR jsonb_typeof(snap->'source_manifest') <> 'object' THEN
    RAISE EXCEPTION 'Reporting snapshot misses whole learner sections';
  END IF;
  IF NEW.source_digest <> encode(sha256(convert_to(public.ilr_4b_canonical_json(snap->'source_manifest'), 'UTF8')), 'hex') THEN
    RAISE EXCEPTION 'Reporting source manifest hash mismatch';
  END IF;
  IF EXISTS (SELECT 1 FROM jsonb_object_keys(snap) AS keys(key)
    WHERE key NOT IN ('provider', 'collection_year', 'learner', 'learner_fam_records',
      'provider_learner_monitoring_records', 'employment_records', 'prior_attainment',
      'health_records', 'episodes', 'source_manifest')) THEN
    RAISE EXCEPTION 'Reporting snapshot contains an unknown top-level field';
  END IF;
  SELECT * INTO p FROM public.ilr_learner_reporting_profile WHERE id = NEW.profile_id FOR UPDATE;
  SELECT * INTO r FROM public.ilr_learner_reference WHERE id = NEW.reference_id;
  SELECT * INTO cfg FROM public.ilr_provider_reporting_config WHERE id = NEW.provider_config_id;
  IF p.id IS NULL OR r.learner_id IS DISTINCT FROM p.learner_id OR r.learner_uuid IS DISTINCT FROM p.learner_uuid
     OR (r.provider_id IS NOT NULL AND r.provider_id <> p.provider_id)
     OR cfg.provider_id IS DISTINCT FROM p.provider_id OR cfg.collection_year IS DISTINCT FROM p.collection_year
     OR cfg.status IS DISTINCT FROM 'approved'
     OR snap->>'provider' IS DISTINCT FROM p.provider_id::text
     OR snap->>'collection_year' IS DISTINCT FROM p.collection_year
     OR snap->'learner'->>'learner_uuid' IS DISTINCT FROM p.learner_uuid::text
     OR snap->'learner'->>'learn_ref_number' IS DISTINCT FROM r.value THEN
    RAISE EXCEPTION 'Reporting revision scope or reference mismatch';
  END IF;
  SELECT max(number) INTO last_number FROM public.ilr_reporting_revision WHERE profile_id = p.id;
  IF NEW.number <> coalesce(last_number, 0) + 1 OR
     (last_number IS NULL AND NEW.base_revision_id IS NOT NULL) OR
     (last_number IS NOT NULL AND NEW.base_revision_id IS DISTINCT FROM
       (SELECT id FROM public.ilr_reporting_revision WHERE profile_id = p.id AND number = last_number)) THEN
    RAISE EXCEPTION 'Reporting revision predecessor is stale';
  END IF;
  IF NEW.origin <> 'internal' OR nullif(btrim(NEW.reason), '') IS NULL THEN
    RAISE EXCEPTION 'Historical-import seal requires separate reviewed workflow';
  END IF;
  IF jsonb_array_length(snap->'episodes') = 0 THEN RAISE EXCEPTION 'Reporting snapshot has no episodes'; END IF;
  FOR ep IN SELECT value FROM jsonb_array_elements(snap->'episodes') LOOP
    SELECT * INTO ep_registry FROM public.ilr_logical_episode WHERE id = (ep->>'episode_id')::uuid;
    IF ep_registry.id IS NULL OR ep_registry.provider_id <> p.provider_id
       OR ep_registry.learner_uuid <> p.learner_uuid OR ep_registry.episode_number <> (ep->>'episode_number')::int
       OR jsonb_typeof(ep->'aims') <> 'array'
       OR ep_registry.id = ANY(seen_episodes) OR ep_registry.episode_number = ANY(seen_episode_numbers)
       THEN RAISE EXCEPTION 'Snapshot episode registry mismatch or duplicate'; END IF;
    seen_episodes := array_append(seen_episodes, ep_registry.id);
    seen_episode_numbers := array_append(seen_episode_numbers, ep_registry.episode_number);
    FOR aim IN SELECT value FROM jsonb_array_elements(ep->'aims') LOOP
      SELECT * INTO registry FROM public.ilr_logical_aim WHERE id = (aim->>'logical_aim_id')::uuid;
      IF registry.id IS NULL OR registry.provider_id <> p.provider_id OR registry.learner_uuid <> p.learner_uuid
         OR registry.aim_seq_number <> (aim->>'aim_seq_number')::int
         OR registry.aim_type IS DISTINCT FROM aim->>'aim_type'
         OR lower(replace(coalesce(registry.swsup_aim_id, ''), '-', '')) <> lower(replace(coalesce(aim->>'swsup_aim_id', ''), '-', ''))
         OR (registry.origin_episode_id <> ep_registry.id AND
             (registry.aim_type <> '3' OR ep_registry.transfer_of_id IS DISTINCT FROM registry.origin_episode_id))
         OR registry.id = ANY(seen_ids) OR registry.aim_seq_number = ANY(seen_seq) THEN
        RAISE EXCEPTION 'Snapshot aim registry, ID or sequence mismatch';
      END IF;
      seen_ids := array_append(seen_ids, registry.id);
      seen_seq := array_append(seen_seq, registry.aim_seq_number);
    END LOOP;
  END LOOP;
  IF array_length(seen_ids, 1) IS NULL THEN RAISE EXCEPTION 'Reporting snapshot has no aims'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_revision_guard BEFORE INSERT ON public.ilr_reporting_revision
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_revision_guard();

CREATE FUNCTION public.ilr_4b_draft_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p record; latest uuid;
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Correction draft cannot be deleted'; END IF;
  IF TG_OP = 'UPDATE' AND (OLD.status <> 'open' OR NEW.profile_id <> OLD.profile_id
      OR NEW.base_revision_id IS DISTINCT FROM OLD.base_revision_id OR NEW.open_request_key <> OLD.open_request_key) THEN
    RAISE EXCEPTION 'Correction draft identity or sealed content is immutable';
  END IF;
  SELECT * INTO p FROM public.ilr_learner_reporting_profile WHERE id = NEW.profile_id FOR UPDATE;
  SELECT id INTO latest FROM public.ilr_reporting_revision WHERE profile_id = NEW.profile_id ORDER BY number DESC LIMIT 1;
  IF NEW.base_revision_id IS DISTINCT FROM latest THEN RAISE EXCEPTION 'Correction draft base is stale'; END IF;
  IF NEW.target_episode_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.ilr_logical_episode
      WHERE id = NEW.target_episode_id AND provider_id = p.provider_id AND learner_uuid = p.learner_uuid) THEN
    RAISE EXCEPTION 'Correction episode is outside learner aggregate'; END IF;
  IF NEW.target_aim_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.ilr_logical_aim
      WHERE id = NEW.target_aim_id AND provider_id = p.provider_id AND learner_uuid = p.learner_uuid) THEN
    RAISE EXCEPTION 'Correction aim is outside learner aggregate'; END IF;
  IF nullif(btrim(NEW.reason), '') IS NULL THEN RAISE EXCEPTION 'Correction reason required'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_draft_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_correction_draft
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_draft_guard();

CREATE FUNCTION public.ilr_4b_batch_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p record;
BEGIN
  SELECT * INTO p FROM public.ilr_learner_reporting_profile WHERE id = NEW.profile_id;
  IF p.id IS NULL OR NEW.collection_year <> p.collection_year OR nullif(btrim(NEW.reason), '') IS NULL THEN
    RAISE EXCEPTION 'Batch decision scope or reason invalid'; END IF;
  IF NEW.aim_id IS NOT NULL AND NEW.episode_id IS NULL THEN
    RAISE EXCEPTION 'Aim batch decision requires an episode'; END IF;
  IF NEW.episode_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.ilr_logical_episode
      WHERE id = NEW.episode_id AND provider_id = p.provider_id AND learner_uuid = p.learner_uuid) THEN
    RAISE EXCEPTION 'Batch episode outside learner aggregate'; END IF;
  IF NEW.aim_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.ilr_logical_aim
      WHERE id = NEW.aim_id AND provider_id = p.provider_id AND learner_uuid = p.learner_uuid
      AND (NEW.episode_id IS NULL OR origin_episode_id = NEW.episode_id)) THEN
    RAISE EXCEPTION 'Batch aim outside episode or learner aggregate'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ilr_4b_batch_guard BEFORE INSERT ON public.ilr_batch_decision
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_batch_guard();

CREATE FUNCTION public.ilr_4b_audit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
CREATE TRIGGER ilr_4b_audit_guard BEFORE INSERT ON public.ilr_reporting_audit_event
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_audit_guard();

CREATE FUNCTION public.ilr_4b_base_seal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target_learner bigint; target_uuid uuid; target_aim uuid;
BEGIN
  IF TG_TABLE_NAME = 'ilr_learner_episode' THEN
    target_learner := CASE WHEN TG_OP = 'INSERT' THEN NEW.learner_id ELSE OLD.learner_id END;
    target_uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.learner_uuid ELSE OLD.learner_uuid END;
  ELSIF TG_TABLE_NAME = 'ilr_learning_delivery' THEN
    target_learner := CASE WHEN TG_OP = 'INSERT' THEN NEW.learner_id ELSE OLD.learner_id END;
    SELECT learner_uuid INTO target_uuid FROM public.ilr_learner_episode
      WHERE id = CASE WHEN TG_OP = 'INSERT' THEN NEW.episode_id ELSE OLD.episode_id END;
  ELSE
    target_aim := CASE WHEN TG_OP = 'INSERT' THEN NEW.aim_id ELSE OLD.aim_id END;
    SELECT e.learner_id, e.learner_uuid INTO target_learner, target_uuid
      FROM public.ilr_learning_delivery a JOIN public.ilr_learner_episode e ON e.id = a.episode_id
      WHERE a.id = target_aim;
  END IF;
  IF EXISTS (SELECT 1 FROM public.ilr_reporting_revision r
    JOIN public.ilr_learner_reporting_profile p ON p.id = r.profile_id
    WHERE p.learner_id = target_learner AND p.learner_uuid = target_uuid) THEN
    RAISE EXCEPTION 'Sealed base ILR history requires a correction draft';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER zz_ilr_4b_base_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_learner_episode
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_base_seal_guard();
CREATE TRIGGER zz_ilr_4b_base_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_learning_delivery
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_base_seal_guard();
CREATE TRIGGER zz_ilr_4b_base_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_aim_fam
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_base_seal_guard();
CREATE TRIGGER zz_ilr_4b_base_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_aim_financial_record
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_base_seal_guard();
CREATE TRIGGER zz_ilr_4b_base_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_aim_hours_record
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_base_seal_guard();
CREATE TRIGGER zz_ilr_4b_base_guard BEFORE INSERT OR UPDATE OR DELETE ON public.ilr_aim_provider_monitoring
  FOR EACH ROW EXECUTE FUNCTION public.ilr_4b_base_seal_guard();
'''

REMOVE = r'''
DROP TRIGGER IF EXISTS zz_ilr_4b_base_guard ON public.ilr_aim_provider_monitoring;
DROP TRIGGER IF EXISTS zz_ilr_4b_base_guard ON public.ilr_aim_hours_record;
DROP TRIGGER IF EXISTS zz_ilr_4b_base_guard ON public.ilr_aim_financial_record;
DROP TRIGGER IF EXISTS zz_ilr_4b_base_guard ON public.ilr_aim_fam;
DROP TRIGGER IF EXISTS zz_ilr_4b_base_guard ON public.ilr_learning_delivery;
DROP TRIGGER IF EXISTS zz_ilr_4b_base_guard ON public.ilr_learner_episode;
DROP FUNCTION IF EXISTS public.ilr_4b_base_seal_guard();
DROP TRIGGER IF EXISTS ilr_4b_audit_guard ON public.ilr_reporting_audit_event;
DROP FUNCTION IF EXISTS public.ilr_4b_audit_guard();
DROP TRIGGER IF EXISTS ilr_4b_batch_guard ON public.ilr_batch_decision;
DROP FUNCTION IF EXISTS public.ilr_4b_batch_guard();
DROP TRIGGER IF EXISTS ilr_4b_draft_guard ON public.ilr_correction_draft;
DROP FUNCTION IF EXISTS public.ilr_4b_draft_guard();
DROP TRIGGER IF EXISTS ilr_4b_revision_guard ON public.ilr_reporting_revision;
DROP FUNCTION IF EXISTS public.ilr_4b_revision_guard();
DROP FUNCTION IF EXISTS public.ilr_4b_canonical_json(jsonb);
DROP TRIGGER IF EXISTS ilr_4b_learner_monitor_guard ON public.ilr_provider_spec_learner_monitoring;
DROP TRIGGER IF EXISTS ilr_4b_learner_fam_guard ON public.ilr_learner_fam;
DROP FUNCTION IF EXISTS public.ilr_4b_learner_child_guard();
DROP TRIGGER IF EXISTS ilr_4b_logical_aim_guard ON public.ilr_logical_aim;
DROP FUNCTION IF EXISTS public.ilr_4b_logical_aim_guard();
DROP TRIGGER IF EXISTS ilr_4b_logical_episode_guard ON public.ilr_logical_episode;
DROP FUNCTION IF EXISTS public.ilr_4b_logical_episode_guard();
DROP TRIGGER IF EXISTS ilr_4b_profile_guard ON public.ilr_learner_reporting_profile;
DROP FUNCTION IF EXISTS public.ilr_4b_profile_guard();
DROP TRIGGER IF EXISTS ilr_4b_config_guard ON public.ilr_provider_reporting_config;
DROP FUNCTION IF EXISTS public.ilr_4b_config_guard();
DROP TRIGGER IF EXISTS ilr_4b_provider_guard ON public.ilr_provider_identity;
DROP FUNCTION IF EXISTS public.ilr_4b_provider_guard();
DROP TRIGGER IF EXISTS ilr_reporting_audit_immutable ON public.ilr_reporting_audit_event;
DROP TRIGGER IF EXISTS ilr_batch_decision_immutable ON public.ilr_batch_decision;
DROP TRIGGER IF EXISTS ilr_reporting_revision_immutable ON public.ilr_reporting_revision;
DROP TRIGGER IF EXISTS ilr_logical_aim_immutable ON public.ilr_logical_aim;
DROP TRIGGER IF EXISTS ilr_logical_episode_immutable ON public.ilr_logical_episode;
DROP FUNCTION IF EXISTS public.ilr_4b_immutable();
DROP INDEX IF EXISTS public.ilr_logical_aim_software_uq;
'''


def refuse_populated_reverse(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ('ilr_provider_reporting_config', 'ilr_learner_reporting_profile',
                      'ilr_logical_episode', 'ilr_logical_aim', 'ilr_reporting_revision',
                      'ilr_reporting_audit_event', 'ilr_correction_draft',
                      'ilr_batch_decision', 'ilr_learner_fam',
                      'ilr_provider_spec_learner_monitoring'):
            cursor.execute(f'SELECT EXISTS (SELECT 1 FROM public.{table} LIMIT 1)')
            if cursor.fetchone()[0]:
                raise RuntimeError('Refusing to remove populated Phase 4B reporting guards')


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0038_phase4b_reporting_aggregate')]
    operations = [
        migrations.RunSQL(INSTALL, REMOVE),
        migrations.RunPython(migrations.RunPython.noop, refuse_populated_reverse),
    ]
