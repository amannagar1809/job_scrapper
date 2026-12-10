import argparse
import os
import time

from pymongo.errors import PyMongoError

import database
import gmail_sender


def run_batch(limit: int = 10, dry_run: bool = False) -> dict[str, int]:
    result = {"sent": 0, "failed": 0, "pending": 0, "previewed": 0}

    try:
        posts = database.find_unsent_posts(limit)
    except PyMongoError as exc:
        raise RuntimeError(f"Unable to read unsent posts from MongoDB: {exc}") from exc

    result["pending"] = len(posts)
    for post in posts:
        post_id = post["_id"]
        if dry_run:
            try:
                sender_email = os.getenv("GMAIL_ADDRESS", "").strip().lower()
                sender_name = gmail_sender._sender_name(
                    os.getenv("GMAIL_SENDER_NAME"),
                    sender_email or "candidate@example.com",
                )
                message, recipients, recipient_groups = gmail_sender.build_message(
                    post,
                    sender_email or "candidate@example.com",
                    sender_name,
                )
                experience = gmail_sender._effective_experience(post, sender_name)
                skills = gmail_sender._required_skills(post)
                print(
                    f"[DRY-RUN] Post {post_id}: "
                    f"subject={message['Subject']!r}, "
                    f"to={recipient_groups['to']}, "
                    f"experience={experience}, skills={skills}"
                )
                result["previewed"] += 1
            except gmail_sender.EmailSendError as exc:
                print(f"[DRY-RUN FAILED] Post {post_id}: {exc}")
                result["failed"] += 1
            continue

        try:
            # Claim the post before sending so another worker cannot repeat it.
            if not database.mark_post_status(post_id, True):
                result["failed"] += 1
                continue
            gmail_sender.send_post_email(str(post_id))
        except (gmail_sender.EmailSendError, PyMongoError) as exc:
            database.mark_post_status(post_id, False)
            result["failed"] += 1
            print(f"[FAILED] Post {post_id}: {exc}")
            continue

        result["sent"] += 1
        print(f"[SENT] Post {post_id}")

    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Automatically send Gmail emails for unsent MongoDB hiring posts."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process one batch and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview emails without Gmail delivery or MongoDB status changes.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=int(os.getenv("EMAIL_WORKER_BATCH_SIZE", "500")),
        help="Maximum number of unsent posts to process (maximum 500).",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=int(os.getenv("EMAIL_WORKER_INTERVAL_SECONDS", "300")),
        help="Seconds between batches in continuous mode.",
    )
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.limit > 500:
        parser.error("--limit cannot exceed 500 emails per batch.")
    if not args.once and args.interval < 1:
        parser.error("--interval must be at least 1")

    if args.once:
        result = run_batch(args.limit, dry_run=args.dry_run)
        if args.dry_run:
            print(
                f"Dry-run complete: {result['previewed']} previewed, "
                f"{result['failed']} preview failures."
            )
        else:
            print(
                f"Completed batch: {result['sent']} sent, "
                f"{result['failed']} failed."
            )
        return

    print(
        f"Email worker started; checking {args.limit} unsent post(s) "
        f"every {args.interval} seconds."
    )
    while True:
        try:
            result = run_batch(args.limit, dry_run=args.dry_run)
            if args.dry_run:
                print(
                    f"Dry-run batch: {result['previewed']} previewed, "
                    f"{result['failed']} preview failures."
                )
            else:
                print(
                    f"Batch complete: {result['sent']} sent, "
                    f"{result['failed']} failed."
                )
        except RuntimeError as exc:
            print(f"[ERROR] {exc}")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
