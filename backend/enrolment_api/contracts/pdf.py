"""Branded A4 Contract of Services PDFs from frozen issue data only."""
import base64
from calendar import month_name
from decimal import Decimal, InvalidOperation
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
import re
from xml.sax.saxutils import escape

from enrolment_api.document_templates.registry import PROGRAMMES
from .domain import ContractConflict


BRAND = '#7043A0'
BRAND_DARK = '#522A7E'
BRAND_LIGHT = '#F5EEFA'
INK = '#1D1920'
MUTED = '#534C58'
EMPLOYER_SIGNATURE_NOTE = 'Signature and date are recorded after review of the issued PDF.'
PROVIDER_SIGNATURE_NOTE = 'Awaiting authorised provider signature.'
LOGO = Path(__file__).resolve().parents[2] / 'learner_api' / 'assets' / 'kbc-logo.png'
PROVIDER = (
    # Companies House record 10367575, checked 29 November 2026.
    # https://find-and-update.company-information.service.gov.uk/company/10367575
    ('Legal entity', 'Kent Business College Ltd'),
    ('Company number', '10367575'),
    ('Registered office', '4 Macgrory Drive, Maidstone, Kent, England, ME14 5GF'),
)


def provider_fields(provider):
    from .template import is_kbc_provider
    rows = list(PROVIDER) if is_kbc_provider(provider) else [('Legal entity', provider['name'])]
    if provider:
        if provider.get('ukprn'):
            rows.append(('UKPRN', provider['ukprn']))
        if provider.get('address') and provider['address'] != PROVIDER[2][1]:
            rows.append(('Provider address', provider['address']))
    return rows


def validate_signature(data_url):
    """Reject forged MIME labels, oversized images and empty marks before persistence."""
    from PIL import Image, ImageChops

    if not isinstance(data_url, str) or not data_url.startswith('data:image/png;base64,') or len(data_url) > 380000:
        raise ContractConflict('A drawn PNG signature is required.')
    try:
        raw = base64.b64decode(data_url.split(',', 1)[1], validate=True)
        if not raw.startswith(b'\x89PNG\r\n\x1a\n') or len(raw) > 300000:
            raise ValueError('Invalid PNG bytes')
        image = Image.open(BytesIO(raw))
        image.verify()
        layer = Image.open(BytesIO(raw)).convert('RGBA')
        image = Image.new('RGBA', layer.size, 'white')
        image.alpha_composite(layer)
        image = image.convert('RGB')
        if not (40 <= image.width <= 2400 and 20 <= image.height <= 1000):
            raise ValueError('Invalid dimensions')
        if ImageChops.difference(image, Image.new('RGB', image.size, 'white')).getbbox() is None:
            raise ValueError('Empty mark')
    except (ValueError, OSError, TypeError) as exc:
        raise ContractConflict('Signature image is invalid or blank.') from exc
    return raw


def _font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [Path('C:/Windows/Fonts/segoeui.ttf'),
                  Path('C:/Windows/Fonts/arial.ttf'),
                  Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')]
    for path in candidates:
        if path.is_file():
            if 'ContractUnicode' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('ContractUnicode', str(path)))
            return 'ContractUnicode'
    raise ContractConflict('A Unicode PDF font is required to preserve contractual wording.')


def _date(value):
    if not value:
        return ''
    if isinstance(value, (date, datetime)):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            try:
                parsed = date.fromisoformat(str(value))
            except ValueError:
                return str(value)
    return parsed.strftime('%-d %B %Y') if not Path('C:/Windows').exists() else parsed.strftime('%#d %B %Y')


def _month_year(value):
    if not value:
        return ''
    try:
        parsed = date.fromisoformat(str(value))
    except ValueError:
        return ''
    return f'{month_name[parsed.month]} {parsed.year}'


def _value(value):
    if value is True:
        return 'Yes'
    if value is False:
        return 'No'
    return str(value).strip() if value is not None else ''


def _label(value, choices):
    return choices.get(str(value).strip().casefold(), _value(value))


def _markdown(line):
    """Render emphasis and hyperlinks while keeping the exact visible legal words."""
    pattern = re.compile(r'\[([^\]]+)\]\((https?://[^)]+)\)|\*\*(.*?)\*\*|__([^_]+)__|\*([^*]+)\*')
    out, start = [], 0
    for match in pattern.finditer(line):
        out.append(escape(line[start:match.start()]))
        if match.group(1) is not None:
            visible = match.group(1).strip('*')
            out.append(f'<link href="{escape(match.group(2), {"\"": "&quot;"})}" color="{BRAND_DARK}">{escape(visible)}</link>')
        elif match.group(3) is not None:
            out.append(f'<b>{escape(match.group(3))}</b>')
        elif match.group(4) is not None:
            out.append(f'<u>{escape(match.group(4))}</u>')
        else:
            out.append(f'<i>{escape(match.group(5))}</i>')
        start = match.end()
    out.append(escape(line[start:]))
    return ''.join(out)


def _builder_text(story, text, values, styles, *, require_values=False):
    """Render the safe Markdown subset used by the editor and issued PDF."""
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    def resolve(match):
        key = match.group(1)
        value = values.get(key)
        if require_values and (value is None or value == ''):
            raise ContractConflict(f'The dynamic field {key} has no verified value for this contract.')
        return str(value or '')
    rendered = re.sub(r'{{\s*([^{}]+?)\s*}}', resolve, text)
    lines = rendered.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            story.append(Spacer(1, 1.3 * mm))
        elif line.startswith('|') and line.endswith('|') and line.count('|') >= 3:
            rows = []
            while index < len(lines):
                table_line = lines[index].strip()
                if not (table_line.startswith('|') and table_line.endswith('|')):
                    break
                cells = [cell.strip() for cell in table_line.strip('|').split('|')]
                if not all(re.fullmatch(r':?-{3,}:?', cell) for cell in cells):
                    rows.append([Paragraph(_markdown(cell), styles['legal']) for cell in cells])
                index += 1
            if rows and all(len(row) == len(rows[0]) for row in rows):
                table = Table(rows, hAlign='LEFT', repeatRows=1)
                table.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), .25, colors.HexColor('#D8D3DD')),
                                           ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(BRAND_LIGHT)),
                                           ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
                story.append(table)
            continue
        elif line.startswith('#') and line.lstrip('#').startswith(' '):
            story.append(Paragraph(_markdown(line.lstrip('#').strip()), styles['heading']))
        elif line.startswith(('- ', '* ')):
            story.append(Paragraph('&bull; ' + _markdown(line[2:]), styles['legal']))
        else:
            story.append(Paragraph(_markdown(line), styles['legal']))
        index += 1


def _styles(font):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle

    return {
        'title': ParagraphStyle('contract-title', fontName=font, fontSize=19, leading=24,
                                textColor=colors.HexColor(BRAND_DARK), spaceAfter=7),
        'heading': ParagraphStyle('contract-heading', fontName=font, fontSize=11, leading=15,
                                  textColor=colors.HexColor(BRAND_DARK), spaceBefore=11,
                                  spaceAfter=5, keepWithNext=True),
        'body': ParagraphStyle('contract-body', fontName=font, fontSize=8.6, leading=12.5,
                               textColor=colors.HexColor(INK), spaceAfter=4),
        'legal': ParagraphStyle('contract-legal', fontName=font, fontSize=8.5, leading=12.6,
                                textColor=colors.HexColor(INK), spaceAfter=4,
                                allowWidows=0, allowOrphans=0),
        'legal-heading': ParagraphStyle('contract-legal-heading', fontName=font, fontSize=9.3,
                                leading=13.5, textColor=colors.HexColor(BRAND_DARK),
                                spaceBefore=10, spaceAfter=4, keepWithNext=True),
        'small': ParagraphStyle('contract-small', fontName=font, fontSize=7.4, leading=10.5,
                                textColor=colors.HexColor(MUTED), spaceAfter=4),
        'label': ParagraphStyle('contract-label', fontName=font, fontSize=7.2, leading=10,
                                textColor=colors.HexColor(BRAND_DARK)),
    }


def _section(story, number, heading, styles):
    from reportlab.platypus import Paragraph

    story.append(Paragraph(f'{number:02d}  {escape(heading)}', styles['heading']))


def _field(story, label, value, styles):
    from reportlab.platypus import Paragraph, Table, TableStyle
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    if value is None or value == '':
        return
    cells = [[Paragraph(escape(label), styles['label']),
              Paragraph(escape(_value(value)).replace('\n', '<br/>'), styles['body'])]]
    row = Table(cells, colWidths=[48*mm, 122*mm], hAlign='LEFT')
    row.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor(BRAND_LIGHT)),
        ('LINEBELOW', (0, -1), (-1, -1), .3, colors.HexColor('#E1D3EE')),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(row)


def _frame(canvas, doc, *, reference, preview, fictional=False, preview_label=None, provider=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader

    width, height = A4
    canvas.saveState()
    canvas.setFillColor(colors.HexColor(BRAND))
    canvas.rect(0, height-3*mm, width, 3*mm, fill=1, stroke=0)
    provider_name = provider_fields(provider)[0][1]
    logo = (provider or {}).get('logo')
    image = BytesIO(base64.b64decode(logo.split(',', 1)[1])) if logo else None
    if not image and provider_name == PROVIDER[0][1]:
        image = str(LOGO)
    if image:
        try:
            canvas.drawImage(ImageReader(image), 18*mm, height-25*mm, width=38*mm,
                             height=16*mm, preserveAspectRatio=True, mask='auto')
        except (OSError, ValueError):
            image = None
    if not image:
        canvas.setFillColor(colors.HexColor(BRAND_DARK))
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Paragraph
        name = Paragraph(escape(provider_name), ParagraphStyle('Provider header', fontName='Helvetica-Bold',
                         fontSize=8, leading=9, textColor=colors.HexColor(BRAND_DARK)))
        _, name_height = name.wrap(104*mm, 20*mm)
        name.drawOn(canvas, 18*mm, height-13*mm-name_height)
    canvas.setFillColor(colors.HexColor(INK))
    canvas.setFont('Helvetica-Bold', 8)
    canvas.drawRightString(width-18*mm, height-16*mm, 'CONTRACT OF SERVICES')
    canvas.setStrokeColor(colors.HexColor('#E1D3EE'))
    canvas.line(18*mm, height-29*mm, width-18*mm, height-29*mm)
    canvas.line(18*mm, 14*mm, width-18*mm, 14*mm)
    canvas.setFillColor(colors.HexColor(MUTED))
    canvas.setFont('Helvetica', 6.8)
    canvas.drawString(18*mm, 9*mm, f'{provider_name}  |  {reference}')
    canvas.drawRightString(width-18*mm, 9*mm, f'Page {doc.page}')
    if fictional:
        canvas.setFillColor(colors.HexColor('#9C2745'))
        canvas.setFont(_font(), 8)
        canvas.drawCentredString(width/2, height-34*mm,
                                 'FICTIONAL TEST DOCUMENT — NOT FOR BUSINESS USE')
    if preview:
        canvas.setFillColor(colors.HexColor('#9C2745'))
        canvas.setFont(_font(), 8)
        canvas.drawCentredString(width/2, height-39*mm,
                                 preview_label or 'DRAFT PREVIEW - NOT ISSUED OR SIGNABLE')
    canvas.restoreState()


def _render_form_fields(story, content, answers, section_key, groups, styles):
    """Render the same ordered field configuration used by the employer form."""
    from reportlab.platypus import Paragraph
    from .form_layout import validate_layout, field_applies, DISPLAY_KINDS
    layout = validate_layout(content.get('formLayout'))
    section = next(row for row in layout if row['key'] == section_key)
    modern_programme = any(item['path'] == 'programme.planned_start_date' and item['visible']
                           for item in section['fields']) if section_key == 'programme' else False
    for item in section['fields']:
        if not field_applies(item, answers) or item.get('includeInPdf') is False:
            continue
        group, key = item['path'].split('.', 1)
        if group not in groups:
            continue
        if (group == 'line_manager' and answers.get('line_manager', {}).get('same_as_representative') is True
                and key in {'first_name', 'surname', 'change_reviewed'}):
            continue
        if group == 'functional_skills' and key != 'opt_in' and answers.get('functional_skills', {}).get('opt_in') is not True:
            continue
        if item['kind'] in DISPLAY_KINDS:
            if item['kind'] == 'headline':
                story.append(Paragraph(escape(item['label']), styles['heading']))
            elif item['kind'] == 'description':
                story.append(Paragraph(escape(item['label']), styles['body']))
            else:
                from reportlab.platypus import HRFlowable
                story.append(HRFlowable(width='100%', thickness=.3, color='#D8D3DD'))
            continue
        value = answers.get(group, {}).get(key)
        if group == 'custom' and value in (None, ''):
            continue
        if item['path'] == 'programme.title':
            programme = answers.get('programme') or {}
            if not modern_programme:
                value = value or PROGRAMMES.get(programme.get('programme_ref')) or programme.get('programme_ref')
        elif item['path'] in {'programme.planned_start_date', 'programme.planned_end_date'}:
            value = _month_year(value)
        elif item['path'] == 'programme.duration_months' and value is not None:
            value = f'{value} months'
        elif item['path'] == 'programme.total_cost' and value not in (None, ''):
            try:
                value = f'£{Decimal(str(value)):,.2f}'
            except (InvalidOperation, ValueError, TypeError):
                value = ''
        elif item['path'] == 'line_manager.name' and (answers.get('line_manager') or {}).get('same_as_representative'):
            value = (answers.get('representative') or {}).get('name')
        elif item['path'] == 'line_manager.name' and not value:
            manager = answers.get('line_manager') or {}
            value = ' '.join(filter(None, [manager.get('first_name'), manager.get('surname')]))
        elif item['path'] in {'line_manager.email', 'line_manager.phone'} and (answers.get('line_manager') or {}).get('same_as_representative'):
            value = (answers.get('representative') or {}).get(key)
        elif item['path'] == 'organisation.levy_status':
            value = _label(value, {'yes': 'Levy paying', 'true': 'Levy paying', 'levy': 'Levy paying',
                                   'no': 'Non levy paying', 'false': 'Non levy paying', 'non levy': 'Non levy paying'})
        elif item['kind'] == 'date':
            value = _date(value)
        elif item['kind'] == 'object' and isinstance(value, dict):
            value = ', '.join(str(value.get(name)) for name in ('name', 'startDate', 'endDate') if value.get(name))
        if item['options']:
            value = next((option['label'] for option in item['options'] if option['value'] == value), value)
        if item['path'] == 'funding.option':
            selected = next((option for option in item['options']
                             if option['value'] == answers.get('funding', {}).get('option')), None)
            if selected and selected.get('description'):
                value = f'{value} — {selected["description"]}'
        if item['path'] == 'organisation.company_registration_number' and value in (None, ''):
            value = 'Not provided / not applicable'
        if item['path'] in {'functional_skills.english', 'functional_skills.maths'} and answers.get('functional_skills', {}).get('opt_in') is True and value in (None, ''):
            value = 'No'
        _field(story, item['label'], value, styles)
        if item['description']:
            story.append(Paragraph(escape(item['description']), styles['small']))


def _render_redesign(snapshot, *, issue_id, issued_at, preview):
    """Render the seven-section agreement from one frozen version and answer set."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                   TableStyle, PageBreak, KeepTogether, CondPageBreak)
    from .form_layout import validate_layout

    content = snapshot['templateContent']
    provider = snapshot.get('learningProvider')
    parties = provider_fields(provider)
    provider_name = parties[0][1]
    layout = validate_layout(content['formLayout'])
    labels = {item['path']: item['label'] for section in layout for item in section['fields']}
    details = {item['path']: item for section in layout for item in section['fields']}
    answers = snapshot.get('contractAnswers') or {}
    org, rep = answers.get('organisation') or {}, answers.get('representative') or {}
    learner, programme = answers.get('learner') or {}, answers.get('programme') or {}
    funding, manager = answers.get('funding') or {}, answers.get('line_manager') or {}
    skills, decisions = answers.get('functional_skills') or {}, answers.get('declarations') or {}
    schedule = programme.get('schedule') if isinstance(programme.get('schedule'), dict) else {}
    schedule = schedule or {}
    ref = f'COS-{str(issue_id).replace("-", "")[:12].upper()}' if issue_id else 'COS-PREVIEW'
    stream = BytesIO()
    font, fictional = _font(), bool(preview)
    styles = _styles(font)
    document = SimpleDocTemplate(stream, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
                                 topMargin=43*mm if preview else 37*mm, bottomMargin=20*mm,
                                 title='Contract of Services', author=provider_name, invariant=True)
    story = [Paragraph('Contract of Services', styles['title'])]
    if preview:
        story.append(Paragraph('Unapproved draft preview. This document cannot be issued or signed.', styles['body']))
    _field(story, 'Agreement reference', ref, styles)
    _field(story, 'Issued', _date(issued_at) if issued_at else 'Not issued', styles)

    def heading(number, section):
        _section(story, number, section['title'], styles)
        if section['description']:
            story.append(Paragraph(escape(section['description']), styles['small']))

    heading(1, layout[0])
    story.append(Paragraph('Training Provider', styles['heading']))
    for label, value in parties:
        _field(story, label, value, styles)
    story.append(Paragraph('Employer / Organisation', styles['heading']))
    _field(story, labels['organisation.name'], org.get('name'), styles)
    _field(story, labels['organisation.company_registration_number'],
           org.get('company_registration_number') or 'Not provided / not applicable', styles)
    address = ', '.join(str(org[key]).strip() for key in
                        ('address_1', 'address_2', 'city', 'county', 'postcode') if org.get(key))
    _field(story, 'Registered address', address, styles)
    for key in ('size', 'levy_status'):
        _field(story, labels[f'organisation.{key}'], org.get(key), styles)
    _field(story, labels['organisation.agreement_type'], _label(org.get('agreement_type'), {
        option['value']: option['label'] for option in details['organisation.agreement_type']['options']}), styles)
    rule = org.get('agreement_expiry_rule')
    _field(story, labels['organisation.agreement_expiry_rule'], _label(rule, {
        option['value']: option['label'] for option in details['organisation.agreement_expiry_rule']['options']}), styles)
    story.append(Paragraph(escape(details['organisation.agreement_expiry_rule']['description']), styles['small']))
    story.append(Paragraph('Employer Representative', styles['heading']))
    for key in ('name', 'email', 'position', 'phone'):
        _field(story, labels[f'representative.{key}'], rep.get(key), styles)
    story.append(Paragraph('Apprentice', styles['heading']))
    for key in ('name', 'email', 'phone'):
        _field(story, labels[f'learner.{key}'], learner.get(key), styles)
    _render_form_fields(story, content, answers, 'agreement', {'custom'}, styles)

    heading(2, layout[1])
    _field(story, labels['programme.title'], programme.get('title'), styles)
    level = programme.get('level')
    if level is not None and not re.search(rf'\blevel\s*{re.escape(str(level))}\b',
                                            str(programme.get('title') or ''), re.I):
        _field(story, labels['programme.level'], level, styles)
    story.append(Paragraph('The displayed programme content, duration and price are indicative. '
                           'Initial Assessment and Recognition of Prior Learning may change them '
                           'before the individual Training Plan is agreed.', styles['small']))
    for key in ('planned_start_date', 'planned_end_date'):
        _field(story, labels[f'programme.{key}'], _month_year(programme.get(key)), styles)
    _field(story, labels['programme.duration_months'],
           f"{programme['duration_months']} months" if programme.get('duration_months') else '', styles)
    cost = programme.get('total_cost')
    try:
        cost = f'£{Decimal(str(cost)):,.2f}' if cost not in (None, '') else ''
    except InvalidOperation:
        cost = ''
    _field(story, labels['programme.total_cost'], cost, styles)
    modules = schedule.get('modules') if isinstance(schedule.get('modules'), list) else []
    if modules:
        rows = [[Paragraph('Module', styles['label']), Paragraph('Description', styles['label']),
                 Paragraph('Duration', styles['label'])]]
        for module in modules:
            if not isinstance(module, dict):
                continue
            rows.append([Paragraph(escape(str(module.get('title') or '')), styles['body']),
                         Paragraph(escape(str(module.get('description') or '—')), styles['small']),
                         Paragraph(f"{module['weeks']} weeks" if module.get('weeks') else '—', styles['body'])])
        table = Table(rows, colWidths=[55*mm, 90*mm, 25*mm], repeatRows=1, hAlign='LEFT')
        table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),
            ('BACKGROUND',(0,0),(-1,0),colors.HexColor(BRAND_LIGHT)),
            ('LINEBELOW',(0,0),(-1,-1),.25,colors.HexColor('#D8D3DD')),
            ('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),
            ('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
        story.append(table)
    if 'programme.standard_sequence_shared' in details:
        _field(story, labels['programme.standard_sequence_shared'],
               programme.get('standard_sequence_shared'), styles)
    _field(story, labels['programme.accepted'], programme.get('accepted'), styles)
    _render_form_fields(story, content, answers, 'programme', {'custom'}, styles)

    heading(3, layout[2])
    route = funding.get('option')
    choice = next((row for row in details['funding.option']['options'] if row['value'] == route), None)
    _field(story, labels['funding.option'], choice['label'] if choice else '', styles)
    if choice:
        story.append(Paragraph(escape(choice['description']), styles['body']))
    if route == 'levy_transfer':
        _field(story, labels['funding.transfer_subsidy'], _label(funding.get('transfer_subsidy'), {
            row['value']: row['label'] for row in details['funding.transfer_subsidy']['options']}), styles)
        _field(story, labels['funding.sending_employer_name'], funding.get('sending_employer_name'), styles)
    story.append(Paragraph('Funding eligibility criteria', styles['heading']))
    for line in details['funding.eligibility_confirmed']['description'].splitlines():
        story.append(Paragraph(escape(line), styles['legal']))
    _field(story, labels['funding.eligibility_confirmed'], funding.get('eligibility_confirmed'), styles)
    _render_form_fields(story, content, answers, 'funding', {'custom'}, styles)

    heading(4, layout[3])
    manager_block = [Paragraph('The nominated Line Manager signs the Training Plan, conducts quarterly reviews, '
                           'monitors progress and supports the apprentice’s development.', styles['body'])]
    _field(manager_block, 'Line Manager', rep.get('name') if manager.get('same_as_representative') else
           ' '.join(str(manager.get(key) or '').strip() for key in ('first_name', 'surname')).strip()
           or manager.get('name'), styles)
    _field(manager_block, 'Line Manager email', rep.get('email') if manager.get('same_as_representative') else manager.get('email'), styles)
    _field(manager_block, 'Line Manager phone', rep.get('phone') if manager.get('same_as_representative') else manager.get('phone'), styles)
    _field(manager_block, labels['line_manager.confirmed'], manager.get('confirmed'), styles)
    story.append(KeepTogether(manager_block))
    story.append(Paragraph('Functional Skills', styles['heading']))
    story.append(Paragraph(escape(details['functional_skills.opt_in']['description']), styles['small']))
    _field(story, labels['functional_skills.opt_in'], skills.get('opt_in'), styles)
    if skills.get('opt_in'):
        _field(story, 'English', skills.get('english'), styles)
        _field(story, 'Maths', skills.get('maths'), styles)
    _render_form_fields(story, content, answers, 'manager', {'custom'}, styles)

    heading(5, layout[4])
    for line in details['declarations.wage_compliance']['description'].splitlines():
        story.append(Paragraph(escape(line), styles['body']))
    _field(story, labels['declarations.wage_compliance'], decisions.get('wage_compliance'), styles)
    _render_form_fields(story, content, answers, 'responsibilities', {'custom'}, styles)

    # Keep the Builder's authored clauses in the agreement, using the same
    # placeholder resolution and issuance checks as earlier template versions.
    dynamic_values = {
        'learner.name': learner.get('name'), 'learner.email': learner.get('email'),
        'organisation.name': org.get('name'),
        'organisation.company_registration_number': org.get('company_registration_number'),
        'organisation.address_1': org.get('address_1'),
        'representative.name': rep.get('name'), 'representative.email': rep.get('email'),
        'programme.title': programme.get('title'),
        'programme.programme_ref': programme.get('programme_ref'),
        'programme.start_date': programme.get('planned_start_date'),
        'programme.planned_end_date': programme.get('planned_end_date'),
        'line_manager.name': rep.get('name') if manager.get('same_as_representative') else
                             manager.get('name') or ' '.join(str(manager.get(key) or '').strip()
                             for key in ('first_name', 'surname')).strip(),
        'contract.reference': ref, 'contract.date': _date(issued_at) if issued_at else 'Not issued',
        'provider.name': provider_name,
    }
    for section in content.get('builderSections') or []:
        if not section.get('body') and not any(clause.get('body') for clause in section.get('clauses', [])):
            continue
        story.append(Paragraph(escape(section['heading']), styles['heading']))
        if section.get('body'):
            _builder_text(story, section['body'], dynamic_values, styles, require_values=not preview)
        for clause in section.get('clauses', []):
            _builder_text(story, clause['body'], dynamic_values, styles, require_values=not preview)

    heading(6, layout[5])
    privacy = (content.get('sourceStatements') or {}).get('dataProcessing')
    if privacy:
        story.append(Paragraph('Privacy information', styles['heading']))
        story.append(Paragraph(escape(privacy), styles['body']))
    story.append(CondPageBreak(45*mm))
    story.append(Paragraph('Terms and Conditions', styles['heading']))
    story.append(Paragraph('Version ' + escape(str(snapshot.get('termsVersion') or '')), styles['small']))
    for part in content.get('termsParts', []):
        story.append(Paragraph(escape(part['heading']), styles['heading']))
        for line in part['body'].splitlines():
            if not line.strip():
                story.append(Spacer(1, 1.3*mm))
            else:
                legal_style = styles['legal-heading'] if re.match(r'^\*\*\d+\.\s', line) else styles['legal']
                story.append(Paragraph(_markdown(line), legal_style))
        part_key = f'declarations.terms_part_{part["number"]}_accepted'
        if part_key in details:
            _field(story, labels[part_key], decisions.get(f'terms_part_{part["number"]}_accepted'), styles)
    story.append(CondPageBreak(70*mm))
    story.append(Paragraph('Mandatory declarations and legal acceptance', styles['heading']))
    for key, path in (('authority', 'representative.authority_declared'),
                      ('employer', 'declarations.employer'), ('terms', 'declarations.terms_accepted'),
                      ):
        statement = next((row['text'] for row in content.get('contractDeclarations', []) if row['key'] == key), '')
        if statement:
            story.append(Paragraph(escape(statement), styles['body']))
        group, field = path.split('.', 1)
        _field(story, labels[path], answers.get(group, {}).get(field), styles)
    _field(story, labels['declarations.accuracy'], decisions.get('accuracy'), styles)
    story.append(CondPageBreak(65*mm))
    story.append(Paragraph('Optional consents', styles['heading']))
    for key, path in (('marketing', 'declarations.marketing_consent'),
                      ('logo', 'declarations.logo_consent')):
        statement = next((row['text'] for row in content.get('contractDeclarations', []) if row['key'] == key), '')
        if statement:
            story.append(Paragraph(escape(statement), styles['body']))
        group, field = path.split('.', 1)
        _field(story, labels[path], answers.get(group, {}).get(field), styles)
    _render_form_fields(story, content, answers, 'declarations', {'custom'}, styles)

    story.append(PageBreak())
    _section(story, 7, 'Review & Sign', styles)
    story.append(Paragraph('The Employer Representative must review this exact issued PDF before signing. '
                           'The provider countersignature is a separate subsequent action.', styles['body']))
    execution = Table([[
        [Paragraph('Employer Representative', styles['heading']),
         Paragraph(escape(str(rep.get('name') or 'Designated representative')), styles['body']),
         Paragraph(escape(str(rep.get('position') or 'Signing capacity to be confirmed')), styles['small']),
         Spacer(1, 18*mm), Paragraph(EMPLOYER_SIGNATURE_NOTE, styles['small'])],
        [Paragraph(escape(provider_name), styles['heading']),
         Paragraph('Separate provider countersignature', styles['body']),
         Spacer(1, 25*mm), Paragraph(PROVIDER_SIGNATURE_NOTE, styles['small'])],
    ]], colWidths=[85*mm, 85*mm], hAlign='LEFT')
    execution.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOX', (0, 0), (-1, -1), .5, colors.HexColor('#D8D3DD')),
        ('LINEBEFORE', (1, 0), (1, -1), .5, colors.HexColor('#D8D3DD')),
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#FBF9FD')),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(execution)
    story.append(Spacer(1, 8*mm))
    _field(story, 'Document reference', ref, styles)
    story.append(Paragraph('Signature images, verified identity, timestamps and document hashes are '
                           'recorded in the separate signed artifact and audit evidence.', styles['small']))
    if preview and content.get('missingClauses'):
        story.append(Paragraph('Legal review outstanding: ' + escape('; '.join(content['missingClauses'])), styles['small']))
    preview_label = ('LEGAL REVIEW OUTSTANDING - UNAPPROVED - NOT FOR SIGNING'
                     if preview and content.get('missingClauses') else 'DRAFT PREVIEW - NOT ISSUED OR SIGNABLE')
    def frame(canvas, doc):
        _frame(canvas, doc, reference=ref, preview=preview, fictional=fictional,
               preview_label=preview_label, provider=provider)
    document.build(story, onFirstPage=frame, onLaterPages=frame)
    return stream.getvalue()


def _render(snapshot, *, issue_id, issued_at, preview):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak

    content = snapshot['templateContent']
    if content.get('schemaVersion') == 2:
        return _render_redesign(snapshot, issue_id=issue_id, issued_at=issued_at, preview=preview)
    provider = snapshot.get('learningProvider')
    parties = provider_fields(provider)
    provider_name = parties[0][1]
    font = _font()
    styles = _styles(font)
    answers = snapshot.get('contractAnswers') or {}
    org = answers.get('organisation') or {}
    rep = answers.get('representative') or {}
    learner = answers.get('learner') or {}
    programme = answers.get('programme') or {}
    manager = answers.get('line_manager') or {}
    skills = answers.get('functional_skills') or {}
    decisions = answers.get('declarations') or {}
    schedule = programme.get('schedule') if isinstance(programme.get('schedule'), dict) else {}
    schedule = schedule or {}
    ref = f'COS-{str(issue_id).replace("-", "")[:12].upper()}' if issue_id else 'COS-PREVIEW'
    stream = BytesIO()
    fictional = preview or str(snapshot.get('termsVersion') or '').startswith(('PHASE8-FICTIONAL-TEST-', 'FICTIONAL-UNIT-TEST'))
    document = SimpleDocTemplate(stream, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
                                 topMargin=(46 if preview else 42 if fictional else 38)*mm,
                                 bottomMargin=20*mm, title='Contract of Services',
                                 author=provider_name, invariant=True)
    story = [Paragraph('Contract of Services', styles['title']),
             Paragraph('Preliminary apprenticeship employer agreement', styles['small'])]
    if preview:
        warning = ('This review copy contains incomplete, unapproved original legal text. '
                   if content.get('missingClauses') else 'Fictional template and contract preview. ')
        story.append(Paragraph(warning + 'It cannot be issued, accepted or signed.', styles['body']))

    _section(story, 1, 'Contract Particulars', styles)
    _field(story, 'Contract reference', ref, styles)
    _field(story, 'Document status', 'Unapproved preview' if preview else 'Issued unsigned document', styles)
    _field(story, 'Issued date', _date(issued_at) if issued_at else 'Not issued', styles)
    _field(story, 'Terms version', snapshot.get('termsVersion'), styles)
    for label, value in parties:
        _field(story, f'Provider {label.lower()}', value, styles)

    from .form_layout import validate_layout
    layout = validate_layout(content.get('formLayout'))
    section_number = 1
    modern_programme = any(item['path'] == 'programme.planned_start_date' and item['visible']
                           for section in layout for item in section['fields'])
    for form_section in layout:
        if form_section.get('visible') is False:
            continue
        section_number += 1
        key = form_section['key']
        _section(story, section_number, form_section['title'], styles)
        if form_section['description']:
            story.append(Paragraph(escape(form_section['description']), styles['small']))
        if key == 'employer':
            _render_form_fields(story, content, answers, key, {'organisation', 'representative', 'custom'}, styles)
        elif key == 'learner':
            _render_form_fields(story, content, answers, key, {'learner', 'custom'}, styles)
        elif key == 'programme':
            _render_form_fields(story, content, answers, key, {'programme', 'funding', 'custom'}, styles)
            if not modern_programme:
                _field(story, 'Cohort', schedule.get('name'), styles)
                _field(story, 'Programme start', _date(schedule.get('startDate') or schedule.get('start')), styles)
                _field(story, 'Programme end', _date(schedule.get('endDate') or schedule.get('end')), styles)
                _field(story, 'Programme duration', schedule.get('duration') or
                       (f'{schedule["durationMonths"]} months' if schedule.get('durationMonths') else ''), styles)
                _field(story, 'Published delivery model', schedule.get('deliveryModel'), styles)
                _field(story, 'Published delivery notes', schedule.get('deliveryNotes'), styles)
                for index, module in enumerate(schedule.get('modules') or [], 1):
                    if isinstance(module, dict):
                        description = module.get('title', '')
                        if module.get('sessions'):
                            description += f' ({module["sessions"]} sessions)'
                        _field(story, f'Schedule module {index}', description, styles)
            if (schedule.get('startDate') or schedule.get('start')) and org.get('agreement_expires_at'):
                try:
                    start = date.fromisoformat(schedule.get('startDate') or schedule.get('start'))
                    expiry = date.fromisoformat(org['agreement_expires_at'])
                    if start > expiry:
                        story.append(Paragraph('Schedule review: the programme start falls after the stated '
                                               'agreement expiry.', styles['small']))
                    if schedule.get('endDate') and date.fromisoformat(schedule['endDate']) < start:
                        story.append(Paragraph('Schedule review: the programme end falls before its start.',
                                               styles['small']))
                except ValueError:
                    pass
        elif key == 'manager':
            _render_form_fields(story, content, answers, key, {'line_manager', 'functional_skills', 'custom'}, styles)
        elif key == 'declarations':
            declaration_paths = {'authority': 'representative.authority_declared',
                                 'employer': 'declarations.employer', 'terms': 'declarations.terms_accepted',
                                 'logo': 'declarations.logo_consent'}
            fields = {item['path']: item for item in form_section['fields']}
            for row in content.get('contractDeclarations', []):
                path = declaration_paths.get(row.get('key'))
                item = fields.get(path) if path else None
                if not item or not item['visible']:
                    continue
                group, field_key = path.split('.', 1)
                story.append(Paragraph(escape(row.get('text', '')), styles['body']))
                value = answers.get(group, {}).get(field_key)
                _field(story, item['label'], 'Not recorded' if value is None else value, styles)
            _render_form_fields(story, content, answers, key, {'custom'}, styles)
        else:
            _render_form_fields(story, content, answers, key, {'custom'}, styles)
    # Unadopted source statements are editorial reference material. Keep them
    # separate from contractual consent in the incomplete review preview.
    if preview:
        statements = content.get('sourceStatements') or {}
        for key in ('dataProcessing', 'marketing'):
            if statements.get(key):
                story.append(Paragraph('Original reference statement (not an active consent): ' +
                                       escape(statements[key]), styles['small']))

    builder_sections = content.get('builderSections') or []
    if builder_sections:
        dynamic_values = {
            'learner.name': learner.get('name'), 'learner.email': learner.get('email'),
            'organisation.name': org.get('name'),
            'organisation.company_registration_number': org.get('company_registration_number'),
            'organisation.address_1': org.get('address_1'),
            'representative.name': rep.get('name'), 'representative.email': rep.get('email'),
            'programme.title': programme.get('title') or PROGRAMMES.get(programme.get('programme_ref')),
            'programme.programme_ref': programme.get('programme_ref'),
            'programme.start_date': schedule.get('startDate') or schedule.get('start'),
            'programme.planned_end_date': schedule.get('endDate') or schedule.get('end'),
            'line_manager.name': manager.get('name') or rep.get('name') if manager.get('same_as_representative') else manager.get('name'),
            'contract.reference': ref, 'contract.date': _date(issued_at) if issued_at else 'Not issued',
            'provider.name': provider_name,
        }
        for section in builder_sections:
            if not section.get('body') and not any(clause.get('body') for clause in section.get('clauses', [])):
                continue
            story.append(Paragraph(escape(section['heading']), styles['heading']))
            if section.get('body'):
                _builder_text(story, section['body'], dynamic_values, styles, require_values=not preview)
            for clause in section.get('clauses', []):
                _builder_text(story, clause['body'], dynamic_values, styles, require_values=not preview)

    story.append(PageBreak())
    _section(story, section_number + 1, 'Terms and Conditions', styles)
    story.append(Paragraph(f'Version {escape(str(snapshot.get("termsVersion") or ""))}', styles['small']))
    for part in content.get('termsParts', []):
        story.append(Paragraph(escape(part['heading']), styles['heading']))
        heading_style = styles['heading']
        heading_pending = False
        for line in part['body'].splitlines():
            if line.strip():
                clause_heading = line.strip().startswith('**') and line.strip().endswith('**')
                story.append(Paragraph(_markdown(line), heading_style if clause_heading else styles['legal']))
                heading_pending = clause_heading
            else:
                # Heading spaceAfter already provides the paragraph break;
                # keepWithNext must bind the heading to its opening paragraph.
                if not heading_pending:
                    story.append(Spacer(1, 1.3*mm))
        if not preview:
            story.append(Paragraph('Recorded acceptance of this part: Yes, as part of the approved Terms '
                                   'and Conditions version shown above.', styles['small']))

    story.append(PageBreak())
    _section(story, section_number + 2, 'Issued Document — Intended Signatories', styles)
    story.append(Paragraph('The signatories review this exact issued document before signing. '
                           'The final signed artifact contains the signature images and evidence.', styles['body']))
    _field(story, 'Employer signatory', rep.get('name'), styles)
    _field(story, 'Capacity', rep.get('position') or 'Employer Representative', styles)
    _field(story, 'Provider signatory', f'{provider_name} authorised representative', styles)
    _section(story, section_number + 3, 'Issued Document — Verification Reference', styles)
    _field(story, 'Issue identifier', str(issue_id) if issue_id else 'No issue: preview only', styles)
    _field(story, 'Template version', snapshot.get('termsVersion'), styles)
    _field(story, 'Issued timestamp (UTC)', issued_at.isoformat() if issued_at else 'Not issued', styles)
    story.append(Paragraph('The issued document SHA-256 is recorded with the immutable issue and '
                           'reproduced in the final signature evidence. The final signed PDF is a separate artifact.',
                           styles['small']))
    if preview and content.get('missingClauses'):
        story.append(Paragraph('Missing legal text: ' +
            escape('; '.join(content.get('missingClauses') or [])), styles['small']))

    preview_label = ('INCOMPLETE ORIGINAL TEXT - UNAPPROVED - NOT FOR SIGNING'
                     if content.get('missingClauses') and content.get('legalStatus') != 'approved'
                     else 'DRAFT PREVIEW - NOT ISSUED OR SIGNABLE')
    def frame(canvas, doc):
        _frame(canvas, doc, reference=ref, preview=preview, fictional=fictional,
               preview_label=preview_label, provider=provider)
    document.build(story, onFirstPage=frame, onLaterPages=frame)
    return stream.getvalue()


def render_issued(snapshot, *, issue_id, issued_at):
    """Render only a complete approved frozen template for an immutable issue."""
    content = snapshot['templateContent']
    from .legal_review import published_decision
    from .template_management import validate_content
    validate_content(content, publishing=True, review_decision=published_decision(content))
    if (content.get('legalStatus') != 'approved' or len(content.get('termsParts', [])) != 5
            or content.get('completeParts') != [1, 2, 3, 4, 5]):
        raise ContractConflict('Incomplete legal content cannot be rendered for signing.')
    return _render(snapshot, issue_id=issue_id, issued_at=issued_at, preview=False)


def render_reference_preview(content):
    """Render incomplete original text for manual review, never as an issue."""
    if content.get('legalStatus') == 'approved' or not content.get('missingClauses'):
        raise ContractConflict('Only incomplete, unapproved source text can use this preview.')
    snapshot = {'templateContent': content, 'termsVersion': content.get('termsVersion'),
                'contractAnswers': {
                    'organisation': {'name': 'Fictional Example Employer Ltd', 'address_1': '14 Fictional Road',
                                     'company_registration_number': '12345678', 'agreement_type': 'fixed',
                                     'agreement_expires_at': '2027-11-29'},
                    'representative': {'name': 'Morgan Example', 'position': 'Director',
                                       'email': 'morgan@example.test'},
                    'learner': {'name': 'Avery Example', 'email': 'avery@example.test'},
                    'programme': {'programme_ref': 'ME_L4', 'title': PROGRAMMES['ME_L4'],
                                  'schedule': {'startDate': '2026-12-01', 'endDate': '2027-11-30'}},
                    'line_manager': {'name': 'Jamie Manager'}}}
    return _render(snapshot, issue_id=None, issued_at=None, preview=True)


def render_builder_preview(content):
    """Fictional PDF from unsaved editor content; never an issued contract."""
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


def render_draft_preview(contract, version):
    """Watermarked admin preview; never creates an issue or signing artifact."""
    from .template import approved_terms
    approved = approved_terms(version)
    snapshot = {'contractId': str(contract.pk), 'contractRevision': contract.revision,
                'termsVersion': approved['terms_version'], 'templateContent': version.content,
                'learningProvider': (contract.draft_source or {}).get('learningProvider'),
                'contractAnswers': contract.draft_answers,
                'programmeSnapshot': contract.draft_answers.get('programme', {})}
    return _render(snapshot, issue_id=None, issued_at=None, preview=True)


def _embed_review_signatures(document, signatures):
    """Annotate only recognised signature boxes in a NEW derived artifact.

    Old issued layouts without these anchors retain their signature certificate.
    Never rewrite the stored unsigned PDF or any previously signed artifact.
    """
    import fitz
    from zoneinfo import ZoneInfo
    for page in document:
        if '07 Review & Sign' not in page.get_text():
            continue
        left = page.search_for(EMPLOYER_SIGNATURE_NOTE)
        right = page.search_for(PROVIDER_SIGNATURE_NOTE)
        if not right:
            # A previously issued unsigned PDF may still use the earlier note.
            right = page.search_for('Awaiting authorised KBC signature.')
        if len(left) != 1 or len(right) != 1 or left[0].x1 >= right[0].x0:
            continue
        for signature in signatures:
            employer = signature.signer_party == 'employer_representative'
            anchor = left[0] if employer else right[0]
            # These anchors belong to the two explicitly rendered signature cells.
            x = anchor.x0
            top = anchor.y0 - 54
            page.add_redact_annot(anchor + (-1, -1, 1, 2), fill=(0.973, 0.957, 1))
            page.apply_redactions(images=0, graphics=0)
            page.insert_image(fitz.Rect(x, top, x + 190, top + 44),
                              stream=validate_signature(signature.signature_data), keep_proportion=True)
            if not employer:
                page.insert_text((x, top - 6), signature.signer_name, fontsize=8)
            signed = signature.signed_at.astimezone(ZoneInfo('Europe/London'))
            page.insert_text((x, anchor.y0 + 8), 'Signed ' + signed.strftime('%d %B %Y, %H:%M UK'), fontsize=7)
        break


def render_signed(unsigned_pdf, *, issue_id, unsigned_hash, signatures, fully_executed=True,
                  fictional_preview=False, provider=None):
    """Wrap exact issued pages with a signed cover and certificate; retain source bytes."""
    import fitz
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as pdf_canvas
    from reportlab.platypus import Paragraph

    if len(signatures) > 2:
        raise ContractConflict('Too many signatures for this contract evidence page.')
    original = fitz.open(stream=unsigned_pdf, filetype='pdf')
    fictional = fictional_preview or bool(signatures and str(signatures[0].consent_version).startswith(
        ('PHASE8-FICTIONAL-TEST-', 'FICTIONAL-UNIT-TEST')))
    reference = f'COS-{str(issue_id).replace("-", "")[:12].upper()}'
    provider_name = provider_fields(provider)[0][1]
    cover_stream = BytesIO()
    document_title = ('Fully signed Contract of Services' if fully_executed
                      else 'Employer-signed Contract of Services - provider signature pending')
    cover_page = pdf_canvas.Canvas(cover_stream, pagesize=A4, pageCompression=1,
                                   invariant=1, author=provider_name,
                                   title=document_title)
    class Cover:
        page = 1
    _frame(cover_page, Cover(), reference=reference, preview=False, fictional=fictional, provider=provider)
    cover_page.setFillColor(colors.HexColor(BRAND_DARK))
    cover_page.setFont('Helvetica-Bold', 22)
    cover_page.drawString(18*mm, 230*mm,
                          'FULLY SIGNED AGREEMENT' if fully_executed else 'EMPLOYER-SIGNED AGREEMENT')
    if not fully_executed:
        cover_page.setFont('Helvetica-Bold', 10)
        cover_page.drawString(18*mm, 222*mm, 'Provider countersignature pending')
    cover_page.setFillColor(colors.HexColor(INK))
    cover_page.setFont('Helvetica', 11)
    cover_page.drawString(18*mm, 217*mm, 'Contract of Services')
    cover_page.setFont('Helvetica', 9)
    for index, line in enumerate((
        f'Contract reference: {reference}',
        f'Issue identifier: {issue_id}',
        f'Terms version: {signatures[0].consent_version if signatures else ""}',
        f'Issued unsigned document SHA-256: {unsigned_hash}',
    )):
        cover_page.drawString(18*mm, (195-index*9)*mm, line)
    cover_page.setFillColor(colors.HexColor(BRAND_LIGHT))
    cover_page.roundRect(18*mm, 93*mm, 174*mm, 47*mm, 4*mm, fill=1, stroke=0)
    cover_page.setFillColor(colors.HexColor(BRAND_DARK))
    cover_page.setFont('Helvetica-Bold', 10)
    cover_page.drawString(23*mm, 128*mm, 'Document contents')
    cover_page.setFillColor(colors.HexColor(INK))
    cover_page.setFont('Helvetica', 8.5)
    for index, line in enumerate((
        'The immutable issued agreement and complete accepted Terms and Conditions follow.',
        ('The final signature certificate appears after the issued document.' if fully_executed
         else 'The employer signature certificate follows the issued document.'),
        'The issued document remains separately stored with its original SHA-256.',
    )):
        cover_page.drawString(23*mm, (116-index*7)*mm, line)
    cover_page.showPage()
    cover_page.save()
    output = BytesIO()
    page = pdf_canvas.Canvas(output, pagesize=A4, pageCompression=1,
                             invariant=1, author=provider_name,
                             title='Contract of Services signature evidence')
    class Doc:
        page = len(original) + 2
    _frame(page, Doc(), reference=reference, preview=False, fictional=fictional, provider=provider)
    page.setFillColor(colors.HexColor(BRAND_DARK))
    page.setFont('Helvetica-Bold', 15)
    page.drawString(18*mm, 246*mm,
                    'Final Signature Certificate' if fully_executed else 'Employer Signature Certificate')
    page.setFillColor(colors.HexColor(MUTED))
    page.setFont('Helvetica', 8)
    page.drawString(18*mm, 239*mm, ('Final signed artifact - each signature binds to the issued document below.'
                    if fully_executed else 'Employer-signed artifact - provider countersignature remains pending.'))
    for index, signature in enumerate(signatures):
        top = (225 - index*72)*mm
        capacity = ('Employer Representative' if signature.signer_party == 'employer_representative'
                    else 'Provider countersignatory')
        page.setFillColor(colors.HexColor(BRAND_LIGHT))
        page.roundRect(18*mm, top-59*mm, 174*mm, 62*mm, 3*mm, fill=1, stroke=0)
        page.setFillColor(colors.HexColor(BRAND_DARK))
        page.setFont('Helvetica-Bold', 10)
        page.drawString(23*mm, top-5*mm, capacity)
        identity = Paragraph('<br/>'.join(escape(line) for line in (
            f'Name: {signature.signer_name}',
            f'Verified email: {signature.verified_email}',
            f'Signed: {_date(signature.signed_at)}',
            f'Authority declared: {"Yes" if signature.authority_declared else "Not applicable"}',
        )), ParagraphStyle(f'signature-{index}', fontName=_font(), fontSize=8,
                           leading=12, splitLongWords=1, textColor=colors.HexColor(INK)))
        _width, height = identity.wrap(80*mm, 43*mm)
        if height > 43*mm:
            raise ContractConflict('Signature identity is too long for the evidence page.')
        identity.drawOn(page, 23*mm, top-12*mm-height)
        page.drawImage(ImageReader(BytesIO(validate_signature(signature.signature_data))), 111*mm,
                       top-47*mm, width=67*mm, height=33*mm, preserveAspectRatio=True, mask='auto')
    page.setFillColor(colors.HexColor(BRAND_DARK))
    page.setFont('Helvetica-Bold', 12)
    page.drawString(18*mm, 83*mm, 'Certificate Verification')
    page.setFillColor(colors.HexColor(INK))
    page.setFont('Helvetica', 8)
    for index, line in enumerate((
        f'Issue identifier: {issue_id}',
        f'Terms version: {signatures[0].consent_version if signatures else ""}',
        f'Issued document SHA-256: {unsigned_hash}',
        'This signed artifact is separate from the immutable unsigned issued document.',
    )):
        page.drawString(18*mm, (73-index*7)*mm, line)
    for index, signature in enumerate(signatures):
        party = ('Employer Representative' if signature.signer_party == 'employer_representative'
                 else 'Provider countersignatory')
        page.setFont('Helvetica-Bold', 8)
        page.drawString(18*mm, (43-index*14)*mm, f'{party} - signed {_date(signature.signed_at)}')
        page.setFont('Helvetica', 8)
        page.drawString(18*mm, (37-index*14)*mm,
                        f'UTC timestamp: {signature.signed_at.isoformat()} | '
                        f'{getattr(signature, "signature_method", "drawn signature")} | email verified')
    page.showPage()
    page.save()
    cover = fitz.open(stream=cover_stream.getvalue(), filetype='pdf')
    supplement = fitz.open(stream=output.getvalue(), filetype='pdf')
    final = fitz.open()
    final.insert_pdf(cover)
    final.insert_pdf(original)
    final.insert_pdf(supplement)
    _embed_review_signatures(final, signatures)
    final.set_metadata({'title': document_title,
                        'author': provider_name})
    result = final.tobytes(garbage=4, deflate=True)
    final.close()
    cover.close()
    supplement.close()
    original.close()
    return result
