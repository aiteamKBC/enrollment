"""Actual ORM regressions, run only by the verified disposable PostgreSQL tool."""
from copy import deepcopy
from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from django.db import connections, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from learner_api.models import EnrolmentUser, LearnerProfile
from programme_suitability.models import Assessment
from programme_suitability.catalog_models import (
    CatalogProgramme, CatalogCohort, CatalogGroup, CatalogModule, CatalogModuleRevision,
    CatalogDelivery, CatalogKsb, CatalogSourceLink,
)
from enrolment_api.models import ExtendedIlr
from enrollment_service.lms_catalogue_source import SOURCE_PROJECT_ID, SOURCE_BRANCH_ID
from .curriculum_impact import learner_module_impact


def weight(hard=1, soft=0, possible=0):
    return dict(hard_count=hard, soft_count=soft, possible_count=possible,
                hard_weight=str(hard * 40), soft_weight=str(soft * 20), possible_weight=str(possible * 5),
                mapping_count=hard + soft + possible, total_weight=str(hard * 40 + soft * 20 + possible * 5))


@unittest.skipUnless(connections['enrolment'].vendor == 'postgresql' and
                     connections['enrolment'].settings_dict['NAME'].startswith('radar_coverage_'),
                     'Run tools/verify_radar_coverage.py on the verified disposable PostgreSQL database.')
class CohortCoverageTests(unittest.TestCase):
    def setUp(self):
        if connections['enrolment'].vendor != 'postgresql' or not connections['enrolment'].settings_dict['NAME'].startswith('radar_coverage_'):
            raise RuntimeError('This suite requires the verified disposable local PostgreSQL runner.')
        self.atomic = transaction.atomic(using='enrolment')
        self.atomic.__enter__()
        self.addCleanup(lambda: self.atomic.__exit__(RuntimeError, RuntimeError('rollback synthetic fixtures'), None))
        self.user = EnrolmentUser.objects.create(username='Synthetic Radar Learner', email='radar@example.test',
                                                learner_type='apprenticeship', programme='Marketing Manager Level 6', cohort='Feb 2027')
        self.programme = CatalogProgramme.objects.create(name=self.user.programme, code='PROG-MM-L6',
            level=6, total_cost=0, epa_cost=0, source_system='lms', external_id='PROG-MM-L6')
        self.cohort = CatalogCohort.objects.create(programme=self.programme, name='Feb 2027',
            start_date=date(2027, 2, 1), training_end_date=date(2028, 2, 1), training_duration_months=12,
            epa_period=3, epa_unit='months', source_system='lms', external_id='COHORT-SYNTHETIC')
        self.group = self.add_group('A')
        self.ksbs = {code: CatalogKsb.objects.create(programme=self.programme, code=code, description=code,
            kind='Behaviour' if code.startswith('B') else 'Knowledge', standard='ST0612', standard_version='1.0')
            for code in ('K1', 'K2', 'B1')}
        self.config = {'schemaVersion': 1, 'programmes': [{'id': 'MM_L6', 'modules': [
            {'id': 'legacy-a', 'title': 'Old editable module title', 'active': True},
            {'id': 'legacy-b', 'title': 'Another old title', 'active': True}], 'pathways': []}]}
        self.assessment = Assessment.objects.create(learner_id=self.user.pk, learner_kind='apprenticeship',
            configuration_version=7, configuration={'programmes': [{'id': 'MM_L6', 'level': 6,
                'catalogueId': str(self.programme.pk), 'title': self.programme.name}]}, pathway='',
            selected_programme='MM_L6', selection_confirmed_at=timezone.now(), modules_configuration_version=7,
            modules_configuration=deepcopy(self.config))
        self.draft = {'skillsRadar': {'assessments': {'st0612-v1-0-K1': {'level': 'mastery', 'note': 'Retain note'}}},
                      'signedHistory': {'signature': 'original-synthetic', 'date': '2026-10-01'}}
        ExtendedIlr.objects.create(learner_kind='apprenticeship', learner_id=self.user.pk, wizard_draft=deepcopy(self.draft))

    def add_group(self, name):
        return CatalogGroup.objects.create(cohort=self.cohort, name=name, weekday=2, start_time='09:00', end_time='10:00',
                                           source_system='lms', external_id='GROUP-' + name)

    def delivery(self, source='MOD-A', title='Current title & punctuation', codes=('K1', 'K2'), group=None, weights=None):
        module = CatalogModule.objects.create(programme=self.programme, name=title, weeks=2,
            source_system='lms', external_id=source, lms_source_type='module_authoring', lms_source_id=source)
        CatalogSourceLink.objects.create(source_system='lms', source_project_id=SOURCE_PROJECT_ID,
            source_branch_id=SOURCE_BRANCH_ID, source_entity_type='module_template', source_entity_id=source,
            local_entity_type='module_template', local_record_id=module.pk, accepted_fingerprint='synthetic',
            last_synced_at=timezone.now())
        revision = CatalogModuleRevision.objects.create(module=module, number=1, name=title, weeks=2,
            ksbs=[{'id': str(self.ksbs[code].pk), 'code': code, 'mapping_weight': deepcopy((weights or {}).get(code, weight()))}
                  for code in codes])
        CatalogDelivery.objects.create(group=group or self.group, module=module, module_revision=revision,
                                      start_date=date(2027, 2, 3))
        return module, revision

    def read(self):
        return learner_module_impact('apprenticeship', self.user.pk)

    def test_no_assigned_group_uses_actual_module_ids_not_legacy_titles(self):
        a, _ = self.delivery()
        b, _ = self.delivery('MOD-B', 'Renamed second module', ('K1', 'B1'), weights={'B1': weight(0, 1)})
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual({m['id'] for m in result['modules']}, {str(a.pk), str(b.pk)})
        self.assertNotIn('groupId', result)
        self.assertEqual(sum(any(k['code'] == 'K1' for k in m['ksbs']) for m in result['modules']), 2)
        self.assertEqual(next(k['weight']['soft_count'] for m in result['modules'] for k in m['ksbs'] if k['code'] == 'B1'), 1)

    def test_suitability_embeds_the_exact_same_coverage_without_loading_a_scheduling_group(self):
        from programme_suitability.enrolment_catalogue import programme_modules
        a, _ = self.delivery()
        b, _ = self.delivery('MOD-B', codes=('B1',))
        expected = self.read()
        with patch('programme_suitability.allocation_service.resolve_curriculum_group',
                   side_effect=AssertionError('Academic coverage must not choose a scheduling group.')):
            result = programme_modules(self.assessment)
        self.assertEqual(result['curriculumCoverage'], {**expected, 'minimumQualifyingRating': 5,
            'maximumQualifyingRating': 9, 'minimumHighRatedHardKsbs': 2,
            'modules': [{**item, 'screening': {'status': 'none', 'qualifyingCodes': ['K1'] if
                         item['catalogueModuleId'] == str(a.pk) else []}} for item in expected['modules']]})
        self.assertEqual({m['id'] for m in result['catalogueProgramme']['modules']}, {str(a.pk), str(b.pk)})
        self.assertEqual(result['curriculumContext']['cohortId'], str(self.cohort.pk))
        self.assertNotIn('_configuration', result['curriculumCoverage'])

    def test_mixed_legacy_slugs_and_stable_ids_use_the_same_full_cohort_module_set(self):
        a, _ = self.delivery()
        b, _ = self.delivery('MOD-B', codes=('B1',))
        self.config['programmes'][0]['modules'][0]['id'] = str(a.pk)
        Assessment.objects.filter(pk=self.assessment.pk).update(modules_configuration=self.config)
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual({m['catalogueModuleId'] for m in result['modules']}, {str(a.pk), str(b.pk)})

    def test_published_fallback_is_shared_and_does_not_pin_or_write(self):
        self.delivery()
        # Unconfigured PCP cohorts in the same global publication cannot block
        # the independently confirmed Marketing programme's legitimate fallback.
        self.config['programmes'].append(dict(id='PCP_L6', pathways=[], cohortPathwaysVersion=1, cohortPathways=[]))
        Assessment.objects.filter(pk=self.assessment.pk).update(modules_configuration=None, modules_configuration_version=None)
        with patch('programme_suitability.modules_service.published_modules', return_value=(29, self.config)) as published, \
                CaptureQueriesContext(connections['enrolment']) as queries:
            result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual(result['configurationVersion'], 29)
        published.assert_called_once_with()
        self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in queries), queries.captured_queries)
        self.assessment.refresh_from_db()
        self.assertIsNone(self.assessment.modules_configuration)
        self.assertEqual(ExtendedIlr.objects.get(learner_id=self.user.pk).wizard_draft, self.draft)

    def test_equivalent_groups_do_not_multiply_weights_or_queries(self):
        module, revision = self.delivery()
        with CaptureQueriesContext(connections['enrolment']) as first:
            one = self.read()
        for index in range(12):
            group = self.add_group(str(index))
            CatalogDelivery.objects.create(group=group, module=module, module_revision=revision,
                                          start_date=date(2027, 3, index + 1))
        with CaptureQueriesContext(connections['enrolment']) as second:
            many = self.read()
        self.assertEqual(one['modules'], many['modules'])
        self.assertEqual(len(first), len(second))
        print(f'Coverage SQL queries: one group={len(first)}, thirteen groups={len(second)}')
        self.assertEqual(len(many['modules']), 1)
        self.assertEqual(many['modules'][0]['ksbs'][0]['weight']['hard_weight'], '40')

    def test_conflicting_group_weight_metadata_is_rejected(self):
        module, revision = self.delivery()
        changed = deepcopy(revision.ksbs)
        changed[0]['mapping_weight'] = weight(0, 2)
        other = CatalogModuleRevision.objects.create(module=module, number=2, name=revision.name, weeks=2, ksbs=changed)
        CatalogDelivery.objects.create(group=self.add_group('B'), module=module, module_revision=other,
                                      start_date=date(2027, 3, 2))
        self.assertEqual(self.read()['reason'], 'catalogue_curriculum_inconsistent')

    def test_conflicting_group_ksb_sets_and_missing_group_modules_are_rejected(self):
        module, revision = self.delivery()
        group = self.add_group('B')
        self.assertEqual(self.read()['reason'], 'catalogue_curriculum_inconsistent')
        other = CatalogModuleRevision.objects.create(module=module, number=2, name=revision.name, weeks=2, ksbs=revision.ksbs[:1])
        CatalogDelivery.objects.create(group=group, module=module, module_revision=other, start_date=date(2027, 3, 2))
        self.assertEqual(self.read()['reason'], 'catalogue_curriculum_inconsistent')

    def test_equivalent_revision_numbers_and_numeric_formats_do_not_choose_a_group(self):
        module, revision = self.delivery()
        entries = deepcopy(revision.ksbs)
        for entry in entries:
            entry['mapping_weight']['hard_weight'] = '40.00'
        other = CatalogModuleRevision.objects.create(module=module, number=2, name='Different display name', weeks=2, ksbs=entries)
        CatalogDelivery.objects.create(group=self.add_group('B'), module=module, module_revision=other,
                                      start_date=date(2027, 3, 2))
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual(set(result['modules'][0]['revisionIds']), {str(revision.pk), str(other.pk)})

    def test_missing_and_ambiguous_cohort_do_not_guess(self):
        self.delivery()
        EnrolmentUser.objects.filter(pk=self.user.pk).update(cohort='')
        self.assertEqual(self.read()['status'], 'unavailable')
        EnrolmentUser.objects.filter(pk=self.user.pk).update(cohort=self.cohort.name)
        CatalogCohort.objects.create(programme=self.programme, name=self.cohort.name, start_date=date(2027, 2, 1),
            training_end_date=date(2028, 2, 1), training_duration_months=12, epa_period=3, epa_unit='months')
        self.assertEqual(self.read()['status'], 'unavailable')

    def test_legacy_programme_definition_reuses_suitability_catalogue_resolution(self):
        from programme_suitability.enrolment_catalogue import programme_for
        self.delivery()
        CatalogProgramme.objects.filter(pk=self.programme.pk).update(code='IMPORTED-DYNAMIC-CODE', external_id='IMPORTED-DYNAMIC-CODE')
        definition = {'id': 'MM_L6', 'title': self.programme.name, 'level': 6, 'catalogueId': 'legacy-import-id'}
        Assessment.objects.filter(pk=self.assessment.pk).update(configuration={'programmes': [definition]})
        resolved = programme_for(definition)
        self.assertEqual(resolved.pk, self.programme.pk)
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual(result['catalogueProgrammeId'], str(resolved.pk))

    def test_each_programme_resolves_the_confirmed_identity_and_current_selection(self):
        self.delivery()
        for pid, name, level, standard in (
                ('ME_L4', 'Marketing Executive Level 4', 4, 'ST0596'),
                ('MM_L6', 'Marketing Manager Level 6', 6, 'ST0612'),
                ('APM_L4', 'Associate Project Manager Level 4', 4, 'ST0310')):
            with self.subTest(programme=pid):
                config = deepcopy(self.config)
                config['programmes'][0]['id'] = pid
                code = {'ME_L4': 'PROG-ME-L4', 'MM_L6': 'PROG-MM-L6', 'APM_L4': 'PROG-APM-L4'}[pid]
                CatalogProgramme.objects.filter(pk=self.programme.pk).update(name=name, code=code, external_id=code, level=level)
                EnrolmentUser.objects.filter(pk=self.user.pk).update(programme=name)
                CatalogKsb.objects.filter(programme=self.programme).update(standard=standard)
                definition = {'id': pid, 'level': level, 'catalogueId': str(self.programme.pk)}
                Assessment.objects.filter(pk=self.assessment.pk).update(selected_programme=pid,
                    configuration={'programmes': [definition]}, modules_configuration=config)
                result = self.read()
                self.assertEqual(result['status'], 'ready', result)
                self.assertEqual(result['programmeId'], pid)
                self.assertEqual(result['modules'][0]['ksbs'][0]['standard'], standard)

    def test_explicit_revision_pin_ignores_newer_unscheduled_revision(self):
        module, revision = self.delivery()
        self.config['programmes'][0].update(catalogueBindingsVersion=1, modules=[dict(
            id='legacy-a', title='Completely changed label', active=True,
            catalogueBindings=[dict(moduleId=str(module.pk), revisionId=str(revision.pk))])])
        Assessment.objects.filter(pk=self.assessment.pk).update(modules_configuration=self.config)
        CatalogModuleRevision.objects.create(module=module, number=2, name='Newer', weeks=2, ksbs=[])
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual(result['modules'][0]['revisionId'], str(revision.pk))
        self.assertEqual(len(result['modules'][0]['ksbs']), 2)

    def test_programme_change_uses_only_new_cohort_modules_and_standard(self):
        old, _ = self.delivery()
        self.assertEqual(self.read()['modules'][0]['catalogueModuleId'], str(old.pk))
        programme = CatalogProgramme.objects.create(name='Associate Project Manager Level 4', code='PROG-APM-L4',
            level=4, total_cost=0, epa_cost=0)
        cohort = CatalogCohort.objects.create(programme=programme, name='New intake', start_date=date(2027, 6, 1),
            training_end_date=date(2028, 6, 1), epa_period=3, epa_unit='months')
        group = CatalogGroup.objects.create(cohort=cohort, name='New group', weekday=3, start_time='09:00', end_time='10:00')
        module = CatalogModule.objects.create(programme=programme, name='New programme module', weeks=2)
        ksb = CatalogKsb.objects.create(programme=programme, code='K1', description='APM K1', kind='Knowledge',
                                       standard='ST0310', standard_version='1.0')
        revision = CatalogModuleRevision.objects.create(module=module, number=1, name=module.name, weeks=2,
            ksbs=[{'id': str(ksb.pk), 'mapping_weight': weight()}])
        CatalogDelivery.objects.create(group=group, module=module, module_revision=revision, start_date=date(2027, 6, 2))
        config = deepcopy(self.config)
        config['programmes'][0]['id'] = 'APM_L4'
        Assessment.objects.filter(pk=self.assessment.pk).update(selected_programme='APM_L4', modules_configuration=config,
            configuration={'programmes': [{'id': 'APM_L4', 'catalogueId': str(programme.pk), 'level': 4}]})
        EnrolmentUser.objects.filter(pk=self.user.pk).update(programme=programme.name, cohort=cohort.name)
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual(result['cohortId'], str(cohort.pk))
        self.assertEqual([m['catalogueModuleId'] for m in result['modules']], [str(module.pk)])
        self.assertEqual(result['modules'][0]['ksbs'][0]['standard'], 'ST0310')
        self.assertEqual(ExtendedIlr.objects.get(learner_id=self.user.pk).wizard_draft, self.draft)

    def test_identical_titles_or_coverage_do_not_prove_module_equivalence(self):
        self.delivery()
        self.delivery('UNRELATED-ID', group=self.add_group('B'))
        self.assertEqual(self.read()['reason'], 'catalogue_curriculum_inconsistent')

    def test_explicit_bindings_can_verify_distinct_local_modules_across_groups(self):
        a, ar = self.delivery()
        b, br = self.delivery('SECOND-ID', title='Different label', group=self.add_group('B'))
        self.config['programmes'][0].update(catalogueBindingsVersion=1, modules=[dict(
            id='academic-module', title='Saved label', active=True, catalogueBindings=[
                dict(moduleId=str(a.pk), revisionId=str(ar.pk)), dict(moduleId=str(b.pk), revisionId=str(br.pk))])])
        Assessment.objects.filter(pk=self.assessment.pk).update(modules_configuration=self.config)
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual(len(result['modules']), 1)
        self.assertEqual(set(result['modules'][0]['catalogueModuleIds']), {str(a.pk), str(b.pk)})
        self.assertEqual(result['modules'][0]['ksbs'][0]['weight']['hard_count'], 1)

    def test_http_projection_is_read_only_and_uses_the_cohort_resolver(self):
        import inspect
        import json
        from django.test import RequestFactory
        from .views import module_impact
        module, revision = self.delivery()
        with patch('enrolment_api.skills_radar.views.read_setting', return_value={
                'minimumQualifyingRating': 5, 'maximumQualifyingRating': 9, 'minimumHighRatedHardKsbs': 2}), \
                CaptureQueriesContext(connections['enrolment']) as queries:
            response = inspect.unwrap(module_impact)(RequestFactory().get('/'), 'apprenticeship', self.user.pk)
        data = json.loads(response.content)
        self.assertEqual(response.status_code, 200, data)
        self.assertEqual(data['coverageScope'], 'cohort')
        self.assertEqual(data['modules'][0]['catalogueModuleId'], str(module.pk))
        self.assertEqual(data['modules'][0]['revisionId'], str(revision.pk))
        self.assertEqual(data['minimumHighRatedHardKsbs'], 2)
        self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in queries))

    def test_pcp_keeps_pathway_selection_and_explicit_bindings(self):
        CatalogProgramme.objects.filter(pk=self.programme.pk).update(name='Project Controls Professional Level 6',
            code='PROG-PCP-L6', external_id='PROG-PCP-L6')
        EnrolmentUser.objects.filter(pk=self.user.pk).update(programme='Project Controls Professional Level 6')
        CatalogKsb.objects.filter(programme=self.programme).update(standard='ST0167')
        module, revision = self.delivery()
        other, _ = self.delivery('UNSELECTED', 'Different pathway module', ('B1',))
        item = dict(id='pinned-path-module', title='Editable label', active=True, isMandatory=True, credits=1,
                    selectable=True, catalogueBindings=[dict(moduleId=str(module.pk), revisionId=str(revision.pk))])
        config = {'schemaVersion': 2, 'programmes': [dict(id='PCP_L6', catalogueBindingsVersion=1,
            pathways=[dict(id='operational', active=True, allowModuleSelection=False, modules=[item],
                           requiredOptionalModulesCount=0, targetCredits=1)])]}
        choice = dict(programme='PCP_L6', pathway='operational', configurationVersion=7,
                      modulesByPathway={'operational': [item['id']]})
        Assessment.objects.filter(pk=self.assessment.pk).update(selected_programme='PCP_L6',
            configuration={'programmes': [dict(id='PCP_L6', catalogueId=str(self.programme.pk))]},
            modules_configuration=config, modules_selection=choice)
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual([m['catalogueModuleId'] for m in result['modules']], [str(module.pk)])
        self.assertNotIn(str(other.pk), [m['catalogueModuleId'] for m in result['modules']])
        # The same published cohort registry projection must work without
        # resolving or assigning a scheduling group to this learner.
        registry = deepcopy(config)
        definition = registry['programmes'][0]
        definition.update(cohortPathwaysVersion=1, cohortPathways=[dict(
            programmeId=str(self.programme.pk), cohortId=str(self.cohort.pk), cohortName=self.cohort.name,
            pathways=deepcopy(definition['pathways']), catalogueSnapshot={'records': [
                {'catalogueKsbId': str(k.pk), 'code': k.code} for k in self.ksbs.values()]})])
        definition['pathways'] = []
        Assessment.objects.filter(pk=self.assessment.pk).update(modules_configuration=registry)
        projected = self.read()
        self.assertEqual(projected['status'], 'ready', projected)
        self.assertEqual(projected['modules'], result['modules'])
        choice['pathway'] = 'missing'
        Assessment.objects.filter(pk=self.assessment.pk).update(modules_selection=choice)
        self.assertEqual(self.read()['reason'], 'module_selection_unavailable')

    def test_genuine_unmapped_ksb_is_not_invented_and_classifications_are_retained(self):
        self.delivery(codes=('K1',), weights={'K1': weight(0, 0, 2)})
        result = self.read()
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual([k['code'] for m in result['modules'] for k in m['ksbs']], ['K1'])
        self.assertEqual(result['modules'][0]['ksbs'][0]['weight']['possible_count'], 2)

    def test_all_three_pcp_routes_use_their_explicit_pins_and_legacy_saved_choice(self):
        modules = [self.delivery(f'ROUTE-{index}', codes=(code,)) for index, code in enumerate(('K1', 'K2', 'B1'))]
        paths = []
        for name, (module, revision) in zip(('operational', 'strategic', 'chartered'), modules):
            item = dict(id='academic-' + name, title='Editable ' + name, active=True, isMandatory=True,
                        selectable=True, credits=6, catalogueBindings=[dict(moduleId=str(module.pk), revisionId=str(revision.pk))])
            paths.append(dict(id=name, active=True, allowModuleSelection=False, modules=[item],
                              requiredOptionalModulesCount=0, targetCredits=6))
        config = dict(schemaVersion=2, programmes=[dict(id='PCP_L6', catalogueBindingsVersion=1, pathways=paths)])
        Assessment.objects.filter(pk=self.assessment.pk).update(selected_programme='PCP_L6',
            configuration={'programmes': [dict(id='PCP_L6', catalogueId=str(self.programme.pk))]},
            modules_configuration=config, modules_selection=None)
        for path, (module, revision) in zip(paths, modules):
            choice = dict(programme='PCP_L6', pathway=path['id'], configurationVersion=7,
                          modulesByPathway={path['id']: [path['modules'][0]['id']]})
            ExtendedIlr.objects.filter(learner_id=self.user.pk).update(wizard_draft={**self.draft, 'programmeModules': choice})
            result = self.read()
            self.assertEqual(result['status'], 'ready', result)
            self.assertEqual([m['catalogueModuleId'] for m in result['modules']], [str(module.pk)])
            self.assertEqual(result['modules'][0]['revisionId'], str(revision.pk))
            self.assertEqual(ExtendedIlr.objects.get(learner_id=self.user.pk).wizard_draft['programmeModules'], choice)

    def test_invalid_provenance_and_foreign_ksb_fail_closed(self):
        module, revision = self.delivery()
        link = CatalogSourceLink.objects.get(local_record_id=module.pk)
        CatalogSourceLink.objects.filter(pk=link.pk).update(source_branch_id='unverified')
        self.assertEqual(self.read()['reason'], 'module_provenance_unavailable')
        CatalogSourceLink.objects.filter(pk=link.pk).update(source_branch_id=SOURCE_BRANCH_ID)
        CatalogKsb.objects.filter(pk=self.ksbs['K1'].pk).update(archived_at=timezone.now())
        self.assertEqual(self.read()['reason'], 'revision_ksb_unavailable')
