from pymongo import MongoClient
from pymongo.errors import PyMongoError

from database import MONGO_URI


def main() -> None:
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
    except PyMongoError as error:
        raise SystemExit(
            f"MongoDB connection failed ({type(error).__name__}). "
            "Check .env and network access."
        ) from None
    finally:
        client.close()

    print("MongoDB connection successful.")


if __name__ == "__main__":
    main()
