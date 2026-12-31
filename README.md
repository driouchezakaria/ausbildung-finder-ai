# Ausbildung Finder AI

A Streamlit app focused on finding Ausbildung opportunities in Germany for the 2027 intake, saving selected offers, and tracking applications.

## Run locally

```bash
python -m pip install -r requirements.txt
streamlit run app.py
```

## Gmail OAuth setup

1. Create a Google Cloud project and enable the Gmail API.
2. Configure the OAuth consent screen and create an OAuth client of type **Web application**.
3. Add the Streamlit app URL as an authorized redirect URI:
   `https://ausbildung-finder-ai-qdvktmehaxmkhseqlvdyjw.streamlit.app/`
4. In Streamlit Cloud, open the app's Settings → Secrets and add:

```toml
[google_oauth]
client_id = "YOUR_GOOGLE_OAUTH_CLIENT_ID"
client_secret = "YOUR_GOOGLE_OAUTH_CLIENT_SECRET"
```

Never commit OAuth credentials or tokens to GitHub. The app uses Gmail read-only and compose scopes, creates drafts for user review, and does not send messages automatically. OAuth access is held in the active app session.

## Notes

Search results come from the Bundesagentur für Arbeit job-search service. Review each listing to confirm it is an Ausbildung starting in 2027. Saved opportunities are currently session-based; export the CSV tracker regularly.
