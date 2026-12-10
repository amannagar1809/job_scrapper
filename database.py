from functools import lru_cache
import os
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
) -> dict | None:
    """Return only a resume matching both experience and role label."""
    if not role_labels:
        return None

    def normalize(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(value).lower())

    def labels_match(stored: list[str], requested: list[str]) -> bool:
        stored_normalized = [normalize(label) for label in stored]
        requested_normalized = [normalize(label) for label in requested]
        for stored_label in stored_normalized:
            for requested_label in requested_normalized:
                if (
                    stored_label == requested_label
                    or stored_label in requested_label
                    or requested_label in stored_label
                ):
                    return True
        return False

    for resume in _get_resumes_collection().find(
        {"experience_years": experience_years}
    ):
        stored_labels = resume.get("role_labels")
        if isinstance(stored_labels, list) and stored_labels:
            if labels_match(stored_labels, role_labels):
                return resume
            continue

        filename_text = " ".join(
            str(resume.get(key, ""))
            for key in ("original_filename", "filename")
        ).lower()
        filename_text = normalize(filename_text)
        derived_labels = [
            normalize(label)
            for label in role_labels
            if normalize(label) in filename_text
        ]
        if derived_labels:
            return resume
    return None