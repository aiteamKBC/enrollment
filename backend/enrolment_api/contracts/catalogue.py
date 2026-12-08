"""Preliminary Contract of Services fields; legal wording requires approval."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    section: str
    key: str
    mode: str  # system, editable, correction (populated master values are correction-only)
    kind: str = 'text'
    required: bool = False
    when: str = ''
    sources: tuple[str, ...] = ()

    @property
    def path(self):
        return f'{self.section}.{self.key}'


FIELDS = (
    Field('representative', 'name', 'correction', required=True, sources=('organisation_contact.contact_name',)),
    Field('representative', 'email', 'correction', 'email', True, sources=('organisation_contact.contact_email',)),
    Field('representative', 'phone', 'correction', sources=('organisation_contact.contact_phone',)),
    Field('representative', 'position', 'correction', sources=('organisation_contact.contact_role',)),
    Field('representative', 'authority_declared', 'editable', 'bool', True),
    Field('organisation', 'name', 'correction', required=True, sources=('organisation.name',)),
    Field('organisation', 'address_1', 'correction', required=True, sources=('organisation.address_1',)),
    Field('organisation', 'address_2', 'correction', sources=('organisation.address_2',)),
    Field('organisation', 'city', 'correction', required=True, sources=('organisation.city_town',)),
    Field('organisation', 'county', 'correction', sources=('organisation.county',)),
    Field('organisation', 'postcode', 'correction', required=True, sources=('organisation.post_code',)),
    Field('organisation', 'company_registration_number', 'correction', sources=()),
    Field('organisation', 'size', 'correction', 'integer', True, sources=('organisation.approx_no_of_employees',)),
    Field('organisation', 'levy_status', 'correction', required=True, sources=('organisation.levy_status',)),
    Field('organisation', 'agreement_type', 'editable', required=True),
    Field('organisation', 'agreement_expires_at', 'editable', 'date', True, 'agreement_type_requires_expiry'),
    # Version 2 uses a choice rather than overloading the historical date answer.
    Field('organisation', 'agreement_expiry_rule', 'editable', 'select', True),
    Field('learner', 'name', 'correction', required=True, sources=('learner.username',)),
    Field('learner', 'email', 'correction', 'email', True, sources=('learner.email',)),
    Field('learner', 'phone', 'correction', required=True, sources=('learner.phone_number',)),
    Field('programme', 'programme_ref', 'correction', required=True, sources=('assessment.selected_programme_confirmed', 'learner.target_programme', 'learner.programme')),
    Field('programme', 'title', 'system', sources=('published_structure.programme.title',)),
    Field('programme', 'schedule', 'system', 'object', sources=('your_modules.modules', 'published_structure.programme')),
    Field('programme', 'schedule_version', 'system', 'integer', sources=('published_layout.version',)),
    Field('programme', 'planned_start_date', 'system', 'date', sources=('published_structure.programme.cohorts.startDate',)),
    Field('programme', 'planned_end_date', 'system', 'date', sources=('published_structure.programme.cohorts.endDate',)),
    Field('programme', 'duration_months', 'system', 'integer', sources=('published_structure.programme.durationMonths', 'programme_catalogue.duration_months')),
    Field('programme', 'total_cost', 'system', sources=('programme_catalogue.total_cost',)),
    Field('programme', 'level', 'system', 'integer', True, sources=('programme_catalogue.level',)),
    Field('programme', 'accepted', 'editable', 'bool', True),
    Field('programme', 'standard_sequence_shared', 'editable', 'bool', True),
    Field('programme', 'delivery_model', 'editable'),
    Field('funding', 'option', 'editable', 'select'),
    Field('funding', 'transfer_subsidy', 'editable', 'select', True, 'levy_transfer'),
    Field('funding', 'sending_employer_name', 'editable', 'text', True, 'levy_transfer'),
    Field('funding', 'eligibility_confirmed', 'editable', 'bool', True),
    Field('functional_skills', 'english', 'editable', 'bool'),
    Field('functional_skills', 'maths', 'editable', 'bool'),
    Field('functional_skills', 'preferences', 'editable'),
    Field('functional_skills', 'opt_in', 'editable', 'bool', True),
    Field('line_manager', 'same_as_representative', 'editable', 'bool'),
    Field('line_manager', 'first_name', 'editable', required=True, when='not_same_as_representative', sources=('assignment.employer.first_name', 'learner.employer.first_name')),
    Field('line_manager', 'surname', 'editable', required=True, when='not_same_as_representative', sources=('assignment.employer.surname', 'learner.employer.surname')),
    Field('line_manager', 'name', 'system', sources=('assignment.employer.full_name', 'learner.employer.full_name')),
    Field('line_manager', 'email', 'editable', 'email', True, 'not_same_as_representative', ('assignment.employer.email', 'learner.employer.email')),
    Field('line_manager', 'phone', 'editable', required=True, when='not_same_as_representative', sources=('assignment.employer.mobile', 'learner.employer.mobile')),
    Field('line_manager', 'confirmed', 'editable', 'bool', True),
    Field('line_manager', 'change_reviewed', 'system', 'bool', when='existing_assignment_changed'),
    Field('declarations', 'employer', 'editable', 'bool', True),
    Field('declarations', 'logo_consent', 'editable', 'bool'),
    Field('declarations', 'data_processing_consent', 'editable', 'bool'),
    Field('declarations', 'terms_accepted', 'editable', 'bool', True),
    Field('declarations', 'terms_part_1_accepted', 'editable', 'bool', True),
    Field('declarations', 'terms_part_2_accepted', 'editable', 'bool', True),
    Field('declarations', 'terms_part_3_accepted', 'editable', 'bool', True),
    Field('declarations', 'terms_part_4_accepted', 'editable', 'bool', True),
    Field('declarations', 'terms_part_5_accepted', 'editable', 'bool', True),
    Field('declarations', 'wage_compliance', 'editable', 'bool', True),
    Field('declarations', 'accuracy', 'editable', 'bool', True),
    Field('declarations', 'marketing_consent', 'editable', 'bool'),
    Field('declarations', 'terms_version', 'system', required=True, sources=('approved_template.content.termsVersion',)),
)
BY_PATH = {field.path: field for field in FIELDS}
GROUPS = {group: {field.key for field in FIELDS if field.section == group}
          for group in dict.fromkeys(field.section for field in FIELDS)}


def catalogue():
    """JSON-friendly catalogue for a future contract UI and business review."""
    return [dict(section=f.section, key=f.key, mode=f.mode, kind=f.kind,
                 required=f.required, when=f.when, sources=list(f.sources)) for f in FIELDS]
