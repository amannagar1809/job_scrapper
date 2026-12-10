from functools import lru_cache
import os
from pathlib import Path

from bson import ObjectId
from dotenv import load_dotenv
from pymongo import ASCENDING, MongoClient
from pymongo.errors import DuplicateKeyError

load_dotenv(Path(__file__).with_name(".env"))

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
DB_NAME = os.getenv("DB_NAME", "linkedin_jobs")
COLLECTION_NAME = os.getenv("COLLECTION_NAME", "hiring_posts")
RESUMES_COLLECTION_NAME = os.getenv("RESUMES_COLLECTION_NAME", "resumes")


@lru_cache(maxsize=1)
def _get_collection():
    collection = MongoClient(MONGO_URI)[DB_NAME][COLLECTION_NAME]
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


def save_post(data: dict) -> bool:
    """Insert a post, returning False when its author and contact already exist."""
    try:
        _get_collection().insert_one(data)
    except DuplicateKeyError:
        return False
    return True


def find_post_by_id(post_id: ObjectId) -> dict | None:
    """Return one saved hiring post by its MongoDB ObjectId."""
    return _get_collection().find_one({"_id": post_id})


def find_unsent_posts(limit: int = 10) -> list[dict]:
    """Return unsent hiring posts from the configured MongoDB collection."""
    return list(
        _get_collection()
        .find({"status": {"$ne": True}})
        .sort("scraped_at", -1)
        .limit(limit)
    )


def mark_post_status(post_id: ObjectId, status: bool) -> bool:
    """Update a hiring-post status after or while processing it."""
    result = _get_collection().update_one(
        {"_id": post_id},
        {"$set": {"status": status}},
    )
    return result.modified_count == 1


@lru_cache(maxsize=1)
def _get_resumes_collection():
    return MongoClient(MONGO_URI)[DB_NAME][RESUMES_COLLECTION_NAME]


def upsert_resume(resume: dict) -> bool:
    """Add or replace the resume for an experience level."""
    result = _get_resumes_collection().update_one(
        {"experience_years": resume["experience_years"]},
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
    return _get_resumes_collection().find_one(
        {
            "experience_years": experience_years,
            "role_labels": {"$in": role_labels},
        }
    )