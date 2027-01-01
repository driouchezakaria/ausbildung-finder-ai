# DE Ausbildung Finder AI 5.5

Streamlit app to search Ausbildung vacancies in Germany, save selected opportunities, track application progress, export/import a CSV tracker, and prepare individual Gmail drafts for manual review.

## Features
- Search the Bundesagentur für Arbeit job-search API by Ausbildung field and German city/region.
- Retrieve up to 200 results per search (subject to API availability and pagination).
- Save and track selected vacancies.
- Export and re-import the application tracker as CSV.
- Connect Gmail using Google OAuth; create drafts and optionally read recent inbox message metadata.
- OAuth state is signed and time-limited, so the callback does not rely on Streamlit session state surviving the Google redirect.
- No automatic sending and no bulk email functionality.

## Run locally
```bash
pip install -r requirements.txt
streamlit run app.py
```

## Streamlit Cloud Secrets
Add the following in **App settings → Secrets**. Replace all placeholders; never commit real credentials to GitHub.

```toml
[google_oauth]
client_id = "YOUR_GOOGLE_OAUTH_CLIENT_ID"
client_secret = "YOUR_GOOGLE_OAUTH_CLIENT_SECRET"

[app]
oauth_state_secret = "YOUR_LONG_RANDOM_SECRET"
```

Generate a random state secret with a password manager or a secure random generator. Keep it private.

## Google OAuth setup
1. Use a Google Cloud project you control and enable the Gmail API.
2. Configure OAuth consent as External for a personal Gmail account.
3. While the app is in Testing, add the Gmail account you will connect as a Test user under Audience.
4. Create an OAuth client of type **Web application**.
5. Add this exact authorized redirect URI:
   `https://ausbildung-finder-ai-qdvktmehaxmkhseqlvdyjw.streamlit.app/`
6. Add the client ID and client secret to Streamlit Cloud Secrets.
7. If the app is published for general public use, Google verification may be required for Gmail scopes.

## Important limitations
- Search results must be checked on the original listing; the API does not guarantee that an offer starts in 2027.
- Saved application data and Gmail credentials are session-based. Export the CSV tracker regularly; reconnect Gmail if the app session resets.
- Gmail drafts are not sent by the app. Review every recipient and message and send manually in Gmail.
- Google OAuth credentials must remain in Streamlit Secrets, never in source code or GitHub.
