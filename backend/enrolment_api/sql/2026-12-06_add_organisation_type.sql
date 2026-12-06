-- PostgreSQL appends new columns. Move the columns after Name to place Type
-- third while retaining the original table, identity, and foreign keys to id.
DO $$
DECLARE
  organisation_table constant regclass := 'enrolment."Organisations"'::regclass;
  leading_columns text[];
  last_attribute smallint;
  definition text;
  constraints_to_restore text[];
  indexes_to_restore text[];
  column_spec record;
  temporary_name text;
  assignments text[] := ARRAY[]::text[];
  old_columns text[] := ARRAY[]::text[];
  required_columns text[] := ARRAY[]::text[];
BEGIN
  PERFORM set_config('lock_timeout', '4s', true);
  LOCK TABLE enrolment."Organisations" IN ACCESS EXCLUSIVE MODE;

  SELECT (array_agg(attname::text ORDER BY attnum))[1:3], max(attnum)
  INTO leading_columns, last_attribute
  FROM pg_attribute
  WHERE attrelid = organisation_table AND attnum > 0 AND NOT attisdropped;

  IF leading_columns = ARRAY['id', 'Name', 'Type'] THEN
    RETURN;
  END IF;
  IF leading_columns IS DISTINCT FROM ARRAY['id', 'Name', 'Status']
    OR EXISTS (SELECT FROM pg_attribute WHERE attrelid = organisation_table AND attname = 'Type')
  THEN
    RAISE EXCEPTION 'Unexpected layout of enrolment.Organisations';
  END IF;

  IF EXISTS (SELECT FROM pg_trigger WHERE tgrelid = organisation_table AND NOT tgisinternal)
    OR EXISTS (SELECT FROM pg_policy WHERE polrelid = organisation_table)
    OR EXISTS (SELECT FROM pg_publication_tables WHERE schemaname = 'enrolment' AND tablename = 'Organisations')
    OR EXISTS (
      SELECT FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid
      WHERE a.attrelid = organisation_table AND a.attnum > 2 AND NOT a.attisdropped
        AND (a.attidentity <> '' OR a.attgenerated <> ''
          OR a.attcollation <> t.typcollation OR a.attstorage <> t.typstorage
          OR a.attcompression <> '' OR a.attstattarget >= 0 OR a.attacl IS NOT NULL
          OR EXISTS (SELECT FROM unnest(a.attoptions) AS option WHERE split_part(option, '=', 1) <> 'pg_attver')
          OR col_description(a.attrelid, a.attnum) IS NOT NULL)
    )
    OR EXISTS (
      SELECT FROM pg_depend
      WHERE refclassid = 'pg_class'::regclass AND refobjid = organisation_table
        AND classid = 'pg_rewrite'::regclass
    )
  THEN
    RAISE EXCEPTION 'Organisations has column settings or table dependencies that need review';
  END IF;

  -- Local constraints and indexes on the moved columns are removed by DROP
  -- COLUMN. Save their definitions before any column names change.
  SELECT array_agg(format('ADD CONSTRAINT %I %s', c.conname, pg_get_constraintdef(c.oid)) ORDER BY c.oid)
  INTO constraints_to_restore
  FROM pg_constraint c
  WHERE c.conrelid = organisation_table AND c.contype <> 'n'
    AND EXISTS (SELECT FROM unnest(c.conkey) AS key WHERE key > 2);

  SELECT array_agg(pg_get_indexdef(i.indexrelid) ORDER BY i.indexrelid)
  INTO indexes_to_restore
  FROM pg_index i
  WHERE i.indrelid = organisation_table
    AND EXISTS (
      SELECT FROM pg_depend d
      WHERE d.classid = 'pg_class'::regclass AND d.objid = i.indexrelid
        AND d.refclassid = 'pg_class'::regclass AND d.refobjid = organisation_table AND d.refobjsubid > 2
    )
    AND NOT EXISTS (
      SELECT FROM pg_constraint c
      WHERE c.conrelid = organisation_table AND c.conindid = i.indexrelid AND c.contype IN ('p', 'u', 'x')
    );

  ALTER TABLE enrolment."Organisations"
    ADD COLUMN "Type" text NOT NULL DEFAULT 'Employer',
    ADD CONSTRAINT organisation_type_valid CHECK ("Type" IN ('Employer', 'Training Provider'));

  FOR column_spec IN
    SELECT a.attname, a.attnum, format_type(a.atttypid, a.atttypmod) AS data_type, a.attnotnull,
      pg_get_expr(d.adbin, d.adrelid) AS default_expression
    FROM pg_attribute a
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    WHERE a.attrelid = organisation_table AND a.attnum BETWEEN 3 AND last_attribute AND NOT a.attisdropped
    ORDER BY a.attnum
  LOOP
    temporary_name := '__organisation_before_type_' || column_spec.attnum;
    EXECUTE format('ALTER TABLE %s RENAME COLUMN %I TO %I', organisation_table, column_spec.attname, temporary_name);
    EXECUTE format('ALTER TABLE %s ADD COLUMN %I %s', organisation_table, column_spec.attname, column_spec.data_type);
    assignments := array_append(assignments, format('%I = %I', column_spec.attname, temporary_name));
    old_columns := array_append(old_columns, format('DROP COLUMN %I', temporary_name));
    IF column_spec.default_expression IS NOT NULL THEN
      required_columns := array_append(required_columns, format('ALTER COLUMN %I SET DEFAULT %s', column_spec.attname, column_spec.default_expression));
    END IF;
    IF column_spec.attnotnull THEN
      required_columns := array_append(required_columns, format('ALTER COLUMN %I SET NOT NULL', column_spec.attname));
    END IF;
  END LOOP;

  EXECUTE format('UPDATE %s SET %s', organisation_table, array_to_string(assignments, ', '));
  EXECUTE format('ALTER TABLE %s %s', organisation_table, array_to_string(old_columns, ', '));
  IF cardinality(required_columns) > 0 THEN
    EXECUTE format('ALTER TABLE %s %s', organisation_table, array_to_string(required_columns, ', '));
  END IF;
  IF cardinality(constraints_to_restore) > 0 THEN
    EXECUTE format('ALTER TABLE %s %s', organisation_table, array_to_string(constraints_to_restore, ', '));
  END IF;
  FOREACH definition IN ARRAY coalesce(indexes_to_restore, ARRAY[]::text[]) LOOP
    EXECUTE definition;
  END LOOP;
END $$;
