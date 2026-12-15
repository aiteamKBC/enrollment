"""Contract-specific approval gate on the existing immutable TemplateVersion."""
import re
from copy import deepcopy
from enrolment_api.document_templates.registry import digest
from .domain import ContractConflict
from .template_management import validate_content
from .legal_review import published_decision


def is_kbc_provider(provider):
    name = str((provider or {}).get('name') or '').strip().casefold()
    return name in {'', 'kent business college', 'kent business college ltd'}


def require_provider_terms(version, provider):
    """The approved wording and the selected party must agree."""
    if is_kbc_provider(provider):
        return
    content = version.content
    def names_kbc(value):
        if isinstance(value, dict):
            return any(names_kbc(item) for item in value.values())
        if isinstance(value, list):
            return any(names_kbc(item) for item in value)
        return isinstance(value, str) and bool(re.search(r'\b(?:Kent Business College|KBC|10367575)\b', value, re.I))

    if any(names_kbc(content.get(key)) for key in (
        'termsParts', 'contractDeclarations', 'sourceStatements', 'builderSections',
    )):
        raise ContractConflict('Publish approved terms for the assigned Learning Provider before accepting or issuing this contract.')


def approved_terms(version):
    """Fail closed until the complete legal text has a recorded approval."""
    content = version.content if version else None
    # Local integration tests publish explicitly fictional legal versions.
    # They must never become signable if a test record is copied into a
    # reviewed standard installation by mistake.
    if isinstance(content, dict) and str(content.get('termsVersion') or '').upper().startswith(
            ('FICTIONAL', 'PHASE8-FICTIONAL')):
        from .http_api import isolated_database, standard_database
        if standard_database() and not isolated_database():
            raise ContractConflict('Fictional test Terms cannot be issued in a standard environment.')
    try:
        canonical = validate_content(content, publishing=True,
                                     review_decision=published_decision(content, version=version))
    except ContractConflict as exc:
        raise ContractConflict('A complete, approved and unchanged legal template is required before issue.') from exc
    if (not version or version.document_key != 'contract-of-services'
            or not isinstance(content, dict) or content.get('legalStatus') != 'approved'
            or not str(content.get('termsVersion') or '').strip()
            or not str(content.get('termsText') or '').strip()
            or content.get('termsText') != canonical['termsText']
            or content.get('termsParts') != canonical['termsParts']
            or content.get('completeParts') != [1, 2, 3, 4, 5]
            or not str(content.get('legalApprovedBy') or '').strip()
            or not str(content.get('legalApprovedAt') or '').strip()
            or not str(version.approval_note or '').strip()
            or digest(content) != version.content_hash):
        raise ContractConflict('A complete, approved and unchanged legal template is required before issue.')
    return {'template_version_id': str(version.pk), 'template_hash': version.content_hash,
            'terms_version': content['termsVersion'], 'terms_hash': digest(content['termsText'])}


def build_issue_snapshot(contract, version):
    """Freeze one approved legal version and one ready contract revision for PDF rendering."""
    approved = approved_terms(version)
    provider = (getattr(contract, 'draft_source', None) or {}).get('learningProvider') or {}
    require_provider_terms(version, provider)
    if contract.status != 'ready_to_issue' or str(contract.template_version_id) != str(version.pk):
        raise ContractConflict('The contract is not ready for this template version.')
    if contract.draft_answers.get('declarations', {}).get('terms_version') != approved['terms_version']:
        raise ContractConflict('The signatory did not accept this terms version.')
    return {'contractId': str(contract.pk), 'contractRevision': contract.revision,
            'organisationId': str(contract.organisation_id),
            'representative': deepcopy(contract.draft_answers.get('representative', {})),
            'learningProvider': deepcopy(provider),
            'providerSignatureRequired': contract.provider_signature_required,
            'templateHash': approved['template_hash'], 'termsVersion': approved['terms_version'],
            'termsHash': approved['terms_hash'], 'templateContent': deepcopy(version.content),
            'contractAnswers': deepcopy(contract.draft_answers),
            'programmeSnapshot': deepcopy(contract.draft_answers.get('programme', {}))}


def issued_binding_matches(contract, issue, approved):
    """Require exact terms, draft and programme snapshot in the issued artifact."""
    snapshot = issue.template_snapshot or {}
    return (str(issue.version_id) == str(contract.template_version_id)
            and snapshot.get('templateHash') == approved['template_hash']
            and snapshot.get('termsVersion') == approved['terms_version']
            and snapshot.get('termsHash') == approved['terms_hash']
            and isinstance(snapshot.get('templateContent'), dict)
            and digest(snapshot['templateContent']) == approved['template_hash']
            and digest(snapshot['templateContent'].get('termsText')) == approved['terms_hash']
            and snapshot.get('contractAnswers') == contract.draft_answers
            and (snapshot.get('learningProvider') or {}) == ((contract.draft_source or {}).get('learningProvider') or {})
            and snapshot.get('programmeSnapshot') == contract.draft_answers.get('programme', {}))
