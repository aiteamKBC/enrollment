"""Diagnostic export remains tied to current validation and provider QA policy."""
from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase

from .phase5_qa import _validation_digest, diagnostic_eligibility


class DiagnosticEligibilityTests(SimpleTestCase):
    def test_current_validation_and_required_human_qa_are_mandatory(self):
        result = {'ready_for_qa': True, 'counts': {'error': 0, 'review_required': 0}}
        revision = SimpleNamespace(id=uuid4(), provider_config=SimpleNamespace(
            reporting_scope={'human_qa_required': True}))
        profile = SimpleNamespace()

        missing = diagnostic_eligibility(profile, revision, evaluated_result=result,
                                         validated=None, qa=None)
        self.assertFalse(missing['eligible'])
        self.assertIn('Run current compliance validation for this exact candidate.', missing['blockers'])

        validation = SimpleNamespace(metadata={'validation_digest': _validation_digest(result)})
        awaiting_review = diagnostic_eligibility(profile, revision, evaluated_result=result,
                                                  validated=validation, qa=None)
        self.assertFalse(awaiting_review['eligible'])
        self.assertIn('Provider policy requires human QA verification.', awaiting_review['blockers'])

        reviewed = SimpleNamespace(event_type='qa_verified',
                                   metadata={'validation_digest': _validation_digest(result)})
        self.assertTrue(diagnostic_eligibility(profile, revision, evaluated_result=result,
                                               validated=validation, qa=reviewed)['eligible'])

        validation.metadata['validation_digest'] = 'stale'
        self.assertFalse(diagnostic_eligibility(profile, revision, evaluated_result=result,
                                                validated=validation, qa=reviewed)['eligible'])
