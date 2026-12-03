"""Invitation regression tests with offline PostgreSQL compilation and no I/O.

Run with enrollment_service.settings_test and Django's DiscoverRunner. SQLite
does not implement row locks, so compile the real querysets for PostgreSQL while
supplying synthetic rows instead of executing SQL.
"""
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch

from django.db.backends.postgresql.base import DatabaseWrapper
from django.db.models.query import QuerySet
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from . import invitations
from .models import Invitation, LoginAccount, PasswordReset
from .security import PasswordPolicyError, hash_token, verify_password


@override_settings(DATABASE_ROUTERS=["learner_api.routers.EnrolmentRouter"])
class InvitationLockingTests(SimpleTestCase):
    token = "synthetic-invitation-token"
    password = "Vaulted-Harbour-92!"

    def setUp(self):
        self.account = LoginAccount(
            id=7, subject_type="employer", subject_id=17, role="employer",
            email="pat@example.test", display_name="Pat Jones",
            password_hash="", is_active=False, failed_attempts=3,
        )
        self.account._state.db = "enrolment"
        self.invitation = Invitation(
            id=11, account=self.account, email=self.account.email,
            token_hash=hash_token(self.token),
            expires_at=timezone.now() + timedelta(days=1),
        )
        self.invitation._state.db = "enrolment"

    @contextmanager
    def queries(self, row):
        db = DatabaseWrapper(
            {"ENGINE": "django.db.backends.postgresql", "NAME": "offline"},
            "offline",
        )
        captured = []

        def fetch(queryset):
            if queryset._result_cache is not None:
                return
            sql, params = queryset.query.get_compiler(connection=db).as_sql()
            captured.append((queryset.db, sql, params))
            if queryset.model in (Invitation, PasswordReset):
                queryset._result_cache = [] if row is None else [row]
            elif queryset.model is LoginAccount:
                queryset._result_cache = [self.account]
            else:
                raise AssertionError("Unexpected model query in invitation loading")

        with (
            patch.object(db, "get_autocommit", return_value=False),
            patch.object(db, "ensure_connection", side_effect=AssertionError("No database I/O")),
            patch.object(QuerySet, "_fetch_all", fetch),
        ):
            yield captured

    def assert_safe_lock(self, query, table, parameter):
        alias, sql, params = query
        self.assertEqual(alias, "enrolment")
        self.assertIn(table, sql)
        self.assertIn("FOR UPDATE", sql)
        self.assertNotIn("FOR UPDATE OF", sql)  # Schema-qualified OF is invalid too.
        self.assertNotIn("JOIN", sql)
        self.assertIn("WHERE", sql)
        self.assertIn("LIMIT", sql)
        self.assertEqual(params, (parameter,))

    def test_existing_account_and_invitation_are_locked_without_joins(self):
        with self.queries(self.invitation) as queries:
            row = invitations._load_token(Invitation, self.token, lock=True)
        self.assertIs(row.account, self.account)
        self.assertEqual(len(queries), 2)
        self.assert_safe_lock(queries[0], '"login"."Invitations"', hash_token(self.token))
        self.assert_safe_lock(queries[1], '"login"."Login_accounts"', self.account.pk)

    def test_eligibility_invitation_without_account_can_be_locked(self):
        self.invitation.account = None
        self.invitation.eligibility_application_id = 23
        with self.queries(self.invitation) as queries:
            row = invitations._load_token(Invitation, self.token, lock=True)
        self.assertIsNone(row.account)
        self.assertEqual(row.eligibility_application_id, 23)
        self.assertEqual(len(queries), 1)
        self.assert_safe_lock(queries[0], '"login"."Invitations"', hash_token(self.token))

    def test_unknown_used_and_expired_tokens_are_rejected_before_account_access(self):
        for state in ("unknown", "used", "expired"):
            with self.subTest(state=state):
                self.invitation.used_at = timezone.now() if state == "used" else None
                self.invitation.expires_at = timezone.now() + timedelta(
                    days=-1 if state == "expired" else 1,
                )
                with self.queries(None if state == "unknown" else self.invitation) as queries:
                    with self.assertRaises(invitations.TokenError):
                        invitations._load_token(Invitation, self.token, lock=True)
                self.assertEqual(len(queries), 1)
                self.assert_safe_lock(queries[0], '"login"."Invitations"', hash_token(self.token))

    def test_invitation_and_reset_previews_remain_unlocked(self):
        reset = PasswordReset(
            account=self.account, token_hash=hash_token(self.token),
            expires_at=self.invitation.expires_at,
        )
        for peek, row in (
            (invitations.peek_invitation, self.invitation),
            (invitations.peek_reset, reset),
        ):
            with self.subTest(flow=peek.__name__), self.queries(row) as queries:
                result = peek(self.token)
            self.assertEqual(result["email"], self.account.email)
            self.assertEqual(len(queries), 1)
            self.assertNotIn("FOR UPDATE", queries[0][1])
            self.assertEqual(queries[0][2], (hash_token(self.token),))
            self.assertIsNone(row.used_at)

    @contextmanager
    def acceptance(self):
        # Exercise the service body without opening its transaction or writing
        # accounts, sessions, audit rows or eligibility records.
        with (
            self.queries(self.invitation),
            patch.object(LoginAccount, "save") as save_account,
            patch.object(Invitation, "save") as save_invitation,
            patch.object(invitations, "revoke_all_for_account") as revoke,
            patch.object(invitations, "record") as record,
            patch("enrolment_api.eligibility_link.mark_activated") as activated,
        ):
            yield save_account, save_invitation, revoke, record, activated

    def test_acceptance_sets_password_consumes_link_and_revokes_sessions_for_each_role(self):
        for subject_type, role in (
            ("employer", "employer"), ("staff", "staff"),
            ("staff", "admin"), ("learner", "learner"),
        ):
            with self.subTest(subject_type=subject_type, role=role):
                self.account.subject_type = subject_type
                self.account.role = role
                self.account.is_active = False
                self.invitation.used_at = None
                with self.acceptance() as (save_account, save_invitation, revoke, record, activated):
                    result = invitations.accept_invitation.__wrapped__(self.token, self.password)
                    self.assertIs(result, self.account)
                    self.assertTrue(verify_password(self.password, result.password_hash))
                    self.assertTrue(result.is_active)
                    self.assertIsNotNone(result.password_set_at)
                    self.assertEqual(result.failed_attempts, 0)
                    self.assertIsNone(result.locked_until)
                    self.assertIsNotNone(self.invitation.used_at)
                    save_account.assert_called_once()
                    save_invitation.assert_called_once_with(update_fields=["used_at"])
                    revoke.assert_called_once_with(self.account)
                    activated.assert_called_once_with(self.account)
                    record.assert_called_once()
                    with self.assertRaises(invitations.TokenError):
                        invitations.accept_invitation.__wrapped__(self.token, "Another-Password-73!")
                    save_account.assert_called_once()
                    revoke.assert_called_once()

    def test_weak_password_keeps_invitation_unused(self):
        with self.acceptance() as (save_account, save_invitation, revoke, record, activated):
            with self.assertRaises(PasswordPolicyError):
                invitations.accept_invitation.__wrapped__(self.token, "short")
        self.assertIsNone(self.invitation.used_at)
        self.assertFalse(self.account.is_active)
        for effect in (save_account, save_invitation, revoke, record, activated):
            effect.assert_not_called()

    def test_eligibility_acceptance_attaches_the_new_account(self):
        self.invitation.account = None
        self.invitation.eligibility_application_id = 23
        self.account.subject_type = "learner"
        self.account.role = "learner"
        with self.acceptance() as (_, save_invitation, revoke, _, activated):
            with patch.object(invitations, "_accept_eligibility_account", return_value=self.account) as create:
                invitations.accept_invitation.__wrapped__(self.token, self.password)
        create.assert_called_once_with(self.invitation)
        self.assertIs(self.invitation.account, self.account)
        self.assertEqual(self.invitation.eligibility_accepted_at, self.invitation.used_at)
        self.assertIsNotNone(self.invitation.used_at)
        save_invitation.assert_called_once_with(
            update_fields=["account", "eligibility_accepted_at", "used_at"],
        )
        revoke.assert_called_once_with(self.account)
        activated.assert_called_once_with(self.account)
