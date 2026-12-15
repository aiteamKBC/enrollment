"""Bulk policy acknowledgement round trips, using synthetic SQLite data only.

Run with --settings=enrolment_api.plr_test_settings.
"""
from django.test import TestCase

from .models import WizardPolicyAck
from .policy_documents import POLICY_DOCUMENTS
from .wizard_steps import project_draft, read_projection


class PolicyAcknowledgementPersistenceTests(TestCase):
    databases = {'default', 'enrolment'}

    def test_consolidated_save_preserves_existing_acknowledgement_records_and_manual_choices(self):
        for kind in ('apprenticeship', 'commercial'):
            with self.subTest(kind=kind):
                scope = {'learner_kind': kind, 'learner_id': 90210}
                first = next(iter(POLICY_DOCUMENTS))
                original = {first: True, 'historical-policy-version': True}
                project_draft(kind, scope['learner_id'], {'policies': {'acknowledged': original}})
                before = {row.policy_id: (row.pk, row.acknowledged_at)
                          for row in WizardPolicyAck.objects.filter(**scope)}
                other = WizardPolicyAck.objects.create(
                    learner_kind=kind, learner_id=90211, policy_id=first, acknowledged=False,
                )

                # One complete draft save, using the existing projection path.
                acknowledged = {**original, **dict.fromkeys(POLICY_DOCUMENTS, True)}
                draft = {'policies': {'acknowledged': acknowledged}}
                project_draft(kind, scope['learner_id'], draft)
                self.assertEqual(read_projection(kind, scope['learner_id'])['policies'], draft['policies'])
                rows = list(WizardPolicyAck.objects.filter(**scope))
                self.assertEqual(len(rows), len(acknowledged))
                self.assertTrue(all(row.acknowledged and row.acknowledged_at for row in rows))
                for row in rows:
                    if row.policy_id in before:
                        self.assertEqual((row.pk, row.acknowledged_at), before[row.policy_id])

                # Re-saving never duplicates records or changes first-ack dates.
                saved = {row.policy_id: (row.pk, row.acknowledged_at) for row in rows}
                project_draft(kind, scope['learner_id'], draft)
                self.assertEqual({row.policy_id: (row.pk, row.acknowledged_at)
                                  for row in WizardPolicyAck.objects.filter(**scope)}, saved)

                acknowledged[first] = False
                project_draft(kind, scope['learner_id'], draft)
                self.assertEqual(read_projection(kind, scope['learner_id'])['policies'], draft['policies'])
                unchecked = WizardPolicyAck.objects.get(**scope, policy_id=first)
                self.assertFalse(unchecked.acknowledged)
                self.assertIsNone(unchecked.acknowledged_at)
                self.assertEqual(unchecked.pk, saved[first][0])
                other.refresh_from_db()
                self.assertFalse(other.acknowledged)
                self.assertIsNone(other.acknowledged_at)
