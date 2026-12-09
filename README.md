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
