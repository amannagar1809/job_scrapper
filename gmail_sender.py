import argparse
from email.message import EmailMessage
from email.utils import formataddr
import os
import re
import smtplib
from pathlib import Path
from typing import Any

from bson import ObjectId
from pymongo.errors import PyMongoError

import database


EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class EmailSendError(Exception):
    """A hiring-post email could not be composed or sent."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _field_recipients(post: dict[str, Any], field_names: tuple[str, ...]) -> list[str]:
    value: Any = None
    for field_name in field_names:
        if post.get(field_name) is not None:
            value = post[field_name]
            break
    if value is None:
        return []
    if isinstance(value, str):
        addresses = value.split(",")
    elif isinstance(value, list):
        addresses = value
    else:
        raise EmailSendError(
            f"MongoDB field {field_names[0]} must contain email addresses.",
            422,
        )

    normalized_addresses = []
    for address in addresses:
        if not isinstance(address, str):
            raise EmailSendError(
                f"MongoDB field {field_names[0]} contains an invalid address.",
                422,
            )
        normalized_address = address.strip().lower()
        if not EMAIL_PATTERN.fullmatch(normalized_address):
            raise EmailSendError(
                f"MongoDB field {field_names[0]} contains an invalid email address.",
                422,
            )
        normalized_addresses.append(normalized_address)
    return normalized_addresses


def _recipients(post: dict[str, Any]) -> dict[str, list[str]]:
    source_groups = {
        "to": _field_recipients(post, ("to_emails", "to", "email_ids")),
        "cc": _field_recipients(post, ("cc_emails", "cc")),
        "bcc": _field_recipients(post, ("bcc_emails", "bcc")),
    }

    seen = set()
    groups: dict[str, list[str]] = {"to": [], "cc": [], "bcc": []}
    for group_name, addresses in source_groups.items():
        for address in addresses:
            if address not in seen:
                groups[group_name].append(address)
                seen.add(address)
    if not any(groups.values()):
        raise EmailSendError(
            "The MongoDB hiring post has no recipient addresses.",
            404,
        )
    return groups


def _job_role(post: dict[str, Any]) -> str:
    for key in ("searched_role", "job_title", "hiring_role"):
        value = post.get(key)
        if isinstance(value, str) and value.strip():
            role = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
            role = re.sub(r"#[a-zA-Z0-9._+-]+", "", role)
            role = re.sub(r"\s+", " ", role).strip(" ,")
            if role:
                return role[:120]
    return "the advertised role"


def _required_skills(post: dict[str, Any], limit: int = 8) -> list[str]:
    text = " ".join(
        str(post.get(key, "")).strip()
        for key in ("hiring_role", "full_post_text", "job_title")
        if isinstance(post.get(key), str) and str(post.get(key)).strip()
    )
    if not text:
        return []

    stopwords = {
        "a", "an", "and", "are", "at", "be", "for", "from", "hiring", "in",
        "is", "of", "on", "or", "required", "role", "the", "to", "with",
        "years", "year", "yrs", "experience", "developer", "engineer",
        "analyst", "architect", "consultant", "remote", "contract",
        "location", "mode", "exp", "full", "stack", "fullstack",
    }
    candidates: list[str] = []

    for hashtag in re.findall(r"(?<!\w)#([a-z0-9][a-z0-9._+-]*)", text, re.I):
        label = hashtag.replace("_", " ").replace("-", " ").strip()
        label = re.sub(r"\b(100daysofcode|codenewbie|codinglife|devlife)\b", "", label, flags=re.I)
        label = " ".join(label.split())
        if len(label) >= 2:
            candidates.append(label)

    generic_stopwords = stopwords | {
        "hiring", "position", "vacancy", "opportunity", "drop", "resume",
        "profile", "send", "email", "remote", "location", "visa", "rate",
        "contract", "employment", "work", "mode", "company", "team",
        "required", "requirement", "requirements", "urgent", "c2c",
    }
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]*", text)
    for word in words:
        normalized = re.sub(r"[^a-zA-Z0-9+#.-]", "", word).strip("._")
        if (
            len(normalized) >= 2
            and normalized.lower() not in generic_stopwords
        ):
            candidates.append(normalized)

    role_text = " ".join(
        str(post.get(key, "")).strip()
        for key in ("searched_role", "hiring_role", "job_title")
        if isinstance(post.get(key), str) and str(post.get(key)).strip()
    )
    role_text = re.sub(r"(?<![A-Z])([A-Z]+)", r" \1", role_text)
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]*", role_text)
    cleaned_words = []
    for word in words:
        normalized = re.sub(r"[^a-zA-Z0-9+#.-]", "", word).strip("._")
        if normalized and normalized.lower() not in stopwords:
            cleaned_words.append(normalized)

    for size in (3, 2, 1):
        for index in range(len(cleaned_words) - size + 1):
            phrase = " ".join(cleaned_words[index:index + size]).strip()
            if len(phrase) >= 3 and phrase.lower() not in stopwords:
                candidates.append(phrase)

    deduplicated = []
    seen = set()
    for candidate in candidates:
        key = re.sub(r"[^a-z0-9]+", " ", candidate.lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        deduplicated.append(candidate)
        if len(deduplicated) >= limit:
            break
    return deduplicated


def _role_labels(post: dict[str, Any]) -> list[str]:
    role_text = " ".join(
        str(post.get(key, "")).strip()
        for key in ("searched_role", "job_title", "hiring_role")
        if isinstance(post.get(key), str) and str(post.get(key)).strip()
    )
    labels: list[str] = []

    for hashtag in re.findall(r"(?<!\w)#([a-z0-9][a-z0-9._+-]*)", role_text, re.I):
        label = hashtag.replace("_", " ").replace("-", " ").strip()
        label = re.sub(r"\bdeveloper|engineer|analyst|architect|consultant|hiring|jobs?\b",
                       "", label, flags=re.I)
        label = " ".join(label.split())
        if len(label) >= 2:
            labels.append(label)

    for field in ("searched_role", "job_title", "hiring_role", "full_post_text"):
        value = post.get(field)
        if not isinstance(value, str):
            continue
        if field == "full_post_text":
            value = value[:400]
        value = re.sub(r"#([a-z0-9][a-z0-9._+-]*)", r"\1", value, flags=re.I)
        words = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]*", value)
        stopwords = {
            "a", "an", "and", "for", "hiring", "in", "is", "of", "on", "or",
            "remote", "role", "the", "to", "with", "years", "year", "yrs",
            "experience", "job", "contract", "location", "required",
        }
        cleaned = [word for word in words if word.lower() not in stopwords]
        phrase = " ".join(cleaned).strip()
        phrase = re.sub(
            r"\b(?:developer|engineer|analyst|architect|consultant|position)\b.*$",
            "",
            phrase,
            flags=re.I,
        ).strip()
        if len(phrase) >= 2:
            labels.append(phrase)

    deduplicated = []
    seen = set()
    for label in labels:
        key = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        deduplicated.append(label)
    return deduplicated[:20]


def _experience_years(post: dict[str, Any]) -> int | None:
    text_parts = [
        post.get("hiring_role"),
        post.get("job_title"),
        post.get("full_post_text"),
        post.get("searched_role"),
    ]
    text = " ".join(
        str(part).strip()
        for part in text_parts
        if isinstance(part, str) and part.strip()
    )
    if not text:
        return None

    normalized = re.sub(r"\s+", " ", text.lower())
    exp_field_match = re.search(
        r"\bexp(?:erience)?\s*[:=-]\s*(12|11|10|2[0-9]|1[3-9]|[1-9])"
        r"\s*\+?",
        normalized,
    )
    if exp_field_match:
        return min(10, int(exp_field_match.group(1)))

    range_match = re.search(
        r"\b(12|11|10|2[0-9]|1[3-9]|[1-9])\s*(?:-|to)\s*"
        r"(12|11|10|2[0-9]|1[3-9]|[1-9])\s*\+?\s*(?:yrs?|years?)"
        r"(?:\s*(?:of)?\s*experience)?",
        normalized,
    )
    if range_match:
        return min(10, int(range_match.group(1)))

    experience_patterns = (
        r"\b(12|11|10|2[0-9]|1[3-9]|[1-9])\s*\+\s*"
        r"(?:yrs?|years?)\b",
        r"\b(12|11|10|2[0-9]|1[3-9]|[1-9])\s*(?:yrs?|years?)\b"
        r"(?:\s*(?:of)?\s*experience)?",
        r"\bexperience\b.{0,30}?\b(12|11|10|2[0-9]|1[3-9]|[1-9])\s*\+?"
        r"\s*(?:yrs?|years?)\b",
    )
    for pattern in experience_patterns:
        match = re.search(pattern, normalized)
        if match:
            return min(10, int(match.group(1)))
    return None


def _sender_name(sender_name: str | None, sender_email: str) -> str:
    if not sender_name:
        sender_name = sender_email.partition("@")[0]
    clean_name = re.sub(r"[\x00-\x1f\x7f/\\]+", " ", sender_name)
    clean_name = " ".join(clean_name.split())[:120]
    if not clean_name:
        raise EmailSendError("GMAIL_SENDER_NAME must not be empty.")
    return clean_name


def _default_experience_for_sender(sender_name: str) -> int | None:
    normalized_name = re.sub(r"[^a-z0-9]+", " ", sender_name.lower()).strip()
    if normalized_name == "rohit nagar":
        return 5
    if normalized_name == "aman nagar":
        return 3
    return None


def _effective_experience(post: dict[str, Any], sender_name: str) -> int | None:
    return _experience_years(post) or _default_experience_for_sender(sender_name)


def _job_description(post: dict[str, Any]) -> str:
    return " ".join(
        str(post.get(key, "")).strip()
        for key in ("searched_role", "job_title", "hiring_role", "full_post_text")
        if isinstance(post.get(key), str) and str(post.get(key)).strip()
    )


def _resume_role(resume: dict[str, Any]) -> str:
    labels = resume.get("role_labels")
    if isinstance(labels, list):
        labels = [str(label).strip() for label in labels if str(label).strip()]
        if labels:
            return labels[0][:120]

    filename = str(
        resume.get("original_filename")
        or resume.get("filename")
        or ""
    )
    stem = Path(filename).stem
    stem = re.sub(r"(?i)\b(?:docx|pdf)\b", "", stem)
    stem = re.sub(r"[_\-.]+", " ", stem)
    stem = re.sub(
        r"(?i)\b(?:[1-9]|10|11|12|1[3-9]|2[0-9])\s*(?:yrs?|years?|yr)\b",
        "",
        stem,
    )
    stem = re.sub(
        r"\b(?:AmanNagar|RohitNagar|Aman Nagar|Rohit Nagar)\b",
        "",
        stem,
        flags=re.I,
    )
    stem = " ".join(stem.split())
    if stem:
        return stem[:120]
    return "Application"


def build_message(
    post: dict[str, Any],
    sender_email: str,
    sender_name: str,
) -> tuple[EmailMessage, list[str], dict[str, list[str]]]:
    recipient_groups = _recipients(post)
    all_recipients = [
        address
        for group_name in ("to", "cc", "bcc")
        for address in recipient_groups[group_name]
    ]
    role = _job_role(post)
    author = post.get("post_author")
    greeting_name = (
        " ".join(author.split())[:80]
        if isinstance(author, str)
        and author.strip()
        and author.strip().lower() != "unknown author"
        else "Hiring Team"
    )

    message = EmailMessage()
    message["From"] = formataddr((sender_name, sender_email))
    message["To"] = ", ".join(recipient_groups["to"]) or "undisclosed-recipients:;"
    if recipient_groups["cc"]:
        message["Cc"] = ", ".join(recipient_groups["cc"])
    if recipient_groups["bcc"]:
        message["Bcc"] = ", ".join(recipient_groups["bcc"])
    experience_years = _effective_experience(post, sender_name)
    resume_role = role
    if experience_years is not None:
        try:
            resume = database.find_resume_by_experience(
                experience_years,
                _role_labels(post),
                _job_description(post),
            )
            if resume is not None:
                resume_role = _resume_role(resume)
        except PyMongoError:
            resume_role = role

    if experience_years is not None:
        message["Subject"] = (
            f"{resume_role} - {experience_years}+ Years Experience"
        )
    else:
        message["Subject"] = f"Application for {role}"

    message.set_content(
        f"Hello {greeting_name},\n\n"
        f"I am writing regarding the {role} opportunity listed in your hiring post.\n\n"
        "I am an experienced technology professional interested in contributing "
        "to your team and adding value to the role. I have reviewed the requirements "
        "and believe my background is relevant to this opportunity. "
        "Please find my resume attached for your consideration.\n\n"
        "I would appreciate the opportunity to discuss the position and learn "
        "more about your team requirements.\n\n"
        f"Best regards,\n{sender_name}"
    )
    return message, all_recipients, recipient_groups


def _attach_resume(
    message: EmailMessage,
    post: dict[str, Any],
    sender_name: str,
) -> int | None:
    experience_years = _effective_experience(post, sender_name)
    if experience_years is None:
        return None

    try:
        role_labels = _role_labels(post)
        resume = database.find_resume_by_experience(
            experience_years,
            role_labels,
            _job_description(post),
        )
    except PyMongoError as exc:
        raise EmailSendError("MongoDB is unavailable while looking up the resume.", 503) from exc

    if resume is None:
        return None

    stored_path = resume.get("file_path")
    if not isinstance(stored_path, str) or not stored_path.strip():
        raise EmailSendError(
            f"No resume file path is stored for {experience_years} years of experience.",
            404,
        )

    resume_path = Path(stored_path)
    if not resume_path.is_absolute():
        resume_path = Path(__file__).resolve().parent / resume_path
    if not resume_path.is_file():
        raise EmailSendError(
            f"The mapped resume file does not exist: {resume_path}",
            404,
        )

    clean_sender_name = re.sub(r'[^\w.-]+', "_", sender_name).strip("_.") or "Candidate"
    message.add_attachment(
        resume_path.read_bytes(),
        maintype="application",
        subtype="pdf",
        filename=f"{clean_sender_name}_Resume.pdf",
    )
    return experience_years


def send_post_email(post_id: str) -> dict[str, Any]:
    if not ObjectId.is_valid(post_id):
        raise EmailSendError("post_id must be a MongoDB ObjectId.", 422)

    sender_email = os.getenv("GMAIL_ADDRESS", "").strip().lower()
    app_password = os.getenv("GMAIL_APP_PASSWORD", "")
    if not sender_email or not EMAIL_PATTERN.fullmatch(sender_email):
        raise EmailSendError("Set a valid GMAIL_ADDRESS in the environment.", 503)
    if not app_password.strip():
        raise EmailSendError("Set GMAIL_APP_PASSWORD in the environment.", 503)
    sender_name = _sender_name(os.getenv("GMAIL_SENDER_NAME"), sender_email)

    try:
        post = database.find_post_by_id(ObjectId(post_id))
    except PyMongoError as exc:
        raise EmailSendError("MongoDB is unavailable.", 503) from exc
    if post is None:
        raise EmailSendError("Hiring post was not found in MongoDB.", 404)

    message, recipients, recipient_groups = build_message(
        post,
        sender_email,
        sender_name,
    )
    experience_years = _attach_resume(message, post, sender_name)
    normalized_app_password = "".join(app_password.split())

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
            smtp.login(sender_email, normalized_app_password)
            refused_recipients = smtp.send_message(message, to_addrs=recipients)
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailSendError(
            "Gmail rejected GMAIL_ADDRESS or GMAIL_APP_PASSWORD.",
            502,
        ) from exc
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailSendError("Unable to send the email through Gmail.", 502) from exc

    if refused_recipients:
        raise EmailSendError(
            f"Gmail refused {len(refused_recipients)} recipients.",
            502,
        )

    return {
        "post_id": post_id,
        "subject": message["Subject"],
        "to_count": len(recipient_groups["to"]),
        "cc_count": len(recipient_groups["cc"]),
        "bcc_count": len(recipient_groups["bcc"]),
        "sender": sender_email,
        "experience_years": experience_years,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Send an application email using a saved MongoDB hiring post."
    )
    parser.add_argument("post_id", help="MongoDB ObjectId of the hiring post")
    args = parser.parse_args()

    try:
        result = send_post_email(args.post_id)
    except EmailSendError as exc:
        parser.exit(1, f"Error: {exc}\n")

    print(
        f"Email sent for post {result['post_id']} to "
        f"{result['to_count']} To, {result['cc_count']} Cc, and "
        f"{result['bcc_count']} Bcc recipient(s)."
    )


if __name__ == "__main__":
    main()
