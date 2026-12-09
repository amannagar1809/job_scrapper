import re

_EMAIL_RE = re.compile(
    r"(?<![\w.+-])[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,}(?![\w-])",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(
    r"(?<![\w])(?:"
    r"\+\d(?:[\s().-]*\d){9,14}"
    r"|(?:\+?91[\s().-]*)?[6-9](?:[\s().-]*\d){9}"
    r")(?!\w)"
)
_HIRING_KEYWORD_RE = re.compile(
    r"\b(?:hiring|roles?|experience|yrs?|years?|developers?|engineers?|openings?)\b",
    re.IGNORECASE,
)
_ROLE_KEYWORD_RE = re.compile(
    r"\b(?:roles?|developers?|engineers?|openings?)\b", re.IGNORECASE
)
_EXPERIENCE_KEYWORD_RE = re.compile(r"\b(?:experience|yrs?|years?)\b", re.IGNORECASE)
_EXPERIENCE_DURATION_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:\+|[-–])?\s*(?:yrs?|years?)\b", re.IGNORECASE
)


def extract_contact_details(text: str) -> tuple[list[str], list[str]]:
    """Return unique email addresses and phone numbers found in post text."""
    emails: list[str] = []
    seen_emails: set[str] = set()
    for match in _EMAIL_RE.finditer(text):
        email = match.group()
        normalized_email = email.casefold()
        if normalized_email not in seen_emails:
            emails.append(email)
            seen_emails.add(normalized_email)

    phone_numbers: list[str] = []
    seen_phone_numbers: set[str] = set()
    for match in _PHONE_RE.finditer(text):
        phone_number = match.group().strip()
        digits = re.sub(r"\D", "", phone_number)

        if phone_number.startswith("+"):
            if not 10 <= len(digits) <= 15:
                continue
            if len(digits) == 12 and digits.startswith("91"):
                digits = digits[2:]
        elif len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        elif len(digits) != 10 or digits[0] not in "6789":
            continue

        if digits not in seen_phone_numbers:
            phone_numbers.append(phone_number)
            seen_phone_numbers.add(digits)

    return emails, phone_numbers


def extract_hiring_role(text: str, fallback_role: str) -> str:
    """Select the strongest role/experience line, or return the supplied fallback."""
    best_line = ""
    best_score = -1

    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if not line:
            continue

        matches = _HIRING_KEYWORD_RE.findall(line)
        if not matches:
            continue

        score = len({match.casefold() for match in matches})
        if _ROLE_KEYWORD_RE.search(line):
            score += 2
        if _EXPERIENCE_KEYWORD_RE.search(line):
            score += 2
        if _EXPERIENCE_DURATION_RE.search(line):
            score += 2

        if score > best_score:
            best_line = line
            best_score = score

    return best_line or fallback_role
