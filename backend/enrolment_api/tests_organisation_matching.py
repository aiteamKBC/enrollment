"""Company matching reuses exact identity and flags possible matches."""
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from enrolment_api import organisation_matching as matching


ROW = {
    "employer_name": " Example Ltd ", "employer_postcode": "CT1 1AA",
    "employer_address_line1": "1 Office Park", "employer_address_line2": "Unit 4",
    "employer_town_city": "Canterbury", "employer_county": "Kent",
    "representative_name": "A Contact", "representative_email": "contact@example.test",
}


class OrganisationMatchingTests(SimpleTestCase):
    def test_reuses_exact_name_and_postcode_even_if_address_differs(self):
        org = SimpleNamespace(pk=8, name="Example Ltd", post_code="CT11AA",
            address_1="Different street", address_2="Unit 4", city_town="Canterbury",
            county="Kent")
        with patch.object(matching, "connections"), patch.object(matching, "Organisation") as model, \
                patch.object(matching, "_candidate_organisations", return_value=[org]) as candidates:
            self.assertIs(matching.resolve_application_organisation(ROW), org)
            model.objects.create.assert_not_called()
            candidates.assert_called_once_with("CT11AA", name="Example Ltd")

    def test_similar_company_is_created_and_flagged_for_staff(self):
        org = SimpleNamespace(pk=8, name="Example Limited", post_code="CT1 1AB")
        with patch.object(matching, "connections"), patch.object(matching, "Organisation") as model, \
                patch.object(matching, "_candidate_organisations", return_value=[org]):
            matching.resolve_application_organisation(ROW)
            self.assertEqual(model.objects.create.call_args.kwargs["potential_match_ids"], [8])

    def test_creates_company_when_no_match_exists(self):
        with patch.object(matching, "connections"), patch.object(matching, "Organisation") as model, \
                patch.object(matching, "_candidate_organisations", return_value=[]):
            model.objects.create.return_value = SimpleNamespace(pk=9)
            matching.resolve_application_organisation(ROW)
            self.assertEqual(model.objects.create.call_args.kwargs["potential_match_ids"], [])
            self.assertEqual(model.objects.create.call_args.kwargs["edrs_ern_number"], "999999999")

    def test_optimised_candidate_path_matches_previous_full_scan_decisions(self):
        cases = [
            [SimpleNamespace(pk=1, name=" EXAMPLE, LTD ", post_code="ct1 1aa")],
            [SimpleNamespace(pk=1, name="Example Ltd", post_code="CT11AA"),
             SimpleNamespace(pk=2, name="Example-Ltd", post_code="CT1 1AA")],
            [SimpleNamespace(pk=3, name="Example Limited", post_code="CT1 1AB"),
             SimpleNamespace(pk=4, name="Example Limited", post_code="CT2 1AB")],
            [SimpleNamespace(pk=5, name="Other Firm", post_code="CT1 1AA")],
            [],
        ]
        name, postcode = ROW["employer_name"], ROW["employer_postcode"]
        for active in cases:
            with self.subTest(ids=[org.pk for org in active]):
                exact = [org for org in active if matching._key(org.name) == matching._key(name)
                         and matching._postcode(org.post_code) == matching._postcode(postcode)]
                old = "ambiguous" if len(exact) > 1 else exact[0].pk if exact else [
                    org.pk for org in active
                    if matching._postcode_area(org.post_code) == matching._postcode_area(postcode)
                    and matching.SequenceMatcher(None, matching._key(org.name), matching._key(name)).ratio() >= 0.8
                ]

                def candidates(code, *, name=None):
                    return [org for org in active
                            if matching._postcode_area(org.post_code) == matching._postcode_area(code)
                            and (name is None or matching._postcode(org.post_code) == code)]

                with patch.object(matching, "connections"), patch.object(matching, "Organisation") as model, \
                        patch.object(matching, "_candidate_organisations", side_effect=candidates):
                    if old == "ambiguous":
                        with self.assertRaisesRegex(ValueError, "Multiple exact organisation matches"):
                            matching.resolve_application_organisation(ROW)
                    else:
                        result = matching.resolve_application_organisation(ROW)
                        if isinstance(old, int):
                            self.assertEqual(result.pk, old)
                            model.objects.create.assert_not_called()
                        else:
                            self.assertEqual(model.objects.create.call_args.kwargs["potential_match_ids"], old)
