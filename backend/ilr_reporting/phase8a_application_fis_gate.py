"""Disposable-only application export rehearsal; never edits generated XML content."""
import copy
import hashlib
import json
import os
import uuid
from datetime import date
from pathlib import Path

import django
django.setup()

from django.test import Client  # noqa: E402
from lxml import etree  # noqa: E402

from enrolment_api.employment_status_history import HISTORY_KEY  # noqa: E402
from enrolment_api.models import ExtendedIlr, WizardIlrLearnerDetails, WizardPersonalDetails, WizardPlr  # noqa: E402
from learner_api.models import EnrolmentUser  # noqa: E402
from programme_suitability.phase7_models import IlrBatchMembership, IlrXmlArtifact  # noqa: E402
from .phase4b_service import open_correction, patch_correction, seal_correction  # noqa: E402
from .phase5_qa import run_validation  # noqa: E402
from .phase6_xml import schema_release  # noqa: E402
from .phase7_postgres_rehearsal import Phase7PostgresRehearsal  # noqa: E402


ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / 'docs' / 'ilr-phase8a-application-artifacts'
PROVIDER_UKPRN = 42897208


def _uln(index):
    valid = []
    for base in range(100000000, 100000100):
        first = f'{base:09d}'
        remainder = sum(int(digit) * weight for digit, weight in zip(first, range(10, 1, -1))) % 11
        if remainder not in (0, 1):
            valid.append(first + str(10 - remainder))
    return valid[index]


def _sha(payload):
    return hashlib.sha256(payload).hexdigest()


def _request(client, method, path, body=None):
    call = getattr(client, method)
    response = call(path, data=json.dumps(body), content_type='application/json') if body else call(path)
    if response.status_code not in (200, 201):
        raise RuntimeError(f'{method.upper()} {path}: {response.status_code} {response.content[:1200]!r}')
    return response


def _source_candidate(fixture, name, uln, ni):
    learner, profile, actor = fixture.learner, fixture.profile, fixture.actor
    EnrolmentUser.all_learners.using('enrolment').filter(pk=learner.id).update(
        current_postcode='SW1A 1AA', legal_sex='Female', national_insurance_number=ni,
        date_of_birth='1998-04-05', address_line_1='1 Synthetic Street')
    WizardPersonalDetails.objects.using('enrolment').create(
        learner_kind='apprenticeship', learner_id=learner.id,
        first_name=name, last_name='Synthetic', date_of_birth=date(1998, 4, 5))
    WizardIlrLearnerDetails.objects.using('enrolment').create(
        learner_kind='apprenticeship', learner_id=learner.id,
        ethnicity='31', long_term_disability=False,
        postcode_prior_to_enrolment='SW1A 1AA')
    WizardPlr.objects.using('enrolment').create(
        learner_kind='apprenticeship', learner_id=learner.id, uln=uln)
    ExtendedIlr.objects.using('enrolment').create(
        learner_kind='apprenticeship', learner_id=learner.id,
        wizard_draft={HISTORY_KEY: [{
            'employmentStatus': 'In paid employment',
            'dateStatusApplies': '2026-09-09', 'employmentStartDate': '2026-08-01',
            'workingHoursPerWeek': '35', 'agreementIdentifier': 'SYN123',
            'employerIdentifier': '123456789',
        }]})
    draft = open_correction(profile.id, request_key=uuid.uuid4(), expected_candidate=None,
                            actor=actor, reason='Synthetic authoritative source review')
    snapshot = draft.changes['snapshot']
    assert snapshot['employment_records'][0]['monitoring'] == [
        {'type': 'EII', 'code': '8'}, {'type': 'LOE', 'code': '1'}]
    assert snapshot['learner']['uln'] == uln
    assert snapshot['learner']['given_names'] == name
    snapshot['prior_attainment_records'] = [{
        'id': str(uuid.uuid4()), 'level': '2', 'date_applies': '2026-09-10',
        'evidence': 'Synthetic assessment', 'source': 'staff_confirmed'}]
    for aim in snapshot['episodes'][0]['aims']:
        programme = aim['aim_type'] == '1'
        aim.update(learn_aim_ref='ZPROG001' if programme else 'Z0001946',
                   standard_code='1', planned_end_date='2027-09-01',
                   source_of_funding='105', completion_status='1',
                   delivery_postcode='SW1A 1AA',
                   assessment_organisation='EPA0001' if programme else '')
        aim['fam_records'] = [{'id': str(uuid.uuid4()), 'type': 'SOF', 'code': '105',
                               'evidence': 'Synthetic source'}]
        if programme:
            aim['fam_records'].append({'id': str(uuid.uuid4()), 'type': 'ACT',
                                       'code': '1', 'date_from': '2026-09-10',
                                       'evidence': 'Synthetic contract'})
            aim['hours_records'] = [{'id': str(uuid.uuid4()), 'type': 'HRS',
                                    'code': '1', 'amount': 200,
                                    'evidence': 'Synthetic plan'}]
            aim['financial_records'] = [{
                'id': str(uuid.uuid4()), 'type': 'TNP', 'code': code,
                'date': '2026-09-10', 'amount': amount,
                'evidence': 'Synthetic agreed price'}
                for code, amount in (('1', 10000), ('2', 2000))]
    patched = patch_correction(draft.id, snapshot=snapshot, expected_revision=draft.draft_revision,
                               actor=actor, reason='Synthetic complete reporting facts')
    revision = seal_correction(draft.id, expected_revision=patched.draft_revision,
        expected_candidate=None, reviewed_source_digest=patched.source_digest,
        request_key=uuid.uuid4(), actor=actor, reason='Synthetic source and Admin seal')
    return revision


def _scenario(fixture, prior, kind):
    draft = open_correction(fixture.profile.id, request_key=uuid.uuid4(),
        expected_candidate=prior.id, actor=fixture.actor,
        reason=f'Synthetic {kind} correction evidence')
    snapshot = draft.changes['snapshot']
    old = snapshot['episodes'][0]
    old_programme, old_component = old['aims']
    end = '2026-11-30'
    old_programme.update(completion_status='6' if kind == 'restart' else '3',
                         actual_end_date=end, outcome='3')
    for fam in old_programme['fam_records']:
        if fam['type'] == 'ACT':
            fam['date_to'] = end
    if kind == 'transfer':
        old_programme['withdrawal_reason'] = '40'
        old_programme['hours_records'].append({
            'id': str(uuid.uuid4()), 'type': 'HRS', 'code': '3', 'amount': 50,
            'evidence': 'Synthetic actual hours'})
    else:
        old_component.update(completion_status='6', actual_end_date=end, outcome='3')
    new_programme = copy.deepcopy(old_programme)
    new_programme.update(logical_aim_id='temp:restart-programme' if kind == 'restart' else 'temp:transfer-programme',
        aim_seq_number=0, swsup_aim_id=None, completion_status='1', actual_end_date=None,
        outcome=None, withdrawal_reason=None, start_date='2026-12-12',
        planned_end_date='2027-12-12')
    for group in ('fam_records', 'financial_records', 'hours_records'):
        for record in new_programme[group]:
            record['id'] = str(uuid.uuid4())
    new_programme['hours_records'] = [row for row in new_programme['hours_records'] if row['code'] == '1']
    for record in new_programme['financial_records']:
        record['date'] = '2026-12-12'
    for record in new_programme['fam_records']:
        if record.get('date_from'):
            record['date_from'] = '2026-12-12'
        record.pop('date_to', None)
    if kind == 'restart':
        new_programme['fam_records'].append({'id': str(uuid.uuid4()), 'type': 'RES',
                                             'code': '1', 'evidence': 'Synthetic agreed break'})
        component = copy.deepcopy(old_component)
        component.update(logical_aim_id='temp:restart-component', aim_seq_number=0,
            swsup_aim_id=None, parent_id='temp:restart-programme',
            completion_status='1', actual_end_date=None, outcome=None,
            start_date='2026-12-12', planned_end_date='2027-12-12')
        for group in ('fam_records', 'financial_records', 'hours_records'):
            for record in component.get(group, []):
                record['id'] = str(uuid.uuid4())
        new_aims = [new_programme, component]
        continuing = []
    else:
        old['aims'] = [old_programme]
        old_component['parent_id'] = 'temp:transfer-programme'
        new_aims = [new_programme, old_component]
        continuing = []
    old_id = old['episode_id']
    snapshot['episodes'].append({
        'episode_id': f'temp:{kind}', 'episode_number': 0,
        'restart_of_id': old_id if kind == 'restart' else None,
        'transfer_of_id': old_id if kind == 'transfer' else None,
        'continuing_component_ids': continuing,
        'fields': {'learning_start_date': '2026-12-12'}, 'aims': new_aims,
    })
    patched = patch_correction(draft.id, snapshot=snapshot, expected_revision=draft.draft_revision,
                               actor=fixture.actor, reason=f'Synthetic {kind} whole-learner correction')
    return seal_correction(draft.id, expected_revision=patched.draft_revision,
        expected_candidate=prior.id, reviewed_source_digest=patched.source_digest,
        request_key=uuid.uuid4(), actor=fixture.actor, reason=f'Synthetic {kind} seal')


def _save_artifact(name, original_filename, payload, revision_ids, artifact_sha, extra=None):
    assert _sha(payload) == artifact_sha
    schema, _ = schema_release()
    assert schema.validate(etree.fromstring(payload)), str(schema.error_log)
    directory = DEST / name
    directory.mkdir(parents=True, exist_ok=False)
    original = directory / original_filename
    original.write_bytes(payload)
    compatible = directory / original_filename.removeprefix('DIAGNOSTIC-')
    compatible.write_bytes(payload)
    assert _sha(original.read_bytes()) == _sha(compatible.read_bytes()) == artifact_sha
    return {'name': name, 'original_filename': original.name,
            'fis_filename': compatible.name, 'artifact_sha256': artifact_sha,
            'bytes': len(payload), 'revision_ids': revision_ids,
            'original_path': original.relative_to(ROOT).as_posix(),
            'fis_path': compatible.relative_to(ROOT).as_posix(), **(extra or {})}


def main():
    if os.environ.get('DJANGO_SETTINGS_MODULE') != 'ilr_reporting.postgres_phase7_settings' or os.environ.get('ILR_DISPOSABLE_POSTGRES_APPROVED') != '1':
        raise RuntimeError('Only the approved disposable Phase 7 settings may run this rehearsal')
    Phase7PostgresRehearsal.setUpClass()
    if DEST.exists():
        raise RuntimeError('Refusing to overwrite existing application artifact evidence')
    fixture = Phase7PostgresRehearsal()
    fixture.setUp(provider_ukprn=PROVIDER_UKPRN)
    first = (fixture.learner, fixture.profile, fixture.episode, fixture.programme_aim,
             fixture.component_aim)
    learners = [first]
    for _ in range(3):
        learner, episode, programme, component, profile = fixture._second_learner()
        learners.append((learner, profile, episode, programme, component))
    client = Client()
    prepared = []
    names = ['First', 'Second', 'Restart', 'Transfer']
    for i, (learner, profile, episode, programme, component) in enumerate(learners):
        fixture.learner, fixture.profile = learner, profile
        fixture.episode, fixture.programme_aim, fixture.component_aim = episode, programme, component
        candidate = _source_candidate(fixture, names[i], _uln(i),
                                      f'AB{123456 + i:06d}C')
        if i >= 2:
            candidate = _scenario(fixture, candidate, 'restart' if i == 2 else 'transfer')
        result = run_validation(profile.id, actor=fixture.actor)
        if not result['ready_for_qa']:
            raise RuntimeError(f'{names[i]} local validation blocked: {result["issues"]}')
        prepared.append((learner, profile, candidate))
    DEST.mkdir(parents=True)
    manifest = {'purpose': 'Exact application API downloaded synthetic artifacts; FIS copies change filename only',
                'provider_ukprn': PROVIDER_UKPRN, 'artifacts': [], 'duplicate_uln_blocked': False}
    for index in (0, 2, 3):
        learner, profile, candidate = prepared[index]
        path = f'/enrolment_api/learners/{learner.id}/ilr/reporting-profile/2026-27/diagnostic-xml/'
        response = _request(client, 'post', path, {
            'candidate_id': str(candidate.id), 'candidate_sha256': candidate.snapshot_sha256,
            'reason': 'Synthetic Phase 8A application FIS gate', 'request_key': str(uuid.uuid4())})
        row = response.json()
        download = _request(client, 'get', path + row['event_id'] + '/download/')
        artifact = IlrXmlArtifact.objects.get(diagnostic_event_id=row['event_id'])
        assert bytes(artifact.xml_bytes) == download.content == row['xml'].encode()
        manifest['artifacts'].append(_save_artifact(
            ['individual', None, 'restart', 'transfer'][index], artifact.filename,
            download.content, [str(candidate.id)], artifact.artifact_sha256,
            {'event_id': row['event_id'], 'profile_ids': [str(profile.id)],
             'snapshot_sha256': [candidate.snapshot_sha256],
             'source_digest': [candidate.source_digest], 'api_status': response.status_code}))
    entries = [{'profile_id': str(profile.id), 'candidate_id': str(candidate.id),
                'candidate_sha256': candidate.snapshot_sha256}
               for _, profile, candidate in prepared[:2]]
    batch_body = {'provider_id': str(fixture.provider.id), 'year': '2026-27',
                  'period': 'R05', 'export_type': 'diagnostic_filtered', 'entries': entries,
                  'reason': 'Synthetic Phase 8A application FIS batch',
                  'request_key': str(uuid.uuid4())}
    response = _request(client, 'post', '/enrolment_api/ilr/batches/', batch_body)
    batch = response.json()
    detail = _request(client, 'get', f'/enrolment_api/ilr/batches/{batch["id"]}/').json()
    download = _request(client, 'get', f'/enrolment_api/ilr/batches/{batch["id"]}/download/')
    artifact = IlrXmlArtifact.objects.get(batch_id=batch['id'])
    members = list(IlrBatchMembership.objects.filter(batch_id=batch['id']))
    assert len(members) == 2
    assert {str(row.revision_id) for row in members} == {row['revision_id'] for row in detail['members']}
    assert {str(row.revision_id) for row in members} == {str(candidate.id) for _, _, candidate in prepared[:2]}
    assert bytes(artifact.xml_bytes) == download.content
    manifest['artifacts'].append(_save_artifact(
        'batch', artifact.filename, download.content,
        [row['revision_id'] for row in detail['members']], artifact.artifact_sha256,
        {'batch_id': batch['id'], 'members': detail['members'], 'api_status': response.status_code}))
    # A separately sealed synthetic learner deliberately repeats the first known ULN.
    learner, episode, programme, component, profile = fixture._second_learner()
    fixture.learner, fixture.profile = learner, profile
    fixture.episode, fixture.programme_aim, fixture.component_aim = episode, programme, component
    duplicate = _source_candidate(fixture, 'Duplicate', _uln(0), 'AB123460C')
    validation = run_validation(profile.id, actor=fixture.actor)
    assert validation['ready_for_qa'], validation['issues']
    duplicate_entries = [entries[0], {'profile_id': str(profile.id),
        'candidate_id': str(duplicate.id), 'candidate_sha256': duplicate.snapshot_sha256}]
    blocked = client.post('/enrolment_api/ilr/batches/', data=json.dumps({**batch_body,
        'entries': duplicate_entries, 'request_key': str(uuid.uuid4())}),
        content_type='application/json')
    assert blocked.status_code != 201 and 'R_59' in blocked.content.decode(), blocked.content
    manifest['duplicate_uln_blocked'] = True
    manifest['duplicate_uln_api_status'] = blocked.status_code
    manifest['duplicate_uln_response'] = blocked.json()
    (DEST / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'artifacts': [(row['name'], row['artifact_sha256'], row['revision_ids'])
                                    for row in manifest['artifacts']],
                      'duplicate_uln_status': blocked.status_code}, indent=2))


if __name__ == '__main__':
    main()
