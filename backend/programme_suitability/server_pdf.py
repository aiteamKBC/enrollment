"""Canonical Suitability & RPL PDF renderer.

Every live report preview and every newly issued report is rendered here. The
renderer consumes the report's frozen evidence snapshot plus the assessor's
recorded decisions. Historical issued PDF bytes remain in ``RenderHistory``
and are never passed through this renderer again.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import partial
from io import BytesIO
from math import cos, isfinite, pi, sin
from pathlib import Path
from xml.sax.saxutils import escape

from .training_hours import training_hours_summary


SECTION_TITLES = (
    'Learner & Programme Details',
    'Programme Understanding',
    'Programme Suitability Assessment',
    'Skills Radar - Initial Assessment',
    'CV, Qualifications & PLR Evidence',
    'Recognition of Prior Learning Assessment',
    'Final Assessment & Recommendation',
    'Declarations & Signatures',
)


def _text(value, fallback=''):
    if value is None:
        return fallback
    if isinstance(value, (list, tuple)):
        return ', '.join(str(item).strip() for item in value if str(item).strip()) or fallback
    return str(value).strip() or fallback


def _date(value):
    if not value:
        return ''
    if isinstance(value, (datetime, date)):
        parsed = value
    else:
        raw = str(value).strip()
        try:
            parsed = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        except ValueError:
            return raw
    return parsed.strftime('%d %B %Y')


def _hours(value, fallback='Not available'):
    if value in (None, ''):
        return fallback
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return _text(value, fallback)
    if not number.is_finite():
        return fallback
    display = format(number, 'f')
    return f"{display.rstrip('0').rstrip('.') if '.' in display else display} hours"


def _safe_dict(value):
    return value if isinstance(value, dict) else {}


def _safe_list(value):
    return value if isinstance(value, list) else []


def _programme_date_rows(report, programme):
    # The snapshot predates finalisation. Use the approval copied onto this
    # report, never mutable learner or assessment records, for approved dates.
    versions = _safe_dict(getattr(report, 'source_versions', {}))
    approved = _safe_dict(versions.get('programmeDates'))
    if getattr(report, 'status', '') == 'finalised' and approved.get('status') == 'approved':
        return [
            ('Official programme start date', _date(approved.get('startDate'))),
            ('Practical training end date', _date(approved.get('practicalTrainingEndDate') or approved.get('endDate'))),
            ('Apprenticeship end date', _date(approved.get('apprenticeshipEndDate'))),
        ]
    return [('Practical start date', _date(programme.get('startDate') or getattr(report, 'practical_start_date', '')))]


def _radar_score(value, maximum):
    if isinstance(value, bool):
        return None
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return score if isfinite(score) and 1 <= score <= maximum else None


# Match the five score bands used in the Skills Radar questionnaire.
RADAR_BANDS = (
    (2, '#15803D', '#DCFCE7', '#14532D', '1'),
    (4, '#65A30D', '#ECFCCB', '#365314', '2–3'),
    (6, '#CA8A04', '#FEF9C3', '#713F12', '4–5'),
    (8, '#EA580C', '#FFEDD5', '#7C2D12', '6–7'),
    (10, '#B91C1C', '#FEE2E2', '#7F1D1D', '8–9'),
)
RADAR_UNANSWERED = ('#64748B', '#F1F5F9', '#475569', 'Unanswered')


def _radar_colours(score):
    if score is None:
        return RADAR_UNANSWERED[:3]
    rounded = int(score + .5)
    return next((fill, tint, text) for upper, fill, tint, text, _ in RADAR_BANDS if rounded < upper)


def _radar_categories(items):
    """Group frozen responses, never substitute precomputed summary averages."""
    categories = {'Knowledge': [], 'Skills': [], 'Behaviours': []}
    names = {'knowledge': 'Knowledge', 'skill': 'Skills', 'skills': 'Skills',
             'behaviour': 'Behaviours', 'behaviours': 'Behaviours',
             'behavior': 'Behaviours', 'behaviors': 'Behaviours'}
    for item in items:
        category = names.get(_text(item.get('kind')).casefold())
        if category:
            categories[category].append((_text(item.get('code'), str(len(categories[category]) + 1)),
                                         _radar_score(item.get('score'), 9)))
    result = []
    for name, rows in categories.items():
        scores = [score for _, score in rows if score is not None]
        result.append({'name': name, 'rows': rows,
                       'average': sum(scores) / len(scores) if scores else None})
    return result


def render_report(report) -> bytes:
    """Render one draft or finalised report with the approved branded design."""
    from reportlab.lib import colors
    from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, Rect, String
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (
        BaseDocTemplate, CondPageBreak, Frame, KeepTogether, LongTable,
        NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
    )

    snapshot = _safe_dict(getattr(report, 'source_snapshot', {}))
    learner = _safe_dict(snapshot.get('learner'))
    programme = _safe_dict(snapshot.get('programme'))
    understanding = _safe_list(snapshot.get('programmeUnderstanding'))
    suitability = _safe_dict(snapshot.get('programmeSuitability'))
    skills = _safe_dict(snapshot.get('skillsRadar'))
    evidence = _safe_dict(snapshot.get('evidence'))
    training = _safe_dict(snapshot.get('trainingPlan'))

    purple = colors.HexColor('#7043A0')
    purple_dark = colors.HexColor('#522A7E')
    purple_line = colors.HexColor('#E1D3EE')
    purple_wash = colors.HexColor('#F5EEFA')
    ink = colors.HexColor('#1D1920')
    muted = colors.HexColor('#534C58')
    white = colors.white
    page_margin = 18 * mm
    content_width = A4[0] - 2 * page_margin

    styles = getSampleStyleSheet()
    title = ParagraphStyle('rpl-title', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=20, leading=23, textColor=purple_dark, alignment=TA_LEFT, spaceAfter=4)
    subtitle = ParagraphStyle('rpl-subtitle', parent=styles['BodyText'], fontName='Helvetica', fontSize=8, leading=11, textColor=muted, spaceAfter=0)
    section_title = ParagraphStyle('rpl-section', parent=styles['Heading2'], fontName='Helvetica-Bold', fontSize=11, leading=14, textColor=ink, spaceAfter=0)
    meta = ParagraphStyle('rpl-meta', parent=styles['BodyText'], fontName='Helvetica-Bold', fontSize=6.5, leading=8, textColor=muted, alignment=TA_RIGHT)
    body = ParagraphStyle('rpl-body', parent=styles['BodyText'], fontName='Helvetica', fontSize=8.3, leading=11.2, textColor=ink, spaceAfter=0)
    small = ParagraphStyle('rpl-small', parent=body, fontSize=7.1, leading=9.2, textColor=muted)
    label = ParagraphStyle('rpl-label', parent=body, fontName='Helvetica-Bold', fontSize=7, leading=9, textColor=purple_dark)
    table_head = ParagraphStyle('rpl-table-head', parent=label, fontSize=6.7, leading=8.2)
    signature_title = ParagraphStyle('rpl-signature-title', parent=label, alignment=TA_CENTER)

    def p(value, style=body, fallback=''):
        return Paragraph(escape(_text(value, fallback)).replace('\n', '<br/>'), style)

    def section(number, heading, note, content=()):
        number_style = ParagraphStyle('rpl-section-number', parent=label, fontSize=9, leading=11, alignment=TA_CENTER, textColor=ink)
        number_box = Table([[p(f'{number:02d}', number_style)]], colWidths=[9.7 * mm], rowHeights=[8.4 * mm], cornerRadii=[5] * 4, style=TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), purple_wash), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]))
        return KeepTogether([
            Spacer(1, 5 * mm),
            Table([[number_box, p(heading, section_title), p(note.upper(), meta)]], colWidths=[13 * mm, content_width - 51 * mm, 38 * mm], style=TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ])),
            Spacer(1, 5 * mm if number == 4 else 2.5 * mm),
            *content,
        ])

    def data_table(headings, rows, widths, *, first_column_bold=False):
        content = [[p(item, table_head) for item in headings]]
        for row in rows:
            content.append([p(value, label if first_column_bold and index == 0 else body, '—') for index, value in enumerate(row)])
        value = LongTable(content, colWidths=widths, repeatRows=1, hAlign='LEFT', splitByRow=1, splitInRow=1)
        commands = [
            ('BACKGROUND', (0, 0), (-1, 0), purple_wash), ('TEXTCOLOR', (0, 0), (-1, 0), purple_dark),
            ('BOX', (0, 0), (-1, -1), 0.45, purple_line), ('INNERGRID', (0, 0), (-1, -1), 0.3, purple_line),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 5),
            ('RIGHTPADDING', (0, 0), (-1, -1), 5), ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]
        if len(content) > 1:
            commands.append(('ROWBACKGROUNDS', (0, 1), (-1, -1), [white, colors.HexColor('#FCFAFE')]))
        value.setStyle(TableStyle(commands))
        return value

    def narrative(heading, text, fallback='Not recorded'):
        card = Table([[p(heading.upper(), label)], [p(text, body, fallback)]], colWidths=[174 * mm], repeatRows=1, splitByRow=1, splitInRow=1, style=TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), purple_wash), ('BOX', (0, 0), (-1, -1), 0.45, purple_line),
            ('LINEBELOW', (0, 0), (-1, 0), 0.35, purple_line), ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6), ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))
        return [card, Spacer(1, 2.5 * mm)]

    def radar_panels(categories):
        chart_height, card_height, gap = 65 * mm, 21 * mm, 3 * mm
        width = (content_width - 2 * gap) / 3
        legend_height = 8 * mm
        height = chart_height + card_height + gap + legend_height
        drawing = Drawing(content_width, height)
        for column, category in enumerate(categories):
            left = column * (width + gap)
            bottom = legend_height + card_height + gap
            drawing.add(Rect(left, bottom, width, chart_height, rx=7, ry=7,
                             strokeColor=purple_line, strokeWidth=0.6, fillColor=white))
            drawing.add(String(left + width / 2, height - 8 * mm, category['name'],
                               fontName='Helvetica-Bold', fontSize=10, fillColor=purple_dark, textAnchor='middle'))
            rows = category['rows']
            count = max(3, len(rows))
            cx, cy, radius = left + width / 2, bottom + 31 * mm, 18 * mm

            def point(index, fraction):
                angle = pi / 2 - 2 * pi * index / count
                return cx + cos(angle) * radius * fraction, cy + sin(angle) * radius * fraction

            for ring in (3, 6, 9):
                drawing.add(Polygon([v for i in range(count) for v in point(i, ring / 9)],
                                    fillColor=None, strokeColor=purple_line, strokeWidth=0.5))
            for index, (code, score) in enumerate(rows):
                drawing.add(Line(cx, cy, *point(index, 1), strokeColor=purple_line, strokeWidth=0.4))
                # Stagger dense labels without omitting any saved response.
                x, y = point(index, 1.1 + 0.2 * (index % 2) if len(rows) > 24 else 1.17)
                drawing.add(String(x, y - 2, code, fontName='Helvetica', fontSize=5 if len(rows) > 24 else 6,
                                   fillColor=muted, textAnchor='middle'))
            points = [point(i, score / 9) if score is not None else None
                      for i, (_, score) in enumerate(rows)]
            if len(points) >= 3 and all(xy is not None for xy in points):
                drawing.add(Polygon([v for xy in points for v in xy],
                                    fillColor=colors.Color(purple.red, purple.green, purple.blue, alpha=0.18),
                                    strokeColor=purple, strokeWidth=1.4))
            # Missing answers have no plotted point and never become zero.
            for xy, (_, score) in zip(points, rows):
                if xy is not None:
                    drawing.add(Circle(*xy, 2.1, fillColor=colors.HexColor(_radar_colours(score)[0]),
                                       strokeColor=white, strokeWidth=0.4))
            answered = sum(score is not None for _, score in rows)
            drawing.add(String(cx, bottom + 5 * mm,
                               f'{answered} saved responses' if answered else 'No saved scores',
                               fontName='Helvetica', fontSize=7, fillColor=muted, textAnchor='middle'))
            average = category['average']
            _, tint, text = _radar_colours(average)
            drawing.add(Rect(left, legend_height, width, card_height, rx=7, ry=7,
                             strokeColor=purple_line, strokeWidth=0.6, fillColor=colors.HexColor(tint)))
            drawing.add(String(cx, legend_height + card_height - 6 * mm, category['name'] + ' average',
                               fontName='Helvetica', fontSize=8, fillColor=purple_dark, textAnchor='middle'))
            drawing.add(String(cx, legend_height + 5 * mm, f'{average:.1f}/9' if average is not None else 'Not available',
                               fontName='Helvetica-Bold', fontSize=16 if average is not None else 10,
                               fillColor=colors.HexColor(text), textAnchor='middle'))
        legend = [(fill, label) for _, fill, _, _, label in RADAR_BANDS] + [(RADAR_UNANSWERED[0], RADAR_UNANSWERED[3])]
        for index, (colour, label) in enumerate(legend):
            x = (index + .35) * content_width / len(legend)
            drawing.add(Circle(x, 3 * mm, 2.6, fillColor=colors.HexColor(colour), strokeColor=None))
            drawing.add(String(x + 5, 3 * mm - 2.5, label, fontName='Helvetica', fontSize=7, fillColor=ink))
        return drawing

    status = _text(getattr(report, 'status', 'draft'), 'draft').upper()
    reference = _text(getattr(report, 'report_reference', ''), 'DRAFT')
    report_version = _text(getattr(report, 'report_version', 1), '1')
    report_revision = _text(getattr(report, 'revision', 0), '0')
    logo_path = Path(__file__).resolve().parents[1] / 'learner_api' / 'assets' / 'kbc-logo.png'

    def page_frame(canvas, document, *, evidence_page=False):
        canvas.saveState()
        width, height = A4
        right = width - page_margin
        canvas.setFillColor(purple)
        canvas.rect(0, height - 3 * mm, width, 3 * mm, fill=1, stroke=0)
        if document.page == 1:
            try:
                canvas.drawImage(ImageReader(str(logo_path)), page_margin, height - 25 * mm, width=38 * mm, height=16 * mm, preserveAspectRatio=True, anchor='sw', mask='auto')
            except Exception:
                canvas.setFont('Helvetica-Bold', 7.5)
                canvas.setFillColor(purple_dark)
                canvas.drawString(page_margin, height - 17 * mm, 'KENT BUSINESS COLLEGE')
        canvas.setFont('Helvetica-Bold', 9.5)
        canvas.setFillColor(ink)
        report_title = 'SUITABILITY & RECOGNITION OF PRIOR LEARNING REPORT'
        if document.page == 1:
            canvas.setFont('Helvetica-Bold', 7.2)
            canvas.drawRightString(right, height - 14 * mm, report_title)
        else:
            canvas.drawString(page_margin, height - 17 * mm, report_title)
        if evidence_page:
            canvas.setFont('Helvetica', 8)
            canvas.setFillColor(muted)
            canvas.drawString(page_margin, height - 26 * mm, 'SKILLS RADAR & AVAILABLE EVIDENCE')
        canvas.setFillColor(purple_wash)
        pill_y = height - (23 if document.page == 1 else 17.5) * mm
        canvas.roundRect(right - 35 * mm, pill_y, 35 * mm, 7 * mm, 3.5 * mm, fill=1, stroke=0)
        canvas.setFillColor(purple_dark)
        canvas.setFont('Helvetica-Bold', 6.7)
        canvas.drawString(right - 31.5 * mm, pill_y + 2.45 * mm, status)
        canvas.setStrokeColor(purple_line)
        canvas.setLineWidth(0.5)
        header_bottom = height - (31.5 if evidence_page else 28) * mm
        canvas.line(page_margin, header_bottom, right, header_bottom)
        canvas.line(page_margin, 13 * mm, right, 13 * mm)
        canvas.setFillColor(muted)
        canvas.setFont('Helvetica', 6.7)
        canvas.drawString(page_margin, 8 * mm, 'Kent Business College | Suitability & RPL assessment report')
        canvas.setFont('Helvetica-Bold', 6.9)
        canvas.drawRightString(right, 8 * mm, f'Page {document.page}')
        canvas.restoreState()

    story = [
        Spacer(1, 3 * mm), p('Suitability & Recognition\nof Prior Learning Report', title),
        p('ENROLMENT SYSTEM  /  LEARNER ASSESSMENT', subtitle), Spacer(1, 2 * mm),
        Table([[p(f'REPORT {reference}', label), p(f'VERSION {report_version}  |  REVISION {report_revision}', label)]], colWidths=[112 * mm, 62 * mm], style=TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), purple_wash), ('BOX', (0, 0), (-1, -1), 0.45, purple_line),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6), ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5), ('ALIGN', (-1, 0), (-1, -1), 'RIGHT'),
        ])),
    ]

    story += [section(1, SECTION_TITLES[0], 'Auto-populated')]
    story += [data_table(('FIELD', 'RECORDED VALUE'), [
        ('Learner name', learner.get('name')), ('Learner reference', learner.get('reference') or learner.get('id')),
        ('Employer / organisation', learner.get('employer')), ('Job title', learner.get('jobTitle')),
        ('Programme', programme.get('name') or programme.get('id')), ('Programme level', programme.get('level')),
        *_programme_date_rows(report, programme),
        ('Assessment captured', _date(snapshot.get('capturedAt'))),
    ], [53 * mm, 121 * mm], first_column_bold=True)]

    story += [section(2, SECTION_TITLES[1], 'Learner responses')]
    understanding_rows = [(f'{index}. {_text(item.get("question"), "Programme understanding")}', item.get('answer')) for index, item in enumerate(understanding, start=1) if isinstance(item, dict)]
    story += [data_table(('QUESTION', 'RECORDED RESPONSE'), understanding_rows or [('Programme understanding', 'No saved response')], [68 * mm, 106 * mm])]

    story += [section(3, SECTION_TITLES[2], 'Assessment evidence')]
    pathway = _text(suitability.get('pathway'))
    if pathway:
        story += narrative('Programme Suitability Pathway', pathway.replace('-', ' ').replace('_', ' ').title())
    suitability_rows = []
    for item in _safe_list(suitability.get('responses')):
        if not isinstance(item, dict):
            continue
        selected = item.get('selectedOptions') or item.get('answers') or []
        labels = [(option.get('label') or option.get('id')) if isinstance(option, dict) else option for option in selected]
        suitability_rows.append((item.get('group') or item.get('question') or 'Programme suitability', labels))
    story += [data_table(('GROUP / QUESTION', 'SAVED ANSWERS'), suitability_rows or [('Programme suitability', 'No saved selection')], [68 * mm, 106 * mm]), Spacer(1, 2.5 * mm)]
    story += narrative('Approved programme suitability justification', getattr(report, 'suitability_justification', ''), 'Awaiting assessor approval') if getattr(report, 'suitability_reviewed_at', None) else narrative('Programme suitability justification - draft, awaiting assessor approval' if status == 'DRAFT' else 'Programme suitability justification', getattr(report, 'suitability_justification', '') if status == 'DRAFT' else '', 'Awaiting assessor approval')

    scale = 9
    items = [item for item in _safe_list(skills.get('items')) if isinstance(item, dict)]
    story += [NextPageTemplate('Skills Radar'), PageBreak(), section(4, SECTION_TITLES[3], 'Saved self-assessment'),
              radar_panels(_radar_categories(items)), Spacer(1, 3.5 * mm)]
    story += [p('Scores are saved self-assessment scores on a 1–9 scale. Charts summarise saved responses by category; '
                'the detailed competency table appears below. This is initial evidence, not independent proof of prior learning.', small),
              Spacer(1, 3 * mm)]
    if items:
        score_table = data_table(('KSB', 'SAVED ASSESSMENT ITEM', 'SCORE / 9'), [
            (item.get('code') or item.get('id'), item.get('description'),
             item.get('score') if _radar_score(item.get('score'), scale) is not None else 'Not answered') for item in items
        ], [24 * mm, 118 * mm, 32 * mm])
        score_table.setStyle(TableStyle([
            ('BACKGROUND', (2, row), (2, row), colors.HexColor(_radar_colours(_radar_score(item.get('score'), scale))[1]))
            for row, item in enumerate(items, start=1)
        ]))
        story += [score_table]

    story += [section(5, SECTION_TITLES[4], 'Available sources')]
    cv = _safe_dict(evidence.get('cv')); qualifications = _safe_dict(evidence.get('qualifications')); plr = _safe_dict(evidence.get('plr'))
    cv_documents = ', '.join(_text(item.get('filename')) for item in _safe_list(cv.get('documents')) if isinstance(item, dict) and _text(item.get('filename')))
    story += narrative('Curriculum Vitae (CV)', '\n'.join(filter(None, [
        f"Status: {_text(cv.get('status'), 'Not provided').replace('_', ' ').title()}",
        f'Documents: {cv_documents}' if cv_documents else '',
        f"Relevant experience: {_text(cv.get('experience'))}" if _text(cv.get('experience')) else '',
    ])), 'Not provided')
    qualification_rows = [(item.get('label'), item.get('value'), item.get('source')) for item in _safe_list(qualifications.get('items')) if isinstance(item, dict)]
    if qualification_rows:
        story += [data_table(('QUALIFICATION', 'RECORDED VALUE', 'SOURCE'), qualification_rows, [48 * mm, 86 * mm, 40 * mm]), Spacer(1, 2.5 * mm)]
    else:
        story += narrative('Qualifications', qualifications.get('status'), 'Not provided')
    story += narrative('Personal Learning Record (PLR)', plr.get('message') or plr.get('status'), 'Not available')

    relevant = getattr(report, 'relevant_prior_learning', None)
    justified = getattr(report, 'reduction_justified', None)
    finalised = status == 'FINALISED'
    reduction = relevant is True and justified is True
    no_reduction = relevant is False or (relevant is True and justified is False)
    if reduction:
        decision = 'Relevant prior learning - training reduction approved' if finalised else 'Relevant prior learning - training reduction proposed'
        impact = ('The remaining programme hours reflect the approved RPL reduction.' if finalised else
                  'If finalised, the proposed reduction would reduce the programme hours shown below.')
    elif no_reduction:
        decision = 'No relevant prior learning' if relevant is False else 'Relevant prior learning - no training reduction justified'
        impact = ('Full standard Training Plan retained. No RPL reduction was approved.' if finalised else
                  'If finalised, the recorded decision would retain the full standard Training Plan.')
    else:
        decision = 'RPL decision pending'
        impact = 'The training plan impact will be confirmed after the assessor records the RPL decision.'
    rows = list(report.reductions.all()) if reduction else []
    hours = training_hours_summary(training.get('plannedHours'), (row.reduced_hours for row in rows))
    pending = not (reduction or no_reduction)
    story += [section(6, SECTION_TITLES[5], 'Admin decision', [
        *narrative('Assessor-recorded decision', decision),
        *narrative('Training plan impact', impact),
        data_table(
            ('ORIGINAL PROGRAMME HOURS',
             'APPROVED RPL REDUCTION' if finalised or pending else 'PROPOSED RPL REDUCTION',
             'REMAINING PROGRAMME HOURS' if finalised or pending else 'PROJECTED REMAINING HOURS'),
            [(_hours(hours['originalHours']),
              'Pending decision' if pending else _hours(hours['reductionHours']),
              'Pending decision' if pending else _hours(hours['remainingHours']))],
            [58 * mm, 58 * mm, 58 * mm],
        ),
        Spacer(1, 2.5 * mm),
    ])]
    story += narrative('Evidence reviewed by assessor', getattr(report, 'assessor_evidence_review', ''), 'Not recorded')
    if relevant is True and justified is False:
        reason_heading = 'Reason no training reduction was approved' if finalised else 'Reason no training reduction is proposed'
        story += narrative(reason_heading, getattr(report, 'no_reduction_reason', ''), 'Not recorded')
    story += narrative('Approved RPL assessment justification', getattr(report, 'rpl_justification', ''), 'Awaiting assessor approval') if getattr(report, 'rpl_reviewed_at', None) else narrative('RPL assessment justification - draft, awaiting assessor approval' if status == 'DRAFT' else 'RPL assessment justification', getattr(report, 'rpl_justification', '') if status == 'DRAFT' else '', 'Awaiting assessor approval')
    if reduction:
        reduction_rows = []
        for row in rows:
            original = row.planned_hours
            reduced = row.reduced_hours
            reduction_rows.append((row.module_title, _hours(original), _hours(reduced), _hours(original - reduced), _text(row.ksb_codes, '—'), row.evidence))
        story += [data_table(('MODULE', 'ORIGINAL', 'REDUCTION', 'ADJUSTED', 'MAPPED KSBS', 'VERIFIED EVIDENCE'), reduction_rows, [43 * mm, 23 * mm, 23 * mm, 23 * mm, 25 * mm, 37 * mm])]

    review = _safe_dict(_safe_dict(getattr(report, 'source_versions', {})).get('rplAssessment'))
    if review:
        applied = (getattr(report, 'source_versions', {}) or {}).get('planApplication')
        story += narrative('Assessment scope',
            ('The approved official Training Plan was applied on ' + applied['at'] + '. Assigned training: ' + applied['assignedHours'] + ' hours. ILR and contract prices have not been changed.')
            if applied else 'Draft or historical report-only assessment. Official assignments have not been changed by this report. Finalisation of a new learner assessment requires a valid home placement and reviewed curriculum. ILR and contract prices remain unchanged.')
        story += [data_table(('STANDARD MODULE', 'ORIGINAL HOURS', 'DURATION'), [
            (m['title'], _hours(m.get('plannedHours')), f"{m['durationWeeks']} weeks" if m.get('durationWeeks') is not None else 'Not available')
            for m in training.get('modules', [])], [100 * mm, 40 * mm, 34 * mm])]
        proposal = _safe_dict(snapshot.get('proposedPlan'))
        if proposal:
            exclusions = _safe_dict(proposal.get('state')).get('excludedModuleIds', [])
            proposal_modules = _safe_dict(proposal.get('data')).get('modules', [])
            story += narrative('Learner-proposed exclusions - advisory only', ', '.join(m['name'] for m in proposal_modules if m['id'] in exclusions), 'None')
        story += [data_table(('HOURS MEASURE', 'RECORDED VALUE'), [
            ('RPL reduction percentage', format(Decimal(review['reductionPercentage']), '.2f') + '%' if review.get('reductionPercentage') is not None else 'Not available'),
            ('Delivery curriculum difference (not RPL)', _hours(review.get('deliveryHoursDifference'))),
            ('Projected delivery-plan hours', _hours(review.get('projectedDeliveryHours'))),
        ], [87 * mm, 87 * mm])]
        def currency(value):
            return 'Not confirmed' if value is None else '£' + format(Decimal(str(value)), ',.2f')
        story += [Spacer(1, 3 * mm), data_table(('PROGRAMME COST ADJUSTMENT', 'AMOUNT'), [
            ('Original programme price', currency(review.get('originalPrice'))),
            ('EPA cost - unchanged', currency(review.get('epaCost'))),
            ('Training cost excluding EPA', currency(review.get('trainingCost'))),
            ('Suggested reduction - not an approval', currency(review.get('suggestedDiscount'))),
            ('No RPL financial reduction' if no_reduction else 'Assessor-confirmed reduction', currency('0' if no_reduction else review.get('confirmedDiscount'))),
            ('Programme price - unchanged' if no_reduction else ('Approved learner-specific price' if applied else 'Adjusted price - draft'), currency(review.get('originalPrice') if no_reduction else review.get('adjustedPrice'))),
        ], [110 * mm, 64 * mm])]
        story += narrative('Financial adjustment reason', review.get('financialReason'), 'No manual override reason recorded')
        story += narrative('Financial review', f"{review.get('financialReviewedBy') or 'Not yet saved/confirmed'} · {review.get('financialReviewedAt') or ''}")
        if review.get('selectedDeliveries'):
            story += [data_table(('ASSESSED DELIVERY', 'COHORT / DATES', 'APPROVAL' if applied else 'EQUIVALENCE'), [
                (next((m['title'] for m in training.get('modules', []) if m['moduleId'] == (o.get('requiredModuleId') or o.get('academicModuleId') or o['moduleId'])), o['moduleId']),
                 f"{o['cohortName']} / {o['start']} - {o['end']}", 'Finalise approved' if applied else o.get('equivalence', 'unverified'))
                for o in review['selectedDeliveries']], [65 * mm, 79 * mm, 30 * mm])]
        story += narrative('Financial policy', 'The assessor-confirmed reduction becomes the learner-specific price when this suitable report is finalised. Employer agreement, signatures and funding compliance remain subject to their document and reporting checks.')
    story += [CondPageBreak(34 * mm), section(7, SECTION_TITLES[6], 'Final assessment')]
    outcome_labels = {'not_assessed': 'Not assessed', 'suitable': 'Suitable', 'further_assessment': 'Further assessment required'}
    outcome = _text(getattr(report, 'suitability_outcome', 'not_assessed'), 'not_assessed')
    story += [data_table(('FIELD', 'RECORDED VALUE'), [
        ('Suitability outcome', outcome_labels.get(outcome, outcome.replace('_', ' ').title())), ('Report status', status.title()),
        ('Report reference', reference), ('Version / revision', f'{report_version} / {report_revision}'),
        ('Approval date', _date(getattr(report, 'finalised_at', ''))),
    ], [53 * mm, 121 * mm], first_column_bold=True), Spacer(1, 2.5 * mm)]
    story += narrative('Final assessment rationale and recommendation', getattr(report, 'final_summary', ''), 'Not recorded')

    signatures = Table([
        [p('ASSESSOR / ADMIN', signature_title), p('LEARNER', signature_title), p('EMPLOYER / LINE MANAGER', signature_title)],
        [
            p('I have reviewed the evidence and approve the recorded assessment and training recommendation.', small),
            p('The assessment and its outcome have been discussed with me, and I acknowledge this record.', small),
            p('I have discussed the assessment and support the recorded programme recommendation.', small),
        ],
        [p('Name:\n\nSignature:\n\nDate:', small), p('Name:\n\nSignature:\n\nDate:', small), p('Name:\n\nSignature:\n\nDate:', small)],
    ], colWidths=[58 * mm, 58 * mm, 58 * mm], rowHeights=[10 * mm, None, 38 * mm])
    signatures.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), purple_wash), ('BOX', (0, 0), (-1, -1), 0.45, purple_line),
        ('INNERGRID', (0, 0), (-1, -1), 0.35, purple_line), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 6), ('RIGHTPADDING', (0, 0), (-1, -1), 6), ('TOPPADDING', (0, 0), (-1, -1), 6),
    ]))
    story += [section(8, SECTION_TITLES[7], 'Assessor + learner + employer', [
        p('Each declaration is for the named party to make when signing.', small),
        p('The parties confirm that they have reviewed this exact report version. Electronic signatures are recorded against the immutable issued PDF and its checksum.', small),
        Spacer(1, 3 * mm),
        signatures,
    ])]

    output = BytesIO()
    # Match previews and issuance byte for byte for the same finalised revision.
    document = BaseDocTemplate(output, pagesize=A4, invariant=True, title='Suitability & Recognition of Prior Learning Report', author='Kent Business College', subject='Suitability and recognition of prior learning assessment')
    frame = Frame(page_margin, 18 * mm, content_width, A4[1] - 52 * mm, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    document.addPageTemplates([
        PageTemplate('Report', [frame], onPage=page_frame),
        PageTemplate('Skills Radar', [frame], onPage=partial(page_frame, evidence_page=True), autoNextPageTemplate='Report'),
    ])
    document.build(story)
    return output.getvalue()


def render_finalised_report(report) -> bytes:
    """Compatibility entry point used by the immutable issuance workflow."""
    return render_report(report)
