"""Narrow, source-bound review decisions; never a missing-text override.

The catalogue identifies verified, complete source content with advisory review
findings. Unknown/missing clauses remain publication blockers. Decisions are
constructed by the publication service, never accepted from draft JSON.
Catalogue entries are immutable once used by a published decision; new verified
sources need separately reviewed entries, not a client-controlled eligibility flag.
"""
from copy import deepcopy
import json
from pathlib import Path
import re
from uuid import UUID

from enrolment_api.document_templates.registry import digest
from .domain import ContractConflict

REVIEW_KEYS = {'legalStatus', 'completeParts', 'missingClauses', 'legalApprovedBy',
               'legalApprovedAt', 'legalReviewDecision'}
STATES = {'pending_review': 'Pending review', 'accepted_unchanged': 'Accepted unchanged',
          'corrected': 'Corrected'}


def contractual_hash(content):
    return digest({key: value for key, value in content.items() if key not in REVIEW_KEYS})


def catalogue():
    return json.loads(Path(__file__).with_name('legal_review_findings.json').read_text(encoding='utf-8'))['profiles']


def assessment(content):
    fingerprint = contractual_hash(content)
    profile = next((row for row in catalogue() if row['contractualHash'] == fingerprint), None)
    notices = content.get('missingClauses') or []
    allowed = profile['reviewNotices'] if profile else []
    blockers = [notice for notice in notices if notice not in allowed]
    parts = content.get('termsParts') or []
    complete_text = ([part.get('number') for part in parts] == [1, 2, 3, 4, 5]
                     and all(str(part.get('heading') or '').strip() and str(part.get('body') or '').strip()
                             for part in parts))
    findings = [{**deepcopy(row), 'state': 'pending_review'} for row in profile['findings']] if profile else []
    return {'contractualHash': fingerprint, 'findings': findings, 'blockingNotices': blockers,
            'completeText': complete_text,
            'unreviewedParts': [number for number in range(1, 6) if number not in content.get('completeParts', [])],
            'canAcceptUnchanged': bool(findings and complete_text and not blockers)}


def decision_for(content, head, *, reviewer_email, reviewer_account_id, note, reviewed_at, reviewed_parts):
    review = assessment(content)
    if (not review['canAcceptUnchanged'] or not isinstance(reviewed_parts, list)
            or reviewed_parts != [1, 2, 3, 4, 5] or any(type(number) is not int for number in reviewed_parts)
            or reviewer_account_id is None or not reviewer_email or not note.strip()):
        raise ContractConflict('Complete all five part reviews and explicitly accept only eligible findings.')
    return {'schemaVersion': 1, 'decision': 'accepted_unchanged',
            'reviewerEmail': reviewer_email, 'reviewerAccountId': str(reviewer_account_id),
            'reviewedAt': reviewed_at, 'approvalNote': note.strip(),
            'sourceRevision': head.revision, 'sourceSnapshotId': str(head.pk),
            'sourceRevisionHash': head.content_hash, 'sourceReviewedParts': deepcopy(content['completeParts']),
            'contractualHash': review['contractualHash'],
            'findings': [{**row, 'state': 'accepted_unchanged'} for row in review['findings']]}


def valid_decision(content, decision):
    """Validate the evidence against the exact unmodified source snapshot hash."""
    if not isinstance(decision, dict):
        return False
    try:
        UUID(decision['sourceSnapshotId'])
        review = assessment(content)
        source = {key: deepcopy(value) for key, value in content.items()
                  if key not in {'legalApprovedBy', 'legalApprovedAt', 'legalReviewDecision'}}
        source['legalStatus'] = 'draft'
        source['completeParts'] = decision['sourceReviewedParts']
        expected = [{**row, 'state': 'accepted_unchanged'} for row in review['findings']]
        return bool(review['canAcceptUnchanged'] and decision['schemaVersion'] == 1
            and decision['decision'] == 'accepted_unchanged'
            and type(decision['sourceRevision']) is int and decision['sourceRevision'] > 0
            and re.fullmatch(r'[a-f0-9]{64}', decision['sourceRevisionHash'])
            and digest(source) == decision['sourceRevisionHash']
            and decision['contractualHash'] == review['contractualHash']
            and decision['findings'] == expected
            and str(decision['reviewerAccountId']).strip()
            and decision['reviewerEmail'].strip() and decision['reviewedAt'].strip()
            and decision['approvalNote'].strip())
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def published_decision(content, *, version=None):
    if not isinstance(content, dict):
        return None
    decision = content.get('legalReviewDecision')
    if not decision:
        return None
    if (not valid_decision(content, decision)
            or content.get('legalStatus') != 'approved'
            or decision['reviewerEmail'] != content.get('legalApprovedBy')
            or decision['reviewedAt'] != content.get('legalApprovedAt')
            or version is not None and (
                str(getattr(version, 'source_draft_snapshot_id', None)) != decision['sourceSnapshotId']
                or getattr(version, 'published_by', None) != decision['reviewerEmail']
                or getattr(version, 'approval_note', None) != decision['approvalNote'])):
        raise ContractConflict('The legal review decision does not match this published source revision.')
    return decision
