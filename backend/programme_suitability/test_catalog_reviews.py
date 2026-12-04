from copy import deepcopy
from unittest.mock import patch

from django.test import Client, TestCase
from django.utils import timezone

from enrollment_service.lms_programme_reviews_source import ReviewsSourceError
from enrollment_service.test_lms_programme_reviews_source import snapshot
from enrollment_service.lms_catalogue_source import SOURCE_PROJECT_ID, SOURCE_BRANCH_ID
from learner_api.models import StaffUser
from login.models import LoginAccount
from login.sessions import COOKIE_NAME, issue_session
from .catalog_models import CatalogProgramme, CatalogProgrammeReviews, CatalogSourceLink
from .catalog_reviews import get_programme_reviews, sync_programme_reviews


class ReviewMirrorTests(TestCase):
    def setUp(self):
        self.programme = self.make_programme('fixture-programme')

    def make_programme(self, pid):
        programme = CatalogProgramme.objects.create(name=pid, code=pid, level=4, total_cost=100, epa_cost=10, source_system='lms', external_id=pid)
        CatalogSourceLink.objects.create(source_system='lms', source_project_id=SOURCE_PROJECT_ID,
            source_branch_id=SOURCE_BRANCH_ID, source_entity_type='programme', source_entity_id=pid,
            local_entity_type='programme', local_record_id=programme.pk, accepted_fingerprint='a' * 64,
            last_synced_at=timezone.now())
        return programme

    @patch('programme_suitability.catalog_reviews.read_review_snapshot')
    def test_sync_is_idempotent_structured_ordered_and_does_not_change_programme(self, read):
        read.return_value = snapshot()
        before = deepcopy(CatalogProgramme.objects.values().get(pk=self.programme.pk))
        first = sync_programme_reviews(self.programme)
        second = sync_programme_reviews(self.programme)
        self.assertEqual(CatalogProgrammeReviews.objects.count(), 1)
        self.assertEqual(first['reviews'], second['reviews'])
        self.assertEqual(CatalogProgramme.objects.values().get(pk=self.programme.pk), before)
        row = first['reviews'][0]
        self.assertEqual(row['review_type']['id'], 't1')
        self.assertEqual([s['id'] for s in row['sections']], ['s1', 's2'])
        self.assertEqual([f['id'] for f in row['sections'][0]['fields']], ['f1', 'f2'])
        self.assertEqual(row['sections'][0]['fields'][1]['configuration'], {'options': ['a', 'b']})
        self.assertEqual((row['recurrence_interval'], row['recurrence_unit'], row['occurrence_count']), (12, 'weeks', 3))
        self.assertEqual(row['applicability'], {'condition': 'fixture'})
        self.assertFalse(first['reviews'][1]['enabled'])
        read.assert_called_with('fixture-programme')

    @patch('programme_suitability.catalog_reviews.read_review_snapshot')
    def test_failures_and_cross_programme_responses_preserve_last_successful_import(self, read):
        read.return_value = snapshot(); sync_programme_reviews(self.programme)
        before = CatalogProgrammeReviews.objects.values().get()
        read.side_effect = ReviewsSourceError('reviews_connection_unavailable', 'Unavailable')
        with self.assertRaises(ReviewsSourceError): sync_programme_reviews(self.programme)
        self.assertEqual(CatalogProgrammeReviews.objects.values().get(), before)
        read.side_effect = None; read.return_value = snapshot('other')
        with self.assertRaises(ReviewsSourceError): sync_programme_reviews(self.programme)
        self.assertEqual(CatalogProgrammeReviews.objects.values().get(), before)

    @patch('programme_suitability.catalog_reviews.read_review_snapshot')
    def test_programme_scoping_filters_and_missing_mapping(self, read):
        read.return_value = snapshot(); sync_programme_reviews(self.programme)
        other = self.make_programme('other')
        self.assertEqual(get_programme_reviews(other)['state'], 'not_synced')
        self.assertEqual(len(get_programme_reviews(self.programme, enabled=False)['reviews']), 1)
        self.assertEqual(get_programme_reviews(self.programme, template_id='missing')['reviews'], [])
        self.assertEqual(len(get_programme_reviews(self.programme, review_type_id='t1')['reviews']), 1)
        self.programme.external_id = 'unverified'
        with self.assertRaises(ReviewsSourceError): get_programme_reviews(self.programme)

    def test_api_permissions_csrf_schema_gate_and_no_auto_sync(self):
        url = f'/enrolment_api/programme-structure/catalog/programmes/{self.programme.pk}/reviews/'
        self.assertEqual(Client().get(url).status_code, 401)
        staff = StaffUser.objects.create(id=890, username='Reviews staff', access='enrolment')
        account = LoginAccount.objects.create(id=890, subject_type='staff', subject_id=staff.pk,
            role='staff', email='reviews@example.test', is_active=True)
        client = Client(enforce_csrf_checks=True); client.cookies[COOKIE_NAME] = issue_session(account)[0]
        self.assertEqual(client.get(url).json()['state'], 'not_synced')
        self.assertEqual(client.post(url).status_code, 403)
        with patch('programme_suitability.catalog_reviews.reviews_schema_ready', return_value=False):
            self.assertEqual(client.get(url).json()['code'], 'reviews_schema_not_ready')
        self.assertEqual(client.get(url + '?enabled=invalid').status_code, 400)
        csrf = client.get('/learner_api/enrollment-csrf/').json()['csrfToken']
        self.assertEqual(client.delete(url, HTTP_X_CSRFTOKEN=csrf).status_code, 405)
