"""Build the organisation directory export."""

from collections import defaultdict
from io import BytesIO

from xlsxwriter import Workbook

from .constants import organisation_categories, organisation_levy_status
from .models import Organisation, OrganisationContact


EXPORT_FIELDS = (
    'name', 'status', 'category', 'apprenticeship_agreement_id', 'post_code',
    'address_1', 'address_2', 'city_town', 'county', 'country', 'website',
    'reference_number', 'levy_status', 'approx_no_of_employees',
)
EXPORT_FORMATTERS = {
    'category': lambda value: ', '.join(organisation_categories(value)),
    'levy_status': organisation_levy_status,
}


def organisations_workbook(queryset):
    fields = [Organisation._meta.get_field(name) for name in EXPORT_FIELDS]
    organisations = list(queryset.values_list('pk', *EXPORT_FIELDS))
    contacts = defaultdict(list)
    for organisation_id, *details in OrganisationContact.objects.using(queryset.db).filter(
        organisation_id__in=[row[0] for row in organisations],
    ).order_by('organisation_id', '-is_primary', 'id').values_list(
        'organisation_id', 'contact_name', 'contact_email', 'contact_phone', 'contact_role',
    ):
        contacts[organisation_id].append(details)

    headers = ['Levy status' if field.name == 'levy_status' else field.column for field in fields]
    headers += ['Contact name', 'Contact email', 'Contact phone', 'Contact role']
    empty_contact = (None,) * 4
    output = BytesIO()
    with Workbook(output, {'in_memory': True}) as workbook:
        sheet = workbook.add_worksheet('Organisations')
        heading = workbook.add_format({'bold': True, 'bg_color': '#F3EDFF', 'font_color': '#372265'})
        sheet.freeze_panes(1, 0)
        sheet.write_row(0, 0, headers, heading)
        for column, header in enumerate(headers):
            sheet.set_column(column, column, min(34, max(16, len(header) + 3)))

        row_number = 0
        for organisation_id, *values in organisations:
            values = [EXPORT_FORMATTERS[field](value) if field in EXPORT_FORMATTERS else value
                      for field, value in zip(EXPORT_FIELDS, values)]
            for details in contacts.get(organisation_id, [empty_contact]):
                row_number += 1
                for column, value in enumerate((*values, *details)):
                    if isinstance(value, str):
                        sheet.write_string(row_number, column, value)
                    else:
                        sheet.write(row_number, column, value)
        sheet.autofilter(0, 0, row_number, len(headers) - 1)
    return output.getvalue()
