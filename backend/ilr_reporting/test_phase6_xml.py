"""Pinned XSD and synthetic one-learner diagnostic serialization tests."""
import copy
from datetime import datetime, timezone

from django.test import SimpleTestCase
from lxml import etree

from .phase6_xml import (XmlMappingError, batch_identity_issues, diagnostic_filename,
                         schema_release, serialize_batch, serialize_individual)
from .test_phase5_validation import candidate


class Phase6XmlTests(SimpleTestCase):
    def fixture(self):
        value = candidate()
        value['episodes'][0]['aims'][0]['financial_records'][0]['evidence'] = 'Synthetic evidence'
        return value

    def serialize(self, value):
        return serialize_individual(value, ukprn=12345678,
            prepared_at=datetime(2026, 12, 12, 12, 30, tzinfo=timezone.utc))

    def test_supplied_agreement_identifier_retains_its_official_xml_mapping(self):
        data, _ = self.serialize(self.fixture())
        root = etree.fromstring(data)
        self.assertEqual(root.xpath('//i:LearnerEmploymentStatus/i:AgreemId/text()',
                                    namespaces={'i': 'ILR/2026-27'}), ['SYN123'])

    def test_official_xsd_accepts_ordered_one_learner_multiple_aims(self):
        value = self.fixture()
        second = copy.deepcopy(value['episodes'][0])
        second['episode_number'] = 2
        second['episode_id'] = '71dbca29-c8db-42f7-91d3-c997d54b62f7'
        second['aims'][0]['logical_aim_id'] = 'a688878e-fdd2-42a0-9de0-3e51e2555e49'
        second['aims'][0]['aim_seq_number'] = 3
        second['aims'][0]['swsup_aim_id'] = second['aims'][0]['logical_aim_id']
        second['aims'][1]['logical_aim_id'] = 'fc941832-df62-4b4d-970d-82e4a534193e'
        second['aims'][1]['aim_seq_number'] = 4
        second['aims'][1]['swsup_aim_id'] = second['aims'][1]['logical_aim_id']
        value['episodes'].append(second)
        data, digest = self.serialize(value)
        root = etree.fromstring(data)
        schema, pinned_digest = schema_release()
        self.assertTrue(schema.validate(root))
        self.assertEqual(digest, pinned_digest)
        ns = {'i': 'ILR/2026-27'}
        self.assertEqual(len(root.xpath('/i:Message/i:Learner', namespaces=ns)), 1)
        self.assertEqual(len(root.xpath('/i:Message/i:Learner/i:LearningDelivery', namespaces=ns)), 4)
        self.assertEqual(root.xpath('//i:LearningDelivery/i:AimSeqNumber/text()', namespaces=ns),
                         ['1', '2', '3', '4'])

    def test_missing_mandatory_value_does_not_get_fabricated(self):
        value = self.fixture()
        value['learner'].pop('postcode_prior')
        with self.assertRaises(XmlMappingError) as raised:
            self.serialize(value)
        self.assertEqual(raised.exception.path, 'learner.postcode_prior')

    def test_applicable_learner_employment_and_provider_monitoring_elements(self):
        value = self.fixture()
        value['learner_fam_records'] = [{'type': 'EHC', 'code': '1'}]
        value['provider_learner_monitoring_records'] = [
            {'occurrence': 'A', 'value': 'SYNTHETIC'}]
        value['employment_records'] = [{'employmentStatusCode': '10',
            'dateStatusApplies': '2026-09-01', 'employerIdentifier': '123456789',
            'monitoring': [{'type': 'EII', 'code': '8'}, {'type': 'LOE', 'code': '1'}]}]
        value['episodes'][0]['aims'][0]['provider_monitoring_records'] = [
            {'occurrence': 'A', 'value': 'SYNTHETIC'}]
        data, _ = self.serialize(value)
        root = etree.fromstring(data)
        ns = {'i': 'ILR/2026-27'}
        for element in ('LearnerFAM', 'ProviderSpecLearnerMonitoring',
                        'LearnerEmploymentStatus', 'ProviderSpecDeliveryMonitoring'):
            self.assertEqual(len(root.xpath(f'//i:{element}', namespaces=ns)), 1)
        self.assertEqual(root.xpath('//i:EmploymentStatusMonitoring/i:ESMType/text()', namespaces=ns),
                         ['EII', 'LOE'])
        self.assertEqual(root.xpath('//i:Learner/i:AddLine1/text()', namespaces=ns),
                         ['1 Synthetic Street'])
        self.assertEqual(root.xpath('//i:LearningDelivery/i:EPAOrgID/text()', namespaces=ns),
                         ['EPA0001'])
        self.assertEqual(root.xpath('//i:LearningDelivery/i:DelLocPostCode/text()', namespaces=ns),
                         ['SW1A 1AA', 'SW1A 1AA'])
        self.assertEqual(root.xpath('//i:LearnerEmploymentStatus/i:AgreemId/text()', namespaces=ns), [])

    def test_xsd_rejects_invalid_value(self):
        value = self.fixture()
        value['learner']['sex'] = 'not a code'
        with self.assertRaisesRegex(XmlMappingError, 'Official 2026/27 XSD'):
            self.serialize(value)

    def test_duplicate_aim_and_order_failure(self):
        value = self.fixture()
        value['episodes'][0]['aims'][1]['aim_seq_number'] = 1
        with self.assertRaises(XmlMappingError):
            self.serialize(value)

    def test_two_learners_one_header_provider_and_valid_complete_message(self):
        first, second = self.fixture(), self.fixture()
        second['learner']['learn_ref_number'] = 'KBC8N5Y3R4TA'
        second['learner']['learner_uuid'] = '1c5056a6-9871-40d4-a938-f268a25061ae'
        second['learner']['uln'] = '1000000019'
        second['learner']['ni_number'] = 'AB123457C'
        second['learner']['given_names'] = 'Second'
        prepared = datetime(2026, 12, 12, 12, 30, tzinfo=timezone.utc)
        data, digest = serialize_batch([first, second], ukprn=12345678, prepared_at=prepared)
        root = etree.fromstring(data)
        ns = {'i': 'ILR/2026-27'}
        self.assertTrue(schema_release()[0].validate(root))
        self.assertEqual(digest, schema_release()[1])
        self.assertEqual(len(root.xpath('/i:Message/i:Header', namespaces=ns)), 1)
        self.assertEqual(len(root.xpath('/i:Message/i:LearningProvider', namespaces=ns)), 1)
        self.assertEqual(len(root.xpath('/i:Message/i:Learner', namespaces=ns)), 2)
        self.assertEqual(len(root.xpath('/i:Message/i:Learner/i:LearningDelivery', namespaces=ns)), 4)
        self.assertEqual(root.xpath('//i:FilePreparationDate/text()', namespaces=ns), ['2026-12-12'])
        self.assertEqual(root.xpath('//i:SerialNo/text()', namespaces=ns), ['01'])
        self.assertEqual(diagnostic_filename(12345678, prepared),
                         'DIAGNOSTIC-ILR-12345678-2627-20261212-123000-01.XML')
        with self.assertRaises(XmlMappingError):
            serialize_batch([first, first], ukprn=12345678, prepared_at=prepared)

    def test_cross_learner_uln_and_ni_conflicts_with_official_uln_exception(self):
        first, second = self.fixture(), self.fixture()
        second['learner']['learn_ref_number'] = 'KBC8N5Y3R4TA'
        issues = batch_identity_issues([first, second])
        self.assertIn('R_59', {row['official_rule'] for row in issues})
        self.assertTrue(any(row['official_rule'] is None and row['path'] == 'learner.ni_number'
                            for row in issues))
        with self.assertRaisesRegex(XmlMappingError, 'R_59'):
            serialize_batch([first, second], ukprn=12345678,
                            prepared_at=datetime(2026, 12, 12, tzinfo=timezone.utc))
        first['learner']['uln'] = second['learner']['uln'] = '9999999999'
        first['learner']['ni_number'] = 'AB123456C'
        second['learner']['ni_number'] = 'AB123457C'
        self.assertEqual(batch_identity_issues([first, second]), [])
