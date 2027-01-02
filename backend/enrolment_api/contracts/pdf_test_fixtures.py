"""Fictional contract data used by PDF rendering tests."""
from enrolment_api.document_templates.registry import PROGRAMMES
from .pdf import _render


def render_fixture_pdf(content):
    """Render an agreement with fictional answers for PDF layout tests."""
    from .form_layout import validate_layout, DISPLAY_KINDS
    layout = validate_layout(content.get('formLayout'))
    custom = {}
    for section in layout:
        for item in section['fields']:
            if not item['path'].startswith('custom.') or item['kind'] in DISPLAY_KINDS:
                continue
            custom[item['path'].split('.', 1)[1]] = (True if item['kind'] == 'bool'
                else 3 if item['kind'] == 'integer'
                else '2027-03-01' if item['kind'] == 'date'
                else 'example@example.test' if item['kind'] == 'email'
                else '07000 000013' if item['kind'] == 'phone'
                else item['options'][0]['value'] if item['kind'] in {'select', 'radio'}
                else 'Fictional example answer')
    snapshot = {'templateContent': content, 'termsVersion': content.get('termsVersion'),
                'contractAnswers': {
                    'organisation': {'name': 'Fictional Example Employer Ltd', 'company_registration_number': '12345678',
                                     'address_1': '14 Fictional Road', 'city': 'Maidstone', 'postcode': 'ME14 1AA',
                                     'size': 48, 'levy_status': 'Non levy paying', 'agreement_type': 'fixed',
                                     'agreement_expires_at': '2027-11-29'},
                    'representative': {'name': 'Morgan Example', 'position': 'Director',
                                       'email': 'morgan@example.test', 'phone': '07000 000010'},
                    'learner': {'name': 'Avery Example', 'email': 'avery@example.test',
                                'phone': '07000 000011'},
                    'programme': {'programme_ref': 'ME_L4', 'title': PROGRAMMES['ME_L4'],
                                  'planned_start_date': '2027-02-01', 'planned_end_date': '2028-06-01',
                                  'duration_months': 16, 'total_cost': '6000.00'},
                    'funding': {'option': 'non_levy'},
                    'line_manager': {'name': 'Jamie Manager', 'email': 'jamie@example.test',
                                     'phone': '07000 000012', 'confirmed': True},
                    'functional_skills': {'opt_in': True, 'english': True, 'maths': False},
                    'declarations': {'employer': True, 'terms_accepted': False, 'logo_consent': False},
                    'custom': custom}}
    if content.get('schemaVersion') == 2:
        answers = snapshot['contractAnswers']
        answers['organisation']['agreement_expiry_rule'] = 'full_programme'
        answers['representative']['authority_declared'] = False
        answers['programme'].update(level=4, accepted=True, schedule={'modules': [
            {'title': 'Fictional module one', 'description': 'Illustrative learning only', 'weeks': 8},
            {'title': 'Fictional module two', 'description': 'Illustrative learning only', 'weeks': 10}]})
        if any(item['path'] == 'programme.standard_sequence_shared'
               for section in layout for item in section['fields']):
            answers['programme']['standard_sequence_shared'] = True
        answers['funding']['eligibility_confirmed'] = True
        answers['declarations'].update(employer=False, wage_compliance=True,
                                       accuracy=True, marketing_consent=False)
        for number in range(1, 6):
            if any(item['path'] == f'declarations.terms_part_{number}_accepted'
                   for section in layout for item in section['fields']):
                answers['declarations'][f'terms_part_{number}_accepted'] = False
    return _render(snapshot, issue_id=None, issued_at=None, preview=True)
