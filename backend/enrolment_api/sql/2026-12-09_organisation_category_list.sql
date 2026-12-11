-- Keep the existing Category column and convert its saved selections to arrays.
DO $migration$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'enrolment' AND table_name = 'Organisations'
      AND column_name = 'Category' AND data_type = 'text'
  ) THEN
    ALTER TABLE enrolment."Organisations"
      ALTER COLUMN "Category" DROP DEFAULT,
      ALTER COLUMN "Category" TYPE jsonb USING (
        CASE
          WHEN nullif(btrim("Category"), '') IS NULL THEN '[]'::jsonb
          WHEN btrim("Category") IN ('Both', 'Marketing, Project Management', 'Project Management, Marketing')
            THEN '["Marketing", "Project Management"]'::jsonb
          ELSE jsonb_build_array("Category")
        END
      ),
      ALTER COLUMN "Category" SET DEFAULT '[]'::jsonb,
      ADD CONSTRAINT organisations_category_list CHECK (
        jsonb_typeof("Category") = 'array'
        AND NOT jsonb_path_exists("Category", '$[*] ? (@.type() != "string")')
      );
  END IF;
END $migration$;
