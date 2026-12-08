"""Offline integration checks. No real learner, LMS or publication is changed."""
import copy
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, RequestFactory
from django.utils import timezone
from enrolment_api.skills_radar.module_impact import learner_module_impact
from personal_calendar.models import LearningCalendar, LearningCalendarRevision
from .catalog_models import CatalogCohort, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogDelivery, CatalogKsb, CatalogSourceLink
from .configuration import ConfigurationError
from .modules_configuration import defaults, validate, integrate_layout
from .modules_rules import available_modules
from .modules_service import validate_snapshot_choices
from .pathway_catalogue import pcp, sources, inspect, freeze, publication, name_configuration, whole_pathway_configuration, NAME_MATCHING
from .pathway_choices import choices
from .programme_change import ChangeError
from . import test_programme_change as change_fixture


class PathwayTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        change_fixture.ProgrammeChangeTests.setUp(self)
        self.calendar.delete()
        self.programme = self.programmes['PCP_L6']
        self.programme.source_system, self.programme.external_id = 'lms', 'PROG-PCP-L6'
        self.programme.save()
        self.cohort = self.cohorts['PCP_L6']
        self.group = CatalogGroup.objects.create(cohort=self.cohort, name='Isolated reference group', weekday=2, start_time='09:00', end_time='11:00')
        self.cohort.reference_group = self.group
        self.cohort.save()
        self.source.programme, self.source.cohort = self.programme.name, self.cohort.name
        self.source.save(update_fields=['programme', 'cohort'])
        self.profile.programme, self.profile.programme_id = self.programme.name, str(self.programme.pk)
        self.profile.cohort, self.profile.cohort_id = self.cohort.name, str(self.cohort.pk)
        self.profile.save()
        self.row.selected_programme = 'PCP_L6'
        self.row.review = {'programmeAssignment': {'source': 'programme_catalogue', 'cohortId': str(self.cohort.pk), 'cohortName': self.cohort.name}}
        self.row.save()
        self.config = validate(defaults())
        pcp(self.config)['catalogueBindingsVersion'] = 1
        self.ksb = CatalogKsb.objects.create(programme=self.programme, code='K1', description='Verified knowledge', kind='Knowledge', standard='ST0845', standard_version='1.1')
        self.modules = {}
        from enrollment_service.lms_catalogue_source import SOURCE_BRANCH_ID, SOURCE_PROJECT_ID
        for path in pcp(self.config)['pathways']:
            for module in available_modules(path['modules']):
                if module['id'] not in self.modules:
                    local = CatalogModule.objects.create(programme=self.programme, name='Verified ' + module['id'], weeks=20,
                        source_system='lms', external_id='fixture-' + module['id'])
                    revision = CatalogModuleRevision.objects.create(module=local, number=1, name=local.name, weeks=20,
                        ksbs=[{'id': str(self.ksb.pk), 'mapping_weight': {'mapping_count': 1, 'hard_count': 1, 'hard_weight': '10', 'total_weight': '10'}}])
                    delivery = CatalogDelivery.objects.create(group=self.group, module=local, module_revision=revision, start_date=date(2027, 2, 1))
                    CatalogSourceLink.objects.create(source_system='lms', source_project_id=SOURCE_PROJECT_ID,
                        source_branch_id=SOURCE_BRANCH_ID, source_entity_type='module_template', source_entity_id=local.external_id,
                        local_entity_type='module_template', local_record_id=local.pk, last_synced_at=timezone.now(), accepted_fingerprint='fixture')
                    self.modules[module['id']] = (local, revision, delivery)
                local, revision, _ = self.modules[module['id']]
                module['catalogueBindings'] = [{'moduleId': str(local.pk), 'revisionId': str(revision.pk)}]
        freeze(self.config)
        self.published = patch('programme_suitability.pathway_choices.published_modules', return_value=(91, self.config))
        self.published.start(); self.addCleanup(self.published.stop)
        self.draft.wizard_draft.pop('yourModulesProposal', None)
        self.draft.save()

    def selection(self, path_id='operational'):
        path = next(p for p in pcp(self.config)['pathways'] if p['id'] == path_id)
        modules = available_modules(path['modules'])
        ids = [m['id'] for m in modules if m.get('isMandatory')]
        ids += [m['id'] for m in modules if not m.get('isMandatory')][:path['requiredOptionalModulesCount']]
        return {'programme': 'PCP_L6', 'pathway': path_id, 'configurationVersion': 91, 'modulesByPathway': {path_id: ids}}

    def save(self, path_id='operational'):
        self.row.refresh_from_db()
        return choices('apprenticeship', self.source.pk, {**self.selection(path_id), 'expectedRevision': self.row.modules_revision,
                       'programmeChangeRevision': self.row.revision})

    def test_three_pathways_keep_six_credit_mandatory_rules(self):
        for path in pcp(self.config)['pathways']:
            selection = self.selection(path['id'])
            canonical = validate_snapshot_choices(selection, 91, self.config, complete=True)
            ids = canonical['modulesByPathway'][path['id']]
            self.assertEqual(sum(m['credits'] for m in available_modules(path['modules']) if m['id'] in ids), 6)
            optional = [m['id'] for m in available_modules(path['modules']) if not m.get('isMandatory')]
            selection['modulesByPathway'][path['id']] += [next(m for m in optional if m not in ids)]
            with self.assertRaises(ConfigurationError):
                validate_snapshot_choices(selection, 91, self.config, complete=True)

    def test_missing_wrong_duplicate_and_ksb_bindings_block_publication(self):
        for mutation in ('missing', 'wrong', 'duplicate', 'ksb'):
            config = copy.deepcopy(self.config)
            module = pcp(config)['pathways'][0]['modules'][0]
            if mutation == 'missing': module['catalogueBindings'] = []
            if mutation == 'wrong': module['catalogueBindings'][0]['moduleId'] = str(self.programme.pk)
            if mutation == 'duplicate': pcp(config)['pathways'][0]['modules'][1]['catalogueBindings'] = module['catalogueBindings']
            if mutation == 'ksb': CatalogKsb.objects.create(programme=self.programme, code='K2', description='Unmapped required', kind='Knowledge', standard='ST0845', standard_version='1.1')
            self.assertFalse(inspect(config, sources())['publishable'])
            with self.assertRaises(ConfigurationError): freeze(config)

    def test_unrelated_publication_preserves_snapshot_and_does_not_read_live_catalogue(self):
        old = copy.deepcopy(self.config)
        candidate = copy.deepcopy(self.config)
        pcp(candidate)['catalogueSnapshot'] = {'forged': True}
        with patch('programme_suitability.pathway_catalogue.sources', side_effect=AssertionError('Unexpected refresh')):
            self.assertEqual(publication(candidate, old), old)

    def test_cannot_remove_published_bindings(self):
        candidate = defaults()
        with self.assertRaises(ConfigurationError):
            integrate_layout({'programmeModules': candidate}, {'programmeModules': self.config}, {})

    def test_selected_ids_not_names_drive_radar_modules_and_calendar(self):
        from .your_modules import learner_data
        from personal_calendar.service import build
        from programme_delivery_sessions.models import DeliverySession, ProgrammeScheduleSync
        for local, revision, delivery in self.modules.values():
            DeliverySession.objects.create(programme=self.programme, cohort=self.cohort, group=self.group, delivery=delivery,
                curriculum_revision=revision, source_key=str(delivery.pk), source_module_id=local.external_id,
                week_id='week', component_id='live', week_number=1, delivery_date='2027-02-09', title=local.name,
                status='active', date_basis='week_delivery', match_basis='component')
        ProgrammeScheduleSync.objects.create(programme=self.programme, last_success_at=timezone.now())
        for path in ('operational', 'strategic', 'chartered'):
            self.save(path)
            selected = self.selection(path)['modulesByPathway'][path]
            impact = learner_module_impact('apprenticeship', self.source.pk)
            self.assertEqual(impact['status'], 'ready')
            self.assertEqual({m['id'] for m in impact['modules']}, set(selected))
            self.assertTrue(all(m['status'] == 'ready' for m in impact['modules']), impact)
            expected = {str(self.modules[key][0].pk) for key in selected}
            data = learner_data('apprenticeship', self.source.pk, require_layout=False)
            self.assertEqual({m['id'] for m in data['modules']}, expected)
            calendar = build('apprenticeship', self.source.pk)
            self.assertEqual({d['moduleId'] for d in calendar['academic']['deliveries']}, expected)
            self.assertEqual(len(calendar['events']), len(expected))
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(self.profile.cohort_id, str(self.cohort.pk))
        self.assertEqual(self.source.cohort, self.cohort.name)
        self.assertFalse(self.source.learning_plan)

    def test_archive_persistence_stale_request_and_unchanged_answers(self):
        self.save()
        first = choices('apprenticeship', self.source.pk)
        self.row.refresh_from_db(); self.draft.refresh_from_db()
        self.assertEqual(first['savedSelection']['pathway'], 'operational')
        self.assertEqual(self.draft.wizard_draft['personalDetails']['firstName'], 'Preserved')
        archived = self.row.history[-1]['archive']
        self.assertEqual(archived['radarProjection'][0]['note'], 'Original note')
        self.assertEqual(self.row.responses, self.original['responses'])
        with self.assertRaises(ChangeError):
            choices('apprenticeship', self.source.pk, {**self.selection('strategic'), 'expectedRevision': 0, 'programmeChangeRevision': 0})
        before = len(self.row.history)
        self.save()
        self.row.refresh_from_db()
        self.assertEqual(len(self.row.history), before)

    def test_unpublished_configuration_and_finalised_evidence_fail_closed(self):
        with patch('programme_suitability.pathway_choices.published_modules', return_value=(91, defaults())):
            self.assertFalse(choices('apprenticeship', self.source.pk)['editable'])
            with self.assertRaises(ChangeError): self.save()
        from .models import SuitabilityRplReport
        SuitabilityRplReport.objects.create(learner_kind='apprenticeship', learner_id=self.source.pk, status='finalised')
        with self.assertRaises(ChangeError): self.save()

    def test_read_projection_does_not_upgrade_equivalence(self):
        from .pathway_catalogue import scope_proposal
        self.save()
        self.row.refresh_from_db()
        module, revision, delivery = self.modules['pmp']
        other = {'id': 'alternative', 'moduleId': str(module.pk), 'revisionId': str(revision.pk), 'home': False, 'academicModuleId': None, 'equivalence': 'unverified'}
        home = {**other, 'id': str(delivery.pk), 'home': True}
        data = scope_proposal(self.row, {'modules': [{'id': str(module.pk)}], 'offerings': [home, other], 'alternativeModules': []})
        self.assertEqual(data['offerings'][1]['requiredModuleId'], str(module.pk))
        self.assertIsNone(data['offerings'][1]['academicModuleId'])
        self.assertEqual(data['offerings'][1]['equivalence'], 'unverified')

    def test_initial_choice_endpoint_loads_without_selected_deliveries(self):
        from .modules_views import learner_modules
        request = RequestFactory().get('/')
        request.login_account = SimpleNamespace(pk=1, is_active=True, role='learner', subject_type='learner', subject_id=self.source.pk)
        with patch('programme_suitability.modules_views.published_modules', return_value=(91, self.config)):
            response = learner_modules(request, kind='apprenticeship', learner_id=self.source.pk)
        self.assertEqual(response.status_code, 200, response.content)
        result = json.loads(response.content)
        self.assertTrue(result['pathwayBindings'])
        self.assertFalse(result['selectionComplete'])
        self.assertFalse(self.row.modules_selection)

    def test_draft_api_shares_existing_editor_and_blocks_stale_or_unauthorised_saves(self):
        from .pathway_views import pathway_draft
        from .models import ModuleConfigurationDraft
        factory = RequestFactory()
        staff = SimpleNamespace(pk=42, is_authenticated=True, is_staff=True, is_superuser=True)

        def request(data=None, user=staff):
            req = factory.get('/') if data is None else factory.put('/', json.dumps(data), content_type='application/json')
            req.user, req.login_account, req._dont_enforce_csrf_checks = user, None, True
            return pathway_draft(req, self.programme.pk)

        config = copy.deepcopy(self.config)
        pcp(config)['pathways'][0]['modules'][0]['title'] = 'Editable module name'
        with patch('programme_suitability.pathway_views.published_modules', return_value=(91, self.config)):
            self.assertEqual(request().status_code, 200)
            self.assertFalse(ModuleConfigurationDraft.objects.exists())
            body = {'baseVersion': 91, 'draftUpdatedAt': None, 'programme': pcp(config)}
            result = request(body)
            self.assertEqual(result.status_code, 200, result.content)
            self.assertTrue(json.loads(result.content)['publishable'])
            saved = ModuleConfigurationDraft.objects.get(pk='django:42')
            self.assertEqual(pcp(saved.configuration)['catalogueMatching'], NAME_MATCHING)
            module = pcp(saved.configuration)['pathways'][0]['modules'][0]
            self.assertEqual(module['title'], 'Editable module name')
            self.assertNotIn('catalogueBindings', module)
            self.assertEqual([p for p in saved.configuration['programmes'] if p['id'] != 'PCP_L6'],
                             [p for p in self.config['programmes'] if p['id'] != 'PCP_L6'])
            self.assertEqual(request(body).status_code, 409)
            self.assertEqual(request(body, SimpleNamespace(is_authenticated=True, is_staff=False, is_superuser=False)).status_code, 403)
            self.assertEqual(request({**body, 'baseVersion': 90, 'draftUpdatedAt': saved.updated_at.isoformat()}).status_code, 409)
        self.assertEqual(pcp(self.config)['pathways'][0]['modules'][0]['catalogueBindings'],
                         pcp(choices('apprenticeship', self.source.pk)['configuration'])['pathways'][0]['modules'][0]['catalogueBindings'])

    def test_pathway_change_preserves_unaffected_meetings_and_archives_removed_reviews(self):
        from personal_calendar.service import build, save
        self.save('operational')
        before = build('apprenticeship', self.source.pk)
        chosen = {}
        preserved_id = removed_id = None
        for item in before['requirements']:
            if item['type'] == 'coaching' and not chosen:
                chosen[item['id']] = {'date': next(day for day in item['dates'] if day.endswith('-20')), 'time': '13:00'}
                preserved_id = item['id']
            elif item.get('moduleId') == str(self.modules['planning-control'][0].pk) and removed_id is None:
                chosen[item['id']] = {'date': item['dates'][0], 'time': '14:00'}
                removed_id = item['id']
        self.assertIsNotNone(preserved_id)
        self.assertIsNotNone(removed_id)
        saved = save('apprenticeship', self.source.pk, {'revision': before['revision'], 'contextKey': before['contextKey'],
            'action': 'save', 'monthlyDay': 20, 'monthlyTime': '13:00', 'preferences': chosen}, 'isolated-test')
        original = copy.deepcopy(saved['preferences'])
        self.save('strategic')
        after = build('apprenticeship', self.source.pk)
        self.assertEqual(after['preferences'][preserved_id], original[preserved_id])
        self.assertEqual(after['preferences'][removed_id]['status'], 'superseded')
        self.assertNotIn(removed_id, {e['id'] for e in after['events']})
        self.assertEqual(LearningCalendarRevision.objects.order_by('number').first().preferences, original)
        self.assertEqual(LearningCalendar.objects.count(), 1)
        self.assertEqual(LearningCalendarRevision.objects.count(), 2)

    def test_old_private_draft_can_save_and_reload_without_rebasing_or_publishing(self):
        from .pathway_views import pathway_draft
        from .models import ModuleConfigurationDraft
        from .modules_configuration import legacy_defaults
        old = legacy_defaults()
        old['programmes'][0]['title'] = 'Preserve unrelated unpublished programme edit'
        draft = ModuleConfigurationDraft.objects.create(actor_key='django:42', base_version=8, configuration=old)
        staff = SimpleNamespace(pk=42, is_authenticated=True, is_staff=True, is_superuser=True)
        def call(data=None):
            factory = RequestFactory()
            req = factory.get('/') if data is None else factory.put('/', json.dumps(data), content_type='application/json')
            req.user, req.login_account, req._dont_enforce_csrf_checks = staff, None, True
            return pathway_draft(req, self.programme.pk)
        published = copy.deepcopy(self.config)
        with patch('programme_suitability.pathway_views.published_modules', return_value=(91, published)):
            loaded = json.loads(call().content)
            self.assertTrue(loaded['publicationReviewRequired'])
            incoming = pcp(loaded['configuration'])
            incoming['pathways'][0]['modules'][0]['title'] = 'New staff edit retained'
            payload = {'baseVersion': 8, 'draftUpdatedAt': draft.updated_at.isoformat(), 'programme': incoming}
            saved = call(payload)
            self.assertEqual(saved.status_code, 200, saved.content)
            draft.refresh_from_db()
            self.assertEqual(draft.base_version, 8)
            self.assertEqual(draft.configuration['programmes'][0]['title'], old['programmes'][0]['title'])
            self.assertEqual(pcp(draft.configuration)['pathways'][0]['modules'][0]['title'], 'New staff edit retained')
            reloaded = json.loads(call().content)
            self.assertEqual(reloaded['configuration'], draft.configuration)
            self.assertEqual(reloaded['publishedVersion'], 91)
            self.assertFalse(reloaded['publishable'])
            self.assertNotIn('catalogueSnapshot', pcp(draft.configuration))
            self.assertEqual(call(payload).status_code, 409)  # Older browser cannot overwrite the new save.
        self.assertEqual(published, self.config)
        self.row.refresh_from_db()
        self.assertFalse(self.row.modules_selection)

    def test_name_options_are_exact_current_names_from_active_deliveries_only(self):
        from .pathway_catalogue import module_name_options
        module, revision, delivery = self.modules['pmp']
        module.name = 'Exact catalogue module name'
        module.save()
        revision.name = 'Older pinned name must not be offered'
        revision.save()
        unused = CatalogModule.objects.create(programme=self.programme, name='No scheduled delivery', weeks=10)
        CatalogModuleRevision.objects.create(module=unused, number=1, name=unused.name, weeks=10)
        options = module_name_options(sources())
        names = {item['name'] for item in options}
        self.assertIn(module.name, names)
        self.assertNotIn(revision.name, names)
        self.assertNotIn(unused.name, names)
        entry = next(item for item in options if item['name'] == module.name)
        self.assertEqual(entry['cohorts'], [{'id': str(self.cohort.pk), 'name': self.cohort.name, 'groups': [self.group.name]}])
        self.group.archived_at = timezone.now()
        self.group.save()
        self.assertEqual(module_name_options(sources()), [])

    def test_invalid_configuration_or_request_shape_cannot_change_selection(self):
        for extra in ({'configurationVersion': 90}, {'expectedRevision': True}, {'newAssignment': []}):
            self.row.refresh_from_db()
            with self.assertRaises(ChangeError):
                choices('apprenticeship', self.source.pk, {**self.selection(), 'expectedRevision': self.row.modules_revision,
                    'programmeChangeRevision': self.row.revision, **extra})
        self.row.refresh_from_db()
        self.assertFalse(self.row.modules_selection)

    def test_unchanged_ksb_answers_survive_and_affected_answers_remain_in_history(self):
        extra = CatalogKsb.objects.create(programme=self.programme, code='K2', description='PMP knowledge', kind='Knowledge', standard='ST0845', standard_version='1.1')
        _, revision, _ = self.modules['pmp']
        revision.ksbs.append({'id': str(extra.pk), 'mapping_weight': {'mapping_count': 1, 'hard_count': 1, 'hard_weight': '10', 'total_weight': '10'}})
        revision.save()
        # Chartered needs verified coverage as well; this explicit binding is
        # only an isolated fixture, never a proposed live academic mapping.
        _, chartered, _ = self.modules['pmo-office']
        chartered.ksbs.append(copy.deepcopy(revision.ksbs[-1])); chartered.save()
        freeze(self.config)
        self.save('operational')
        self.draft.refresh_from_db()
        values = {key: {'ksbId': key, 'level': 'mastery', 'note': 'Preserve evidence'} for key in ('st0845-v1-1-K1', 'st0845-v1-1-K2')}
        self.draft.wizard_draft['skillsRadar']['assessments'] = copy.deepcopy(values)
        self.draft.save()
        self.save('strategic')
        self.draft.refresh_from_db(); self.row.refresh_from_db()
        self.assertEqual(self.draft.wizard_draft['skillsRadar']['assessments'], {'st0845-v1-1-K2': values['st0845-v1-1-K2']})
        self.assertEqual(self.row.history[-1]['archive']['draft']['skillsRadar']['assessments'], values)

    def test_staff_can_inspect_but_cannot_change_learner_pathway_preferences(self):
        from .pathway_views import pathway_choices
        factory = RequestFactory()
        user = SimpleNamespace(pk=42, is_authenticated=True, is_staff=True, is_superuser=True, get_username=lambda: 'isolated-staff')
        for method in ('GET', 'PUT'):
            req = factory.get('/') if method == 'GET' else factory.put('/', '{}', content_type='application/json')
            req.user, req.login_account, req._dont_enforce_csrf_checks = user, None, True
            response = pathway_choices(req, kind='apprenticeship', learner_id=self.source.pk)
            self.assertEqual(response.status_code, 200 if method == 'GET' else 403)
            if method == 'GET': self.assertFalse(json.loads(response.content)['editable'])


def use_name_matching(case):
    """Isolated name-based published configuration; no live data or publication."""
    config = name_configuration(case.config)
    renamed = set()
    for path in pcp(config)['pathways']:
        for item in available_modules(path['modules']):
            if item['id'] in renamed:
                continue
            local, revision, _ = case.modules[item['id']]
            local.name = item['title']
            local.save(update_fields=['name'])
            renamed.add(item['id'])
    freeze(config)
    # The publication test patch holds this same configuration object.
    case.config.clear()
    case.config.update(config)


class CohortNamePathwayTests(TestCase):
    databases = {'default', 'enrolment'}
    selection = PathwayTests.selection
    save = PathwayTests.save

    def setUp(self):
        PathwayTests.setUp(self)
        use_name_matching(self)

    test_all_paths_scope_radar_modules_and_sessions = PathwayTests.test_selected_ids_not_names_drive_radar_modules_and_calendar
    test_changed_preferences_keep_valid_and_archive_affected = PathwayTests.test_pathway_change_preserves_unaffected_meetings_and_archives_removed_reviews
    test_persistence_and_repeat_save = PathwayTests.test_archive_persistence_stale_request_and_unchanged_answers
    test_locked_reports_remain_protected = PathwayTests.test_unpublished_configuration_and_finalised_evidence_fail_closed

    def test_names_ignore_case_spaces_and_unicode_formatting_only(self):
        module, _, _ = self.modules['pmp']
        module.name = '  PROJECT   MANAGEMENT\u00a0PROFESSIONAL (PMP)  '
        module.save()
        self.save()
        self.row.refresh_from_db()
        saved = pcp(self.row.modules_configuration)
        self.assertEqual(saved['pathways'][0]['modules'][0]['catalogueBindings'][0]['moduleId'], str(module.pk))
        self.assertEqual(saved['cohortCoverage']['operational:pmp'], [str(self.ksb.pk)])
        self.assertEqual(saved['catalogueSnapshot'], pcp(self.config)['catalogueSnapshot'])
        self.assertNotIn('catalogueBindings', pcp(self.config)['pathways'][0]['modules'][0])

    def test_missing_and_ambiguous_names_leave_existing_preferences_intact(self):
        self.save('strategic')
        self.row.refresh_from_db()
        before = (copy.deepcopy(self.row.modules_selection), copy.deepcopy(self.row.history))
        module, revision, _ = self.modules['planning-control']
        original = module.name
        module.name = 'A similar title is not a match'
        module.save()
        with self.assertRaisesMessage(ConfigurationError, 'No module with this name'):
            self.save('operational')
        module.name = original
        module.save()
        duplicate = CatalogModule.objects.create(programme=self.programme, name=original, weeks=20)
        duplicate_revision = CatalogModuleRevision.objects.create(module=duplicate, number=1, name=original, weeks=20, ksbs=revision.ksbs)
        CatalogDelivery.objects.create(group=self.group, module=duplicate, module_revision=duplicate_revision, start_date=date(2027, 2, 1))
        with self.assertRaisesMessage(ConfigurationError, 'More than one matching module delivery'):
            self.save('operational')
        self.row.refresh_from_db()
        self.assertEqual((self.row.modules_selection, self.row.history), before)

    def test_same_names_resolve_to_the_learners_own_cohort(self):
        other = CatalogCohort.objects.create(programme=self.programme, name='Another cohort', start_date=date(2027, 3, 1), training_end_date=date(2028, 1, 31))
        group = CatalogGroup.objects.create(cohort=other, name='Other reference group', weekday=2, start_time='09:00', end_time='11:00')
        other.reference_group = group
        other.save()
        selected = self.selection()['modulesByPathway']['operational']
        clones = {}
        for key in selected:
            original, original_revision, _ = self.modules[key]
            module = CatalogModule.objects.create(programme=self.programme, name=original.name, weeks=20)
            revision = CatalogModuleRevision.objects.create(module=module, number=1, name=module.name, weeks=20, ksbs=original_revision.ksbs)
            CatalogDelivery.objects.create(group=group, module=module, module_revision=revision, start_date=date(2027, 3, 1))
            clones[key] = str(module.pk)
        self.save()
        self.row.refresh_from_db()
        old = pcp(self.row.modules_configuration)['pathways'][0]['modules'][0]['catalogueBindings'][0]['moduleId']
        self.assertEqual(old, str(self.modules['pmp'][0].pk))
        # Simulate another home placement only in this isolated test. The feature
        # must use it as input; it never assigns or changes cohorts itself.
        self.source.cohort = other.name
        self.source.save()
        self.profile.cohort, self.profile.cohort_id = other.name, str(other.pk)
        self.profile.save()
        self.row.review['programmeAssignment'].update(cohortId=str(other.pk), cohortName=other.name)
        self.row.save()
        self.save()
        self.row.refresh_from_db()
        chosen = available_modules(pcp(self.row.modules_configuration)['pathways'][0]['modules'])
        self.assertEqual({m['id']: m['catalogueBindings'][0]['moduleId'] for m in chosen if m['id'] in selected}, clones)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.cohort_id, str(other.pk))

    def test_unused_optional_names_need_no_cohort_match(self):
        module, _, _ = self.modules['pmi-sp']
        module.name = 'Different source name'
        module.save()
        self.save()
        self.row.refresh_from_db()
        self.assertNotIn('pmi-sp', self.row.modules_selection['modulesByPathway']['operational'])

    def test_duplicate_names_and_changed_rules_cannot_be_published(self):
        for mutation in ('duplicate', 'credits'):
            config = copy.deepcopy(self.config)
            path = pcp(config)['pathways'][0]
            if mutation == 'duplicate': path['modules'][1]['title'] = '  ' + path['modules'][0]['title'].upper()
            else: path['modules'][0]['credits'] = 3
            with self.assertRaises(ConfigurationError): freeze(config)

    def test_matching_does_not_approve_alternative_academic_equivalence(self):
        from .pathway_catalogue import scope_proposal
        self.save()
        self.row.refresh_from_db()
        module, revision, delivery = self.modules['pmp']
        home = {'id': str(delivery.pk), 'home': True, 'moduleId': str(module.pk), 'revisionId': str(revision.pk)}
        alternative = {'id': 'alternative', 'moduleId': 'different-module', 'revisionId': 'other-revision',
                       'home': False, 'requiredModuleId': str(module.pk), 'academicModuleId': None, 'equivalence': 'unverified'}
        result = scope_proposal(self.row, {'modules': [{'id': str(module.pk)}], 'offerings': [home, alternative], 'alternativeModules': []})
        self.assertEqual(result['offerings'][1], alternative)

    def test_added_optional_and_reordered_modules_save_reload_and_match(self):
        from .pathway_views import pathway_draft
        from .models import ModuleConfigurationDraft
        config = copy.deepcopy(self.config)
        path = pcp(config)['pathways'][0]
        added = {**copy.deepcopy(path['modules'][-1]), 'id': 'module-extra', 'title': 'Additional cohort module', 'order': 0}
        path['modules'] = [added, *reversed(path['modules'])]
        for index, module in enumerate(path['modules']): module['order'] = index
        staff = SimpleNamespace(pk=42, is_authenticated=True, is_staff=True, is_superuser=True)
        def request(data=None):
            factory = RequestFactory()
            req = factory.get('/') if data is None else factory.put('/', json.dumps(data), content_type='application/json')
            req.user, req.login_account, req._dont_enforce_csrf_checks = staff, None, True
            return pathway_draft(req, self.programme.pk)
        with patch('programme_suitability.pathway_views.published_modules', return_value=(91, self.config)):
            response = request({'programme': pcp(config), 'baseVersion': 91, 'draftUpdatedAt': None})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertTrue(json.loads(response.content)['publishable'])
            reloaded = json.loads(request().content)['configuration']
        self.assertEqual(pcp(reloaded)['pathways'][0]['modules'], pcp(whole_pathway_configuration(config))['pathways'][0]['modules'])
        self.assertEqual(pcp(reloaded)['pathways'][1:], pcp(whole_pathway_configuration(self.config))['pathways'][1:])
        self.assertEqual(ModuleConfigurationDraft.objects.count(), 1)
        # Publish only to an isolated fixture and resolve the added option by name.
        local = CatalogModule.objects.create(programme=self.programme, name=added['title'], weeks=20)
        revision = CatalogModuleRevision.objects.create(module=local, number=1, name=local.name, weeks=20, ksbs=self.modules['pmi-sp'][1].ksbs)
        CatalogDelivery.objects.create(group=self.group, module=local, module_revision=revision, start_date=date(2027, 2, 1))
        freeze(reloaded)
        self.config.clear(); self.config.update(reloaded)
        self.save()
        self.row.refresh_from_db()
        first = pcp(self.row.modules_configuration)['pathways'][0]['modules'][0]
        self.assertEqual(first['catalogueBindings'], [{'moduleId': str(local.pk), 'revisionId': str(revision.pk)}])
        self.assertEqual(sum(m['credits'] for m in available_modules(pcp(self.config)['pathways'][0]['modules'])
            if m['id'] in self.row.modules_selection['modulesByPathway']['operational']), 8)

    def test_added_options_cannot_change_required_modules_or_rules(self):
        for mutation in ('mandatory', 'zero_credit', 'missing_existing', 'optional_count', 'disable_selection'):
            config = copy.deepcopy(self.config)
            path = pcp(config)['pathways'][0]
            added = {**copy.deepcopy(path['modules'][-1]), 'id': 'extra', 'title': 'Additional module'}
            path['modules'].append(added)
            if mutation == 'mandatory': added['isMandatory'] = True
            if mutation == 'zero_credit': added['credits'] = 0
            if mutation == 'missing_existing': path['modules'].pop(0)
            if mutation == 'optional_count': path['requiredOptionalModulesCount'] = 1
            if mutation == 'disable_selection': path['allowModuleSelection'] = False
            with self.subTest(mutation=mutation), self.assertRaises(ConfigurationError): freeze(config)


class WholePathwayTests(TestCase):
    databases = {'default', 'enrolment'}
    selection = PathwayTests.selection
    save = PathwayTests.save

    def setUp(self):
        PathwayTests.setUp(self)
        use_name_matching(self)
        self.historical_config = copy.deepcopy(self.config)
        whole = whole_pathway_configuration(self.config)
        # The isolated fixture reuses the same module ID across paths. Use its
        # exact current catalogue name for every occurrence, including EVM.
        for path in pcp(whole)['pathways']:
            for item in available_modules(path['modules']):
                item['title'] = self.modules[item['id']][0].name
        freeze(whole)
        self.config.clear(); self.config.update(whole)

    test_radar_modules_and_calendar_follow_complete_path = PathwayTests.test_selected_ids_not_names_drive_radar_modules_and_calendar
    test_preferences_and_history_are_reconciled = PathwayTests.test_pathway_change_preserves_unaffected_meetings_and_archives_removed_reviews
    test_locked_reports_and_unpublished_data_stay_protected = PathwayTests.test_unpublished_configuration_and_finalised_evidence_fail_closed
    test_repeated_save_and_reload = PathwayTests.test_archive_persistence_stale_request_and_unchanged_answers

    def test_all_visible_modules_are_required_without_six_credit_limit(self):
        self.assertEqual(validate(self.config, publishing=True), self.config)
        for path in pcp(self.config)['pathways']:
            choice = validate_snapshot_choices(self.selection(path['id']), 91, self.config, complete=True)
            self.assertEqual(set(choice['modulesByPathway'][path['id']]), {m['id'] for m in available_modules(path['modules'])})
            self.assertEqual(path['targetCredits'], 7)
            self.assertEqual(path['requiredOptionalModulesCount'], 0)
            self.assertFalse(path['allowModuleSelection'])
            choice['modulesByPathway'][path['id']].pop()
            restored = validate_snapshot_choices(choice, 91, self.config, complete=True)
            self.assertEqual(set(restored['modulesByPathway'][path['id']]), {m['id'] for m in available_modules(path['modules'])})

    def test_optional_or_hidden_leaf_cannot_bypass_complete_path(self):
        for field in ('isMandatory', 'selectable'):
            candidate = copy.deepcopy(self.config)
            item = pcp(candidate)['pathways'][0]['modules'][0]
            item['isMandatory'] = False
            item[field] = False
            with self.subTest(field=field), self.assertRaises(ConfigurationError):
                validate(candidate, publishing=True)

    def test_old_pinned_configuration_keeps_its_original_rules(self):
        original = copy.deepcopy(self.historical_config)
        path = pcp(original)['pathways'][0]
        ids = [m['id'] for m in available_modules(path['modules']) if m['isMandatory'] or m['id'] in ('planning-control', 'earned-value')]
        selection = {**self.selection(), 'modulesByPathway': {'operational': ids}}
        self.row.modules_configuration = original
        self.row.modules_configuration_version = 88
        self.row.modules_selection = {**selection, 'configurationVersion': 88}
        self.row.save()
        loaded = choices('apprenticeship', self.source.pk)
        self.assertEqual(loaded['configuration'], original)
        self.assertNotIn('pathwaySelectionMode', pcp(original))
        self.assertEqual(path['targetCredits'], 6)
        self.assertEqual(self.historical_config, original)

    def test_builder_preserves_historical_global_draft_without_automatic_conversion(self):
        from .models import ModuleConfigurationDraft
        from .modules_views import modules_draft
        from .pathway_views import pathway_draft
        draft = copy.deepcopy(self.historical_config)
        chartered = pcp(draft)['pathways'][2]
        group = chartered['modules'][0]
        group['active'] = False
        custom = [{**m, 'id': f'new-{i}', 'title': f'Saved exact name {i}', 'isMandatory': False, 'order': i + 4}
                  for i, m in enumerate(group['items'])]
        chartered['modules'].extend(custom)
        ModuleConfigurationDraft.objects.create(actor_key='django:42', base_version=8, configuration=draft)
        staff = SimpleNamespace(pk=42, is_authenticated=True, is_staff=True, is_superuser=True)
        def req():
            value = RequestFactory().get('/')
            value.user, value.login_account = staff, None
            return value
        with patch('programme_suitability.pathway_views.published_modules', return_value=(91, self.config)):
            builder = json.loads(modules_draft(req()).content)['configuration']
            structure = json.loads(pathway_draft(req(), self.programme.pk).content)['configuration']
        self.assertEqual(builder, draft)
        self.assertNotEqual(builder, structure)
        self.assertEqual(pcp(builder)['pathways'][2]['modules'][0], group)
        self.assertEqual([m['id'] for m in available_modules(pcp(builder)['pathways'][2]['modules'])][-4:], [m['id'] for m in custom])
        self.assertTrue(all(not m['isMandatory'] for m in available_modules(pcp(builder)['pathways'][2]['modules']) if m['id'].startswith('new-')))
        self.assertEqual(builder['programmes'][:3], draft['programmes'][:3])
        self.assertEqual(ModuleConfigurationDraft.objects.get(pk='django:42').configuration, draft)
        self.assertEqual(ModuleConfigurationDraft.objects.get(pk='django:42').base_version, 8)
