import unittest
from unittest.mock import patch

from bson import ObjectId

import email_worker


class EmailWorkerTests(unittest.TestCase):
    def test_dry_run_does_not_send_or_change_status(self):
        post_id = ObjectId("656565656565656565656565")
        post = {
            "_id": post_id,
            "searched_role": "MERN Fullstack Developer role",
            "hiring_role": "Fullstack Developer",
            "email_ids": ["hiring@example.com"],
            "full_post_text": "Remote MERN role with React, Node.js, and MongoDB. Exp : 6",
        }

        with (
            patch.object(
                email_worker.database,
                "find_unsent_posts",
                return_value=[post],
            ),
            patch.object(email_worker.database, "mark_post_status") as mark_status,
            patch.object(email_worker.gmail_sender, "send_post_email") as send_post,
            patch.dict(
                "os.environ",
                {
                    "GMAIL_ADDRESS": "sender@example.com",
                    "GMAIL_SENDER_NAME": "Example Sender",
                },
            ),
        ):
            result = email_worker.run_batch(1, dry_run=True)

        mark_status.assert_not_called()
        send_post.assert_not_called()
        self.assertEqual(result["previewed"], 1)
        self.assertEqual(result["sent"], 0)

    def test_successful_post_is_marked_sent(self):
        post_id = ObjectId("656565656565656565656565")

        with (
            patch.object(
                email_worker.database,
                "find_unsent_posts",
                return_value=[{"_id": post_id}],
            ),
            patch.object(
                email_worker.database,
                "mark_post_status",
                return_value=True,
            ) as mark_status,
            patch.object(
                email_worker.gmail_sender,
                "send_post_email",
                return_value={"post_id": str(post_id)},
            ),
        ):
            result = email_worker.run_batch(1)

        mark_status.assert_called_once_with(post_id, True)
        self.assertEqual(result["sent"], 1)
        self.assertEqual(result["failed"], 0)

    def test_failed_post_is_reset_for_retry(self):
        post_id = ObjectId("656565656565656565656565")

        with (
            patch.object(
                email_worker.database,
                "find_unsent_posts",
                return_value=[{"_id": post_id}],
            ),
            patch.object(
                email_worker.database,
                "mark_post_status",
                return_value=True,
            ) as mark_status,
            patch.object(
                email_worker.gmail_sender,
                "send_post_email",
                side_effect=email_worker.gmail_sender.EmailSendError(
                    "Gmail unavailable.",
                    502,
                ),
            ),
        ):
            result = email_worker.run_batch(1)

        self.assertEqual(
            mark_status.call_args_list[0].args,
            (post_id, True),
        )
        self.assertEqual(
            mark_status.call_args_list[1].args,
            (post_id, False),
        )
        self.assertEqual(result["sent"], 0)
        self.assertEqual(result["failed"], 1)


if __name__ == "__main__":
    unittest.main()
