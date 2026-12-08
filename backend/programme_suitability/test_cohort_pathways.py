"""Isolated cohort publication/preferences; no live databases or LMS access."""
from copy import deepcopy
from datetime import date
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, RequestFactory
from django.utils import timezone

from . import cohort_pathways as scoped
from .catalog_models import CatalogCohort, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogDelivery
from .configuration import ConfigurationError
from .models import ModuleConfigurationDraft
from .modules_configuration import validate, integrate_layout
from .modules_rules import available_modules
from .pathway_catalogue import pcp, publication
from .pathway_choices import choices
from .pathway_views import cohort_pathway_draft
from .test_pathways import PathwayTests


class CohortPathwayTests(TestCase):
    databases = {'default', 'enrolment'}
    selection = PathwayTests.selection
    save = PathwayTests.save

    def setUp(self):
        PathwayTests.setUp(self)
        self.global_config = deepcopy(self.config)
        self.record = {'programmeId': str(self.programme.pk), 'cohortId': str(self.cohort.pk),
            'cohortName': self.cohort.name, 'pathways': deepcopy(pcp(self.config)['pathways']), 'baseFingerprint': None}
        self.other = CatalogCohort.objects.create(programme=self.programme, name='October 2026', start_date=date(2026, 10, 1), training_end_date=date(2029, 2, 28))
        self.other_group = CatalogGroup.objects.create(cohort=self.other, name='Other cohort group', weekday=2, start_time='09:00', end_time='11:00')
        self.other.reference_group = self.other_group
        self.other.save()
        self.other_record = {**deepcopy(self.record), 'cohortId': str(self.other.pk), 'cohortName': self.other.name}
        self.other_modules = {}
        for path in self.other_record['pathways']:
            for item in available_modules(path['modules']):
                if item['id'] not in self.other_modules:
                    original, revision, _ = self.modules[item['id']]
                    module = CatalogModule.objects.create(programme=self.programme, name=original.name, weeks=20)
                    rev = CatalogModuleRevision.objects.create(module=module, name=module.name, number=1, weeks=20, ksbs=revision.ksbs)
                    delivery = CatalogDelivery.objects.create(module=module, module_revision=rev, group=self.other_group, start_date=date(2027, 3, 1))
                    self.other_modules[item['id']] = (module, rev, delivery)
                module, rev, _ = self.other_modules[item['id']]
                item['catalogueBindings'] = [{'moduleId': str(module.pk), 'revisionId': str(rev.pk)}]

    def publish(self, records=None):
        candidate = deepcopy(self.global_config)
        pcp(candidate).update(cohortPathwaysVersion=1, cohortPathways=deepcopy(records or [self.record, self.other_record]))
        result = {}
        integrate_layout({'programmeModules': candidate}, {'programmeModules': self.global_config}, result)
        self.config.clear(); self.config.update(result['programmeModules'])
        return self.config

    def api(self, cohort=None, data=None):
        cohort = cohort or self.cohort
        factory = RequestFactory()
        req = factory.get('/') if data is None else factory.put('/', json.dumps(data), content_type='application/json')
        req.user = SimpleNamespace(pk=42, is_authenticated=True, is_staff=True, is_superuser=True)
        req.login_account, req._dont_enforce_csrf_checks = None, True
        with patch('programme_suitability.pathway_views.published_modules', return_value=(91, self.config)):
            result = cohort_pathway_draft(req, self.programme.pk, cohort.pk)
        return result.status_code, json.loads(result.content)

    def test_exact_cohort_picker_deduplicates_academic_ids_retains_groups(self):
        module, revision, _ = self.modules['pmp']
        group = CatalogGroup.objects.create(cohort=self.cohort, name='Second group', weekday=3, start_time='09:00', end_time='11:00')
        CatalogDelivery.objects.create(group=group, module=module, module_revision=revision, start_date=date(2027, 2, 2))
        first = scoped.options(scoped.source(self.programme.pk, self.cohort.pk))
        second = scoped.options(scoped.source(self.programme.pk, self.other.pk))
        ids = {x['moduleId'] for x in first}
        self.assertFalse(ids & {x['moduleId'] for x in second})
        pmp = next(x for x in first if x['moduleId'] == str(module.pk))
        self.assertEqual(len(pmp['deliveries']), 2)
        self.assertEqual(len(pmp['bindings']), 1)
        self.assertEqual({d['cohortId'] for x in first for d in x['deliveries']}, {str(self.cohort.pk)})

    def test_archived_records_and_unrelated_programme_excluded(self):
        _, _, delivery = self.modules['pmp']
        delivery.archived_at = timezone.now(); delivery.save()
        self.assertNotIn(str(delivery.module_id), {o['moduleId'] for o in scoped.options(scoped.source(self.programme.pk, self.cohort.pk))})
        with self.assertRaises(ConfigurationError): scoped.source(self.programmes['ME_L4'].pk, self.cohort.pk)
        self.assertFalse(scoped.review(self.record, scoped.source(self.programme.pk, self.cohort.pk))['publishable'])

    def test_backend_rejects_cross_cohort_and_forged_scope(self):
        _, loaded = self.api()
        definition = pcp(scoped.configuration(self.record))
        definition['pathways'][0]['modules'][0]['catalogueBindings'] = self.other_record['pathways'][0]['modules'][0]['catalogueBindings']
        payload = {'programme': definition, 'baseVersion': loaded['baseVersion'], 'draftUpdatedAt': None}
        status, result = self.api(data=payload)
        self.assertEqual(status, 400, result)
        self.assertIn('outside this cohort', result['error'])
        definition['catalogueCohortId'] = str(self.other.pk)
        self.assertEqual(self.api(data=payload)[0], 400)
        self.assertFalse(ModuleConfigurationDraft.objects.exists())

    def test_private_saves_are_independent_and_preserve_old_draft(self):
        original = deepcopy(self.global_config)
        ModuleConfigurationDraft.objects.create(actor_key='django:42', base_version=8, configuration=original)
        for cohort, record in [(self.cohort, self.record), (self.other, self.other_record)]:
            status, loaded = self.api(cohort)
            self.assertEqual(status, 200)
            status, saved = self.api(cohort, {'programme': pcp(scoped.configuration(record)), 'baseVersion': loaded['baseVersion'], 'draftUpdatedAt': None})
            self.assertEqual(status, 200, saved)
            self.assertTrue(saved['hasDraft'])
        key = scoped.draft_key('django:42', self.other.pk)
        before = ModuleConfigurationDraft.objects.get(pk=key).configuration
        _, current = self.api()
        modified = deepcopy(pcp(current['configuration']))
        modified['pathways'][0]['modules'][0]['title'] = 'Edited label, same academic identity'
        status, saved = self.api(data={'programme': modified, 'baseVersion': current['baseVersion'], 'draftUpdatedAt': current['draftUpdatedAt']})
        self.assertEqual(status, 200, saved)
        self.assertEqual(pcp(self.api()[1]['configuration'])['pathways'][0]['modules'][0]['title'], 'Edited label, same academic identity')
        self.assertEqual(ModuleConfigurationDraft.objects.get(pk=key).configuration, before)
        self.assertEqual(ModuleConfigurationDraft.objects.get(pk='django:42').configuration, original)
        self.assertEqual(self.config, self.global_config)
        # Optimistic locking preserves the later draft.
        self.assertEqual(self.api(data={'programme': modified, 'baseVersion': 91, 'draftUpdatedAt': None})[0], 409)

    def test_publication_rejects_unmapped_and_stale_cohort_but_keeps_unrelated_changes(self):
        seed = scoped.seed(self.config, scoped.source(self.programme.pk, self.cohort.pk))
        self.assertFalse(scoped.review(seed, scoped.source(self.programme.pk, self.cohort.pk))['publishable'])
        with self.assertRaises(ConfigurationError): scoped.freeze(seed)
        published = deepcopy(self.publish())
        self.assertEqual({k: v for k, v in pcp(published).items() if not k.startswith('cohortPathways')}, pcp(self.global_config))
        updated = deepcopy(published)
        pcp(updated)['cohortPathways'][0]['pathways'][0]['title'] = 'Reviewed title'
        with self.assertRaises(ConfigurationError): publication(updated, published)
        record = pcp(updated)['cohortPathways'][0]
        record['baseFingerprint'] = scoped.fingerprint(pcp(published)['cohortPathways'][0])
        updated['programmes'][0]['title'] = 'Unrelated current edit'
        final = publication(updated, published)
        self.assertEqual(pcp(final)['cohortPathways'][1], pcp(published)['cohortPathways'][1])
        self.assertEqual(final['programmes'][0]['title'], 'Unrelated current edit')
        with patch('programme_suitability.cohort_pathways.source', side_effect=AssertionError('No live refresh')):
            self.assertEqual(publication(deepcopy(final), final), final)

    def test_learners_read_exact_home_cohort_and_missing_cohort_fails_closed(self):
        self.publish()
        config = scoped.learner_configuration(self.config, self.row)
        self.assertEqual(pcp(config)['catalogueCohortId'], str(self.cohort.pk))
        expected = {str(m.pk) for m, _, _ in self.modules.values()}
        self.assertEqual({b['moduleId'] for p in pcp(config)['pathways'] for m in available_modules(p['modules']) for b in m['catalogueBindings']}, expected)
        self.source.cohort = self.other.name; self.source.save(update_fields=['cohort'])
        self.profile.cohort, self.profile.cohort_id = self.other.name, str(self.other.pk); self.profile.save()
        other = scoped.learner_configuration(self.config, self.row)
        self.assertEqual(pcp(other)['catalogueCohortId'], str(self.other.pk))
        self.assertEqual(pcp(other)['pathways'][0]['modules'][0]['catalogueBindings'], self.other_record['pathways'][0]['modules'][0]['catalogueBindings'])
        pcp(self.config)['cohortPathways'] = [pcp(self.config)['cohortPathways'][0]]
        loaded = choices('apprenticeship', self.source.pk)
        self.assertFalse(loaded['available'])
        self.assertEqual(pcp(loaded['configuration'])['pathways'], [])

    def test_selected_pathway_reaches_radar_and_calendar_without_changing_home_or_rules(self):
        self.publish()
        # Reuse the complete integration assertions for teaching sessions,
        # selected mandatory/optional modules, all three paths and home identity.
        PathwayTests.test_selected_ids_not_names_drive_radar_modules_and_calendar(self)
        self.row.refresh_from_db()
        self.assertEqual(pcp(self.row.modules_configuration)['catalogueCohortId'], str(self.cohort.pk))
        self.assertNotIn('cohortPathways', pcp(self.row.modules_configuration))
        self.assertEqual(len(pcp(self.row.modules_configuration)['catalogueSnapshot']['records']), 1)

    def test_legacy_learner_pin_is_not_silently_upgraded(self):
        self.row.modules_configuration = deepcopy(self.global_config)
        self.row.modules_configuration_version = 88
        self.row.save()
        self.publish()
        loaded = choices('apprenticeship', self.source.pk)
        self.assertEqual(loaded['configuration'], self.global_config)
        self.assertEqual(loaded['configurationVersion'], 88)

    def test_existing_alternative_delivery_eligibility_survives_cohort_mapping(self):
        from .your_modules import learner_data
        self.publish(); self.save()
        original, revision, _ = self.modules['pmp']
        alt = CatalogDelivery.objects.create(group=self.other_group, module=original, module_revision=revision, start_date=date(2027, 4, 1))
        loaded = learner_data('apprenticeship', self.source.pk, require_layout=False)
        candidate = next(o for o in loaded['offerings'] if o['id'] == str(alt.pk))
        self.assertFalse(candidate['home'])
        self.assertEqual(candidate['requiredModuleId'], str(original.pk))
        self.assertEqual(candidate['equivalence'], 'verified')

    def test_programme_wide_ksbs_survive_unselected_optional_module_coverage(self):
        from .catalog_models import CatalogKsb
        additional = CatalogKsb.objects.create(programme=self.programme, code='K2', description='Required programme knowledge', kind='Knowledge', standard='ST0845', standard_version='1.1')
        # All paths can cover it, though each selected optional combination need not.
        for key in ('pmi-sp', 'successful-programmes', 'earned-value'):
            _, revision, _ = self.modules[key]
            revision.ksbs += [{'id': str(additional.pk)}]; revision.save()
        self.publish([self.record]); self.save()
        self.row.refresh_from_db()
        from .pathway_choices import selected_coverage
        self.assertIn(str(additional.pk), {r['catalogueKsbId'] for r in pcp(self.row.modules_configuration)['catalogueSnapshot']['records']})
        coverage = selected_coverage(self.row.modules_configuration, self.row.modules_selection)
        # Operational selection includes earned-value; unselected pmi-sp never contributes a binding.
        self.assertNotIn(str(self.modules['pmi-sp'][0].pk), {m for refs in coverage.values() for m, _ in refs})

    def test_same_academic_module_can_keep_multiple_group_revisions(self):
        module, revision, _ = self.modules['pmp']
        group = CatalogGroup.objects.create(cohort=self.cohort, name='Second curriculum group', weekday=4, start_time='09:00', end_time='11:00')
        newer = CatalogModuleRevision.objects.create(module=module, name=module.name, number=2, weeks=20, ksbs=revision.ksbs)
        CatalogDelivery.objects.create(group=group, module=module, module_revision=newer, start_date=date(2027, 2, 4))
        source = scoped.source(self.programme.pk, self.cohort.pk)
        option = next(o for o in scoped.options(source) if o['moduleId'] == str(module.pk))
        self.assertEqual(len(option['bindings']), 2)
        for path in self.record['pathways']:
            for item in available_modules(path['modules']):
                if item['id'] == 'pmp': item['catalogueBindings'] = deepcopy(option['bindings'])
        self.assertTrue(scoped.review(self.record, source)['publishable'])
        self.publish([self.record]); self.save()
        self.row.refresh_from_db()
        selected = pcp(self.row.modules_configuration)['pathways'][0]['modules'][0]
        self.assertEqual(selected['catalogueBindings'], [{'moduleId': str(module.pk), 'revisionId': str(revision.pk)}])

    def test_explicit_stale_draft_review_preserves_history_without_publishing(self):
        _, loaded = self.api()
        payload = {'programme': pcp(scoped.configuration(self.record)), 'baseVersion': loaded['baseVersion'], 'draftUpdatedAt': None}
        self.assertEqual(self.api(data=payload)[0], 200)
        self.publish()
        # Simulate another administrator's independently reviewed publication.
        published_record = pcp(self.config)['cohortPathways'][0]
        published_record['pathways'][0]['title'] = 'Published reviewed title'
        _, loaded = self.api()
        self.assertTrue(loaded['publicationReviewRequired'])
        before = deepcopy(self.config)
        payload.update(draftUpdatedAt=loaded['draftUpdatedAt'], reviewedPublishedFingerprint='stale')
        self.assertEqual(self.api(data=payload)[0], 409)
        payload['reviewedPublishedFingerprint'] = loaded['publishedFingerprint']
        status, saved = self.api(data=payload)
        self.assertEqual(status, 200, saved)
        self.assertFalse(saved['publicationReviewRequired'])
        record = ModuleConfigurationDraft.objects.get(pk=scoped.draft_key('django:42', self.cohort.pk)).configuration
        self.assertEqual(len(record['reviews']), 1)
        self.assertEqual(record['reviews'][0]['cohort']['pathways'], self.record['pathways'])
        self.assertEqual(self.config, before)

