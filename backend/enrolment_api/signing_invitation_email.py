"""The two approved KBC signing invitations, rendered for email clients."""
from html import escape
import os
from urllib.parse import urlsplit

from login.email_azure import BRAND_LOGO_CID, mail_config

PURPLE = '#5114a8'
DEEP = '#2b086b'
PALE = '#f3effc'


def _configured_url(name):
    value = (os.environ.get(name) or '').strip()
    return value if urlsplit(value).scheme == 'https' and urlsplit(value).netloc else ''


def _contact():
    """Only installed sender/optional public contact settings are displayed."""
    email = mail_config()['sender']
    phone = (os.environ.get('KBC_CONTACT_PHONE') or '').strip()
    website = _configured_url('KBC_PUBLIC_WEBSITE_URL')
    parts = [f'<a href="mailto:{escape(email, quote=True)}" style="color:{DEEP};text-decoration:none;">{escape(email)}</a>'] if email else []
    if phone:
        parts.append(escape(phone))
    if website:
        parts.append(f'<a href="{escape(website, quote=True)}" style="color:{DEEP};text-decoration:none;">{escape(website)}</a>')
    return ' &nbsp; | &nbsp; '.join(parts), ' | '.join(x for x in (email, phone, website) if x)


def _button(label, url):
    return f'''<table role="presentation" cellpadding="0" cellspacing="0" border="0" align="center" style="margin:22px auto 18px;"><tr>
      <td align="center" bgcolor="{PURPLE}" style="border-radius:9px;background:{PURPLE};">
        <a href="{escape(url, quote=True)}" style="display:inline-block;padding:16px 29px;color:#ffffff;font-size:16px;font-weight:700;text-decoration:none;border-radius:9px;">{escape(label)} &nbsp; &#8594;</a>
      </td></tr></table>'''


def _rows(items):
    midpoint = (len(items) + 1) // 2
    columns = (items[:midpoint], items[midpoint:])
    cells = []
    for group in columns:
        lines = ''.join(f'<p style="margin:0 0 9px;font-size:14px;line-height:1.35;color:#191329;"><span style="color:#2c963d;font-weight:700;">&#10003;</span> &nbsp; {escape(item["title"])}</p>' for item in group)
        cells.append(f'<td class="item-column" valign="top" width="50%" style="padding:0 8px 0 0;">{lines}</td>')
    return ''.join(cells)


def render(*, role, learner_name, manager_name, items, action_url):
    """Return subject, HTML and text. URLs are ordinary authenticated routes."""
    manager = role == 'manager'
    greeting = manager_name if manager else learner_name
    heading = ('Apprenticeship documents require your review and signature' if manager
               else 'Your apprenticeship documents are ready to read and sign')
    lead = (f'The apprenticeship documents and reviews for your apprentice, {learner_name}, are now ready for your review and signature.' if manager
            else 'Your apprenticeship enrolment has progressed, and your documents and reviews are now ready for your action.')
    instructions = (('Review the apprenticeship documents.', 'Add your signature where required on behalf of your organisation.', 'Confirm the apprenticeship arrangements.') if manager
                    else ('Log in to your learner account.', 'Read and sign your documents.', 'Complete your reviews.'))
    action = 'Review and Sign Documents' if manager else 'Go to My Enrolment'
    subject = (f'Action Required: Apprenticeship Documents Ready for Signature – {learner_name}' if manager
               else 'Your Apprenticeship Documents Are Ready to Sign')
    meeting = _configured_url('KBC_COMPLIANCE_MEETING_URL') if manager else ''
    contact_html, contact_text = _contact()
    instruction_html = ''.join(f'<tr><td width="30" valign="top" style="padding:4px 8px 5px 0;color:{PURPLE};font-weight:700;">{index}.</td><td style="padding:4px 0 5px;font-size:14px;line-height:1.5;">{escape(line)}</td></tr>' for index, line in enumerate(instructions, 1))
    support = ('You can book a short Compliance Meeting with our team to go through the documents or ask any questions.' if manager
               else 'Please contact our Enrolment & Compliance Team using the details below.')
    meeting_html = f'<p style="margin:10px 0 0;"><a href="{escape(meeting, quote=True)}" style="color:{PURPLE};font-weight:700;text-decoration:underline;">Book a Compliance Meeting &#8594;</a></p>' if meeting else ''
    note = ('The learner has been copied into this email for visibility and will receive their own signing instructions separately. If you are not the authorised signatory, please contact the Enrolment Team.' if manager
            else 'Your employer and Kent Business College may also need to complete their signatures before enrolment can progress.')
    # Tables and inline styles work in Outlook; the single media query adjusts mobile gutters.
    html = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <style>@media only screen and (max-width:600px){{.outer{{padding:10px!important}}.inner{{padding:24px 20px!important}}.headline{{font-size:25px!important}}.brand-label{{font-size:13px!important}}.item-column{{display:block!important;width:100%!important;}}}}</style></head>
    <body style="margin:0;padding:0;background:#f7f5fb;color:#1c1530;font-family:Arial,Helvetica,sans-serif;">
    <div style="display:none;font-size:1px;color:#f7f5fb;max-height:0;overflow:hidden;">Your Kent Business College documents and reviews are ready.</div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f7f5fb;"><tr><td class="outer" align="center" style="padding:26px 14px;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:660px;background:#ffffff;border:1px solid #e6ddf6;border-radius:14px;">
    <tr><td class="inner" style="padding:16px 28px;border-bottom:1px solid #e4daf4;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
      <td width="82" valign="middle"><img src="cid:{BRAND_LOGO_CID}" width="80" alt="Kent Business College crest" style="display:block;width:80px;max-width:100%;height:auto;border:0;"></td>
      <td width="102" valign="middle" style="padding-left:5px;color:{DEEP};font-family:Georgia,serif;font-size:16px;font-weight:700;line-height:1.03;">Kent<br>Business<br>College</td>
      <td valign="middle" class="brand-label" style="border-left:1px solid #cfc0ed;padding-left:18px;color:{PURPLE};font-size:15px;font-weight:700;">Apprenticeship Enrolment</td>
      </tr></table></td></tr>
    <tr><td class="inner" style="padding:28px 34px 8px;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td valign="top">
        <h1 class="headline" style="margin:0 0 23px;color:{DEEP};font-size:28px;line-height:1.18;letter-spacing:-.5px;">{escape(heading)}</h1>
      </td><td width="86" align="right" valign="top" style="padding-left:12px;">
        <table role="presentation" width="68" cellpadding="0" cellspacing="0" style="border:2px solid {PURPLE};border-radius:5px;transform:rotate(5deg);"><tr><td style="padding:8px 7px;color:{PURPLE};font-size:12px;line-height:1.5;">&#9632; &#9472;<br>&#9472; &#9472;<br>&#9472; &#9472;<br><span style="font-family:Georgia,serif;font-style:italic;">Signed</span></td></tr></table>
      </td></tr></table>
      <p style="margin:0 0 12px;font-size:15px;line-height:1.5;">Hello <strong>{escape(greeting)}</strong>,</p>
      <p style="margin:0 0 22px;font-size:15px;line-height:1.55;">{escape(lead)}</p>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{PALE};border-radius:11px;"><tr><td style="padding:17px 21px;">
        <h2 style="margin:0 0 11px;color:{DEEP};font-size:19px;">What you need to do</h2>
        <table role="presentation" cellpadding="0" cellspacing="0">{instruction_html}</table>
      </td></tr></table>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:16px;border:1px solid #d8c8f1;border-radius:11px;"><tr><td style="padding:18px 21px;">
        <h2 style="margin:0 0 14px;color:{DEEP};font-size:18px;">&#9633; &nbsp; {('Documents and reviews to review' if manager else 'Documents and reviews ready for you')}</h2>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>{_rows(items)}</tr></table>
      </td></tr></table>
      {_button(action, action_url)}
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{PALE};border-radius:11px;"><tr><td style="padding:16px 21px;">
        <strong style="color:{DEEP};font-size:15px;">{('Need to discuss anything?' if manager else 'Need support?')}</strong>
        <p style="margin:5px 0 0;font-size:14px;line-height:1.5;">{escape(support)}</p>{meeting_html}
      </td></tr></table>
      <p style="margin:18px 0 0;font-size:13px;line-height:1.5;color:#504666;">{escape(note)}</p>
      <p style="margin:20px 0 0;font-size:14px;line-height:1.5;">Kind regards,<br><strong>Kent Business College Enrolment &amp; Compliance Team</strong></p>
    </td></tr>
    <tr><td class="inner" style="padding:16px 34px 20px;border-top:1px solid #ded2ef;font-size:12px;line-height:1.6;color:{DEEP};">{contact_html}</td></tr>
    <tr><td height="6" bgcolor="{PURPLE}" style="font-size:0;line-height:0;">&nbsp;</td></tr></table>
    </td></tr></table></body></html>'''
    lines = [heading, '', f'Hello {greeting},', '', lead, '', 'What you need to do',
             *(f'{index}. {line}' for index, line in enumerate(instructions, 1)), '',
             ('Documents and reviews to review' if manager else 'Documents and reviews ready for you'),
             *(f'- {item["title"]}' for item in items),
             '', f'{action}: {action_url}', '', support]
    if meeting:
        lines.extend(['', f'Book a Compliance Meeting: {meeting}'])
    lines.extend(['', note, '', 'Kind regards,', 'Kent Business College Enrolment & Compliance Team', contact_text])
    return subject, html, '\n'.join(lines)
