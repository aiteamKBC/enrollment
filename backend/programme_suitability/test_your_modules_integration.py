"""Your Modules with real curriculum/placement ORM resolution on isolated PG."""
from copy import deepcopy
from datetime import date
import inspect
import json
from unittest.mock import patch
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.db import connections
from enrolment_api.models import ExtendedIlr
from enrolment_api.skills_radar.test_cohort_coverage import CohortCoverageTests, weight
from programme_suitability.catalog_models import CatalogCohort, CatalogGroup, CatalogDelivery
from .models import Assessment
from .your_modules import learner_data, your_modules
from .your_modules_proposal import context, validate


class YourModulesIntegrationTests(CohortCoverageTests):
    def scenario(self):
        a, ar = self.delivery('MOD-A', 'Synthetic omitted', ('K1', 'K2'))
        b, br = self.delivery('MOD-B', 'Synthetic remaining', ('K1', 'B1'),
                              weights={'K1': weight(0, 1), 'B1': weight(0, 1)})
        CatalogDelivery.objects.filter(module=b).update(start_date=date(2027, 3, 3))
        other = CatalogCohort.objects.create(programme=self.programme, name='Other intake',
            start_date=date(2026, 9, 1), training_end_date=date(2028, 2, 1), epa_period=0, epa_unit='months')
        group = CatalogGroup.objects.create(cohort=other, name='Other group', weekday=2, start_time='09:00', end_time='10:00')
        alt = CatalogDelivery.objects.create(group=group, module=b, module_revision=br, start_date=date(2027, 3, 1))
        draft = deepcopy(self.draft)
        draft['skillsRadar']['assessments']['st0612-v1-0-K2'] = {'level': 'consistently'}
        ExtendedIlr.objects.filter(learner_id=self.user.pk).update(wizard_draft=draft)
        return a, ar, b, br, alt

    def test_your_modules_consumes_same_pinned_coverage_without_profile_or_group(self):
        a, _, b, _, alt = self.scenario()
        data = learner_data('apprenticeship', self.user.pk, require_layout=False, today=date(2026, 12, 1))
        state = context('apprenticeship', self.user.pk, data)
        self.assertEqual(state['excludedModuleIds'], [str(a.pk)])
        self.assertEqual(state['screening'][str(b.pk)], 'none')
        self.assertEqual(state['selectableModuleIds'], [str(b.pk)])
        self.assertTrue(state['scheduleReady'])
        saved = validate(data, state, dict(contextKey=state['contextKey'], complete=True,
            selections=[dict(moduleId=str(b.pk), deliveryId=str(alt.pk))]))
        ExtendedIlr.objects.filter(learner_id=self.user.pk).update(wizard_draft={**self.draft, 'yourModulesProposal': saved})
        self.assertEqual(ExtendedIlr.objects.get(learner_id=self.user.pk).wizard_draft['yourModulesProposal'], saved)

    def test_http_get_uses_resolved_placement_once_and_never_writes(self):
        self.scenario()
        with patch('programme_suitability.your_modules.published_layout', return_value=(7, {'steps': [
                {'items': [{'key': 'block.yourModules'}]}]})), \
             patch('programme_suitability.views.learner_record', return_value=self.user), \
             CaptureQueriesContext(connections['enrolment']) as queries:
            response = inspect.unwrap(your_modules)(RequestFactory().get('/'), 'apprenticeship', self.user.pk)
        result = json.loads(response.content)
        self.assertEqual(response.status_code, 200, result)
        self.assertEqual(len(result['proposalContext']['excludedModuleIds']), 1)
        reads = [q['sql'] for q in queries]
        self.assertTrue(all(sql.lstrip().upper().startswith('SELECT') for sql in reads))
        self.assertEqual(sum('FROM "programme_suitability_assessments"' in sql for sql in reads), 1)
        self.assertEqual(sum('FROM "enrolment"."Created_users"' in sql for sql in reads), 1)

    def test_missing_legacy_pin_uses_same_published_fallback_without_backfill(self):
        self.scenario()
        Assessment.objects.filter(pk=self.assessment.pk).update(modules_configuration=None, modules_configuration_version=None)
        with patch('programme_suitability.modules_service.published_modules', return_value=(29, deepcopy(self.config))):
            data = learner_data('apprenticeship', self.user.pk, require_layout=False)
            state = context('apprenticeship', self.user.pk, data)
        self.assertTrue(state['selectionKnown'])
        self.assertEqual(len(state['excludedModuleIds']), 1)
        self.assertIsNone(Assessment.objects.get(pk=self.assessment.pk).modules_configuration)

    def test_window_excludes_entire_delivery_not_only_start(self):
        _, _, b, br, alt = self.scenario()
        alt.start_date = date(2028, 1, 31)
        alt.end_date_override = date(2028, 2, 2)
        alt.save(update_fields=['start_date', 'end_date_override'])
        data = learner_data('apprenticeship', self.user.pk, require_layout=False)
        self.assertNotIn(str(alt.pk), [o['id'] for o in data['offerings']])

    def test_shared_screening_for_all_programmes_and_all_saved_pcp_routes(self):
        a, ar, b, br, _ = self.scenario()
        for programme in ('ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6'):
            for route in (('operational', 'strategic', 'chartered') if programme == 'PCP_L6' else ('standard',)):
                definition = dict(id=programme, modules=deepcopy(self.config['programmes'][0]['modules']))
                choice = None
                if programme == 'PCP_L6':
                    items = [dict(id=str(m.pk), title=m.name, active=True, selectable=True, isMandatory=True, credits=1,
                        catalogueBindings=[dict(moduleId=str(m.pk), revisionId=str(r.pk))]) for m, r in ((a, ar), (b, br))]
                    definition = dict(id=programme, catalogueBindingsVersion=1, pathways=[dict(id=route, active=True,
                        allowModuleSelection=False, requiredOptionalModulesCount=0, targetCredits=2, modules=items)])
                    choice = dict(programme=programme, pathway=route, configurationVersion=7,
                                  modulesByPathway={route: [m['id'] for m in items]})
                Assessment.objects.filter(pk=self.assessment.pk).update(selected_programme=programme,
                    configuration={'programmes': [dict(id=programme, catalogueId=str(self.programme.pk))]},
                    modules_configuration={'schemaVersion': 2, 'programmes': [definition]}, modules_selection=choice)
                data = learner_data('apprenticeship', self.user.pk, require_layout=False)
                state = context('apprenticeship', self.user.pk, data)
                with self.subTest(programme=programme, route=route):
                    self.assertTrue(state['selectionKnown'], state)
                    self.assertEqual(state['excludedModuleIds'], [str(a.pk)])
                    self.assertEqual(state['screening'][str(b.pk)], 'none')
