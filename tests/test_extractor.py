import re
import unittest
from unittest.mock import Mock

from extractor import extract_contact_details, extract_hiring_role
from main import expand_post


class ExtractContactDetailsTests(unittest.TestCase):
    def test_extracts_unique_emails_and_indian_and_international_numbers(self):
        text = (
            "Email Hiring@example.com or hiring@example.com.\n"
            "Call +91 98765-43210 or 9876543210, +44 (0) 7700 900123.\n"
            "Ignore 1234567890 and 5123456789."
        )

        emails, phone_numbers = extract_contact_details(text)

        self.assertEqual(emails, ["Hiring@example.com"])
        self.assertEqual(
            phone_numbers,
            ["+91 98765-43210", "+44 (0) 7700 900123"],
        )


class ExtractHiringRoleTests(unittest.TestCase):
    def test_prefers_role_and_experience_line(self):
        text = (
            "We are hiring!\n"
            "Looking for a Senior Python Engineer with 5+ years of experience."
        )

        self.assertEqual(
            extract_hiring_role(text, "Python Developer"),
            "Looking for a Senior Python Engineer with 5+ years of experience.",
        )

    def test_returns_fallback_without_hiring_keywords(self):
        self.assertEqual(
            extract_hiring_role("Join our great team today.", "Data Analyst"),
            "Data Analyst",
        )


class ExpandPostTests(unittest.TestCase):
    def test_clicks_see_more_or_more_controls(self):
        for label in ("See more", "More"):
            with self.subTest(label=label):
                button = Mock()
                button.is_visible.return_value = True
                button.is_enabled.return_value = True
                controls = Mock()
                controls.count.return_value = 1
                controls.nth.return_value = button
                post = Mock()
                post.get_by_role.return_value = controls

                self.assertTrue(expand_post(post))
                button.click.assert_called_once_with()
                pattern = post.get_by_role.call_args.kwargs["name"]
                self.assertIsNotNone(pattern.fullmatch(label))


if __name__ == "__main__":
    unittest.main()
