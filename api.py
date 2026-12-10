import os
import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bson import ObjectId
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import APIKeyHeader
from fastapi import File, Form, UploadFile
from pydantic import BaseModel, Field, validator

import database
import gmail_sender


api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
app = FastAPI(title="Job Scraper Gmail API")


class SendEmailRequest(BaseModel):
    post_id: str = Field(min_length=24, max_length=24)

    @validator("post_id")
    def validate_post_id(cls, value: str) -> str:
        normalized_id = value.strip()
        if not ObjectId.is_valid(normalized_id):
            raise ValueError("post_id must be a MongoDB ObjectId.")
        return normalized_id

    class Config:
        extra = "forbid"


def require_api_key(api_key: str | None = Depends(api_key_header)) -> None:
    expected_api_key = os.getenv("API_KEY")
    if not expected_api_key:
        raise HTTPException(
            status_code=503,
            detail="API_KEY must be configured before email sending is enabled.",
        )
    if api_key is None or not secrets.compare_digest(
        api_key.encode("utf-8"),
        expected_api_key.encode("utf-8"),
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _detect_experience_years(filename: str) -> int | None:
    text = filename.lower().replace(" ", "")
    match = re.search(r"(10\+|10plus|(?:[1-9]|10)\s*(?:yrs?|years?))", text)
    if not match:
        return None
    value = match.group(1)
    if value.startswith("10"):
        return 10
    digits = re.search(r"[1-9]", value)
    return int(digits.group()) if digits else None


def _parse_experience_mapping(raw_mapping: str | None) -> dict[str, int]:
    if not raw_mapping:
        return {}
    try:
        value = json.loads(raw_mapping)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="experience_mapping must be valid JSON.") from exc

    mapping: dict[str, int] = {}
    entries = value if isinstance(value, list) else [value]
    for entry in entries:
        if not isinstance(entry, dict):
            raise HTTPException(status_code=422, detail="Each experience_mapping entry must be an object.")
        filename = entry.get("filename") or entry.get("file_name")
        years = entry.get("experience_years")
        if filename is None or years is None:
            raise HTTPException(
                status_code=422,
                detail="Each mapping must include filename and experience_years.",
            )
        if isinstance(years, bool):
            raise HTTPException(status_code=422, detail="experience_years must be between 1 and 10.")
        try:
            years_int = int(years)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="experience_years must be between 1 and 10.") from exc
        if not 1 <= years_int <= 10:
            raise HTTPException(status_code=422, detail="experience_years must be between 1 and 10.")
        mapping[str(filename)] = years_int
    return mapping


def _parse_role_mapping(raw_mapping: str | None) -> dict[str, list[str]]:
    if not raw_mapping:
        return {}
    try:
        value = json.loads(raw_mapping)
    except json.JSONDecodeError:
        return {}

    entries = value if isinstance(value, list) else [value]
    mapping: dict[str, list[str]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        filename = entry.get("filename") or entry.get("file_name")
        role_label = entry.get("role_label") or entry.get("role")
        if filename is None:
            continue
        labels = role_label if isinstance(role_label, list) else [role_label]
        mapping[str(filename)] = [
            str(label).strip()
            for label in labels
            if isinstance(label, str) and label.strip()
        ]
    return mapping


def _detect_role_labels(filename: str) -> list[str]:
    name = Path(filename).stem
    experience_match = re.search(
        r"(?:[_\s-]*)(\d+\s*(?:yrs?|years?|yr))",
        name,
        re.I,
    )
    if experience_match:
        tail = name[experience_match.end():].strip(" _.-")
    else:
        tail = name

    tail = re.sub(r"\b(?:docx|pdf)\b", "", tail, flags=re.I)
    tail = re.sub(r"[_\-.]+", " ", tail)
    tail = re.sub(r"\bfullstack\b", "Full Stack", tail, flags=re.I)
    tail = " ".join(tail.split())
    if not tail:
        return []

    return [tail]


async def _save_resume_file(
    upload: UploadFile,
    experience_years: int,
    role_labels: list[str] | None = None,
) -> dict[str, Any]:
    original_filename = Path(upload.filename or "").name
    if not original_filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=422, detail=f"{original_filename} is not a PDF file.")

    content = await upload.read()
    if not content.startswith(b"%PDF"):
        raise HTTPException(status_code=422, detail=f"{original_filename} is not a valid PDF file.")

    resume_directory = Path("uploads") / "resumes"
    resume_directory.mkdir(parents=True, exist_ok=True)
    if role_labels:
        role_slug = re.sub(
            r"[^a-z0-9]+",
            "_",
            role_labels[0].lower(),
        ).strip("_")
        stored_filename = f"{experience_years}yrs_{role_slug}.pdf"
    else:
        stored_filename = f"{experience_years}yrs.pdf"
    stored_path = resume_directory / stored_filename
    stored_path.write_bytes(content)

    uploaded_at = datetime.now(timezone.utc)
    return {
        "original_filename": original_filename,
        "filename": stored_filename,
        "file_path": str(stored_path),
        "experience_years": experience_years,
        "content_type": "application/pdf",
        "size_bytes": len(content),
        "uploaded_at": uploaded_at,
        "is_default": False,
        "role_labels": role_labels or [],
    }


@app.post(
    "/api/resumes/bulk",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_api_key)],
)
async def bulk_upload_resumes(
    files: list[UploadFile] = File(...),
    experience_mapping: str | None = Form(default=None),
) -> dict[str, Any]:
    if len(files) > 15:
        raise HTTPException(status_code=422, detail="A maximum of 15 PDF files can be uploaded at once.")
    if not files:
        raise HTTPException(status_code=422, detail="At least one PDF file is required.")

    mapping = _parse_experience_mapping(experience_mapping)
    role_mapping = _parse_role_mapping(experience_mapping)
    uploaded: list[dict[str, Any]] = []

    for upload in files:
        original_filename = Path(upload.filename or "").name
        experience_years = mapping.get(original_filename)
        if experience_years is None:
            experience_years = _detect_experience_years(original_filename)
        if experience_years is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Experience level is missing for {original_filename}; "
                    "provide it in experience_mapping."
                ),
            )
        role_labels = role_mapping.get(original_filename)
        if role_labels is None:
            role_labels = _detect_role_labels(original_filename)
        resume = await _save_resume_file(upload, experience_years, role_labels)
        database.upsert_resume(resume)
        uploaded.append(
            {
                "filename": original_filename,
                "experience_years": experience_years,
                "file_path": resume["file_path"],
            }
        )

    return {
        "status": "uploaded",
        "count": len(uploaded),
        "resumes": uploaded,
    }


@app.post(
    "/api/send-email",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_api_key)],
)
def send_email(payload: SendEmailRequest) -> dict[str, Any]:
    try:
        result = gmail_sender.send_post_email(payload.post_id)
    except gmail_sender.EmailSendError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"status": "sent", **result}
