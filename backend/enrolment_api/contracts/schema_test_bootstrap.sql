-- Isolated PostgreSQL fixture: only parent keys needed to validate schema.sql.
CREATE SCHEMA enrolment;
CREATE SCHEMA login;
CREATE TABLE enrolment."Organisations" (id integer PRIMARY KEY);
CREATE TABLE enrolment.organisation_contacts (id bigint PRIMARY KEY);
CREATE TABLE enrolment."Created_users" (id bigint PRIMARY KEY);
CREATE TABLE login."Login_accounts" (id bigint PRIMARY KEY);
CREATE TABLE enrolment."Document_Template_Versions" (id uuid PRIMARY KEY);
CREATE TABLE enrolment."Document_Template_Issues" (id uuid PRIMARY KEY);
