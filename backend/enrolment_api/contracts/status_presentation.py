"""Read-only presentation of independent contract workflow dimensions.

These labels are derived from existing evidence; they are not persisted states.
"""
def readiness(answers, missing, *, organisation_assigned, legal_available,
              corrections_pending=False, issued=False):
    organisation = answers.get('organisation') or {}
    representative = answers.get('representative') or {}
    learner = answers.get('learner') or {}
    programme = answers.get('programme') or {}
    declarations = answers.get('declarations') or {}
    missing = set(missing)

    def item(key, complete, detail, source, action=None, owner='administrator'):
        return {'key': key, 'complete': bool(complete), 'detail': detail,
                'source': source, 'action': action, 'owner': owner}

    org_missing = [label for key, label in (
        ('name', 'name'), ('address_1', 'address line 1'), ('city', 'city'),
        ('postcode', 'postcode'), ('size', 'organisation size'),
        ('levy_status', 'levy status')) if organisation.get(key) in (None, '')]
    if organisation.get('size') is not None and (type(organisation['size']) is not int or organisation['size'] < 1):
        org_missing.append('valid organisation size')
    rep_missing = [label for key, label in (('name', 'name'), ('email', 'work email'))
                   if not representative.get(key)]
    if 'representative_missing' in missing and not rep_missing:
        rep_missing.append('valid work email')
    learner_missing = [label for key, label in (('name', 'name'), ('email', 'email'), ('phone', 'phone'))
                       if not learner.get(key)]
    if 'learner_incomplete' in missing and not learner_missing:
        learner_missing.append('valid email')
    programme_missing = [label for key, label in (
        ('programme_ref', 'confirmed programme'), ('title', 'published programme title'),
        ('level', 'programme level'),
        ('planned_start_date', 'cohort start date'), ('planned_end_date', 'cohort end date'),
        ('duration_months', 'cohort duration'), ('total_cost', 'total programme cost')) if not programme.get(key)]
    if not isinstance(programme.get('schedule'), dict) or not programme['schedule'].get('modules'):
        programme_missing.append('assigned modules')
    declarations_complete = (bool(declarations.get('employer') and declarations.get('terms_accepted')
                                  and declarations.get('terms_version')) or issued)
    return [
        item('organisation', organisation_assigned and not org_missing,
             'Organisation not assigned to the learner.' if not organisation_assigned else
             'Complete ' + ', '.join(org_missing) + '.' if org_missing else 'Organisation details are ready.',
             'Organisation record and learner assignment', '/users/organisations' if organisation_assigned else '/users'),
        item('representative', not rep_missing,
             'Add the designated Employer Representative: ' + ', '.join(rep_missing) + '.'
             if rep_missing else 'Designated Employer Representative is ready.',
             'Organisation primary contact', '/users/organisations'),
        item('learner', not learner_missing,
             'Complete learner ' + ', '.join(learner_missing) + '.' if learner_missing else 'Learner details are ready.',
             'Learner record', '/users'),
        item('programme', not programme_missing,
             'Confirm ' + ', '.join(programme_missing) + '.' if programme_missing else 'Programme and cohort are ready.',
             'Programme Structure and assigned cohort', '/users/programme-structure'),
        item('legal', legal_available or issued,
             'KBC must approve and publish the complete legal terms.' if not legal_available and not issued
             else 'Approved legal terms are available for this contract.',
             'KBC legal template', '/users/contracts'),
        item('corrections', not corrections_pending,
             'The enrolment team must review outstanding corrections.' if corrections_pending
             else 'No outstanding corrections.', 'Contract correction requests', '/users/contracts'),
        item('declarations', declarations_complete,
             'Employer Representative must complete the required declarations and accept the terms.'
             if not declarations_complete else 'Required declarations are complete.',
             'Employer contract workflow', None, 'employer'),
    ]


def dimensions(*, required, missing, contract=None, invitation=None, delivery=None,
               delivery_attempt=None,
               opened=False, corrections_pending=False, assessment_allowed=False,
               assessment_reason=None, assessment_completed=False, employer_signed=False,
               provider_signed=False):
    """Map persisted workflow evidence to independent display dimensions."""
    status = getattr(contract, 'status', None)
    issued = bool(getattr(contract, 'current_issue_id', None))
    missing = set(missing)
    invitation_state = 'not_issued'
    delivery_state = 'not_issued'
    if invitation:
        from .invitation_workflow import invitation_status
        raw = invitation_status(invitation)
        sent = bool(delivery and delivery.details.get('sent'))
        suppressed = bool(delivery and delivery.details.get('reason') == 'suppressed_in_isolated_development')
        attempted = bool(delivery_attempt)
        delivery_state = ('sent' if sent else 'retry_available' if delivery and attempted and not suppressed
                          else 'queued' if attempted and not delivery else 'created')
        invitation_state = ('revoked' if raw == 'revoked' else 'expired' if raw == 'expired'
                            else 'verified' if raw in {'verified', 'used'} else 'opened' if opened
                            else 'sent' if sent else 'failed' if delivery and attempted and not suppressed
                            else 'queued' if attempted and not delivery else 'created')
    if not required:
        lifecycle = 'not_required'
    elif status == 'cancelled':
        lifecycle = 'cancelled'
    elif status == 'completed':
        lifecycle = 'fully_signed'
    elif status == 'awaiting_provider_signature':
        lifecycle = 'employer_signed_awaiting_kbc'
    elif status == 'awaiting_employer_signature':
        lifecycle = 'awaiting_employer_signature'
    elif corrections_pending or status == 'correction_pending':
        lifecycle = 'correction_requested'
    elif status == 'ready_to_issue':
        lifecycle = 'employer_completing'
    elif invitation_state == 'expired' and status in {'draft', 'invited'}:
        lifecycle = 'expired'
    elif status == 'invited':
        lifecycle = 'employer_completing' if invitation_state in {'opened', 'verified'} else 'awaiting_employer'
    elif missing - {'legal_unavailable'}:
        lifecycle = 'setup_incomplete'
    elif 'legal_unavailable' in missing:
        lifecycle = 'awaiting_legal_approval'
    else:
        lifecycle = 'ready_to_send'
    if assessment_completed:
        assessment = 'completed'
    elif not required and assessment_allowed:
        assessment = 'available_contract_not_required'
    elif assessment_allowed and assessment_reason == 'admin_assessment_exception':
        assessment = 'available_admin_exception'
    elif assessment_allowed:
        assessment = 'available_employer_requirements'
    else:
        assessment = 'locked_contract_outstanding'
    return {
        'lifecycleStatus': lifecycle, 'invitationDelivery': {
            'invitation': invitation_state, 'delivery': delivery_state,
            'expiresAt': invitation.expires_at.isoformat() if invitation else None,
            'note': ('Invitation created for local review; no email was sent.'
                     if invitation and delivery and delivery.details.get('reason') == 'suppressed_in_isolated_development'
                     else None),
        },
        'signatureProgress': {
            'employer': 'signed' if employer_signed
                        else 'awaiting' if status == 'awaiting_employer_signature' else 'not_started',
            'kbc': 'signed' if provider_signed
                   else 'not_required' if contract and not contract.provider_signature_required
                   else 'awaiting' if status == 'awaiting_provider_signature' else 'not_started',
        },
        'assessmentStatus': assessment,
    }
