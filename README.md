# job_scrapper

A modular LinkedIn job-post scraper project.

## Database setup

Install dependencies with `pip install -r requirements.txt`. Configure MongoDB
using `.env`; the database name and collection name are read from that file.

Use `database.save_post(data)` to insert a post. It returns `True` when inserted
and `False` when the same author already has a matching email address or mobile
number in the collection.

## LinkedIn session setup

Run `python auth.py` to open a visible Chromium browser. Log in manually and
reach the LinkedIn feed within 120 seconds. The session state is saved to
`auth.json` for reuse; this file is ignored by Git because it contains
authentication data.

## Filtered LinkedIn search

At the start of a scraping session, call
`main.open_filtered_search(page, job_role)` with the authenticated Playwright
page and requested role. It opens Posts results sorted by Top Match for the past
24 hours, waits for the results feed, and allows four seconds for cards to
render.

Run `python main.py` to enter a job role and open those filtered results using
the saved `auth.json` session. Press Enter in the terminal to close the browser.

## Post text extraction

Use `extractor.extract_contact_details(text)` to get unique email addresses
and phone numbers, and `extractor.extract_hiring_role(text, fallback_role)` to
select the most relevant hiring/experience line from a post. In the post
processing loop, call `main.expand_post(post_locator)` before reading the post
text; it handles either “See more” or “More” controls.

## Send an email through Gmail

Configure these values locally in `.env`:

```dotenv
GMAIL_ADDRESS=your-sender@gmail.com
GMAIL_APP_PASSWORD=your-google-app-password
GMAIL_SENDER_NAME=Your Name
API_KEY=your-long-random-api-key
```

Use a Google App Password, not your normal account password. App Passwords
require 2-Step Verification to be enabled on the Google account. The sender
uses Gmail SMTP over SSL on port 465. Keep `.env` private and never commit or
share the App Password. `API_KEY` protects the email-send API.

If a post contains no experience requirement, sender-name fallbacks apply:
`Rohit Nagar` uses the 5-year resume and `Aman Nagar` uses the 3-year resume.
The fallback resume still requires a matching role label; unknown sender names
do not receive a default resume.

Start the API from the project directory:

```sh
uvicorn api:app --host 127.0.0.1 --port 8000
```

Check that it started with `GET http://127.0.0.1:8000/health`. Send using only
the MongoDB ObjectId of the hiring post:

```sh
curl -X POST http://127.0.0.1:8000/api/send-email \
  -H 'X-API-Key: YOUR_API_KEY' \
  -H 'Content-Type: application/json' \
  -d '{"post_id":"POST_OBJECT_ID"}'
```

The CLI can also be used directly:

```sh
python gmail_sender.py POST_OBJECT_ID
```

It reads recipients from the saved post's `to_emails`, `cc_emails`, and
`bcc_emails` arrays (or the shorter `to`, `cc`, and `bcc` fields). For existing
scraper records, `email_ids` is used as the To list when no To field is
present. Duplicate addresses are sent only once.
The subject is generated from `job_title`, `hiring_role`, or `searched_role`;
experience is detected from `hiring_role` and `full_post_text`. For example,
a 6-year requirement creates `ServiceNow Developer with 6+ yrs of experience`.

The matching resume is loaded from the `resumes` MongoDB collection and attached
with a clean `{sender_name}_Resume.pdf` filename. Ranges use the lower
experience value, and 12+ years is mapped to the 10-year resume. If no exact
resume is mapped, no resume is attached. The message greets `post_author` when
available.

## Automatic Gmail sending

The email worker sends posts whose MongoDB `status` is `false` or missing.
After a successful Gmail delivery it sets `status` to `true`; failed posts are
reset to `false` so they can be retried.

Process one batch and exit:

```sh
python email_worker.py --once --limit 500
```

Run continuously, checking every 5 minutes:

```sh
python email_worker.py --limit 500 --interval 300
```

Preview real MongoDB posts without sending Gmail or changing status:

```sh
python email_worker.py --once --limit 10 --dry-run
```

Optional `.env` defaults:

```dotenv
EMAIL_WORKER_BATCH_SIZE=500
EMAIL_WORKER_INTERVAL_SECONDS=300
```

Run the worker only after Gmail credentials and recipient fields are verified.
The worker sends real emails.

## Bulk resume upload

Upload up to 15 PDF resumes under `uploads/resumes/`. MongoDB stores each resume
in the `resumes` collection, with one document per experience level:

```sh
curl -X POST 'http://127.0.0.1:8000/api/resumes/bulk' \
  -H 'X-API-Key: YOUR_API_KEY' \
  -F 'files=@Rohit_3yrs.pdf' \
  -F 'files=@Resume_10+yrs.pdf'
```

Experience is detected from filenames containing `1yr` through `10+yrs`.
For filenames without an experience marker, send an JSON array of mappings:

```sh
curl -X POST 'http://127.0.0.1:8000/api/resumes/bulk' \
  -H 'X-API-Key: YOUR_API_KEY' \
  -F 'files=@RohitNagar_6yrs_ServiceNow.pdf' \
  -F 'experience_mapping=[{"filename":"RohitNagar_6yrs_ServiceNow.pdf","experience_years":6}]'
```

Uploading another PDF with the same `experience_years` replaces the existing
resume document and file for that level.

Each resume must also have a matching role label. Add `role_label` to the
mapping when uploading ambiguous filenames:

```sh
-F 'experience_mapping=[{"filename":"Rohit_ServiceNow_6yrs.pdf","experience_years":6,"role_label":"ServiceNow"},{"filename":"Aman_GenAI_7yrs.pdf","experience_years":7,"role_label":"Gen AI"}]'
```

The role filename and MongoDB `role_labels` are matched against
`searched_role`, `hiring_role`, and `full_post_text`. A resume is attached only
when both experience and role match. This prevents a wrong user's or wrong
technology resume from being attached.
