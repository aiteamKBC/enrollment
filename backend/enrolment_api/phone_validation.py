"""Contact telephone format shared by Eligibility and Extended ILR."""
import re

PHONE_RE = re.compile(r'^\+?[\d\s().-]{9,}$')


def valid_phone(value):
    if not isinstance(value, str):
        return False
    number = value.strip()
    return bool(PHONE_RE.fullmatch(number)) and 10 <= len(re.sub(r'\D', '', number)) <= 15


UK_CONTACT_NUMBER = re.compile(
    r"01(?:1[3-8][0-9]{7}|[2-9][0-9]{8})|02[03489][0-9]{8}"
    r"|03[0347][0-9]{8}|07[1-57-9][0-9]{8}|0800[0-9]{6,7}|0808[0-9]{7}"
)
# UK geographic areas with nine-digit national numbers, as listed in libphonenumber's GB fixed-line metadata.
UK_SHORT_LANDLINE_AREAS = (
    "01204", "01208", "01254", "01276", "01297", "01298", "01363", "01364", "01384", "01386",
    "01404", "01420", "01460", "01461", "01480", "01488", "01524", "01527", "01562", "01566",
    "01606", "01629", "01635", "01647", "01659", "01695", "016977", "01726", "01744", "01750", "01768",
    "01827", "01837", "01884", "01900", "01905", "01935", "01946", "01949", "01963", "01995",
)
UK_CONTACT_FORMAT = "Enter a full UK phone number, including the area code for a landline. For an international number, include the country code."


def clean_eligibility_phone(value):
    """Check common UK formats and preserve explicitly international entries."""
    if not re.fullmatch(r"\+?[0-9\s().-]+", value):
        raise ValueError("Use digits, spaces, brackets or hyphens. Put a + at the start for an international number.")

    compact = re.sub(r"[^0-9+]", "", value)
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    if compact.startswith("+") and not compact.startswith("+44"):
        if not re.fullmatch(r"\+[1-9][0-9]{9,14}", compact):
            raise ValueError("Enter the full international number, including the country code.")
        return value

    national = "0" + re.sub(r"^(?:\+440?|0)", "", compact)
    if not (UK_CONTACT_NUMBER.fullmatch(national) or (len(national) == 10 and national.startswith(UK_SHORT_LANDLINE_AREAS))):
        if len(national) <= 10:
            raise ValueError("This number looks incomplete. Enter the full number, for example 07700 900982 or 020 7946 0123. The leading 0 is optional.")
        raise ValueError(UK_CONTACT_FORMAT)

    # Keep familiar formatting, but add an omitted trunk prefix and remove a
    # redundant trunk prefix from an explicitly international UK number.
    if compact.startswith("+440"):
        return "+44" + national[1:]
    return value if compact.startswith(("0", "+44")) else national
