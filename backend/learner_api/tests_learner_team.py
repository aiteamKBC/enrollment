"""Focused regression tests for independent learner-team assignments."""
import json
from contextlib import nullcontext
from datetime import date, time
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from django.test import RequestFactory, SimpleTestCase

from . import coach_assignment, learner_dates, mappers, views
from .mappers import ValidationError, _employment_details, _learner_team


class LearnerTeamMappingTests(SimpleTestCase):
    def test_case_owner_and_skills_coach_are_returned_independently(self):
        source = SimpleNamespace(
            case_owner="Administrative Owner",
            coach_name="Training Coach",
            coach_email="coach@example.test",
        )
        with patch.object(
            coach_assignment,
            "case_owner_coach",
            return_value={"coach_name": "Administrative Owner", "coach_email": "owner@example.test"},
        ):
            team = _learner_team(source)

        self.assertEqual(team["caseOwner"], {"name": "Administrative Owner", "email": "owner@example.test"})
        self.assertEqual(team["skillsCoach"], {"name": "Training Coach", "email": "coach@example.test"})

    def test_missing_assignments_have_explicit_empty_values(self):
        source = SimpleNamespace(case_owner="", coach_name="", coach_email="")
        self.assertEqual(_learner_team(source), {"caseOwner": None, "skillsCoach": None})

    def test_legacy_profile_coach_remains_readable_without_case_owner_fallback(self):
        source = SimpleNamespace(pk=7, email="learner@example.test", case_owner="Owner", coach_name=None, coach_email=None)
        profile = SimpleNamespace(coach_name="Legacy Coach", coach_email="legacy@example.test")
        with patch("learner_api.mappers.learner_profile_for_source", create=True), \
             patch("learner_api.identity.learner_profile_for_source", return_value=profile), \
             patch("learner_api.coach_assignment.case_owner_coach", return_value={"coach_email": "owner@example.test"}):
            team = _learner_team(source)
        self.assertEqual(team["skillsCoach"]["name"], "Legacy Coach")


class EmploymentDetailsMappingTests(SimpleTestCase):
    def _learner(self, **overrides):
        values = {
            "pk": 27,
            "organisation_id": None,
            "employer_id": None,
            "organization": "",
            "employer": "",
            "employer_address": "",
            "line_manager": "",
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_linked_organisation_and_both_assigned_contacts_are_mapped(self):
        learner = self._learner(organisation_id=41, line_manager_contact_id=9, representative_contact_id=10)
        organisation = SimpleNamespace(name="Bright Ideas Ltd", address_1="71 Queen Street",
            address_2="Floor 2", city_town="London", county="Greater London", post_code="ec2a4bx",
            country="United Kingdom")
        manager = SimpleNamespace(full_name="Kerry Manager", email="manager@example.test", mobile="020 7946 0123")
        representative = SimpleNamespace(contact_name="John Smith", contact_email="john@example.test")
        with patch("learner_api.models.Organisation.objects.filter") as organisations, \
             patch("learner_api.organisation_contacts.assigned_contact", side_effect=[manager, representative]) as contact_lookup, \
             patch.object(mappers, "_extended_employment", return_value={}):
            organisations.return_value.first.return_value = organisation
            details = _employment_details(learner)

        self.assertEqual(contact_lookup.call_args_list[0].args, (learner, "line_manager_contact_id"))
        self.assertEqual(contact_lookup.call_args_list[1].args, (learner, "representative_contact_id"))
        self.assertEqual(details["organisation"], {
            "name": "Bright Ideas Ltd",
            "address": "71 Queen Street, Floor 2, London, Greater London, United Kingdom",
            "postcode": "EC2A 4BX",
        })
        self.assertEqual(details["employerRepresentative"], {"name": "John Smith", "email": "john@example.test"})
        self.assertEqual(details["lineManager"], {
            "name": "Kerry Manager", "email": "manager@example.test", "phone": "020 7946 0123",
        })

    def test_extended_ilr_fallback_keeps_organisation_and_manager_fields_coherent(self):
        learner = self._learner()
        extended = {
            "organisationName": "Saved Company",
            "address": "10 Saved Road",
            "city": "York",
            "postcode": "YO1 1AA",
            "lineManagerName": "Saved Manager",
            "lineManagerEmail": "saved@example.test",
            "lineManagerPhone": "01904 000000",
        }
        with patch.object(mappers, "_extended_employment", return_value=extended):
            details = _employment_details(learner)

        self.assertEqual(details["organisation"], {
            "name": "Saved Company", "address": "10 Saved Road, York", "postcode": "YO1 1AA",
        })
        self.assertEqual(details["lineManager"], {
            "name": "Saved Manager", "email": "saved@example.test", "phone": "01904 000000",
        })

    def test_legacy_fallback_and_missing_values_do_not_invent_contact_details(self):
        legacy = self._learner(
            organization="Legacy Company", employer_address="Legacy address", line_manager="Legacy Manager",
        )
        with patch.object(mappers, "_extended_employment", return_value={}):
            details = _employment_details(legacy)
            empty = _employment_details(self._learner())

        self.assertEqual(details["organisation"], {"name": "Legacy Company", "address": "Legacy address", "postcode": ""})
        self.assertEqual(details["lineManager"], {"name": "Legacy Manager", "email": "", "phone": ""})
        self.assertIsNone(details["employerRepresentative"])
        self.assertEqual(empty, {"organisation": None, "employerRepresentative": None, "lineManager": None})


class CoachAssignmentValidationTests(SimpleTestCase):
    def _staff_query(self, staff):
        queryset = MagicMock()
        queryset.filter.return_value = queryset
        queryset.only.return_value = queryset
        queryset.__getitem__.return_value = staff
        return queryset

    def test_explicit_coach_access_allows_assignment(self):
        for access, extra in [("coach", ""), ("enrolment", "coach")]:
            with self.subTest(access=access, extra=extra):
                allowed = SimpleNamespace(
                    pk=7, uuid='11111111-1111-4111-8111-111111111111', status='Active',
                    username="Skills Coach", email="coach@example.test", access=access, access_extra=extra,
                )
                with patch.object(coach_assignment.StaffUser.objects, "all", return_value=self._staff_query([allowed])), \
                     patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={7}):
                    result = coach_assignment.resolve_coach_assignment("Skills Coach", "coach@example.test")
                self.assertEqual(result, {"coach_name": "Skills Coach", "coach_email": "coach@example.test"})

    def test_tutor_only_access_is_not_eligible(self):
        tutor = SimpleNamespace(pk=8, uuid='22222222-2222-4222-8222-222222222222', status='Active',
                                username='Tutor', email='tutor@example.test', access='tutor', access_extra='')
        with patch.object(coach_assignment.StaffUser.objects, 'all', return_value=self._staff_query([tutor])), \
             self.assertRaisesRegex(ValidationError, 'Coach access required'):
            coach_assignment.resolve_coach_assignment('Tutor', 'tutor@example.test')

    def test_tutor_job_title_without_coach_or_tutor_access_is_rejected(self):
        denied = SimpleNamespace(
            username="Case Owner", email="owner@example.test", position="Tutor", access="enrolment", access_extra="",
        )
        with patch.object(coach_assignment.StaffUser.objects, "all", return_value=self._staff_query([denied])):
            with self.assertRaisesRegex(ValidationError, "Coach access required"):
                coach_assignment.resolve_coach_assignment("Case Owner", "owner@example.test")

    def test_reading_a_saved_coach_never_falls_back_to_case_owner(self):
        source = SimpleNamespace(case_owner="Owner", coach_name="Coach", coach_email="coach@example.test")
        self.assertEqual(
            coach_assignment.source_coach(source),
            {"coach_name": "Coach", "coach_email": "coach@example.test"},
        )

    def test_active_learner_caseload_still_uses_authoritative_coach_email(self):
        from login.permissions import coach_owns_learner

        account = SimpleNamespace(role="staff", subject_type="staff", subject_id=4)
        staff = SimpleNamespace(email="coach@example.test", access="coach", access_extra="")
        staff_query = MagicMock()
        staff_query.only.return_value.first.return_value = staff
        profile_query = MagicMock()
        profile_query.filter.return_value.exists.return_value = True
        with patch("learner_api.models.StaffUser.objects.filter", return_value=staff_query), \
             patch("learner_api.models.LearnerProfile.objects.annotate", return_value=profile_query):
            self.assertTrue(coach_owns_learner(account, 27))
        profile_query.filter.assert_called_once()
        self.assertEqual(profile_query.filter.call_args.kwargs["enrolment_id"], 27)


class CaseOwnerAssignmentValidationTests(SimpleTestCase):
    def _staff_query(self, staff):
        queryset = MagicMock()
        queryset.only.return_value = queryset
        queryset.__getitem__.return_value = staff
        return queryset

    def test_super_admin_can_own_a_case(self):
        for access, extra in [("super-admin", ""), ("coach", "super-admin")]:
            with self.subTest(access=access, extra=extra):
                staff = SimpleNamespace(username="Case Owner", access=access, access_extra=extra)
                with patch.object(coach_assignment.StaffUser.objects, "filter",
                                  return_value=self._staff_query([staff])):
                    self.assertEqual(coach_assignment.resolve_case_owner_assignment(" case owner "), "Case Owner")

    def test_other_access_and_admin_job_title_do_not_allow_case_ownership(self):
        for access in ["enrolment", "coach", "tutor", None]:
            with self.subTest(access=access):
                staff = SimpleNamespace(username="Admin", access=access, access_extra="")
                with patch.object(coach_assignment.StaffUser.objects, "filter",
                                  return_value=self._staff_query([staff])):
                    with self.assertRaisesRegex(ValidationError, "must have Super Admin access"):
                        coach_assignment.resolve_case_owner_assignment("Admin")

    def test_unknown_or_ambiguous_case_owner_is_rejected(self):
        staff = SimpleNamespace(username="Case Owner", access="super-admin", access_extra="")
        for matches in [[], [staff, staff]]:
            with self.subTest(matches=len(matches)):
                with patch.object(coach_assignment.StaffUser.objects, "filter",
                                  return_value=self._staff_query(matches)):
                    with self.assertRaisesRegex(ValidationError, "Choose one valid Super Admin"):
                        coach_assignment.resolve_case_owner_assignment("Case Owner")

    def test_unchanged_legacy_case_owner_does_not_block_other_edits(self):
        source = SimpleNamespace(case_owner="Legacy Owner")
        with patch.object(coach_assignment.StaffUser.objects, "filter") as lookup:
            self.assertEqual(coach_assignment.resolve_case_owner_assignment("Legacy Owner", source), "Legacy Owner")
        lookup.assert_not_called()

    def test_explicitly_clearing_case_owner_does_not_query_or_assign_a_coach(self):
        source = SimpleNamespace(case_owner="Owner", coach_name="Coach", coach_email="coach@example.test")
        with patch.object(coach_assignment.StaffUser.objects, "filter") as lookup:
            self.assertEqual(coach_assignment.resolve_case_owner_assignment("", source), "")
        lookup.assert_not_called()
        self.assertEqual(source.coach_email, "coach@example.test")


class IndependentWriteTests(SimpleTestCase):
    def test_profile_edit_preserves_legacy_assignments_without_revalidating_coach(self):
        for kind in ["apprenticeship", "commercial"]:
            with self.subTest(kind=kind):
                source = SimpleNamespace(pk=3, learner_type=kind, case_owner="Legacy Owner",
                                         coach_name="Legacy Coach", coach_email="legacy@example.test")
                manager = MagicMock()
                manager.filter.return_value.first.return_value = source
                request = RequestFactory().patch(
                    "/learner_api/enrolment-users/3/",
                    json.dumps({"caseOwner": "Legacy Owner", "mentor": "New Mentor"}),
                    content_type="application/json",
                )
                with patch.object(views, "EnrolmentUser", SimpleNamespace(all_learners=manager)), \
                     patch.object(views, "_check_learner_reference"), \
                     patch.object(views, "validate_learner_dates"), \
                     patch.object(views, "_check_employer_id"), \
                     patch.object(views.transaction, "atomic", return_value=nullcontext()), \
                     patch.object(views, "save_enrolment_fields") as save, \
                     patch.object(views, "advance_learner"), \
                     patch.object(views, "to_board", return_value={"id": "3"}), \
                     patch.object(views, "resolve_coach_assignment") as coach:
                    response = unwrap(views.enrolment_user_detail)(request, 3)
                self.assertEqual(response.status_code, 200)
                coach.assert_not_called()
                save.assert_called_once_with(source, {"case_owner": "Legacy Owner", "mentor": "New Mentor"})
                self.assertEqual(source.coach_email, "legacy@example.test")

    def test_profile_edit_rejects_new_owner_without_super_admin_access_before_writing(self):
        source = SimpleNamespace(pk=3, case_owner="Old Owner")
        manager = MagicMock()
        manager.filter.return_value.first.return_value = source
        staff_query = MagicMock()
        staff_query.only.return_value.__getitem__.return_value = [
            SimpleNamespace(username="Enrolment Only", access="enrolment", access_extra="")
        ]
        request = RequestFactory().patch(
            "/learner_api/enrolment-users/3/", json.dumps({"caseOwner": "Enrolment Only"}),
            content_type="application/json",
        )
        with patch.object(views, "EnrolmentUser", SimpleNamespace(all_learners=manager)), \
             patch.object(views, "_check_learner_reference"), \
             patch.object(coach_assignment.StaffUser.objects, "filter", return_value=staff_query), \
             patch.object(views, "save_enrolment_fields") as save:
            response = unwrap(views.enrolment_user_detail)(request, 3)
        self.assertEqual(response.status_code, 400)
        self.assertIn("must have Super Admin access", json.loads(response.content)["error"])
        save.assert_not_called()
        self.assertEqual(source.case_owner, "Old Owner")

    def test_updating_case_owner_does_not_change_coach_or_trigger_handover(self):
        user = SimpleNamespace(
            case_owner="New Owner", coach_name="Existing Coach", coach_email="coach@example.test", save=Mock()
        )
        with patch("coach_api.review_handover.save_assignment") as handover:
            learner_dates.save_enrolment_fields(user, {"case_owner": "New Owner"})
        user.save.assert_called_once_with(using='enrolment', update_fields=["case_owner"])
        handover.assert_not_called()
        self.assertEqual(user.coach_name, "Existing Coach")

    def test_updating_skills_coach_mirrors_profile_and_triggers_handover(self):
        user = SimpleNamespace(coach_name="New Coach", coach_email="new@example.test", save=Mock())
        profile = SimpleNamespace(coach_name="Old Coach", coach_email="old@example.test", save=Mock())
        result = {"transferred": ["review:1"], "blocked": []}
        with patch.object(learner_dates, "learner_profile_for_source", side_effect=[profile, profile]), \
             patch("coach_api.review_handover.save_assignment", return_value=(False, result)) as handover, \
             patch.object(learner_dates.transaction, "atomic", return_value=nullcontext()):
            response = learner_dates.save_enrolment_fields(
                user, {"coach_name": "New Coach", "coach_email": "new@example.test"}
            )
        handover.assert_called_once()
        self.assertEqual(profile.coach_name, "New Coach")
        self.assertEqual(profile.coach_email, "new@example.test")
        self.assertEqual(response, {"reviewHandover": result})

    def test_saving_the_same_skills_coach_does_not_trigger_handover(self):
        user = SimpleNamespace(coach_name="Same Coach", coach_email="same@example.test", save=Mock())
        profile = SimpleNamespace(coach_name="Same Coach", coach_email="same@example.test", save=Mock())
        with patch.object(learner_dates, "learner_profile_for_source", side_effect=[profile, profile]), \
             patch("coach_api.review_handover.save_assignment") as handover, \
             patch.object(learner_dates.transaction, "atomic", return_value=nullcontext()):
            learner_dates.save_enrolment_fields(
                user, {"coach_name": "Same Coach", "coach_email": "same@example.test"}
            )
        handover.assert_not_called()

    def test_skills_coach_endpoint_uses_staff_uuid_without_overwriting_case_owner(self):
        source = SimpleNamespace(
            pk=3, case_owner="Administrative Owner", coach_name="Old Coach", coach_email="old@example.test"
        )
        request = RequestFactory().patch(
            "/learner_api/learners/3/coach/",
            json.dumps({"mode": "individual", "staffUuid": "11111111-1111-4111-8111-111111111111"}),
            content_type="application/json",
        )
        request.login_account = SimpleNamespace(role="staff")
        manager = MagicMock()
        manager.filter.return_value.first.return_value = source
        fake_model = SimpleNamespace(all_learners=manager)
        with patch.object(views, "EnrolmentUser", fake_model), \
             patch('learner_api.coach_assignment_state.set_assignment', return_value={
                 'source': 'individual', 'staffUuid': '11111111-1111-4111-8111-111111111111',
                 'coachName': 'New Coach', 'coachEmail': 'new@example.test'}) as assign:
            response = unwrap(views.learner_coach)(request, 3)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(source.case_owner, "Administrative Owner")
        assign.assert_called_once_with(3, mode='individual',
                                       staff_uuid='11111111-1111-4111-8111-111111111111', actor='account:staff')


class LearnerCreationAssignmentTests(SimpleTestCase):
    def test_creation_keeps_case_owner_and_skills_coach_independent_and_books_owner(self):
        manager = MagicMock()
        manager.annotate.return_value.filter.return_value.only.return_value.first.return_value = None
        created = SimpleNamespace(pk=11, id=11)
        manager.create.return_value = created
        fake_model = SimpleNamespace(all_learners=manager)
        request = SimpleNamespace()
        with patch.object(views, "EnrolmentUser", fake_model), \
             patch.object(views, "assert_available_for_new_profile"), \
             patch.object(views, "cohort_delivery_window", return_value=(None, None, None)), \
             patch.object(views, "case_owner_coach", return_value={
                 "coach_name": "Case Owner", "coach_email": "owner@example.test"
             }), \
             patch.object(views, "advance_learner"), \
             patch.object(views, "to_list_row", return_value={"id": "11"}), \
             patch.object(views, "book_first_session", return_value={"booked": True}) as booking, \
             patch.object(views, "_send_platform_invitation", return_value={}):
            views._create_enrolment_user.__wrapped__(
                request,
                {"username": "Learner", "email": "learner@example.test", "case_owner": "Case Owner"},
                session_date=date(2026, 11, 18), session_time=time(10, 0),
            )
        saved = manager.create.call_args.kwargs
        self.assertEqual(saved["case_owner"], "Case Owner")
        self.assertNotIn("coach_name", saved)
        self.assertNotIn("coach_email", saved)
        booking.assert_called_once()
        self.assertEqual(booking.call_args.kwargs["owner_email"], "owner@example.test")
