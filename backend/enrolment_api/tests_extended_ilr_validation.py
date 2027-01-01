from django.test import SimpleTestCase
from .extended_ilr_validation import FIELDS, BOOLEAN, validate_extended_ilr


def complete_answers():
    answers = {}
    for name, path in FIELDS.items():
        parent = answers
        parts = path.split('.')
        for part in parts[:-1]:
            parent = parent.setdefault(part, {})
        parent[parts[-1]] = False if name in BOOLEAN else 0 if name == 'yearsInUk' else 'Answered'
    for section, field in [('nextOfKin', 'email'), ('employer', 'lineManagerEmail')]:
        answers[section][field] = 'synthetic@example.test'
    for section, field in [('nextOfKin', 'phone'), ('employer', 'lineManagerPhone')]:
        answers[section][field] = '07123456789'
    answers['nextOfKin'].update(postcode='CT1 1AA', address='Synthetic address')
    return answers


class ExtendedIlrValidationTests(SimpleTestCase):
    def test_false_answers_and_zero_years_are_completed(self):
        validate_extended_ilr(complete_answers())

    def test_every_visible_mandatory_field_is_required(self):
        for name, path in FIELDS.items():
            data = complete_answers()
            parent, key = path.split('.')
            data[parent][key] = None
            with self.subTest(name=name), self.assertRaisesMessage(ValueError, path):
                validate_extended_ilr(data)

    def test_whatsapp_is_required_even_when_an_old_layout_marked_it_optional(self):
        data = complete_answers()
        del data['contact']['byWhatsApp']
        with self.assertRaisesMessage(ValueError, 'contact.byWhatsApp'):
            validate_extended_ilr(data)

        layout = {'steps': [{'slug': 'ilr', 'items': [
            {'key': 'xilr.contactWhatsApp', 'builtin': True, 'required': False},
        ]}]}
        with self.assertRaisesMessage(ValueError, 'contact.byWhatsApp'):
            validate_extended_ilr(data, layout)
        data['contact']['byWhatsApp'] = False
        validate_extended_ilr(data, layout)

    def test_conditional_fields_are_not_required_when_inapplicable(self):
        data = complete_answers()
        data['eligibility'].update(residentPrev3Years=True, ukEeaNational=True)
        data['eligibility'].pop('yearsInUk')
        data['eligibility'].pop('requiresWorkPermit')
        data['nextOfKin']['sameAddressAsLearner'] = True
        data['nextOfKin'].pop('address')
        data['nextOfKin'].pop('postcode')
        validate_extended_ilr(data)

    def test_hidden_fields_and_hidden_steps_are_not_required(self):
        data = complete_answers()
        data['circumstances']['other'] = ''
        validate_extended_ilr(data, {'steps': [{'slug': 'ilr', 'items': [{'key': 'xilr.otherCircumstances', 'hidden': True}]}]})
        validate_extended_ilr({}, {'steps': [{'slug': 'ilr', 'hidden': True}]})

    def test_conditional_date_phone_and_email_validation(self):
        for path, value in [('nextOfKin.phone', 'abc'), ('nextOfKin.email', 'not-email'), ('eligibility.yearsInUk', -1), ('eligibility.yearsInUk', True)]:
            data = complete_answers()
            section, key = path.split('.')
            data[section][key] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate_extended_ilr(data)
        data = complete_answers()
        data['otherTraining']['attended12m'] = True
        with self.assertRaisesMessage(ValueError, 'completedWhen'):
            validate_extended_ilr(data)
