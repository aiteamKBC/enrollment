-- Keep the table identity and its foreign keys. Name and Status are equal
-- in type and column settings, so exchange their values and column names.
DO $$
DECLARE
  organisation_table constant regclass := 'enrolment."Organisations"'::regclass;
  columns_in_order text[];
  changing_indexes constant text[] := ARRAY[
    'enrolment_organisations_name_idx',
    'enrolment_organisations_status_idx',
    'organisations_active_name_postcode_unique'
  ];
  index_definitions text[];
  index_name text;
  definition text;
BEGIN
  LOCK TABLE enrolment."Organisations" IN ACCESS EXCLUSIVE MODE;

  SELECT array_agg(attname::text ORDER BY attnum) INTO columns_in_order
  FROM pg_attribute
  WHERE attrelid = organisation_table AND attnum BETWEEN 1 AND 3 AND NOT attisdropped;
  IF columns_in_order = ARRAY['id', 'Name', 'Status'] THEN
    RETURN;
  END IF;
  IF columns_in_order IS DISTINCT FROM ARRAY['id', 'Status', 'Name'] THEN
    RAISE EXCEPTION 'Unexpected Organisations column order';
  END IF;

  IF (SELECT count(DISTINCT to_jsonb(a) - ARRAY['attname', 'attnum']::text[])
      FROM pg_attribute AS a WHERE a.attrelid = organisation_table AND a.attnum IN (2, 3)) <> 1
    OR EXISTS (SELECT FROM pg_attribute AS a
               WHERE a.attrelid = organisation_table AND a.attnum IN (2, 3)
                 AND (a.atthasdef OR a.atthasmissing OR a.attidentity <> '' OR a.attgenerated <> ''
                      OR col_description(a.attrelid, a.attnum) IS NOT NULL))
    OR EXISTS (SELECT FROM pg_trigger WHERE tgrelid = organisation_table AND NOT tgisinternal)
    OR EXISTS (SELECT FROM pg_policy WHERE polrelid = organisation_table)
    OR EXISTS (SELECT FROM pg_publication_tables WHERE schemaname = 'enrolment' AND tablename = 'Organisations')
  THEN
    RAISE EXCEPTION 'Organisations has column settings or table dependencies that need review';
  END IF;

  IF EXISTS (
    SELECT FROM pg_depend AS d
    LEFT JOIN pg_index AS i ON d.classid = 'pg_class'::regclass AND i.indexrelid = d.objid
    LEFT JOIN pg_class AS c ON c.oid = i.indexrelid
    WHERE d.refclassid = 'pg_class'::regclass AND d.refobjid = organisation_table
      AND d.refobjsubid IN (0, 2, 3)
      AND (d.refobjsubid IN (2, 3) OR d.classid = 'pg_rewrite'::regclass)
      AND (i.indexrelid IS NULL OR i.indrelid <> organisation_table OR NOT (c.relname = ANY(changing_indexes)))
  ) THEN
    RAISE EXCEPTION 'Name or Status has an unexpected dependency';
  END IF;

  SELECT array_agg(pg_get_indexdef(i.indexrelid) ORDER BY c.relname) INTO index_definitions
  FROM pg_index AS i JOIN pg_class AS c ON c.oid = i.indexrelid
  WHERE i.indrelid = organisation_table AND c.relname = ANY(changing_indexes)
    AND i.indisvalid AND c.reloptions IS NULL AND c.reltablespace = 0
    AND obj_description(c.oid, 'pg_class') IS NULL;
  IF cardinality(index_definitions) IS DISTINCT FROM cardinality(changing_indexes) THEN
    RAISE EXCEPTION 'Expected three standard Name and Status indexes';
  END IF;

  FOREACH index_name IN ARRAY changing_indexes LOOP
    EXECUTE format('DROP INDEX enrolment.%I', index_name);
  END LOOP;

  UPDATE enrolment."Organisations" SET "Name" = "Status", "Status" = "Name";
  ALTER TABLE enrolment."Organisations" RENAME COLUMN "Status" TO __reorder_status;
  ALTER TABLE enrolment."Organisations" RENAME COLUMN "Name" TO "Status";
  ALTER TABLE enrolment."Organisations" RENAME COLUMN __reorder_status TO "Name";

  FOREACH definition IN ARRAY index_definitions LOOP
    EXECUTE definition;
  END LOOP;
END $$;
