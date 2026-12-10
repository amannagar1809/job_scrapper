import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from bson import ObjectId

import gmail_sender


class GmailSenderTests(unittest.TestCase):
    def test_selects_best_resume_from_full_job_description(self):
        resumes = [
            {
                "experience_years": 6,
                "role_labels": ["Java Developer"],
                "original_filename": "RohitNagar_6yrs_Java.pdf",
                "file_path": "uploads/resumes/6yrs_java.pdf",
            },
            {
                "experience_years": 6,
                "role_labels": ["ServiceNow Developer"],
                "original_filename": "RohitNagar_6yrs_ServiceNow.pdf",
                "file_path": "uploads/resumes/6yrs_servicenow.pdf",
            },
        ]
        collection = MagicMock()
        collection.find.return_value = resumes
        with patch.object(
            gmail_sender.database,
            "_get_resumes_collection",
            return_value=collection,
        ):
            resume = gmail_sender.database.find_resume_by_experience(
                6,
                ["Developer"],
                "We need a ServiceNow architect with incident management "
                "and ITSM experience.",
            )

        self.assertIn("servicenow", resume["file_path"])

    def test_same_experience_supports_multiple_role_resumes(self):
        resumes = [
            {
                "experience_years": 4,
                "role_labels": ["ServiceNow"],
                "file_path": "uploads/resumes/4yrs_servicenow.pdf",
            },
            {
                "experience_years": 4,
                "role_labels": ["MERN Full Stack"],
                "file_path": "uploads/resumes/4yrs_mern_full_stack.pdf",
            },
            {
                "experience_years": 4,
                "role_labels": ["Java Full Stack"],
                "file_path": "uploads/resumes/4yrs_java_full_stack.pdf",
            },
        ]
        collection = MagicMock()
        collection.find.return_value = resumes
        with patch.object(
            gmail_sender.database,
            "_get_resumes_collection",
            return_value=collection,
        ):
            service_now = gmail_sender.database.find_resume_by_experience(
                4,
                ["ServiceNow"],
            )
            mern = gmail_sender.database.find_resume_by_experience(
                4,
                ["MERN Full Stack"],
            )

        self.assertIn("servicenow", service_now["file_path"])
        self.assertIn("mern", mern["file_path"])

    def test_uses_rohit_default_experience_when_post_has_none(self):
        post = {
            "searched_role": "ServiceNow Developer role",
            "hiring_role": "ServiceNow Developer",
            "full_post_text": "Hiring a ServiceNow Developer.",
        }
        self.assertEqual(
            gmail_sender._effective_experience(post, "Rohit Nagar"),
            5,
        )

    def test_uses_aman_default_experience_when_post_has_none(self):
        post = {
            "searched_role": "Gen AI Developer role",
            "hiring_role": "Gen AI Developer",
            "full_post_text": "Hiring a Gen AI Developer.",
        }
        self.assertEqual(
            gmail_sender._effective_experience(post, "Aman Nagar"),
            3,
        )

    def test_role_match_is_required_for_resume_attachment(self):
        post = {
            "searched_role": "Gen AI Developer role",
            "hiring_role": "Gen AI Developer",
            "email_ids": ["hiring@example.com"],
            "full_post_text": "Required: 6 years experience with Python.",
        }
        labels = gmail_sender._role_labels(post)
        compact_labels = {
            "".join(label.lower().split())
            for label in labels
        }
        self.assertIn("genai", compact_labels)

        message = gmail_sender.EmailMessage()
        with patch.object(
            gmail_sender.database,
            "find_resume_by_experience",
            return_value=None,
        ) as find_resume:
            experience = gmail_sender._attach_resume(
                message,
                post,
                "Example Sender",
            )

        called_labels = find_resume.call_args.args[1]
        self.assertIn("Required", find_resume.call_args.args[2])
        compact_labels = {
            "".join(label.lower().split())
            for label in called_labels
        }
        self.assertIn("genai", compact_labels)
        self.assertIsNone(experience)
        self.assertEqual(len(list(message.iter_attachments())), 0)

    def test_extracts_experience_for_subject(self):
        post = {
            "hiring_role": "ServiceNow Developer",
            "full_post_text": "We need a ServiceNow Developer with 6+ years of experience.",
            "email_ids": ["hiring@example.com"],
        }
        experience = gmail_sender._experience_years(post)
        self.assertEqual(experience, 6)

        with patch.object(
            gmail_sender.database,
            "find_resume_by_experience",
            return_value=None,
        ):
            message, _, _ = gmail_sender.build_message(
                post,
                "sender@example.com",
                "Example Sender",
            )
        self.assertEqual(
            message["Subject"],
            "ServiceNow Developer - 6+ Years Experience",
        )

    def test_uses_lower_bound_for_experience_range(self):
        post = {"full_post_text": "Gen AI developer required, 4-6 years experience."}
        self.assertEqual(gmail_sender._experience_years(post), 4)

    def test_caps_experience_at_ten(self):
        post = {"full_post_text": "Hiring for 12+ years of experience."}
        self.assertEqual(gmail_sender._experience_years(post), 10)

    def test_body_mentions_required_skills(self):
        post = {
            "searched_role": "MERN Fullstack Developer role",
            "hiring_role": "Fullstack Developer",
            "email_ids": ["hiring@example.com"],
            "full_post_text": (
                "Remote MERN role requiring React, Node.js, MongoDB, "
                "REST API and Docker. Exp : 6"
            ),
        }
        message, _, _ = gmail_sender.build_message(
            post,
            "sender@example.com",
            "Example Sender",
        )
        content = message.get_content()
        self.assertIn("I am writing regarding", content)
        self.assertIn("Please find my resume attached", content)
        self.assertNotIn("#", content)

    def test_builds_message_from_mongodb_to_cc_and_bcc_fields(self):
        post = {
            "to_emails": ["Hiring@example.com", "duplicate@example.com"],
            "cc_emails": ["cc@example.com", "duplicate@example.com"],
            "bcc_emails": ["bcc@example.com"],
            "hiring_role": "Senior Python Engineer",
            "post_author": "Hiring Manager",
        }

        message, recipients, groups = gmail_sender.build_message(
            post,
            "sender@example.com",
            "Example Sender",
        )

        self.assertEqual(groups["to"], ["hiring@example.com", "duplicate@example.com"])
        self.assertEqual(groups["cc"], ["cc@example.com"])
        self.assertEqual(groups["bcc"], ["bcc@example.com"])
        self.assertEqual(
            recipients,
            [
                "hiring@example.com",
                "duplicate@example.com",
                "cc@example.com",
                "bcc@example.com",
            ],
        )
        self.assertEqual(message["To"], "hiring@example.com, duplicate@example.com")
        self.assertEqual(message["Cc"], "cc@example.com")
        self.assertEqual(message["Bcc"], "bcc@example.com")
        self.assertEqual(message["Subject"], "Application for Senior Python Engineer")
        self.assertIn("Hello Hiring Manager,", message.get_content())

    def test_uses_scraper_email_ids_as_to_fallback(self):
        _, recipients, groups = gmail_sender.build_message(
            {"email_ids": ["one@example.com", "two@example.com"]},
            "sender@example.com",
            "Sender",
        )

        self.assertEqual(recipients, ["one@example.com", "two@example.com"])
        self.assertEqual(groups["to"], recipients)
        self.assertEqual(groups["cc"], [])
        self.assertEqual(groups["bcc"], [])

    def test_sends_using_env_credentials_and_mongodb_recipients(self):
        post_id = ObjectId("656565656565656565656565")
        post = {
            "email_ids": ["recipient@example.com"],
            "searched_role": "QA Engineer",
            "full_post_text": "The company is hiring a QA Engineer.",
        }
        with (
            patch.dict(
                os.environ,
                {
                    "GMAIL_ADDRESS": "sender@example.com",
                    "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop",
                    "GMAIL_SENDER_NAME": "Example Sender",
                },
                clear=True,
            ),
            patch.object(gmail_sender.database, "find_post_by_id", return_value=post),
            patch.object(gmail_sender.smtplib, "SMTP_SSL") as smtp_factory,
        ):
            smtp = smtp_factory.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            result = gmail_sender.send_post_email(str(post_id))

        smtp.login.assert_called_once_with("sender@example.com", "abcdefghijklmnop")
        smtp.send_message.assert_called_once()
        message = smtp.send_message.call_args.args[0]
        send_options = smtp.send_message.call_args.kwargs
        self.assertEqual(send_options["to_addrs"], ["recipient@example.com"])
        self.assertEqual(message["To"], "recipient@example.com")
        self.assertEqual(result["post_id"], str(post_id))
        self.assertEqual(result["subject"], "Application for QA Engineer")

    def test_rejects_missing_gmail_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(gmail_sender.EmailSendError):
                gmail_sender.send_post_email("656565656565656565656565")

    def test_attaches_mapped_resume_with_clean_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            resume_path = Path(directory) / "6yrs.pdf"
            resume_path.write_bytes(b"%PDF-1.4 test")

            post = {
                "hiring_role": "ServiceNow Developer",
                "full_post_text": "Required: 6+ yrs of experience.",
            }
            message = gmail_sender.EmailMessage()

            with patch.object(
                gmail_sender.database,
                "find_resume_by_experience",
                return_value={"file_path": str(resume_path)},
            ):
                experience = gmail_sender._attach_resume(
                    message,
                    post,
                    "Rohit Nagar",
                )

        self.assertEqual(experience, 6)
        attachment = next(message.iter_attachments())
        self.assertEqual(attachment.get_filename(), "Rohit_Nagar_Resume.pdf")


if __name__ == "__main__":
    unittest.main()
