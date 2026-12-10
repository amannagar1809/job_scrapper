from functools import lru_cache
import os
import re
import re
from pathlib import Path

from bson import ObjectId
from dotenv import load_dotenv
from pymongo import ASCENDING, MongoClient
from pymongo.errors import DuplicateKeyError

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from datetime import datetime

load_dotenv(Path(__file__).with_name(".env"))

# MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
# DB_NAME = os.getenv("DB_NAME", "linkedin_jobs")
# COLLECTION_NAME = os.getenv("COLLECTION_NAME", "hiring_posts")

# MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
MONGO_URI = os.getenv("MONGO_URI", "mongodb+srv://amannagar1809:bxmaNI9Jdy1bWz2U@cluster0.hkhqyeq.mongodb.net/?appName=Cluster0")

DB_NAME = os.getenv("DB_NAME", "linkedin_jobs")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")


def _get_today_collection_name() -> str:
    """Return today's date formatted like '10 December 2026'."""
    try:
        now = datetime.now(ZoneInfo(TIMEZONE))
    except ZoneInfoNotFoundError:
        now = datetime.now()
    # %d gives '10', %B gives 'December', %Y gives '2026'
    return now.strftime("%d %B %Y").lstrip("0")
COLLECTION_NAME = os.getenv("COLLECTION_NAME", "hiring_posts")
RESUMES_COLLECTION_NAME = os.getenv("RESUMES_COLLECTION_NAME", "resumes")


@lru_cache(maxsize=1)
def _get_collection(collection_name: str | None = None):
    collection_name = collection_name or _get_today_collection_name()
    collection = MongoClient(MONGO_URI)[DB_NAME][collection_name]
    # Drop old indexes if they exist to avoid conflict with updated partial filters
    for idx_name in ("unique_author_email", "unique_author_mobile"):
        if idx_name in collection.index_information():
            collection.drop_index(idx_name)

    collection.create_index(
        [("post_author", ASCENDING), ("email_ids", ASCENDING)],
        unique=True,
        partialFilterExpression={"email_ids": {"$exists": True, "$gt": []}},
        name="unique_author_email",
    )
    collection.create_index(
        [("post_author", ASCENDING), ("mobile_numbers", ASCENDING)],
        unique=True,
        partialFilterExpression={"mobile_numbers": {"$exists": True, "$gt": []}},
        name="unique_author_mobile",
    )
    return collection


# def save_post(data: dict) -> bool:
#     """Insert a post, returning False when its author and contact already exist."""
#     try:
#         _get_collection().insert_one(data)
#     except DuplicateKeyError:
#         return False
#     return True

def save_post(data: dict) -> bool:
    """Insert a post into today's date-named collection."""
    collection_name = _get_today_collection_name()
    try:
        _get_collection(collection_name).insert_one(data)
    except DuplicateKeyError:
        return False
    return True


def find_post_by_id(post_id: ObjectId) -> dict | None:
    """Return one saved hiring post by its MongoDB ObjectId."""
    for collection_name in dict.fromkeys(
        (COLLECTION_NAME, _get_today_collection_name())
    ):
        post = _get_collection(collection_name).find_one({"_id": post_id})
        if post is not None:
            return post
    return None


def find_unsent_posts(limit: int = 10) -> list[dict]:
    """Return unsent posts from configured and today's date-named collections."""
    posts = []
    seen_ids = set()
    for collection_name in dict.fromkeys(
        (_get_today_collection_name(), COLLECTION_NAME)
    ):
        remaining = limit - len(posts)
        if remaining <= 0:
            break
        for post in (
            _get_collection(collection_name)
            .find({"status": {"$ne": True}})
            .sort("scraped_at", -1)
            .limit(remaining)
        ):
            post_id = post["_id"]
            if post_id not in seen_ids:
                seen_ids.add(post_id)
                posts.append(post)
    return posts


def mark_post_status(post_id: ObjectId, status: bool) -> bool:
    """Update a hiring-post status after or while processing it."""
    for collection_name in dict.fromkeys(
        (COLLECTION_NAME, _get_today_collection_name())
    ):
        result = _get_collection(collection_name).update_one(
            {"_id": post_id},
            {"$set": {"status": status}},
        )
        if result.matched_count == 1:
            return True
    return False


@lru_cache(maxsize=1)
def _get_resumes_collection():
    return MongoClient(MONGO_URI)[DB_NAME][RESUMES_COLLECTION_NAME]


def upsert_resume(resume: dict) -> bool:
    """Add or replace a resume for an experience and role combination."""
    role_labels = resume.get("role_labels") or []
    if role_labels:
        match = {
            "experience_years": resume["experience_years"],
            "role_labels": {"$all": role_labels},
        }
    else:
        match = {
            "experience_years": resume["experience_years"],
            "filename": resume["filename"],
        }
    result = _get_resumes_collection().update_one(
        match,
        {"$set": resume},
        upsert=True,
    )
    return result.acknowledged


def find_resume_by_experience(
    experience_years: int,
    role_labels: list[str] | None = None,
    job_description: str = "",
) -> dict | None:
    """Select the resume with the highest role-description match."""
    def normalize(value: str) -> str:
        value = value.lower().replace("_", " ").replace("-", " ")
        value = re.sub(r"[^a-z0-9+.#]+", " ", value)
        return " ".join(value.split())

    description = normalize(job_description)
    description_tokens = set(description.split())
    stopwords = {
        "a", "an", "and", "for", "hiring", "in", "is", "of", "on", "or",
        "role", "the", "to", "with", "year", "years", "yrs", "experience",
        "developer", "engineer", "analyst", "architect", "consultant",
    }
    description_terms = {
        token for token in description_tokens
        if len(token) >= 2 and token not in stopwords
    }

    best_resume = None
    best_score = 0
    candidates = list(
        _get_resumes_collection().find({"experience_years": experience_years})
    )
    for resume in candidates:
        resume_parts = []
        labels = resume.get("role_labels")
        if isinstance(labels, list):
            resume_parts.extend(str(label) for label in labels)
        resume_parts.extend(
            str(resume.get(key, ""))
            for key in ("original_filename", "filename")
        )
        resume_text = normalize(" ".join(resume_parts))

        score = 0
        resume_terms = set(resume_text.split()) - stopwords
        score += len(description_terms.intersection(resume_terms)) * 3

        for label in role_labels or []:
            compact_label = normalize(label).replace(" ", "")
            compact_resume = resume_text.replace(" ", "")
            if compact_label and compact_label in compact_resume:
                score += 25

        for label in role_labels or []:
            label_text = normalize(label)
            if len(label_text) >= 3 and label_text in description:
                score += 15

        if score > best_score:
            best_score = score
            best_resume = resume

    if best_resume is not None:
        return best_resume
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    return None