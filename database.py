from functools import lru_cache
import os
from pathlib import Path

from dotenv import load_dotenv
from pymongo import ASCENDING, MongoClient
from pymongo.errors import DuplicateKeyError

load_dotenv(Path(__file__).with_name(".env"))

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
DB_NAME = os.getenv("DB_NAME", "linkedin_jobs")
COLLECTION_NAME = os.getenv("COLLECTION_NAME", "hiring_posts")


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