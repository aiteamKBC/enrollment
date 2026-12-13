"""Real current learner snapshots through Create, finalise and existing signers."""
import copy
import json
import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from django.db import connection
from django.test import TestCase, override_settings
from curriculum_api.models import ModuleAuthoringKsbMapping
from . import test_binding_audit as fixtures, test_blank_documents as edits, revisions, revision_views as views, service
from .models import LearnerDocumentRevision as Revision
from .registry import seed, seeds, TemplateError


@override_settings(DOCUMENT_REVISIONS_ENABLED=True)
class LearnerDocumentTests(TestCase):
    databases = {'default', 'enrolment'}
    def setUp(self):
        fixtures.LearnerBindingAuditTests.setUp(self)
        from django.utils import timezone
        from learner_api.models import LearnerProfile
        from programme_suitability.models import Assessment
        from programme_suitability.programme_identity import CURRICULUM_PROGRAMME_IDS
        from enrolment_api.models import ExtendedIlr
        from enrolment_api.skills_radar.catalogue import initial
        # These source/version tests represent existing confirmed legacy learners.
        # Supply their real persisted placement/selection and LMS read fixtures;
        # do not mock require_ready, approval, issuance or signature checks.
        for learner, tag, code in zip(self.people, ('A','B'), ('ME_L4','APM_L4')):
            learner.organisation_id=fixtures.OrganisationContact.objects.get(pk=learner.line_manager_contact_id).organisation_id
            pid=CURRICULUM_PROGRAMME_IDS[code];cid=tag+'-cohort';gid=tag+'-group';mid=tag+'-module'
            academic=tag+'-academic'
            start='2030-05-06' if tag=='A' else '2031-07-08'
            end='2030-06-30' if tag=='A' else '2031-08-31'
            learner.learning_plan=[{'moduleId':mid,'lmsOfferingId':mid,'academicModuleId':academic,
                'moduleTitle':f'AUDIT_{tag}_MODULE','programmeId':pid,'cohortId':cid,'cohortName':learner.cohort,
                'groupId':gid,'groupName':learner.group,'hours':3.4,'hoursPending':False,
                'startDate':start,'endDate':end,'assignmentSource':'programme_suitability_fixed'}]
            learner.save(update_fields=['learning_plan','organisation_id'])
            LearnerProfile.objects.create(enrolment_id=learner.pk,full_name=learner.username,email=learner.email,
                programme_id=pid,cohort_id=cid,cohort=learner.cohort,group_id=gid,group_name=learner.group)
            Assessment.objects.create(learner_kind='apprenticeship',learner_id=learner.pk,
                configuration_version=1,configuration={},pathway='marketing' if tag=='A' else 'project',
                modules_configuration_version=1,
                selected_programme=code,selection_confirmed_at=timezone.now(),
                modules_configuration={'programmes':[{'id':code,'modules':[{'id':academic,'title':f'AUDIT_{tag}_MODULE','active':True}]}]},
                review={'programmeAssignment':{'cohortId':cid,'cohortName':learner.cohort}})
            fixtures.ModuleAuthoringModule.objects.filter(pk=mid).update(programme_id=pid,cohort_id=cid,group_id=gid)
            ModuleAuthoringKsbMapping.objects.create(id=tag+'-mapping',module_catalogue_id=mid,
                week_id=tag+'-week',component_id=tag+'-component-0',ksb_code='K1',
                ksb_description='Audited workplace knowledge')
            catalogue=initial(code);record=catalogue['records'][0]
            stored=ExtendedIlr.objects.get(learner_id=learner.pk)
            stored.wizard_draft={'skillsRadar':{'standardId':'','catalogueVersions':{code:catalogue['version']},
                'assessments':{record['id']:{'level':'expert' if tag=='A' else 'rarely','note':f'AUDIT_{tag}_KSB_NOTE'}}}}
            stored.save(update_fields=['wizard_draft'])

        def module_content(mid,pid,cid,gid):
            modules=list(fixtures.ModuleAuthoringModule.objects.filter(pk=mid,programme_id=pid,cohort_id=cid,group_id=gid).values())
            weeks=list(fixtures.ModuleAuthoringWeek.objects.filter(module_catalogue_id=mid).values())
            components=list(fixtures.ModuleAuthoringComponent.objects.filter(module_catalogue_id=mid).values())
            mappings=list(ModuleAuthoringKsbMapping.objects.filter(module_catalogue_id=mid).values())
            return {'modules':modules,'weeks':weeks,'components':components,'ksb_mappings':mappings,
                    'ksb_profiles':[],'ksb_definitions':[],'blockers':[]}
        def cohort_end(learner):
            source=next(person for person in self.people if person.pk==learner.pk)
            return date.fromisoformat(str(source.end_date)),''
        self.stack.enter_context(patch('learner_api.module_activities.get_module_activities',side_effect=module_content))
        # PostgreSQL publication metadata SQL is not SQLite syntax; use the
        # pinned initial catalogue and exercise the actual radar projection.
        self.stack.enter_context(patch('enrolment_api.skills_radar.service.published',return_value=(None,{})))
        self.stack.enter_context(patch('enrolment_api.document_templates.learner_sources.lms_cohort_end',side_effect=cohort_end))
        self.stack.enter_context(patch('learner_api.programme_meetings.read_programme_reviews',return_value={
            'review_templates':[],'review_occurrence_overrides':[],'blockers':[]}))
        self.stack.enter_context(patch('learner_api.training_plan_activities.get_document_week_dates',return_value={'weeks':{},'blockers':[]}))
        self.stack.enter_context(patch('learner_api.training_plan_activities.read_document_review_definitions',return_value={'definitions':{},'blockers':[]}))
    request = fixtures.LearnerBindingAuditTests.request
    payload = fixtures.LearnerBindingAuditTests.payload
    result = fixtures.LearnerBindingAuditTests.payload
    save = fixtures.LearnerBindingAuditTests.save
    publish = fixtures.LearnerBindingAuditTests.publish
    issued = fixtures.LearnerBindingAuditTests.issued
    save_revision = edits.BlankDocumentTests.save_blank
    finalize = edits.BlankDocumentTests.finalize
    learner_request = edits.BlankDocumentTests.learner_request

    @classmethod
    def setUpClass(cls):
        # Reuse the audit's real learner/curriculum fixtures; never the .env DB.
        if connection.vendor != 'sqlite' or connection.settings_dict['NAME'] != ':memory:':
            raise RuntimeError('Learner document tests require isolated SQLite.')
        models = (fixtures.Organisation, fixtures.OrganisationContact,
                  fixtures.WizardPersonalDetails, fixtures.WizardIlrLearnerDetails,
                  fixtures.WizardPlr, fixtures.WizardPlrRecord, fixtures.WizardKsbAssessment,
                  fixtures.WizardSkillsRadar, fixtures.RplReviewDetail, fixtures.ModuleAuthoringModule,
                  fixtures.ModuleAuthoringWeek, fixtures.ModuleAuthoringComponent, ModuleAuthoringKsbMapping)
        with connection.schema_editor() as editor:
            for model in models:
                schema, table = model._meta.db_table.split('"."')
                with connection.cursor() as cursor:
                    cursor.execute(f'SELECT name FROM {schema}.sqlite_master WHERE type=\'table\' AND name=%s', [table])
                    exists = cursor.fetchone()
                if exists:
                    if model is fixtures.ModuleAuthoringModule:
                        # The shared runner starts with a minimal read-only
                        # curriculum table. This fixture also inserts real ORM
                        # authoring records; use the declared model columns.
                        with connection.cursor() as cursor:
                            cursor.execute('PRAGMA curriculum.table_info(modules)')
                            columns = {row[1] for row in cursor.fetchall()}
                            for field in model._meta.local_fields:
                                if field.column not in columns:
                                    cursor.execute(f'ALTER TABLE curriculum.modules ADD COLUMN {connection.ops.quote_name(field.column)} {field.db_type(connection)}')
                    continue
                constrained = [field for field in model._meta.fields if getattr(field, 'db_constraint', False)]
                for field in constrained: field.db_constraint = False
                try: editor.create_model(model)
                finally:
                    for field in constrained: field.db_constraint = True
                editor.deferred_sql.clear()
        with connection.cursor() as cursor:
            cursor.execute('PRAGMA curriculum.table_info(modules)'); columns = {row[1] for row in cursor.fetchall()}
            for name in ('start_date', 'end_date', 'learner_roster_mode'):
                if name not in columns: cursor.execute(f'ALTER TABLE curriculum.modules ADD COLUMN {name} TEXT')
        super().setUpClass()

    def create(self, source, key='training-plan', learner=None, request_id=None, status=201):
        learner = learner or self.learner
        return self.result(self.request(views.start_revision, 'POST', {'sourceId': str(source.pk), 'mode': 'learner',
            'requestId': request_id or str(uuid.uuid4())}, pk=learner.pk, key=key), status)

    def test_create_can_finalize_unchanged_without_reason_and_save_optional_reasons(self):
        for key in ('apprenticeship-agreement', 'ilr', 'training-plan', 'written-agreement'):
            with self.subTest(key=key):
                source, original = self.issued(key, self.learner)
                detail = self.create(source, key)
                final = self.finalize(detail)  # No content edits and no save required.
                self.assertEqual(final['revision']['reason'], '')
                self.assertEqual(final['revision']['signatureMethod'], 'sign-again')
                self.assertFalse(final['revision']['fullySigned'])
                for reason in ('', '   ', 'Optional note for this new document'):
                    detail = self.create(source, key)
                    saved = self.result(self.request(views.revision_detail, 'PUT', {
                        'editVersion': detail['revision']['editVersion'], 'content': detail['preview']['template']['content'],
                        'reason': reason, 'signatureMethod': 'sign-again',
                    }, pk=self.learner.pk, identifier=detail['revision']['id']))
                    final = self.finalize(saved)
                    self.assertEqual(final['revision']['reason'], reason.strip())
                    self.assertTrue(final['revision']['finalizedAt'])
                source.refresh_from_db()
                self.assertEqual(revisions.serialize_source(key, source, self.learner), original)

    def test_edit_still_requires_reason_and_create_still_validates_supplied_reason(self):
        source, _ = self.issued('training-plan', self.learner)
        detail = self.create(source)
        revision = Revision.objects.select_related('issue', 'base').get(pk=detail['revision']['id'])
        for reason in (None, 123, 'x' * 2001):
            with self.subTest(reason_type=type(reason).__name__), self.assertRaises(TemplateError):
                revisions.save(revision, {'editVersion': revision.edit_version, 'content': revision.content,
                    'reason': reason, 'signatureMethod': 'sign-again'}, 'Synthetic Admin')
        # The edit workflow retains its required change explanation.
        revision.changes = {}; revision.reason = ''
        with self.assertRaisesMessage(TemplateError, 'Provide a reason'):
            revisions.save(revision, {'editVersion': revision.edit_version, 'content': revision.content,
                'reason': '', 'signatureMethod': 'sign-again'}, 'Synthetic Admin')
        with self.assertRaisesMessage(TemplateError, 'Provide a reason'):
            revisions.finalize(revision, 'Synthetic Admin')

    def test_all_eight_current_sources_are_scoped_populated_unsigned_and_frozen(self):
        from .preview import learner_data
        for key in seeds()['templates']:
            with self.subTest(key=key):
                source, original = self.issued(key, self.learner)
                self.learner.username = 'AUDIT_A_CURRENT_NAME'; self.learner.learner_start_date = date(2034, 2, 1); self.learner.learner_end_date = date(2036, 2, 1); self.learner.save()
                expected = learner_data(key, self.learner)
                request_id = str(uuid.uuid4()); detail = self.create(source, key, request_id=request_id)
                self.assertEqual(detail['revision']['creationMode'], 'learner')
                self.assertEqual(detail['revision']['number'], 2)
                self.assertEqual(detail['preview']['template']['fields']['learner.fullName'], 'AUDIT_A_CURRENT_NAME')
                self.assertEqual(detail['preview']['template']['fields']['enrolment.startDate'], '2034-02-01')
                self.assertNotIn('AUDIT_B', json.dumps(detail))
                self.assertEqual(detail['revision']['provenance'], {})
                self.assertFalse(detail['revision']['fullySigned']); self.assertTrue(detail['revision']['canDiscard'])
                for role in seed(key)['signatureRoles']:
                    self.assertFalse(detail['preview']['data']['signatures'][role]['signed'])
                    self.assertEqual(detail['preview']['data']['signatures'][role]['name'], '')
                self.assertNotIn(fixtures.MARK, json.dumps(detail))
                if key == 'training-plan':
                    self.assertEqual(detail['preview']['data']['learningPlan'], expected['learningPlan'])
                    self.assertTrue(detail['preview']['data']['learningPlan'])
                if key.startswith('review-'):
                    self.assertEqual(detail['preview']['data']['answers'], expected['answers'])
                    self.assertFalse(detail['preview']['data']['completed'])
                self.assertEqual(self.create(source, key, request_id=request_id)['revision']['id'], detail['revision']['id'])
                saved = self.save_revision(detail)
                self.learner.username = 'Changed AFTER draft'; self.learner.learner_start_date = date(2040, 1, 1); self.learner.save()
                final = self.finalize(saved)
                self.assertEqual(final['preview']['template']['fields'], detail['preview']['template']['fields'])
                signing = revisions.source_record(key, self.learner.pk, Revision.objects.get(pk=final['revision']['id']).signing_source_id)
                if key == 'training-plan': self.assertEqual(signing.learning_plan, expected['learningPlan'])
                if key == 'apprenticeship-agreement': self.assertEqual(signing.apprentice_name, 'AUDIT_A_CURRENT_NAME')
                if key == 'ilr': self.assertEqual(signing.learner_details, expected['learnerDetails'])
                if key == 'written-agreement': self.assertEqual(signing.delivery, expected['delivery'])
                self.assertEqual(final['revision']['status'], 'Available')
                source.refresh_from_db(); self.assertEqual(revisions.serialize_source(key, source, self.learner), original)
                self.result(self.learner_request(views.revision_detail, identifier=final['revision']['id']))

    def test_latest_template_fresh_signing_and_notifications_are_for_the_new_revision_only(self):
        from enrolment_api import pending_signatures
        source, original = self.issued('training-plan', self.learner)
        latest = seed('training-plan'); latest['title'] = 'Latest current-data Training Plan'
        published = self.publish(latest)
        self.learner.onboarding_status = 'Submitted'; self.learner.save()
        detail = self.create(source)
        self.assertEqual(detail['revision']['templateVersionId'], published['id'])
        def pending():
            request = self.factory.get('/'); request.user = SimpleNamespace(is_authenticated=False)
            request.login_account = SimpleNamespace(role='learner', is_active=True, subject_type='learner', subject_id=self.learner.pk)
            return self.result(pending_signatures.pending_signatures(request))
        self.assertFalse(any(row['documentKey'] == 'training-plan' for row in pending()['results']))
        final = self.finalize(self.save_revision(detail))
        notice = next(row for row in pending()['results'] if row['documentKey'] == 'training-plan')
        self.assertEqual(notice['revisionId'], final['revision']['id']); self.assertEqual(notice['templateVersion'], 2)
        for role in ('apprentice', 'employer', 'provider'):
            data = {'party': role, 'name': 'Fresh ' + role, 'signature': fixtures.MARK}
            if role == 'apprentice': signed = self.result(self.learner_request(views.sign_revision, 'POST', data, identifier=final['revision']['id']))
            elif role == 'employer':
                request = self.factory.post('/', data=json.dumps(data), content_type='application/json'); request.user = SimpleNamespace(is_authenticated=False)
                request.login_account = SimpleNamespace(role='employer', is_active=True, subject_id=20); request._dont_enforce_csrf_checks = True
                with patch('enrolment_api.auth._employs', return_value=True): signed = self.result(views.sign_revision(request, pk=self.learner.pk, identifier=final['revision']['id']))
            else: signed = self.result(self.request(views.sign_revision, 'POST', data, pk=self.learner.pk, identifier=final['revision']['id']))
        self.assertEqual(signed['revision']['status'], 'Signed')
        self.assertEqual(signed['preview']['data']['learningPlan'], detail['preview']['data']['learningPlan'])
        source.refresh_from_db(); self.assertEqual(revisions.serialize_source('training-plan', source, self.learner), original)
        self.assertFalse(any(row['documentKey'] == 'training-plan' for row in pending()['results']))

    def test_missing_student_dates_stay_blank_and_do_not_use_cohort_dates(self):
        source, _ = self.issued('apprenticeship-agreement', self.learner)
        self.learner.learner_start_date = None; self.learner.learner_end_date = None; self.learner.save()
        detail = self.create(source, 'apprenticeship-agreement')
        self.assertIsNone(detail['preview']['template']['fields']['enrolment.startDate'])
        self.assertIsNone(detail['preview']['template']['fields']['enrolment.endDate'])
        self.assertEqual([w['code'] for w in detail['preview']['bindingWarnings']], ['missing_date', 'missing_date'])

    def test_pristine_unanswered_draft_is_upgraded_but_saved_work_is_preserved(self):
        source, _ = self.issued('training-plan', self.learner)
        old = self.result(self.request(views.start_revision, 'POST', {'sourceId': str(source.pk), 'mode': 'template', 'requestId': str(uuid.uuid4())}, pk=self.learner.pk, key='training-plan'), 201)
        detail = self.create(source)
        self.assertEqual(detail['revision']['id'], old['revision']['id'])
        self.assertEqual(detail['revision']['editVersion'], 2)
        self.assertTrue(detail['preview']['data']['programme']['apprenticeName'])
        saved = self.save_revision(detail)
        self.create(source, status=409)
        current = self.result(self.request(views.revision_detail, pk=self.learner.pk, identifier=saved['revision']['id']))
        self.assertEqual(current['preview'], saved['preview'])
