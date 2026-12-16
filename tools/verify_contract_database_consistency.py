"""Contract database guard, signing and rollback regression on local PostgreSQL.

Run with backend/.venv/Scripts/python.exe tools/verify_contract_database_consistency.py.
Uses the existing private/local-postgres.json credential file and loopback test
cluster at port 55439. Creates and drops only a uniquely named disposable test
database after verifying its data directory. No dotenv, shared database, email
or external network operations. All people and contractual terms are fictional.
"""
from pathlib import Path
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
import json,os,sys,uuid,socket,hashlib,time
from copy import deepcopy
import psycopg
from psycopg import sql
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/contract-database-consistency'
OUT.mkdir(exist_ok=True)
creds=json.loads((ROOT/'private/local-postgres.json').read_text(encoding='utf-8'))
config=dict(host='127.0.0.1',port=55439,user='enrollment_test_owner',password=creds['password'])
name='contract_signing_'+uuid.uuid4().hex
with psycopg.connect(**config,dbname='postgres',autocommit=True) as admin:
    assert Path(admin.execute('SHOW data_directory').fetchone()[0]).resolve()==(ROOT/'private/postgres-data').resolve()
    admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
try:
    with psycopg.connect(**config,dbname=name,autocommit=True) as db:
        db.execute('CREATE SCHEMA enrolment; CREATE SCHEMA login')
    sys.path.insert(0,str(ROOT/'backend'))
    os.environ.update(DJANGO_SETTINGS_MODULE='enrollment_service.settings_test',CURRICULUM_WARM='0',ENGLAND_HOLIDAY_AUTO_SYNC='0',CHAT_DEMO_BOOTSTRAP_ENABLED='0',CONTRACT_STANDARD_RUNTIME_ENABLED='0')
    from django.conf import settings
    cfg=dict(ENGINE='django.db.backends.postgresql',HOST=config['host'],PORT=config['port'],USER=config['user'],PASSWORD=config['password'],NAME=name,OPTIONS={'options':'-c lock_timeout=5000 -c statement_timeout=20000'})
    os.environ['PGPORT']=str(config['port']);os.environ.pop('PGSERVICE',None)
    settings.DATABASES={'default':dict(cfg),'enrolment':{**cfg,'PORT':''}};settings.DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter']
    import django;django.setup()
    from enrolment_api.contracts.test_phase8 import fictional_content
    from enrolment_api.document_templates.registry import digest
    content=fictional_content()
    published={'id':str(uuid.uuid4()),'template_id':'contract-of-services',
        'document_key':'contract-of-services','number':1,'content':content,
        'content_hash':digest(content),'published_at':'2026-01-01T00:00:00Z',
        'published_by':'FICTIONAL LOCAL TEST','approval_note':'Fictional local fixture only',
        'source_draft_snapshot_id':None}
    from django.db import connections
    from learner_api.models import Organisation, OrganisationContact, EnrolmentUser
    from login.models import LoginAccount
    from django.db.models.signals import post_save, pre_save
    # Only generic audit receivers are outside this minimal fixture; explicit contract audit stays real.
    post_save.receivers=[]; pre_save.receivers=[]
    with connections['enrolment'].schema_editor() as editor:
        for model in (Organisation, OrganisationContact, EnrolmentUser, LoginAccount): editor.create_model(model)
    with psycopg.connect(**config,dbname=name,autocommit=True) as db:
        db.execute((ROOT/'backend/enrolment_api/document_templates/schema.sql').read_text(encoding='utf-8'))
        db.execute('ALTER TABLE enrolment."Document_Template_Versions" ADD source_draft_snapshot_id uuid')
        db.execute((ROOT/'backend/enrolment_api/contracts/schema.sql').read_text(encoding='utf-8'))
        db.execute('INSERT INTO enrolment."Document_Template_Versions" (id,template_id,document_key,number,content,content_hash,published_at,published_by,approval_note,source_draft_snapshot_id) VALUES(%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s)',[published[key] if key!='content' else json.dumps(published[key]) for key in ('id','template_id','document_key','number','content','content_hash','published_at','published_by','approval_note','source_draft_snapshot_id')])
    Organisation.objects.using('enrolment').bulk_create([Organisation(id=20,name='Fictional Ltd')])
    EnrolmentUser.all_learners.using('enrolment').bulk_create([EnrolmentUser(id=i,username='Example Learner',email=f'learner{i}@example.test',organisation_id=20) for i in (41,42)])
    from django.db import connections,transaction,DatabaseError
    from django.test import RequestFactory
    from django.core import signing
    from django.middleware.csrf import _get_new_csrf_string
    from django.utils import timezone
    from enrolment_api.contracts import http_api as base,phase8_api as api,invitation_workflow as flow,services,template
    from enrolment_api.contracts.form_layout import validate_layout
    from enrolment_api.contracts.models import Contract,ContractScope,ContractInvitation,ContractEvent,ContractCorrection,ContractSignature,ManagerAssignment,EmployerMembership
    from enrolment_api.document_templates.models import TemplateVersion,IssuedTemplate,RenderHistory
    version=TemplateVersion.objects.using('enrolment').get(pk=published['id'])
    approved=template.approved_terms(version);layout=validate_layout(version.content['formLayout'])
    answers={'organisation':{'name':'Fictional Ltd','address_1':'1 Example Street','city':'London','postcode':'E1 1AA','size':12,'levy_status':'Non levy','agreement_type':'fixed','agreement_expires_at':'2028-11-30'},
        'representative':{'name':'Example Rep','email':'rep@example.test','phone':'020 7000 0200','position':'Director','authority_declared':True},
        'learner':{'name':'Example Learner','email':'learner@example.test','phone':'07700 900123'},
        'programme':{'programme_ref':'MM_L6','title':'Marketing Manager Level 6','level':6,'planned_start_date':'2027-02-01','planned_end_date':'2028-11-30','duration_months':22,'total_cost':'9000','schedule':{'id':'fictional','name':'February 2027','modules':[{'id':'fictional-module','title':'Example Marketing Module','description':'Synthetic curriculum projection.','weeks':12}]},'standard_sequence_shared':True,'accepted':True},
        'funding':{'option':'non_levy','eligibility_confirmed':True},'functional_skills':{'opt_in':False},
        'line_manager':{'same_as_representative':False,'first_name':'Example','surname':'Manager','name':'Example Manager','email':'manager@example.test','phone':'07700 900124','confirmed':True},
        'declarations':{'accuracy':True,'employer':True,'terms_accepted':True,'terms_version':approved['terms_version'],'wage_compliance':True,'marketing_consent':False,'logo_consent':False,**{f'terms_part_{i}_accepted':True for i in range(1,6)}}}
    source={'fields':{path:{'value':answers[path.split('.')[0]][path.split('.')[1]],'source_entity':'fictional','source_record_id':'41'} for path in ('organisation.name','learner.name','programme.title')},
        'section_confirmations':{'employer':{},'learner':{},'programme':{}},'representative_progress':{'lastSection':6,'maxReached':6,'correctionDrafts':{}}}
    def make_contract(learner_id):
        contract=Contract.objects.using('enrolment').create(organisation_id=20,status='invited',template_version_id=version.pk,provider_signature_required=version.content['signatureRequirements']['provider'],draft_answers=answers,draft_source=source)
        scope=ContractScope.objects.using('enrolment').create(contract=contract,learner_id=learner_id,programme_source='fictional',programme_ref='MM_L6')
        now=timezone.now()
        invitation=ContractInvitation.objects.using('enrolment').create(contract=contract,scope=scope,recipient_email=answers['representative']['email'],token_hash=uuid.uuid4().hex+uuid.uuid4().hex,email_verified_at=now,expires_at=now+timedelta(days=1))
        session=signing.dumps({'invitation':str(invitation.pk),'contract':str(contract.pk),'verified_at':now.isoformat(),'generation':invitation.token_hash},salt=flow.SESSION_SALT,compress=True)
        return contract,invitation,session


    from enrolment_api.contracts.test_phase8 import drawn_signature
    from enrolment_api.contracts.domain import ContractConflict
    out=ROOT/'private/contract-database-consistency'
    services.assert_single_database()
    for alias in ('default','enrolment'):
        with connections[alias].cursor() as cursor:
            cursor.execute('SELECT inet_server_port()');assert cursor.fetchone()[0]==55439
    contract,invite,session=make_contract(41)
    contract=services.record_terms_acceptance(contract.pk,invitation_id=invite.pk,expected_revision=1)
    csrf_token=_get_new_csrf_string()
    def request(handler,data=None,token=session):
        req=RequestFactory().post('/enrolment_api/contracts/external/sign/',json.dumps(data or {}),content_type='application/json',HTTP_X_CSRFTOKEN=csrf_token)
        req.COOKIES[base.COOKIE]=token;req.COOKIES[settings.CSRF_COOKIE_NAME]=csrf_token
        return handler(req)
    connect=socket.socket.connect
    def local_only(sock,address):
        assert address[0] in ('127.0.0.1','::1') and address[1]==55439,'External transport forbidden'
        return connect(sock,address)
    with ExitStack() as stack:
        stack.enter_context(patch('socket.socket.connect',local_only))
        stack.enter_context(patch('login.email_azure.send_mail',side_effect=AssertionError('No real mail')))
        stack.enter_context(patch.object(base,'runtime_database',return_value=True))
        stack.enter_context(patch.object(api,'enabled',return_value=True))
        stack.enter_context(patch.dict(os.environ,{'CONTRACT_PHASE8_ACTIVATION_DELIVERY_ENABLED':'0'}))
        issued=request(api.external_issue,{'revision':contract.revision});assert issued.status_code==201,issued.content
        contract.refresh_from_db();issue,original,digest=api.phase8.issued_artifact(contract)
        payload={'issueId':str(issue.pk),'sha256':digest,'termsVersion':approved['terms_version'],
            'signerName':'Example Rep','signature':drawn_signature(),'acceptedTerms':True,'authorityDeclared':True,'signatureMethod':'drawn'}
        assert ContractEvent.objects.using('enrolment').filter(contract=contract,event_type__in=['document_opened','document_reviewed']).count()==0
        for change in ({'acceptedTerms':False},{'authorityDeclared':False},{'sha256':'0'*64},{'issueId':str(uuid.uuid4())}):
            response=request(api.external_sign,{**payload,**change});assert response.status_code==409,(response.status_code,response.content)
            assert ContractSignature.objects.using('enrolment').count()==0
        assert request(api.external_sign,payload,token='invalid-cookie').status_code==401
        signed=request(api.external_sign,payload);assert signed.status_code==201,(signed.status_code,signed.content)
        result=json.loads(signed.content);contract.refresh_from_db()
        assert result['status']=='awaiting_provider_signature'
        assert ContractSignature.objects.using('enrolment').filter(contract=contract).count()==1
        assert ContractEvent.objects.using('enrolment').filter(contract=contract,event_type__in=['document_opened','document_reviewed']).count()==0
        assert api.phase8.issued_artifact(contract)[1:]==(original,digest)
        signed_raw,signed_hash=api.phase8.employer_signed_artifact(contract)
        assert signed_raw.startswith(b'%PDF-') and hashlib.sha256(signed_raw).hexdigest()==signed_hash
        assert contract.draft_answers==answers
        assert request(api.external_sign,payload).status_code==401
        assert ContractSignature.objects.using('enrolment').count()==1
        assert RenderHistory.objects.using('enrolment').filter(issue=issue,payload__kind='employer_signed_pdf').count()==1
        # Fail after real signature, provisioning and signed-PDF writes, then verify
        # the unchanged enrolment transaction rolls every write back together.
        answers=deepcopy(answers)
        answers['representative']['email']='rep2@example.test'
        answers['line_manager']['email']='manager2@example.test'
        rollback_contract,rollback_invite,rollback_session=make_contract(42)
        rollback_contract=services.record_terms_acceptance(rollback_contract.pk,invitation_id=rollback_invite.pk,expected_revision=1)
        response=request(api.external_issue,{'revision':rollback_contract.revision},token=rollback_session)
        assert response.status_code==201,response.content
        rollback_contract.refresh_from_db(using='enrolment')
        rollback_issue,rollback_unsigned,rollback_hash=api.phase8.issued_artifact(rollback_contract)
        rollback_payload={**payload,'issueId':str(rollback_issue.pk),'sha256':rollback_hash}
        def counts():
            return {m.__name__:m.objects.using('enrolment').count() for m in
                (OrganisationContact,LoginAccount,ManagerAssignment,EmployerMembership,ContractSignature,ContractEvent,RenderHistory)}
        before=counts(); seen={}
        persist=api.phase8.persist_employer_signed_pdf
        def persist_then_fail(contract_id):
            value=persist(contract_id)
            assert connections['enrolment'].in_atomic_block
            assert ContractSignature.objects.using('enrolment').filter(contract_id=contract_id).count()==1
            assert RenderHistory.objects.using('enrolment').filter(issue=rollback_issue,payload__kind='employer_signed_pdf').count()==1
            assert LoginAccount.objects.using('enrolment').filter(email='manager2@example.test').exists()
            assert not LoginAccount.objects.using('default').filter(email='manager2@example.test').exists()
            seen['allUncommittedWritesVisibleInsideEnrolmentTransaction']=True
            raise RuntimeError('Fictional failure after signed PDF persistence')
        with patch.object(api.phase8,'persist_employer_signed_pdf',side_effect=persist_then_fail):
            try: request(api.external_sign,rollback_payload,token=rollback_session)
            except RuntimeError as exc: assert str(exc)=='Fictional failure after signed PDF persistence'
            else: raise AssertionError('Expected rollback failure')
        assert seen and counts()==before,(before,counts())
        rollback_contract.refresh_from_db(using='enrolment');rollback_invite.refresh_from_db(using='enrolment')
        assert rollback_contract.status=='awaiting_employer_signature' and rollback_contract.submitted_at is None
        assert rollback_invite.used_at is None
        rollback_learner=EnrolmentUser.all_learners.using('enrolment').get(pk=42)
        assert rollback_learner.line_manager_contact_id is None and rollback_learner.representative_contact_id is None
        assert api.phase8.issued_artifact(rollback_contract)[1:]==(rollback_unsigned,rollback_hash)
        recovered=request(api.external_sign,rollback_payload,token=rollback_session)
        assert recovered.status_code==201,recovered.content
        assert ContractSignature.objects.using('enrolment').filter(contract=rollback_contract).count()==1
        assert RenderHistory.objects.using('enrolment').filter(issue=rollback_issue,payload__kind='employer_signed_pdf').count()==1
        assert ManagerAssignment.objects.using('enrolment').filter(learner_id=42,ended_at__isnull=True).count()==1
        assert LoginAccount.objects.using('enrolment').filter(email='manager2@example.test').count()==1
        assert request(api.external_sign,rollback_payload,token=rollback_session).status_code==401
        rollback_proof={**seen,'signaturePdfManagerAccountMembershipAssignmentAuditAllRolledBack':True,
            'invitationAndUnsignedPdfPreservedAfterFailure':True,'retryAfterRollbackSucceededWithoutDuplicates':True}
        provider=LoginAccount.objects.using('enrolment').create(subject_type='staff',subject_id=99,email='provider@example.test',display_name='Example KBC Signer',role='admin',is_active=True)
        stack.enter_context(patch('enrolment_api.auth._accesses_of',return_value={'enrolment'}))
        try:services.record_provider_signature(contract.pk,account_id=provider.pk,issue_id=issue.pk,signer_name=provider.display_name,
            signature_data=payload['signature'],consent_version=approved['terms_version'],authority_declared=True)
        except ContractConflict as exc:assert 'review the exact issued PDF' in str(exc)
        else:raise AssertionError('Provider review safeguard changed')
        proof={'environment':'disposable local PostgreSQL, full ORM and existing EnrolmentRouter',
            'actualIssueAndSignHttpHandlers':True,'signWithoutOpenOrReviewStatus':signed.status_code,'reviewAndOpenAuditEvents':0,
            'wrongHashBlocked':True,'wrongIssueBlocked':True,'missingDeclarationsBlocked':True,'invalidVerifiedSessionBlocked':True,
            'originalPdfPreserved':True,'originalHash':digest,'signedArtifactChecksumValid':True,'savedAnswersPreserved':True,
            'duplicateSignatureAndArtifactPrevented':True,'providerReviewStillMandatory':True,'realMail':0,'sharedDatabaseWrites':0}
        proof.update({'realPortRepresentations':{'default':55439,'enrolment':'omitted via PGPORT'},'unmockedDatabaseConsistencyGuard':True,'rollback':rollback_proof})
        (out/'postgres-result.json').write_text(json.dumps(proof,indent=2),encoding='utf-8');print(json.dumps(proof))
    connections.close_all()
finally:
    with psycopg.connect(**config,dbname='postgres',autocommit=True) as admin:
        assert Path(admin.execute('SHOW data_directory').fetchone()[0]).resolve()==(ROOT/'private/postgres-data').resolve()
        assert name.startswith('contract_signing_') and name!='neondb'
        admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
