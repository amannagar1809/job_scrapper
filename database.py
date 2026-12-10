from functools import lru_cache
import os
from pathlib import Path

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

@lru_cache(maxsize=1)
def _get_collection(COLLECTION_NAME: str):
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