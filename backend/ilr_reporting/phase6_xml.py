"""Deterministic single-learner diagnostic ILR XML from a sealed snapshot.

The January 2026/27 DfE XSD is pinned with its original ZIP. This serializer
does not infer missing learner facts or treat XSD success as FIS acceptance.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from datetime import datetime
from pathlib import Path

from lxml import etree

NAMESPACE = 'ILR/2026-27'
SCHEMA_ZIP = Path(__file__).resolve().parents[2] / 'docs/ilr-reference/2026-27/official-schema.zip'
SCHEMA_ZIP_SHA256 = 'a19e9933b156cc3908f8f3ac224dcfb068e2ff38ce5e336b72d96638e4c77d3a'
SCHEMA_MEMBER = 'ILR-2026-27-schemafile-January.xsd'


class XmlMappingError(ValueError):
    def __init__(self, path: str, message: str):
        self.path = path
        super().__init__(message)


def schema_release() -> tuple[etree.XMLSchema, str]:
    raw = SCHEMA_ZIP.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCHEMA_ZIP_SHA256:
        raise XmlMappingError('schema', 'Pinned official XSD ZIP changed')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if archive.namelist() != [SCHEMA_MEMBER]:
            raise XmlMappingError('schema', 'Pinned official XSD contents changed')
        schema_bytes = archive.read(SCHEMA_MEMBER)
    return etree.XMLSchema(etree.fromstring(schema_bytes)), hashlib.sha256(schema_bytes).hexdigest()


def _node(parent, name: str):
    return etree.SubElement(parent, f'{{{NAMESPACE}}}{name}')


def _value(parent, name: str, value, path: str, *, required=False):
    if value is None or str(value).strip() == '':
        if required:
            raise XmlMappingError(path, f'{name} is required for diagnostic XML')
        return None
    child = _node(parent, name)
    child.text = str(value).strip()
    return child


def _items(parent, rows, entity: str, mapping: tuple[tuple[str, str], ...], path: str):
    if not isinstance(rows, list):
        raise XmlMappingError(path, 'Child records must be a list')
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise XmlMappingError(f'{path}.{index}', 'Child record must be an object')
        entity_node = _node(parent, entity)
        for key, tag in mapping:
            _value(entity_node, tag, row.get(key), f'{path}.{index}.{key}',
                   required=key in {'type', 'code', 'occurrence', 'value',
                                    'dateStatusApplies', 'employmentStatusCode', 'date', 'amount'})


def serialize_individual(snapshot: dict, *, ukprn: int, prepared_at: datetime, serial: int = 1) -> tuple[bytes, str]:
    """Return XSD-valid bytes and pinned XSD digest, or an actionable error."""
    if snapshot.get('collection_year') != '2026-27':
        raise XmlMappingError('collection_year', 'Only the pinned 2026/27 collection is supported')
    if not 10000000 <= int(ukprn) <= 99999999:
        raise XmlMappingError('provider.ukprn', 'An eight-digit UKPRN is required')
    schema, schema_sha = schema_release()
    learner = snapshot.get('learner') or {}
    root = etree.Element(f'{{{NAMESPACE}}}Message', nsmap={None: NAMESPACE})
    header = _node(root, 'Header')
    collection = _node(header, 'CollectionDetails')
    _value(collection, 'Collection', 'ILR', 'header.collection', required=True)
    _value(collection, 'Year', '2627', 'header.year', required=True)
    _value(collection, 'FilePreparationDate', prepared_at.date().isoformat(), 'header.file_preparation_date', required=True)
    source = _node(header, 'Source')
    _value(source, 'ProtectiveMarking', 'OFFICIAL-SENSITIVE-Personal', 'header.protective_marking', required=True)
    _value(source, 'UKPRN', ukprn, 'provider.ukprn', required=True)
    _value(source, 'SoftwareSupplier', 'Own Software', 'header.software_supplier')
    _value(source, 'SoftwarePackage', 'KBC Enrolment ILR', 'header.software_package')
    _value(source, 'Release', 'Phase 7 diagnostic', 'header.software_release')
    if not 1 <= serial <= 99:
        raise XmlMappingError('header.serial_number', 'Serial number must be 01 to 99')
    _value(source, 'SerialNo', f'{serial:02d}', 'header.serial_number', required=True)
    _value(source, 'DateTime', prepared_at.isoformat(timespec='seconds'), 'header.date_time', required=True)
    provider = _node(root, 'LearningProvider')
    _value(provider, 'UKPRN', ukprn, 'provider.ukprn', required=True)
    person = _node(root, 'Learner')
    learner_fields = (
        ('learn_ref_number', 'LearnRefNumber', True),
        ('prev_learn_ref_number', 'PrevLearnRefNumber', False),
        ('prev_ukprn', 'PrevUKPRN', False), ('pm_ukprn', 'PMUKPRN', False),
        ('uln', 'ULN', True), ('family_name', 'FamilyName', False),
        ('given_names', 'GivenNames', False), ('date_of_birth', 'DateOfBirth', False),
        ('ethnicity', 'Ethnicity', True), ('sex', 'Sex', True),
        ('lldd_health_prob', 'LLDDHealthProb', True),
        ('ni_number', 'NINumber', False),
        ('postcode_prior', 'PostcodePrior', True), ('postcode', 'Postcode', True),
        ('address_line_1', 'AddLine1', False), ('address_line_2', 'AddLine2', False),
        ('address_line_3', 'AddLine3', False), ('address_line_4', 'AddLine4', False),
        ('phone_number', 'TelNo', False), ('email', 'Email', False),
    )
    for key, tag, required in learner_fields:
        _value(person, tag, learner.get(key), f'learner.{key}', required=required)
    for index, row in enumerate(snapshot.get('prior_attainment_records') or []):
        prior = _node(person, 'PriorAttain')
        _value(prior, 'PriorLevel', row.get('level'), f'prior_attainment_records.{index}.level', required=True)
        _value(prior, 'DateLevelApp', row.get('date_applies'), f'prior_attainment_records.{index}.date_applies', required=True)
    for index, row in enumerate(snapshot.get('health_records') or []):
        health = _node(person, 'LLDDandHealthProblem')
        _value(health, 'LLDDCat', row.get('code'), f'health_records.{index}.code', required=True)
        _value(health, 'PrimaryLLDD', row.get('primary'), f'health_records.{index}.primary')
    _items(person, snapshot.get('learner_fam_records') or [], 'LearnerFAM',
           (('type', 'LearnFAMType'), ('code', 'LearnFAMCode')), 'learner_fam_records')
    _items(person, snapshot.get('provider_learner_monitoring_records') or [],
           'ProviderSpecLearnerMonitoring',
           (('occurrence', 'ProvSpecLearnMonOccur'), ('value', 'ProvSpecLearnMon')),
           'provider_learner_monitoring_records')
    for index, row in enumerate(snapshot.get('employment_records') or []):
        employment = _node(person, 'LearnerEmploymentStatus')
        _value(employment, 'EmpStat', row.get('employmentStatusCode'),
               f'employment_records.{index}.employmentStatusCode', required=True)
        _value(employment, 'DateEmpStatApp', row.get('dateStatusApplies'),
               f'employment_records.{index}.dateStatusApplies', required=True)
        _value(employment, 'EmpId', row.get('employerIdentifier'), f'employment_records.{index}.employerIdentifier')
        _value(employment, 'AgreemId', row.get('agreementIdentifier') or row.get('agreementId'),
               f'employment_records.{index}.agreementIdentifier')
        _items(employment, row.get('monitoring') or [], 'EmploymentStatusMonitoring',
               (('type', 'ESMType'), ('code', 'ESMCode')), f'employment_records.{index}.monitoring')
    seen_ids, seen_sequences = set(), set()
    episodes = snapshot.get('episodes') or []
    if not episodes:
        raise XmlMappingError('episodes', 'At least one reportable programme episode is required')
    for episode in sorted(episodes, key=lambda value: value['episode_number']):
        for aim in sorted(episode.get('aims') or [], key=lambda value: value['aim_seq_number']):
            identity, sequence = aim.get('logical_aim_id'), aim.get('aim_seq_number')
            if not identity or identity in seen_ids or sequence in seen_sequences:
                raise XmlMappingError('episodes.aims', 'Logical aim identity and sequence must be unique across the learner')
            seen_ids.add(identity)
            seen_sequences.add(sequence)
            path = f'episodes.{episode["episode_number"]}.aims.{sequence}'
            delivery = _node(person, 'LearningDelivery')
            fields = (
                ('learn_aim_ref', 'LearnAimRef', True), ('aim_type', 'AimType', True),
                ('aim_seq_number', 'AimSeqNumber', True), ('start_date', 'LearnStartDate', True),
                ('original_start_date', 'OrigLearnStartDate', False),
                ('planned_end_date', 'LearnPlanEndDate', True), ('funding_model', 'FundModel', True),
                ('programme_type', 'ProgType', False), ('standard_code', 'StdCode', False),
                ('delivery_postcode', 'DelLocPostCode', True),
                ('assessment_organisation', 'EPAOrgID', False),
                ('completion_status', 'CompStatus', True), ('actual_end_date', 'LearnActEndDate', False),
                ('withdrawal_reason', 'WithdrawReason', False), ('outcome', 'Outcome', False),
                ('achievement_date', 'AchDate', False), ('outcome_grade', 'OutGrade', False),
                ('swsup_aim_id', 'SWSupAimId', True),
            )
            for key, tag, required in fields:
                _value(delivery, tag, aim.get(key), f'{path}.{key}', required=required)
            _items(delivery, aim.get('fam_records') or [], 'LearningDeliveryFAM',
                   (('type', 'LearnDelFAMType'), ('code', 'LearnDelFAMCode'),
                    ('date_from', 'LearnDelFAMDateFrom'), ('date_to', 'LearnDelFAMDateTo')),
                   f'{path}.fam_records')
            _items(delivery, aim.get('hours_records') or [], 'HRSRecord',
                   (('type', 'HRSType'), ('code', 'HRSCode'), ('amount', 'HRSAmount')),
                   f'{path}.hours_records')
            _items(delivery, aim.get('financial_records') or [], 'AppFinRecord',
                   (('type', 'AFinType'), ('code', 'AFinCode'), ('date', 'AFinDate'), ('amount', 'AFinAmount')),
                   f'{path}.financial_records')
            _items(delivery, aim.get('provider_monitoring_records') or [],
                   'ProviderSpecDeliveryMonitoring',
                   (('occurrence', 'ProvSpecDelMonOccur'), ('value', 'ProvSpecDelMon')),
                   f'{path}.provider_monitoring_records')
    data = etree.tostring(root, encoding='UTF-8', xml_declaration=True, pretty_print=True)
    document = etree.fromstring(data)
    if not schema.validate(document):
        first = schema.error_log[0]
        raise XmlMappingError(first.path or 'xml', f'Official 2026/27 XSD: {first.message}')
    return data, schema_sha


def diagnostic_filename(ukprn: int, generated_at: datetime, serial: int = 1) -> str:
    if not 1 <= serial <= 99:
        raise XmlMappingError('filename.serial', 'Serial number must be 01 to 99')
    return f'DIAGNOSTIC-ILR-{ukprn:08d}-2627-{generated_at:%Y%m%d-%H%M%S}-{serial:02d}.XML'


def batch_identity_issues(snapshots: list[dict]) -> list[dict]:
    """Cross-learner R_59 and a separate, local NI identity review gate."""
    issues = []
    seen_uln, seen_ni = {}, {}
    for index, snapshot in enumerate(snapshots):
        learner = snapshot.get('learner') or {}
        uln = str(learner.get('uln') or '').strip()
        ni = re.sub(r'\s+', '', str(learner.get('ni_number') or '')).upper()
        for value, seen, path, rule, message in (
                (uln if uln != '9999999999' else '', seen_uln, 'learner.uln', 'R_59',
                 'The batch contains more than one learner with this ULN.'),
                (ni, seen_ni, 'learner.ni_number', None,
                 'National Insurance number appears on multiple learners; resolve the identity conflict.')):
            if not value:
                continue
            if value in seen:
                for affected in (seen[value], index):
                    issues.append({'index': affected, 'path': path, 'official_rule': rule,
                                   'message': message})
            else:
                seen[value] = index
    return issues


def serialize_batch(snapshots: list[dict], *, ukprn: int, prepared_at: datetime, serial: int = 1) -> tuple[bytes, str]:
    """Reuse the individual mapping for every learner, then validate one complete Message."""
    if not snapshots:
        raise XmlMappingError('learners', 'Select at least one eligible learner')
    identity_issues = batch_identity_issues(snapshots)
    if identity_issues:
        issue = identity_issues[0]
        raise XmlMappingError(f"learners.{issue['index']}.{issue['path']}",
                              f"{issue['official_rule'] or 'Identity review'}: {issue['message']}")
    seen_references = set()
    root = None
    schema_sha = ''
    for index, snapshot in enumerate(snapshots):
        if snapshot.get('provider_ukprn') not in (None, ukprn):
            raise XmlMappingError(f'learners.{index}.provider', 'Provider identity differs within batch')
        reference = (snapshot.get('learner') or {}).get('learn_ref_number')
        if not reference or reference in seen_references:
            raise XmlMappingError(f'learners.{index}.reference', 'Duplicate or missing learner reference')
        seen_references.add(reference)
        individual, this_schema_sha = serialize_individual(snapshot, ukprn=ukprn, prepared_at=prepared_at, serial=serial)
        if root is None:
            root = etree.fromstring(individual)
            schema_sha = this_schema_sha
        else:
            other = etree.fromstring(individual)
            root.append(other.find(f'{{{NAMESPACE}}}Learner'))
    data = etree.tostring(root, encoding='UTF-8', xml_declaration=True, pretty_print=True)
    schema, digest = schema_release()
    if digest != schema_sha or not schema.validate(etree.fromstring(data)):
        first = schema.error_log[0] if schema.error_log else None
        raise XmlMappingError(first.path if first is not None else 'xml',
                              f'Official 2026/27 XSD: {first.message}' if first is not None else 'Schema digest mismatch')
    return data, schema_sha
