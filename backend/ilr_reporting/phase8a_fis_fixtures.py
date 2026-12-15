"""Export synthetic-only Phase 8A FIS inputs from the disposable PG18 batch.

Negative XML files are deliberate probes, not locally validated submissions.
Their expected rule IDs are hypotheses for independent FIS confirmation.
"""
import copy
import hashlib
import json
import os
import uuid
from pathlib import Path

import django
django.setup()

from django.conf import settings  # noqa: E402
from django.db.models import Count  # noqa: E402
from django.utils import timezone  # noqa: E402
from lxml import etree  # noqa: E402

from learner_api.models import EnrolmentUser  # noqa: E402
from programme_suitability.phase7_models import IlrBatch, IlrBatchMembership, IlrXmlArtifact  # noqa: E402
from .phase6_xml import NAMESPACE, schema_release, serialize_individual  # noqa: E402


ROOT = Path(__file__).resolve().parents[2] / 'docs' / 'ilr-phase8a-fixtures'
NS = {'i': NAMESPACE}


def _one(root, path):
    rows = root.xpath(path, namespaces=NS)
    if not rows:
        raise RuntimeError(f'Fixture source is missing {path}')
    return rows[0]


def _remove(root, path):
    row = _one(root, path)
    row.getparent().remove(row)


def _bytes(root):
    return etree.tostring(root, encoding='UTF-8', xml_declaration=True, pretty_print=True)


def main():
    if settings.SETTINGS_MODULE != 'ilr_reporting.postgres_phase7_settings' or os.environ.get('ILR_DISPOSABLE_POSTGRES_APPROVED') != '1':
        raise RuntimeError('Only the approved disposable settings may export FIS fixtures')
    batch = (IlrBatch.objects.annotate(member_count=Count('memberships'))
             .filter(member_count=2, reason='Synthetic batch test').order_by('-created_at').first())
    if batch is None:
        raise RuntimeError('Verified synthetic two-learner batch is missing')
    members = list(IlrBatchMembership.objects.filter(batch=batch).select_related('profile', 'revision'))
    ids = [row.profile.learner_id for row in members]
    names = list(EnrolmentUser.all_learners.using('enrolment').filter(pk__in=ids).values_list('username', flat=True))
    if len(names) != 2 or not all(name.startswith('Synthetic ') for name in names):
        raise RuntimeError('Refusing to export non-synthetic learner data')
    schema, schema_sha = schema_release()
    batch_bytes = bytes(IlrXmlArtifact.objects.get(batch=batch).xml_bytes)
    if not schema.validate(etree.fromstring(batch_bytes)):
        raise RuntimeError('Stored batch fails pinned XSD')
    first_snapshot = json.loads(members[0].revision.canonical_snapshot)
    individual_bytes, individual_schema_sha = serialize_individual(
        first_snapshot, ukprn=batch.provider.ukprn, prepared_at=timezone.now())
    if schema_sha != individual_schema_sha:
        raise RuntimeError('Individual and batch XSD releases diverged')
    if (ROOT / 'manifest.json').exists():
        raise RuntimeError('Refusing to overwrite the preserved Phase 8A FIS fixtures and manifest')
    ROOT.mkdir(parents=True, exist_ok=True)
    manifest = {'xsd_sha256': schema_sha, 'fis_release': '2627.3 (offline results recorded separately)',
                'inputs': []}

    def save(name, payload, intent):
        valid = schema.validate(etree.fromstring(payload))
        (ROOT / name).write_bytes(payload)
        manifest['inputs'].append({'file': name, 'sha256': hashlib.sha256(payload).hexdigest(),
                                   'bytes': len(payload), 'xsd_valid': valid, 'intent': intent,
                                   'xsd_error': str(schema.error_log[0]) if not valid and schema.error_log else None})

    save('positive-individual.xml', individual_bytes, 'Structurally valid one-learner diagnostic')
    save('positive-batch.xml', batch_bytes, 'Structurally valid two-learner diagnostic with distinct identities')

    def negative(name, intent, mutate):
        root = copy.deepcopy(etree.fromstring(batch_bytes))
        mutate(root)
        save(name, _bytes(root), intent)

    negative('negative-duplicate-uln.xml', 'R_59 duplicate known ULN across learner records',
             lambda root: setattr(_one(root, '/i:Message/i:Learner[2]/i:ULN'), 'text',
                                  _one(root, '/i:Message/i:Learner[1]/i:ULN').text))
    negative('negative-missing-learner-facts.xml',
             'FamilyName_01, GivenNames_01 and DateOfBirth_24 missing for known ULN',
             lambda root: [_remove(root, f'/i:Message/i:Learner[1]/i:{tag}')
                           for tag in ('FamilyName', 'GivenNames', 'DateOfBirth')])
    negative('negative-financial.xml', 'AFinType_10 missing assessment price TNP2/TNP4',
             lambda root: _remove(root, '/i:Message/i:Learner[1]/i:LearningDelivery[1]/i:AppFinRecord[i:AFinCode="2"]'))
    negative('negative-hours.xml', 'HRSAmount_03 planned OTJ hours below minimum',
             lambda root: setattr(_one(root, '/i:Message/i:Learner[1]/i:LearningDelivery[1]/i:HRSRecord/i:HRSAmount'), 'text', '100'))
    negative('negative-learning-date.xml', 'LearnStartDate_05 learning starts before birth',
             lambda root: setattr(_one(root, '/i:Message/i:Learner[1]/i:LearningDelivery[1]/i:LearnStartDate'), 'text', '1990-09-10'))
    negative('negative-learning-aim.xml', 'External LARS lookup: synthetic unknown aim code',
             lambda root: setattr(_one(root, '/i:Message/i:Learner[1]/i:LearningDelivery[2]/i:LearnAimRef'), 'text', 'ZZZZZZZZ'))
    negative('negative-transfer-consistency.xml', 'R_30 programme/component standard mismatch, a transfer continuity probe',
             lambda root: setattr(_one(root, '/i:Message/i:Learner[2]/i:LearningDelivery[2]/i:StdCode'), 'text', '2'))

    def linked_episode(kind):
        snapshot = copy.deepcopy(first_snapshot)
        old = snapshot['episodes'][0]
        old_programme, old_component = old['aims']
        old_programme['completion_status'] = '6' if kind == 'restart' else '3'
        old_programme['actual_end_date'] = '2026-11-30'
        if kind == 'restart':
            old_component['completion_status'] = '6'
            old_component['actual_end_date'] = '2026-11-30'
        new_programme = copy.deepcopy(old_programme)
        new_programme.update(logical_aim_id=str(uuid.uuid4()), swsup_aim_id=str(uuid.uuid4()),
                             aim_seq_number=3, completion_status='1', actual_end_date=None,
                             start_date='2026-12-12', planned_end_date='2027-12-12')
        for record in new_programme['financial_records']:
            record['date'] = '2026-12-12'
        for record in new_programme['fam_records']:
            if record.get('date_from'):
                record['date_from'] = '2026-12-12'
        if kind == 'restart':
            new_programme['fam_records'].append({'id': str(uuid.uuid4()), 'type': 'RES', 'code': '1'})
            new_component = copy.deepcopy(old_component)
            new_component.update(logical_aim_id=str(uuid.uuid4()), swsup_aim_id=str(uuid.uuid4()),
                                 aim_seq_number=4, parent_id=new_programme['logical_aim_id'],
                                 completion_status='1', actual_end_date=None,
                                 start_date='2026-12-12', planned_end_date='2027-12-12')
            new_aims = [new_programme, new_component]
            continuing = []
        else:
            old['aims'] = [old_programme]
            old_component['parent_id'] = new_programme['logical_aim_id']
            new_aims = [new_programme, old_component]
            continuing = [old_component['logical_aim_id']]
        new_episode = {'episode_id': str(uuid.uuid4()), 'episode_number': 2,
                       'restart_of_id': old['episode_id'] if kind == 'restart' else None,
                       'transfer_of_id': old['episode_id'] if kind == 'transfer' else None,
                       'continuing_component_ids': continuing, 'aims': new_aims}
        snapshot['episodes'].append(new_episode)
        payload, _ = serialize_individual(snapshot, ukprn=batch.provider.ukprn,
                                          prepared_at=timezone.now())
        save(f'scenario-{kind}.xml', payload,
             f'Synthetic linked {kind} episode; FIS outcome pending independent validation')

    linked_episode('restart')
    linked_episode('transfer')
    (ROOT / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'count': len(manifest['inputs']), 'xsd_valid': sum(x['xsd_valid'] for x in manifest['inputs']),
                      'xsd_sha256': schema_sha}))


if __name__ == '__main__':
    main()
