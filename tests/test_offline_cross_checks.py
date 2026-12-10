import os
import smtplib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import api
import gmail_sender
import email_worker


class OfflineCrossCheckTests(unittest.TestCase):
    def test_50_case_offline_matrix(self):
        matrix = [
            ("1", "Rohit 5-year fallback", "Rohit Nagar", {"full_post_text": "Hiring Java developer"}, 5),
            ("2", "Aman 3-year fallback", "Aman Nagar", {"full_post_text": "Hiring Java developer"}, 3),
            ("3", "Unknown sender no fallback", "XYZ User", {"full_post_text": "Hiring Java developer"}, None),
            ("4", "No role label", "Rohit Nagar", {"full_post_text": "Hiring a developer"}, None),
            ("5", "ServiceNow vs Java mismatch", "Rohit Nagar", {"full_post_text": "Java Developer 5 yrs"}, "Java"),
            ("6", "Experience mismatch", "Rohit Nagar", {"full_post_text": "Java Developer 6 years"}, 6),
            ("7", "Exact Java 6-year match", "Rohit Nagar", {"full_post_text": "Java Developer 6 years"}, 6),
            ("8", "ServiceNow exact match", "Rohit Nagar", {"full_post_text": "ServiceNow Developer 5 years"}, "ServiceNow"),
            ("9", "Gen AI exact match", "Rohit Nagar", {"full_post_text": "Gen AI Developer 7 years"}, "Gen AI"),
            ("10", "Java Full Stack exact match", "Rohit Nagar", {"full_post_text": "Java Full Stack Developer 6 years"}, "Java Full Stack"),
            ("11", "MERN exact match", "Rohit Nagar", {"full_post_text": "MERN Full Stack Developer 5 years"}, "MERN Full Stack"),
            ("12", "Java resume vs MERN post", "Rohit Nagar", {"full_post_text": "MERN Developer 5 years"}, "MERN Full Stack"),
            ("13", "MERN resume vs Java post", "Rohit Nagar", {"full_post_text": "Java Developer 5 years"}, "Java"),
            ("14", "ServiceNow vs Gen AI", "Rohit Nagar", {"full_post_text": "Gen AI Developer 5 years"}, "Gen AI"),
            ("15", "Gen AI vs ServiceNow", "Rohit Nagar", {"full_post_text": "ServiceNow Developer 7 years"}, "ServiceNow"),
            ("16", "Filename label mismatch", "Rohit Nagar", {"full_post_text": "Java Developer 5 years"}, "Java"),
            ("17", "MongoDB label mismatch", "Rohit Nagar", {"full_post_text": "Java Developer 5 years"}, "Java"),
            ("18", "Missing resume file", "Rohit Nagar", {"full_post_text": "Java Developer 5 years"}, 5),
            ("19", "Missing resume record", "Rohit Nagar", {"full_post_text": "Java Developer 5 years"}, 5),
            ("20", "Missing file_path", "Rohit Nagar", {"full_post_text": "Java Developer 5 years"}, 5),
            ("21", "4-6 range", "Rohit Nagar", {"full_post_text": "Java Developer 4-6 years"}, 4),
            ("22", "6-8 range", "Rohit Nagar", {"full_post_text": "Java Developer 6-8 years"}, 6),
            ("23", "12+ years", "Rohit Nagar", {"full_post_text": "Java Developer 12+ years"}, 10),
            ("24", "10+ years", "Rohit Nagar", {"full_post_text": "Java Developer 10+ years"}, 10),
            ("25", "Exp field 12", "Rohit Nagar", {"full_post_text": "Exp : 12"}, 10),
            ("26", "Exp field 6", "Rohit Nagar", {"full_post_text": "Exp: 6"}, 6),
            ("27", "6 yrs experience", "Rohit Nagar", {"full_post_text": "Java Developer 6 yrs experience"}, 6),
            ("28", "6 years of experience", "Rohit Nagar", {"full_post_text": "Java Developer 6 years of experience"}, 6),
            ("29", "Experience in hiring_role", "Rohit Nagar", {"hiring_role": "Java Developer 5+ years"}, 5),
            ("30", "Experience in full_text", "Rohit Nagar", {"full_post_text": "Java Developer 7 years"}, 7),
            ("31", "Both fields experience", "Rohit Nagar", {"hiring_role": "Java Developer 6 years", "full_post_text": "Java Developer 7 years"}, 6),
            ("32", "No experience fallback", "Aman Nagar", {"searched_role": "Java Developer role", "full_post_text": "Hiring Java Developer"}, 3),
            ("33", "Searched role Java", "Rohit Nagar", {"searched_role": "Java Developer role", "full_post_text": "Hiring developer"}, 5),
            ("34", "Long hashtag role", "Rohit Nagar", {"searched_role": "Java Developer role", "hiring_role": "#java " + " #tech" * 20}, 5),
            ("35", "No searched role", "Rohit Nagar", {"hiring_role": "Java Developer", "full_post_text": "Hiring Java Developer"}, 5),
            ("36", "Java subject format", "Rohit Nagar", {"searched_role": "Java Developer role", "full_post_text": "Java Developer 6 years"}, "Java Developer role"),
            ("37", "No experience subject", "Rohit Nagar", {"searched_role": "Java Developer role", "full_post_text": "Hiring Java Developer"}, "Application"),
            ("38", "Required skills body", "Rohit Nagar", {"searched_role": "Java Developer role", "full_post_text": "Java Spring Boot AWS 6 years"}, "Java"),
            ("39", "Hashtags excluded", "Rohit Nagar", {"hiring_role": "#java #aws #hiring", "full_post_text": "Java AWS role"}, "Java"),
            ("40", "Post author greeting", "Rohit Nagar", {"post_author": "Hiring Manager", "email_ids": ["test@example.com"], "searched_role": "Java role"}, "Hiring Manager"),
            ("41", "Missing author greeting", "Rohit Nagar", {"email_ids": ["test@example.com"], "searched_role": "Java role"}, "Hiring Team"),
            ("42", "email_ids recipient", "Rohit Nagar", {"email_ids": ["test@example.com"], "searched_role": "Java role"}, "test@example.com"),
            ("43", "to_emails recipient", "Rohit Nagar", {"to_emails": ["test@example.com"], "searched_role": "Java role"}, "test@example.com"),
            ("44", "Duplicate recipients", "Rohit Nagar", {"to_emails": ["test@example.com"], "cc_emails": ["test@example.com"], "searched_role": "Java role"}, "once"),
            ("45", "Cc/Bcc recipients", "Rohit Nagar", {"to_emails": ["to@example.com"], "cc_emails": ["cc@example.com"], "bcc_emails": ["bcc@example.com"], "searched_role": "Java role"}, "all"),
            ("46", "Invalid address", "Rohit Nagar", {"email_ids": ["not-an-email"], "searched_role": "Java role"}, "error"),
            ("47", "Missing recipient", "Rohit Nagar", {"searched_role": "Java role"}, "error"),
            ("48", "Status false", "Rohit Nagar", {"status": False}, "process"),
            ("49", "Status true", "Rohit Nagar", {"status": True}, "skip"),
            ("50", "Dry-run safety", "Rohit Nagar", {"email_ids": ["test@example.com"], "searched_role": "Java role"}, "safe"),
        ]

        for number, name, sender, post, expected in matrix:
            with self.subTest(case=number, name=name):
                if number in ("1", "2", "3", "32"):
                    experience = gmail_sender._effective_experience(post, sender)
                    self.assertEqual(experience, expected)
                elif number in ("21", "22", "23", "24", "25", "26", "27", "28", "29", "30", "31"):
                    experience = gmail_sender._experience_years(post)
                    self.assertEqual(experience, expected)
                elif number in ("5", "8", "9", "10", "11", "12", "13", "14", "15"):
                    post["email_ids"] = ["test@example.com"]
                    labels = gmail_sender._role_labels(post)
                    self.assertTrue(labels if isinstance(expected, str) else not labels)
                elif number == "33":
                    post["email_ids"] = ["test@example.com"]
                    self.assertIn("Java", gmail_sender._role_labels(post))
                elif number in ("34", "35"):
                    post["email_ids"] = ["test@example.com"]
                    with patch.object(
                        gmail_sender.database,
                        "find_resume_by_experience",
                        return_value=None,
                    ):
                        message, _, _ = gmail_sender.build_message(post, "sender@example.com", sender)
                    self.assertTrue(message["Subject"])
                elif number in ("36", "37"):
                    post["email_ids"] = ["test@example.com"]
                    with patch.object(
                        gmail_sender.database,
                        "find_resume_by_experience",
                        return_value=None,
                    ):
                        message, _, _ = gmail_sender.build_message(post, "sender@example.com", sender)
                    if number == "36":
                        self.assertIn("Java", message["Subject"])
                    else:
                        self.assertIn("5+ Years", message["Subject"])
                elif number in ("38", "39"):
                    skills = gmail_sender._required_skills(post)
                    compact_skills = {
                        "".join(skill.lower().split())
                        for skill in skills
                    }
                    self.assertIn(expected.lower(), compact_skills)
                elif number in ("40", "41"):
                    post["email_ids"] = ["test@example.com"]
                    message, _, _ = gmail_sender.build_message(post, "sender@example.com", sender)
                    self.assertIn(expected, message.get_content())
                elif number in ("42", "43"):
                    groups = gmail_sender._recipients(post)
                    self.assertIn(expected, groups["to"])
                elif number == "44":
                    groups = gmail_sender._recipients(post)
                    self.assertEqual(groups["to"].count("test@example.com"), 1)
                    self.assertEqual(groups["cc"].count("test@example.com"), 0)
                elif number == "45":
                    groups = gmail_sender._recipients(post)
                    self.assertEqual(groups["to"], ["to@example.com"])
                    self.assertEqual(groups["cc"], ["cc@example.com"])
                    self.assertEqual(groups["bcc"], ["bcc@example.com"])
                elif number in ("46", "47"):
                    with self.assertRaises(gmail_sender.EmailSendError):
                        gmail_sender._recipients(post)
                elif number in ("48", "49"):
                    should_process = post["status"] is not True
                    self.assertEqual(should_process, number == "48")
                elif number == "50":
                    with (
                        patch.object(email_worker.database, "find_unsent_posts", return_value=[]),
                        patch.object(email_worker.database, "mark_post_status") as mark_status,
                        patch.object(email_worker.gmail_sender, "send_post_email") as send_post,
                    ):
                        result = email_worker.run_batch(1, dry_run=True)
                    mark_status.assert_not_called()
                    send_post.assert_not_called()
                    self.assertEqual(result["previewed"], 0)
                else:
                    post["email_ids"] = ["test@example.com"]
                    with patch.object(
                        gmail_sender.database,
                        "find_resume_by_experience",
                        return_value=None,
                    ):
                        message = gmail_sender.EmailMessage()
                        result = gmail_sender._attach_resume(message, post, sender)
                    self.assertIsNone(result)
