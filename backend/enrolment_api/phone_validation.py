"""Contact telephone format shared by Eligibility and Extended ILR."""
import re

PHONE_RE = re.compile(r'^\+?[\d\s().-]{9,}$')


def valid_phone(value):
    if not isinstance(value, str):
        return False
    number = value.strip()
    return bool(PHONE_RE.fullmatch(number)) and 10 <= len(re.sub(r'\D', '', number)) <= 15
