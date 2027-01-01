"""Read GCSE evidence and apply the wizard's documented grade threshold."""
import csv
import io
import os
import re
import shutil
import subprocess
import time
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from django.utils import timezone

SUBJECTS = {'gcse-english': 'English', 'gcse-maths': 'Maths'}
UPLOADED_CERTIFICATES = 'I have uploaded my GCSE certificates'
GRADES = (*'987654321', 'A*', *'ABCDEFG', 'U')
MAX_PAGES = 8
MAX_IMAGE_PIXELS = 30_000_000
OCR_SECONDS = 12

CERTIFICATE = re.compile(r'\b(?:general certificate of secondary education|gcse)\b', re.I)
OTHER_DOCUMENT = re.compile(r'\b(?:i\s?gcse|international gcse|international general certificate|personal learning record|predicted grades?|statement of entry|mock exam)\b', re.I)
PROVISIONAL = re.compile(r'\b(?:provisional|statement of results)\b', re.I)
ISSUERS = {
    'AQA': r'\b(?:AQA|assessment and qualifications alliance)\b',
    'Pearson Edexcel': r'\b(?:edexcel|pearson)\b',
    'OCR': r'\b(?:OCR|oxford cambridge and RSA)\b',
    'WJEC / Eduqas': r'\b(?:WJEC|eduqas)\b',
    'CCEA': r'\bCCEA\b',
}
SUBJECT = re.compile(
    r'^\s*(?:gcse\s+)?(?:[A-Z0-9]{2,8}\s+)?'
    r'(?P<name>(?P<english>english(?:\s+(?:language|literature))?)|(?P<maths>mathematics|maths))\b', re.I,
)
COMPONENT = re.compile(r'\b(?:spoken language|speaking|listening|endorsement|component|paper|unit)\b', re.I)
GRADE_WORDS = dict(zip(('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine'), '123456789'))
GRADE_TOKEN = r'A\*|[A-GU1-9]|' + '|'.join(GRADE_WORDS)
GRADE_ROW = re.compile(
    r'^(?:\s*\((?:higher|foundation)(?: tier)?\)|\s*\(9\s*[-–]\s*1\))*'
    r'(?:\s+(?:[0-9][A-Z][A-Z0-9]{2,6}|[0-9]{4,6}))?\s*[:\-–]?\s*(?:grade\s*[:\-]?\s*)?'
    rf'(?P<grade>{GRADE_TOKEN})(?:\s*\((?P<repeat>{GRADE_TOKEN})\))?\s*$', re.I,
)
EXAM_YEAR = re.compile(
    r'\b(?:january|february|march|april|may|june|july|august|september|october|november|december|'
    r'jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|summer|winter|exam series|awarded in|award year)\s+'
    r'((?:19|20)\d{2})\b', re.I,
)


@dataclass(frozen=True)
class PageText:
    page: int
    text: str
    method: str = 'pdf'


def gcse_level(grade):
    if grade in ('9', '8', '7', '6', '5', '4', 'A*', 'A', 'B', 'C'):
        return 2
    if grade in ('3', '2', '1', 'D', 'E', 'F', 'G'):
        return 1
    return None


def review_result(reason='unreadable'):
    return {'status': 'review', 'reason': reason}


def grade_result(grade, **details):
    level = gcse_level(grade)
    return {'status': 'accepted' if level == 2 else 'below_grade', 'grade': grade, 'level': level, **details}


def _normal_name(text):
    plain = unicodedata.normalize('NFKD', text.casefold())
    plain = ''.join(letter for letter in plain if not unicodedata.combining(letter))
    return ' '.join(re.findall(r'[^\W_]+', plain))


def _name_matches(text, name):
    expected = _normal_name(name)
    if len(expected.split()) < 2:
        return False
    for line in text.splitlines():
        normal = _normal_name(line)
        if f' {expected} ' in f' {normal} ':
            return True
        if ',' in line:
            surname, given = line.split(',', 1)
            if _normal_name(f'{given} {surname}') == expected:
                return True
    return False


def _grade(token):
    return GRADE_WORDS.get(token.casefold(), token.upper())


def assess_pages(pages, target, learner_name):
    """Return only the requested slot, unless the same certificate proves both."""
    results = defaultdict(list)
    gcse_seen = False
    verified_page = False
    uncertain = not pages
    readable = False
    for page in pages:
        text = unicodedata.normalize('NFKC', page.text)
        readable |= len(re.findall(r'[A-Za-z]{2,}', text)) >= 6
        if OTHER_DOCUMENT.search(text):
            continue
        if not CERTIFICATE.search(text):
            uncertain |= page.method == 'ocr' and '<?>' in text
            continue
        gcse_seen = True
        issuers = [issuer for issuer, pattern in ISSUERS.items() if re.search(pattern, text, re.I)]
        years = {int(year) for year in EXAM_YEAR.findall(text) if int(year) <= timezone.now().year}
        if not _name_matches(text, learner_name) or len(issuers) != 1 or len(years) != 1 or PROVISIONAL.search(text):
            uncertain = True
            continue
        verified_page = True
        for line in text.splitlines():
            if COMPONENT.search(line):
                continue
            subject = SUBJECT.match(line)
            if not subject:
                continue
            key = 'gcse-maths' if subject.group('maths') else 'gcse-english'
            tail = line[subject.end():]
            if re.match(r'\s+(?:and|qualifications?|results?)\b', tail, re.I):
                continue
            match = GRADE_ROW.fullmatch(tail)
            if not match or (match['repeat'] and _grade(match['grade']) != _grade(match['repeat'])):
                results[key].append(review_result('grade_unclear'))
                continue
            results[key].append(grade_result(
                _grade(match['grade']), subject=subject['name'].title(), awardingBody=issuers[0],
                year=next(iter(years)), page=page.page, method=page.method,
            ))

    outcomes = {}
    for key, rows in results.items():
        grades = {row['grade'] for row in rows if 'grade' in row}
        if len(grades) != 1 or any(row['status'] == 'review' for row in rows):
            outcomes[key] = review_result('grade_unclear')
        else:
            outcomes[key] = rows[0]
    if target not in outcomes:
        result = {'status': 'wrong_document', 'reason': 'subject_missing'} if verified_page and not uncertain else (
            {'status': 'wrong_document', 'reason': 'not_gcse'} if readable and not gcse_seen and not uncertain else review_result()
        )
        return {target: result}
    if outcomes[target]['status'] == 'review':
        return {target: outcomes[target]}
    return {key: row for key, row in outcomes.items() if key == target or row['status'] in {'accepted', 'below_grade'}}


def _ocr_executable():
    configured = os.environ.get('GCSE_TESSERACT_PATH')
    if configured:
        return configured
    found = shutil.which('tesseract')
    if found or os.name != 'nt':
        return found
    path = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Tesseract-OCR' / 'tesseract.exe'
    return str(path) if path.is_file() else None


def _ocr_text(png, deadline):
    executable = _ocr_executable()
    remaining = deadline - time.monotonic()
    if not executable or remaining <= 0:
        return ''
    try:
        result = subprocess.run(
            [executable, 'stdin', 'stdout', '-l', 'eng', '--psm', '6', 'tsv'],
            input=png, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=remaining, check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ''
    lines = defaultdict(list)
    for word in csv.DictReader(io.StringIO(result.stdout.decode('utf-8', errors='replace')), delimiter='\t'):
        if word.get('level') != '5' or not word.get('text'):
            continue
        key = tuple(word[field] for field in ('block_num', 'par_num', 'line_num'))
        # A weak grade must not turn into a pass simply because it looks valid.
        lines[key].append(word['text'] if float(word['conf']) >= 80 else '<?>')
    return '\n'.join(' '.join(words) for words in lines.values())


def read_pages(data):
    """Read a bounded PDF or image locally. No raw document text is retained."""
    import pymupdf
    from PIL import Image, ImageOps

    deadline = time.monotonic() + OCR_SECONDS
    if b'%PDF-' in data[:1024]:
        with pymupdf.open(stream=data, filetype='pdf') as pdf:
            if pdf.needs_pass or len(pdf) > MAX_PAGES:
                return []
            pages = []
            for page in pdf:
                text = page.get_text(sort=True)
                enough_text = len(re.findall(r'[A-Za-z]{2,}', text)) >= 8
                looks_scanned = not CERTIFICATE.search(text) and any(
                    pymupdf.Rect(image['bbox']).get_area() >= page.rect.get_area() * 0.55
                    for image in page.get_image_info()
                )
                if enough_text and not looks_scanned:
                    pages.append(PageText(page.number + 1, text))
                elif time.monotonic() < deadline and _ocr_executable() and not page.rect.is_empty:
                    scale = min(3, 2400 / max(page.rect.width, page.rect.height))
                    image = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY, alpha=False)
                    text = _ocr_text(image.tobytes('png'), deadline)
                    if not text:
                        return []
                    pages.append(PageText(page.number + 1, text, 'ocr'))
                else:
                    return []
            return pages
    with Image.open(io.BytesIO(data), formats=['JPEG', 'PNG']) as image:
        if image.width * image.height > MAX_IMAGE_PIXELS or not _ocr_executable():
            return []
        oriented = ImageOps.exif_transpose(image)
        oriented.thumbnail((2400, 2400))
        buffer = io.BytesIO()
        oriented.convert('L').save(buffer, format='PNG')
        text = _ocr_text(buffer.getvalue(), deadline)
        return [PageText(1, text, 'ocr')] if text else []


def evidence_results(documents):
    """Select the best evidence per slot, excluding blobs without a saved path."""
    priority = {'wrong_document': 0, 'below_grade': 1, 'review': 2, 'reported': 3, 'accepted': 4}
    result = {}
    for item in documents or []:
        if not isinstance(item, dict) or not item.get('path') or item.get('docKind') not in SUBJECTS:
            continue
        slots = item.get('gcseResults') or {item['docKind']: review_result('legacy')}
        for key, assessment in slots.items():
            status = assessment.get('status')
            if key in SUBJECTS and status in priority and (
                key not in result or priority[status] > priority[result[key]['status']]
            ):
                result[key] = assessment
    return result


def both_accepted(cv, results):
    return all(cv.get('gcse' + label) is True and results.get(key, {}).get('status') == 'accepted'
               for key, label in SUBJECTS.items())


def functional_skills_answer(cv, results):
    if both_accepted(cv, results):
        return UPLOADED_CERTIFICATES
    answer = cv.get('functionalSkillsEnrol') or ''
    return '' if answer == UPLOADED_CERTIFICATES else answer
