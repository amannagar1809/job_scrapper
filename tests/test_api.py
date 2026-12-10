import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import api
import gmail_sender


class GmailApiTests(unittest.TestCase):
    def test_send_endpoint_accepts_only_a_hiring_post_id(self):
        post_id = "656565656565656565656565"
        request = api.SendEmailRequest(post_id=post_id)

        with patch.object(
            api.gmail_sender,
            "send_post_email",
            return_value={"post_id": post_id, "to_count": 1},
        ) as send_post_email:
            response = api.send_email(request)

        send_post_email.assert_called_once_with(post_id)
        self.assertEqual(response, {"status": "sent", "post_id": post_id, "to_count": 1})

    def test_send_endpoint_maps_delivery_errors_to_http_errors(self):
        request = api.SendEmailRequest(post_id="656565656565656565656565")
        with patch.object(
            api.gmail_sender,
            "send_post_email",
            side_effect=gmail_sender.EmailSendError("SMTP failed.", 502),
        ):
            with self.assertRaises(HTTPException) as raised:
                api.send_email(request)

        self.assertEqual(raised.exception.status_code, 502)

    def test_sending_requires_a_configured_and_valid_api_key(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as missing_key:
                api.require_api_key(None)
        self.assertEqual(missing_key.exception.status_code, 503)

        with patch.dict(os.environ, {"API_KEY": "test-key"}):
            api.require_api_key("test-key")
            with self.assertRaises(HTTPException) as invalid_key:
                api.require_api_key("wrong-key")
        self.assertEqual(invalid_key.exception.status_code, 401)


class ResumeUploadTests(unittest.TestCase):
    def test_detects_role_label_from_resume_filename(self):
        compact = lambda label: "".join(label.lower().split())
        service_now = api._detect_role_labels("Rohit_5yrs_ServiceNow.pdf")
        gen_ai = api._detect_role_labels("Aman_6yrs_GenAI.pdf")
        java_full = api._detect_role_labels("Rohit_7yrs_Java_Fullstack.pdf")
        mern = api._detect_role_labels("Aman_4yrs_MERN.pdf")
        self.assertIn("servicenow", {compact(label) for label in service_now})
        self.assertIn("genai", {compact(label) for label in gen_ai})
        self.assertIn("javafullstack", {compact(label) for label in java_full})
        self.assertIn("mern", {compact(label) for label in mern})

    def test_detects_experience_from_filename(self):
        self.assertEqual(api._detect_experience_years("Rohit_3yr.pdf"), 3)
        self.assertEqual(api._detect_experience_years("Resume_10+yrs.pdf"), 10)
        self.assertEqual(api._detect_experience_years("RohitNagar_6yrs_ServiceNow.pdf"), 6)
        self.assertIsNone(api._detect_experience_years("resume.pdf"))

    def test_parses_explicit_experience_mapping(self):
        mapping = api._parse_experience_mapping(
            '[{"filename":"resume.pdf","experience_years":7}]'
        )
        self.assertEqual(mapping, {"resume.pdf": 7})

    def test_rejects_out_of_range_experience_mapping(self):
        with self.assertRaises(HTTPException) as raised:
            api._parse_experience_mapping(
                '[{"filename":"resume.pdf","experience_years":11}]'
            )
        self.assertEqual(raised.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
