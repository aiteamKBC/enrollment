-- Additive schema for new issues. Historic files and signatures stay in their existing tables.
CREATE TABLE IF NOT EXISTS enrolment."Document_Issues" (
    id uuid PRIMARY KEY,
    learner_kind text NOT NULL,
    learner_id bigint NOT NULL,
    doc_type text NOT NULL,
    filename text NOT NULL,
    container text NOT NULL,
    unsigned_blob text NOT NULL UNIQUE,
    unsigned_sha256 text NOT NULL CHECK (unsigned_sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes bigint NOT NULL CHECK (size_bytes > 0),
    issued_by text NOT NULL,
    issued_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS enrolment_document_issue_scope
    ON enrolment."Document_Issues" (learner_kind, learner_id, issued_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS enrolment."Document_Issue_Events" (
    issue_id uuid NOT NULL REFERENCES enrolment."Document_Issues" (id),
    revision integer NOT NULL CHECK (revision > 0),
    party text NOT NULL CHECK (party IN ('learner', 'employer')),
    action text NOT NULL CHECK (action IN ('sign', 'withdraw')),
    actor text NOT NULL,
    recorded_at timestamptz NOT NULL,
    signatures jsonb NOT NULL,
    completed boolean NOT NULL,
    derivative_blob text UNIQUE,
    derivative_sha256 text CHECK (derivative_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK ((derivative_blob IS NULL) = (derivative_sha256 IS NULL)),
    PRIMARY KEY (issue_id, revision)
);

CREATE OR REPLACE FUNCTION enrolment.reject_document_issue_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Issued document history is immutable' USING ERRCODE = 'check_violation';
END;
$$;

CREATE OR REPLACE TRIGGER enrolment_document_issues_immutable
BEFORE UPDATE OR DELETE ON enrolment."Document_Issues"
FOR EACH ROW EXECUTE FUNCTION enrolment.reject_document_issue_mutation();

CREATE OR REPLACE TRIGGER enrolment_document_issue_events_immutable
BEFORE UPDATE OR DELETE ON enrolment."Document_Issue_Events"
FOR EACH ROW EXECUTE FUNCTION enrolment.reject_document_issue_mutation();
