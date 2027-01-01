import base64
import csv
import io
from datetime import datetime, timezone
from email.mime.text import MIMEText
from urllib.parse import urlencode

import requests
import streamlit as st

st.set_page_config(page_title="Ausbildung Finder AI", page_icon="🇩🇪", layout="wide")

API_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]
APP_URL = "https://ausbildung-finder-ai-qdvktmehaxmkhseqlvdyjw.streamlit.app/"
FIELDS = {
    "Koch / Köchin": "Koch Ausbildung",
    "Hotelfachmann / Hotelfachfrau": "Hotelfachmann Ausbildung",
    "Fachmann/-frau für Restaurants": "Fachmann für Restaurants Ausbildung",
    "Fachkraft für Gastronomie": "Fachkraft für Gastronomie Ausbildung",
    "Fachmann/-frau für Systemgastronomie": "Fachmann für Systemgastronomie Ausbildung",
    "Bäcker/in": "Bäcker Ausbildung",
    "Konditor/in": "Konditor Ausbildung",
}
CITIES = ["All Germany", "Berlin", "Hamburg", "München", "Frankfurt", "Köln", "Bonn", "Stuttgart", "Düsseldorf", "Leipzig", "Dortmund", "Hannover", "Nürnberg", "Other"]
STATUSES = ["Not contacted", "Ready to review", "Applied", "Reply received", "Interview", "Rejected", "Closed"]

for key, default in [("saved_jobs", {}), ("last_results", []), ("gmail_credentials", None), ("gmail_state", None), ("gmail_oauth_state", None)]:
    if key not in st.session_state:
        st.session_state[key] = default


def first_value(obj, keys, default=""):
    for key in keys:
        value = obj.get(key)
        if value not in (None, "", []):
            return value
    return default


def job_location(job):
    locs = job.get("stellenlokationen") or []
    if isinstance(locs, dict):
        locs = [locs]
    place = "Germany"
    if locs and isinstance(locs[0], dict):
        place = first_value(locs[0], ["ort", "region"], place)
    work = job.get("arbeitsort")
    if isinstance(work, dict):
        place = first_value(work, ["ort", "region"], place)
    return place


@st.cache_data(ttl=900, show_spinner=False)
def search_jobs(field, location, max_results):
    results, page_size = [], 25
    pages = (max_results + page_size - 1) // page_size
    for page in range(1, pages + 1):
        params = {"was": field, "angebotsart": 4, "page": page, "size": page_size, "pav": "false"}
        if location and location not in ("All Germany", "Other"):
            params["wo"] = location
        response = requests.get(API_URL, headers=HEADERS, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()
        batch = data.get("ergebnisliste", data.get("stellenangebote", []))
        if isinstance(batch, dict):
            batch = batch.get("stellenangebote", [])
        if not isinstance(batch, list) or not batch:
            break
        results.extend(batch)
        if len(batch) < page_size:
            break
    return results[:max_results]


def normalize_job(job):
    ref = str(first_value(job, ["referenznummer", "refnr", "hashId", "id"], ""))
    title = first_value(job, ["stellenangebotsTitel", "titel", "beruf"], "Ausbildung opportunity")
    company = first_value(job, ["firma", "arbeitgeber"], "Company not specified")
    published = first_value(job, ["datumErsteVeroeffentlichung", "aktuelleVeroeffentlichungsdatum"], "Not specified")
    url = first_value(job, ["externeUrl", "arbeitsagenturUrl"], "")
    if not url and ref:
        url = "https://www.arbeitsagentur.de/jobsuche/suche?" + urlencode({"was": title})
    return {"id": ref or f"{company}|{title}|{job_location(job)}", "title": title, "company": company,
            "location": job_location(job), "published": published, "url": url}


def csv_bytes(rows):
    output = io.StringIO()
    columns = ["id", "title", "company", "location", "published", "status", "notes", "url"]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k, "") for k in columns})
    return output.getvalue().encode("utf-8-sig")


def gmail_service():
    from googleapiclient.discovery import build
    creds = st.session_state.gmail_credentials
    if not creds:
        return None
    if creds.expired and creds.refresh_token:
        from google.auth.transport.requests import Request
        creds.refresh(Request())
        st.session_state.gmail_credentials = creds
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def gmail_oauth_config():
    cfg = st.secrets["google_oauth"]
    return {"web": {
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": [APP_URL],
    }}


def make_gmail_draft(service, recipient, subject, body):
    message = MIMEText(body, "plain", "utf-8")
    message["to"] = recipient
    message["subject"] = subject
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
    return service.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()


# Handle Google's OAuth redirect after the user approves access.
if st.query_params.get("code") and st.session_state.gmail_oauth_state:
    try:
        from google_auth_oauthlib.flow import Flow
        flow = Flow.from_client_config(gmail_oauth_config(), scopes=GMAIL_SCOPES, state=st.session_state.gmail_oauth_state)
        flow.redirect_uri = APP_URL
        flow.fetch_token(code=st.query_params["code"])
        st.session_state.gmail_credentials = flow.credentials
        st.session_state.gmail_oauth_state = None
        st.query_params.clear()
        st.success("Gmail connected. You can now create drafts and review recent inbox messages.")
    except Exception as exc:
        st.error("Gmail authorization could not be completed. Check the Google OAuth setup and redirect URL.")
        st.caption(str(exc))

st.title("🇩🇪 Ausbildung Finder AI")
st.caption("Find Ausbildung opportunities across Germany · Target intake: 2027")

with st.sidebar:
    st.title("Navigation")
    page = st.radio("Menu", ["Dashboard", "Find opportunities", "My applications", "Gmail & Settings"])
    st.divider()
    st.caption("Search source: Bundesagentur für Arbeit")

if page == "Dashboard":
    st.header("Dashboard")
    saved = list(st.session_state.saved_jobs.values())
    a, b, c = st.columns(3)
    a.metric("Target year", "2027")
    b.metric("Saved Ausbildung offers", len(saved))
    c.metric("Applications marked as sent", sum(x.get("status") == "Applied" for x in saved))
    st.info("This app focuses on Ausbildung vacancies, not ordinary jobs. Search, save relevant training offers, and track each application.")
    st.caption("Review each employer's application instructions. Emails are prepared as Gmail drafts for your approval; the app does not send bulk messages.")

elif page == "Find opportunities":
    st.header("🔎 Find Ausbildung opportunities")
    with st.form("search_form"):
        a, b = st.columns(2)
        specialty_label = a.selectbox("Ausbildung field", list(FIELDS.keys()))
        region = b.selectbox("Location", CITIES)
        if region == "Other":
            region = st.text_input("Enter German city or region")
        max_results = st.select_slider("Maximum results to retrieve", options=[25, 50, 75, 100], value=50)
        submitted = st.form_submit_button("Search Ausbildung offers", type="primary")
    if submitted:
        try:
            with st.spinner("Searching the German job database..."):
                raw = search_jobs(FIELDS[specialty_label], region, max_results)
                st.session_state.last_results = [normalize_job(j) for j in raw]
            st.success(f"Retrieved {len(st.session_state.last_results)} results. Check each listing to confirm it is an Ausbildung starting in 2027.")
        except requests.RequestException as exc:
            st.error("Could not connect to the employment database. Please try again later.")
            st.caption(str(exc))
        except (ValueError, TypeError, KeyError) as exc:
            st.error("The job database returned an unexpected response.")
            st.caption(str(exc))
    if st.session_state.last_results:
        st.subheader("Search results")
        for i, item in enumerate(st.session_state.last_results):
            with st.container(border=True):
                st.markdown(f"**{item['title']}**")
                st.write(f"🏢 {item['company']} · 📍 {item['location']}")
                st.caption(f"Published: {item['published']} · Reference: {item['id']}")
                left, right = st.columns([1, 3])
                if left.button("Save opportunity", key=f"save_{i}"):
                    st.session_state.saved_jobs[item["id"]] = {**item, "status": "Ready to review", "notes": ""}
                    st.toast("Saved to My applications")
                if item["url"]:
                    right.link_button("Open vacancy", item["url"])
        st.download_button("Download search results (CSV)", csv_bytes([{**x, "status": "Not contacted", "notes": ""} for x in st.session_state.last_results]), "ausbildung_search_results.csv", "text/csv")
    else:
        st.caption("Choose an Ausbildung field and location, then search.")

elif page == "My applications":
    st.header("📋 My applications")
    saved = list(st.session_state.saved_jobs.values())
    if not saved:
        st.info("No saved opportunities yet. Go to Find opportunities and save Ausbildung offers you want to review.")
    else:
        st.write(f"Saved opportunities: **{len(saved)}**")
        for item in saved:
            with st.container(border=True):
                st.markdown(f"**{item['company']} — {item['title']}**")
                st.caption(f"{item['location']} · Published: {item['published']}")
                idx = STATUSES.index(item.get("status", "Ready to review")) if item.get("status", "Ready to review") in STATUSES else 1
                st.session_state.saved_jobs[item["id"]]["status"] = st.selectbox("Application status", STATUSES, index=idx, key=f"status_{item['id']}")
                st.session_state.saved_jobs[item["id"]]["notes"] = st.text_area("Notes", value=item.get("notes", ""), key=f"notes_{item['id']}", height=70)
                if item["url"]:
                    st.link_button("Open vacancy", item["url"])
                st.markdown("**Prepare an individual application email**")
                recipient = st.text_input("Employer email address", key=f"recipient_{item['id']}", placeholder="bewerbung@example.de")
                applicant_name = st.text_input("Your name", key=f"name_{item['id']}", placeholder="Your full name")
                draft_body = (
                    f"Sehr geehrte Damen und Herren,\n\n"
                    f"hiermit bewerbe ich mich mit großem Interesse um einen Ausbildungsplatz als {item['title']}. "
                    f"Ihr Unternehmen, {item['company']}, ist für mich besonders interessant.\n\n"
                    f"Gerne sende ich Ihnen meine Bewerbungsunterlagen zu und freue mich über die Möglichkeit, "
                    f"mich persönlich vorzustellen.\n\nMit freundlichen Grüßen\n{applicant_name or '[Ihr Name]'}"
                )
                with st.expander("Review email text"):
                    edited_body = st.text_area("Email body (German)", value=draft_body, key=f"body_{item['id']}", height=220)
                else_placeholder = None
                if st.button("Create Gmail draft", key=f"draft_{item['id']}", disabled=not bool(st.session_state.gmail_credentials)):
                    if not recipient or "@" not in recipient:
                        st.error("Enter the employer's email address first.")
                    elif not applicant_name.strip():
                        st.error("Enter your name before creating the draft.")
                    else:
                        try:
                            service = gmail_service()
                            make_gmail_draft(service, recipient, f"Bewerbung um einen Ausbildungsplatz – {item['title']}", st.session_state.get(f"body_{item['id']}", draft_body))
                            st.success("Gmail draft created. Open Gmail to review and send it yourself.")
                        except Exception as exc:
                            st.error("Could not create the Gmail draft. Check the Gmail connection.")
                            st.caption(str(exc))
                if not st.session_state.gmail_credentials:
                    st.caption("Connect Gmail in Gmail & Settings to enable draft creation.")
        st.download_button("Export application tracker (CSV)", csv_bytes(list(st.session_state.saved_jobs.values())), "my_ausbildung_applications.csv", "text/csv")
        st.caption("Saved opportunities currently live in this browser session. Export your tracker regularly; Gmail drafts remain in your Gmail account.")

else:
    st.header("✉️ Gmail & Settings")
    st.write("Target year: **2027** · Country: **Germany** · Focus: **Ausbildung only**")
    st.divider()
    st.subheader("Secure Gmail connection")
    st.warning("Never enter your Gmail password here. Connection uses Google's OAuth consent screen. The app creates drafts only; you review and send them in Gmail.")
    if st.session_state.gmail_credentials:
        st.success("Gmail is connected for this browser session.")
        if st.button("Disconnect Gmail"):
            st.session_state.gmail_credentials = None
            st.rerun()
        try:
            service = gmail_service()
            inbox = service.users().messages().list(userId="me", labelIds=["INBOX"], maxResults=10).execute().get("messages", [])
            st.subheader("Recent inbox messages")
            if not inbox:
                st.caption("No recent inbox messages found.")
            for msg in inbox:
                details = service.users().messages().get(userId="me", id=msg["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"]).execute()
                headers = {h["name"].lower(): h["value"] for h in details.get("payload", {}).get("headers", [])}
                st.write(f"**{headers.get('subject', '(No subject)')}**")
                st.caption(f"From: {headers.get('from', 'Unknown')} · {headers.get('date', '')}")
                st.write(details.get("snippet", ""))
        except Exception as exc:
            st.error("Could not read the inbox. You may need to reconnect Gmail.")
            st.caption(str(exc))
    else:
        st.info("To enable Gmail, first configure Google OAuth credentials in Streamlit Cloud Secrets. Do not put credentials in GitHub files.")
        st.markdown("**Required Streamlit secrets**")
        st.code('''[google_oauth]\nclient_id = "YOUR_GOOGLE_OAUTH_CLIENT_ID"\nclient_secret = "YOUR_GOOGLE_OAUTH_CLIENT_SECRET"''', language="toml")
        st.markdown("**Then:** create a Google OAuth Web application, add this authorized redirect URI:\n`" + APP_URL + "`\nEnable the Gmail API, then add the two values above in Streamlit Cloud → App settings → Secrets.")
          if st.button("Connect Gmail", type="primary"):
            try:
                from google_auth_oauthlib.flow import Flow
                flow = Flow.from_client_config(
                    gmail_oauth_config(),
                    scopes=GMAIL_SCOPES
                )
                flow.redirect_uri = APP_URL
                auth_url, state = flow.authorization_url(
                    access_type="offline",
                    include_granted_scopes="true",
                    prompt="consent"
                )
                st.session_state.gmail_oauth_state = state
                st.markdown(f"[Continue to Google]({auth_url})")
            except Exception as exc:
                st.error("Google OAuth is not configured yet. Add the secrets shown above first.")
                st.caption(str(exc))

    st.divider()
    st.caption("Privacy: Gmail access is limited to reading messages and creating drafts. The app does not send messages automatically. You can disconnect the session at any time.")
    st.caption("Build timestamp: " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
