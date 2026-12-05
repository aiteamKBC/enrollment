-- Additive rollout. Apply on the database used by the enrolment alias.
CREATE TABLE IF NOT EXISTS enrolment."Wizard_Answer_Revisions" (
    learner_kind text NOT NULL,
    learner_id bigint NOT NULL,
    revision bigint NOT NULL CHECK (revision > 0),
    PRIMARY KEY (learner_kind, learner_id)
);

CREATE TABLE IF NOT EXISTS enrolment."Wizard_Answer_Mutations" (
    learner_kind text NOT NULL,
    learner_id bigint NOT NULL,
    actor text NOT NULL,
    mutation_id uuid NOT NULL,
    payload_hash char(64) NOT NULL,
    revision bigint NOT NULL CHECK (revision > 0),
    accepted_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (learner_kind, learner_id, actor, mutation_id)
);

CREATE INDEX IF NOT EXISTS wizard_answer_receipt_expiry
    ON enrolment."Wizard_Answer_Mutations" (accepted_at);
