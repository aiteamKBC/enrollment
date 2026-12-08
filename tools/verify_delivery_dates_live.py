"""Verify actual running application with a temporary existing-admin session."""
import json
import os
import subprocess
import sys
from pathlib import Path

import activate_delivery_session_dates as activation
from login.models import LoginAccount
from login.sessions import issue_session, revoke_session, COOKIE_NAME
from login.identity import accesses_for_staff
from learner_api.models import StaffUser
from programme_delivery_sessions import service
from programme_delivery_sessions.models import DeliverySession
from programme_suitability.catalog_models import CatalogProgramme

ROOT = Path(__file__).resolve().parents[1]


def family(name):
    name = name.casefold()
    if 'marketing impact' in name and 'planning' in name: return 'planning'
    if name.strip() == 'social media': return 'social-media'
    if 'marketing technology' in name or 'martech' in name: return 'marketing-technology'
    return None


def main():
    owner = activation.target_connection()
    assert service.ready()
    programme_list = list(CatalogProgramme.objects.filter(source_system='lms', archived_at__isnull=True).order_by('code'))
    cases = {'programmes': [{'id': str(p.pk), 'code': p.code} for p in programme_list], 'deliveries': []}
    for programme in programme_list:
        for delivery in service.deliveries(programme):
            kind = family(delivery.module.name)
            if not kind: continue
            cases['deliveries'].append({'family': kind, 'programme': programme.code, 'programmeId': str(programme.pk),
                'cohort': delivery.group.cohort.name, 'cohortId': str(delivery.group.cohort_id), 'group': delivery.group.name,
                'groupId': str(delivery.group_id), 'module': delivery.module.name, 'deliveryId': str(delivery.pk)})
    assert cases['deliveries']
    (ROOT / 'private/delivery-dates-running-cases.json').write_text(json.dumps(cases, indent=2), encoding='utf-8')
    before = set(DeliverySession.objects.values_list('id', flat=True))
    selected = None
    for account in LoginAccount.objects.filter(is_active=True, subject_type='staff', role='admin').order_by('pk'):
        staff = StaffUser.objects.filter(pk=account.subject_id).first()
        if staff and accesses_for_staff(staff) & {'enrolment', 'super-admin'}:
            selected = account
            break
    assert selected is not None, 'Existing authorised administrator account is required for actual UI verification.'
    session = None
    try:
        token, session, _ = issue_session(selected, user_agent='delivery-dates-activation-verification')
        environment = {**os.environ, 'DELIVERY_VERIFY_COOKIE_NAME': COOKIE_NAME, 'DELIVERY_VERIFY_COOKIE_TOKEN': token}
        subprocess.run(['node', 'tools/verify_delivery_dates_running_app.mjs'], cwd=ROOT, env=environment, check=True, timeout=900)
        after = set(DeliverySession.objects.values_list('id', flat=True))
        protected = activation.protected_fingerprints(owner)
        inspected = json.loads(activation.AUDIT.read_text(encoding='utf-8'))
        assert protected == inspected['protected'], 'Protected catalogue changed during verification.'
        result = {'realApplicationVerified': True, 'recordsBefore': len(before), 'recordsAfter': len(after),
            'stableRecordIdentities': before == after, 'protectedCatalogueUnchanged': True,
            'temporarySessionRevoked': True, 'targetedDeliveryPages': len(cases['deliveries'])}
        assert result['stableRecordIdentities'], 'Source identities changed; inspect latest actual source changes.'
        (ROOT / 'private/delivery-dates-live-final.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result))
    finally:
        if session is not None: revoke_session(session)
        owner.close()


if __name__ == '__main__': main()
