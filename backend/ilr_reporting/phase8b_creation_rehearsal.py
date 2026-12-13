"""Actual creation functions with real PG writes and synthetic peripheral contracts."""
import json
import unittest
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

import django
django.setup()

from django.db import connections, transaction  # noqa: E402
from django.test import RequestFactory  # noqa: E402

from learner_api import views as learner_views  # noqa: E402
from learner_api.models import EnrolmentUser  # noqa: E402
from learner_api import organisation_contacts, profile_email  # noqa: E402
from enrolment_api import eligibility_invitation, organisation_matching  # noqa: E402
from login import identity, invitations  # noqa: E402
from programme_suitability.phase4b_identity_models import IlrLearnerReference  # noqa: E402
from .phase4b_postgres_rehearsal import _local_only  # noqa: E402


class Phase8bCreationRehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _local_only()

    def test_staff_creation_view_and_repeated_email(self):
        email = f'manual-phase8b-{uuid.uuid4().hex}@example.invalid'
        payload = {'username': 'Synthetic manual staff learner', 'email': email,
                   'learnerType': 'apprenticeship'}
        request = RequestFactory().post('/learner_api/enrolment-users/',
            data=json.dumps(payload), content_type='application/json')
        request.login_account = SimpleNamespace(pk=42, role='admin',
            subject_type='staff', is_active=True)
        with ExitStack() as stack:
            # Only peripheral source/account/booking services are stubbed;
            # the view, enrolment transaction, learner INSERT and allocator run.
            stack.enter_context(patch.object(learner_views, '_check_employer_id'))
            stack.enter_context(patch.object(learner_views, 'assert_available_for_new_profile'))
            stack.enter_context(patch.object(learner_views, 'cohort_delivery_window',
                                             return_value=(None, None, None)))
            stack.enter_context(patch.object(learner_views, 'case_owner_coach', return_value={}))
            stack.enter_context(patch.object(learner_views, 'advance_learner'))
            stack.enter_context(patch.object(learner_views, 'to_list_row',
                side_effect=lambda user: {'id': user.pk, 'referenceNumber': user.reference_number}))
            stack.enter_context(patch.object(learner_views, '_send_platform_invitation',
                return_value={'awaitingInvitation': True}))
            response = learner_views.enrolment_users(request)
            self.assertEqual(response.status_code, 201, response.content)
            repeat = learner_views.enrolment_users(request)
            self.assertNotEqual(repeat.status_code, 201)
        learner = EnrolmentUser.all_learners.using('enrolment').get(email=email)
        self.assertRegex(learner.reference_number,
                         r'^KBC[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{9}$')
        self.assertEqual(IlrLearnerReference.objects.using('enrolment').filter(
            learner_id=learner.pk, learner_uuid=learner.uuid,
            value=learner.reference_number).count(), 1)
        self.assertEqual(EnrolmentUser.all_learners.using('enrolment').filter(email=email).count(), 1)

    def _eligibility_source(self, email):
        app_id = uuid.uuid4().int % 1_000_000_000 + 1000
        invitation = SimpleNamespace(pk=app_id + 1, eligibility_application_id=app_id, email=email)
        with connections['enrolment'].cursor() as cursor:
            cursor.execute('CREATE TABLE IF NOT EXISTS enrolment.eligibility_form '
                '(id bigint PRIMARY KEY, answers jsonb, first_name text, surname text, '
                'work_email text, eligible boolean)')
            cursor.execute('CREATE TABLE IF NOT EXISTS enrolment.eligibility_learner_links '
                '(application_id bigint PRIMARY KEY, learner_id bigint, '
                'override_approved_at timestamptz, invitation_id bigint)')
            cursor.execute('INSERT INTO enrolment.eligibility_form VALUES '
                '(%s, %s::jsonb, %s, %s, %s, true)',
                [app_id, '{}', 'Eligible', 'Synthetic', email])
            cursor.execute('INSERT INTO enrolment.eligibility_learner_links '
                '(application_id, invitation_id) VALUES (%s, %s)', [app_id, invitation.pk])
        return invitation

    def _eligibility_mocks(self, email):
        stack = ExitStack()
        stack.enter_context(patch.object(eligibility_invitation, 'learner_fields',
            return_value={'username': 'Eligible Synthetic', 'email': email,
                          'learner_type': 'apprenticeship'}))
        stack.enter_context(patch.object(organisation_matching, 'resolve_application_organisation',
            return_value=SimpleNamespace(pk=1, name='Synthetic employer')))
        stack.enter_context(patch.object(organisation_contacts, 'save_application_contact',
            return_value=None))
        stack.enter_context(patch.object(profile_email, 'assert_available_for_new_profile'))
        stack.enter_context(patch.object(identity, 'ensure_account',
            side_effect=lambda kind, pk, subject: (
                SimpleNamespace(subject_type='learner', subject_id=pk), True)))
        return stack

    def test_eligible_application_creation_and_repeated_redemption(self):
        email = f'eligible-phase8b-{uuid.uuid4().hex}@example.invalid'
        invitation = self._eligibility_source(email)
        with self._eligibility_mocks(email):
            with transaction.atomic(using='enrolment'):
                account = invitations._accept_eligibility_account(invitation)
            with self.assertRaises(invitations.TokenError):
                with transaction.atomic(using='enrolment'):
                    invitations._accept_eligibility_account(invitation)
        learner = EnrolmentUser.all_learners.using('enrolment').get(pk=account.subject_id)
        self.assertEqual(IlrLearnerReference.objects.using('enrolment').filter(
            learner_id=learner.pk, learner_uuid=learner.uuid,
            value=learner.reference_number).count(), 1)
        with connections['enrolment'].cursor() as cursor:
            cursor.execute('SELECT learner_id FROM enrolment.eligibility_learner_links '
                           'WHERE application_id=%s', [invitation.eligibility_application_id])
            self.assertEqual(cursor.fetchone()[0], learner.pk)

    def test_eligibility_account_failure_rolls_back_learner_and_reservation(self):
        email = f'eligible-abort-{uuid.uuid4().hex}@example.invalid'
        invitation = self._eligibility_source(email)
        with self._eligibility_mocks(email), patch.object(identity, 'ensure_account',
                                                          side_effect=RuntimeError('synthetic account failure')):
            with self.assertRaisesRegex(RuntimeError, 'synthetic account failure'):
                with transaction.atomic(using='enrolment'):
                    invitations._accept_eligibility_account(invitation)
        self.assertFalse(EnrolmentUser.all_learners.using('enrolment').filter(email=email).exists())
        with connections['enrolment'].cursor() as cursor:
            cursor.execute('SELECT learner_id FROM enrolment.eligibility_learner_links '
                           'WHERE application_id=%s', [invitation.eligibility_application_id])
            self.assertIsNone(cursor.fetchone()[0])
