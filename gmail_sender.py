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
    for key in ("job_title", "hiring_role", "searched_role"):
        value = post.get(key)
        if isinstance(value, str) and value.strip():
            role = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
            return " ".join(role.split())[:120]
    return "the advertised role"


def _required_skills(post: dict[str, Any], limit: int = 8) -> list[str]:
    text = " ".join(
        str(post.get(key, "")).strip()
        for key in ("hiring_role", "full_post_text", "job_title")
        if isinstance(post.get(key), str) and str(post.get(key)).strip()
    )
    if not text:
        return []

    known_skills = (
        "ServiceNow", "Gen AI", "Generative AI", "MERN", "MEAN", "React",
        "React.js", "Node.js", "Angular", "Vue.js", "Next.js", "JavaScript",
        "TypeScript", "Python", "Django", "Flask", "FastAPI", "Java",
        "Spring Boot", "PHP", "Laravel", "Ruby", "Rails", "Golang", "Go",
        "Rust", "C#", ".NET", "Kotlin", "Swift", "SQL", "MySQL", "PostgreSQL",
        "MongoDB", "Redis", "Firebase", "GraphQL", "REST API", "Microservices",
        "Docker", "Kubernetes", "DevOps", "CI/CD", "Git", "GitHub", "GitLab",
        "AWS", "Azure", "Google Cloud", "Linux", "HTML", "CSS", "SASS",
        "Tailwind CSS", "Bootstrap", "Android", "React Native", "Flutter",
        "Machine Learning", "Artificial Intelligence", "TensorFlow",
        "Cybersecurity", "Selenium", "Cypress", "Jest", "Agile", "Scrum",
        "SAP", "Salesforce", "Jira",
    )
    normalized = re.sub(r"[^a-zA-Z0-9+#.]+", " ", text.lower())
    skills: list[str] = []
    for skill in known_skills:
        pattern = r"(?<![a-z0-9])" + re.escape(skill.lower()) + r"(?![a-z0-9])"
        if re.search(pattern, normalized):
            skills.append(skill)
        if len(skills) >= limit:
            break
    return skills


def _role_labels(post: dict[str, Any]) -> list[str]:
    text = " ".join(
        str(post.get(key, "")).strip()
        for key in ("searched_role", "job_title", "hiring_role", "full_post_text")
        if isinstance(post.get(key), str) and str(post.get(key)).strip()
    ).lower()
    labels: list[str] = []

    if re.search(r"\bjava\s*(?:full\s*stack|fullstack)\b", text):
        return ["Java Full Stack"]
    if re.search(r"\bmern\b|#?mernstack", text):
        return ["MERN Full Stack"]
    if re.search(r"\bfull\s*stack\b|fullstack", text):
        return ["Full Stack"]
    if re.search(r"\bservice\s*now\b|#?\bservicenow\b", text):
        return ["ServiceNow"]
    if re.search(r"\bgen\s*(?:ai|erative\s*ai)\b|generative\s*ai", text):
        return ["Gen AI"]
    if re.search(r"\bjava\b", text):
        return ["Java"]
    return labels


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
        r"\bexp(?:erience)?\s*[:=-]\s*([1-9]|10|11|12|1[3-9]|2[0-9])"
        r"\s*\+?",
        normalized,
    )
    if exp_field_match:
        return min(10, int(exp_field_match.group(1)))

    range_match = re.search(
        r"\b([1-9]|10|11|12|1[3-9]|2[0-9])\s*(?:-|to)\s*"
        r"(?:[1-9]|10|11|12|1[3-9]|2[0-9])\s*\+?\s*(?:yrs?|years?)"
        r"(?:\s*(?:of)?\s*experience)?",
        normalized,
    )
    if range_match:
        return min(10, int(range_match.group(1)))

    experience_patterns = (
        r"\b([1-9]|10|11|12|1[3-9]|2[0-9])\s*\+\s*"
        r"(?:yrs?|years?)\b",
        r"\b([1-9]|10|11|12|1[3-9]|2[0-9])\s*(?:yrs?|years?)\b"
        r"(?:\s*(?:of)?\s*experience)?",
        r"\bexperience\b.{0,30}?\b([1-9]|10|11|12|1[3-9]|2[0-9])\s*\+?"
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
    message["Subject"] = (
        f"{role} with {experience_years}+ yrs of experience"
        if experience_years is not None
        else f"Application for {role}"
    )
    required_skills = _required_skills(post)
    experience_statement = (
        f"I bring {experience_years}+ years of relevant experience"
        if experience_years is not None
        else "I have relevant hands-on experience"
    )
    skill_statement = (
        f"My expertise includes {', '.join(required_skills[:-1])} and "
        f"{required_skills[-1]}."
        if len(required_skills) > 1
        else f"My expertise includes {required_skills[0]}."
        if required_skills
        else "I bring strong experience with the core responsibilities "
        "and technologies for this role."
    )
    message.set_content(
        f"Hello {greeting_name},\n\n"
        f"I came across your hiring post for {role} and would be interested "
        f"in discussing the opportunity. {experience_statement} in this domain.\n\n"
        f"{skill_statement} I would be glad to contribute to the role while "
        "collaborating with your team. Please let me know if my profile fits "
        "your current requirements.\n\n"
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
        resume = database.find_resume_by_experience(experience_years, role_labels)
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
