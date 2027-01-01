import base64
import csv
import hashlib
import io
import json
import secrets as pysecrets
import time
from datetime import datetime, timezone
from email.mime.text import MIMEText
from urllib.parse import urlencode

import requests
import streamlit as st

st.set_page_config(page_title="DE Ausbildung Finder AI 5.6", page_icon="🇩🇪", layout="wide")

APP_URL = "https://ausbildung-finder-ai-qdvktmehaxmkhseqlvdyjw.streamlit.app/"
API_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
API_HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]
FIELDS = {
    "Koch / Köchin": "Koch Ausbildung",
    "Hotelfachmann / Hotelfachfrau": "Hotelfachmann Ausbildung",
    "Fachmann/-frau für Restaurants": "Fachmann für Restaurants Ausbildung",
    "Fachkraft für Gastronomie": "Fachkraft für Gastronomie Ausbildung",
    "Fachmann/-frau für Systemgastronomie": "Fachmann für Systemgastronomie Ausbildung",
    "Bäcker/in": "Bäcker Ausbildung",
    "Konditor/in": "Konditor Ausbildung",
}
CITIES = [
    "All Germany", "Berlin", "Hamburg", "München", "Frankfurt", "Köln", "Bonn",
    "Stuttgart", "Düsseldorf", "Leipzig", "Dortmund", "Hannover", "Nürnberg", "Other",
]
STATUSES = ["To review", "Ready to apply", "Draft created", "Applied", "Reply received", "Interview", "Rejected", "Closed"]
CSV_COLUMNS = ["id", "title", "company", "location", "published", "status", "notes", "url", "contact_email"]

for key, default in {
    "saved_jobs": {},
    "last_results": [],
    "gmail_credentials_json": None,
    "gmail_connected_email": None,
    "gmail_notice": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


def get_secret_config():
    try:
        oauth = st.secrets["google_oauth"]
        app_cfg = st.secrets["app"]
        return oauth["client_id"], oauth["client_secret"], app_cfg["oauth_state_secret"]
    except Exception as exc:
        raise RuntimeError(
            "Streamlit Secrets are incomplete. Add [google_oauth] client_id/client_secret and [app] oauth_state_secret."
        ) from exc


def _fernet_for_oauth_state():
    """Create an authenticated-encryption helper from the private Streamlit secret."""
    from cryptography.fernet import Fernet
    _, _, secret = get_secret_config()
    key = base64.urlsafe_b64encode(hashlib.sha256(str(secret).encode("utf-8")).digest())
    return Fernet(key)


def make_signed_state(code_verifier: str) -> str:
    """Carry the PKCE verifier safely through Google's redirect without session state."""
    payload = json.dumps({
        "nonce": pysecrets.token_urlsafe(24),
        "issued_at": int(time.time()),
        "code_verifier": code_verifier,
    }, separators=(",", ":")).encode("utf-8")
    # Fernet encrypts and authenticates the payload; the verifier is not exposed in the URL.
    return _fernet_for_oauth_state().encrypt(payload).decode("ascii")


def code_verifier_from_state(state: str) -> str:
    """Decrypt and validate the short-lived OAuth state, returning its PKCE verifier."""
    from cryptography.fernet import InvalidToken
    try:
        payload = _fernet_for_oauth_state().decrypt(state.encode("ascii"), ttl=900)
        data = json.loads(payload.decode("utf-8"))
        issued_at = int(data["issued_at"])
        age = int(time.time()) - issued_at
        verifier = data["code_verifier"]
        nonce = data["nonce"]
        if not nonce or not isinstance(verifier, str) or not (43 <= len(verifier) <= 128):
            raise ValueError("Invalid OAuth state contents")
        if not (0 <= age <= 900):
            raise ValueError("OAuth state expired")
        return verifier
    except (InvalidToken, KeyError, TypeError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("OAuth state is invalid or expired. Start Connect Gmail again.") from exc

def oauth_client_config():
    client_id, client_secret, _ = get_secret_config()
    return {"web": {
        "client_id": client_id,
        "client_secret": client_secret,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": [APP_URL],
    }}


def credentials_from_session():
    raw = st.session_state.get("gmail_credentials_json")
    if not raw:
        return None
    from google.oauth2.credentials import Credentials
    return Credentials.from_authorized_user_info(json.loads(raw), GMAIL_SCOPES)


def gmail_service():
    creds = credentials_from_session()
    if creds is None:
        raise RuntimeError("Gmail is not connected. Connect it from Gmail & Settings.")
    if creds.expired and creds.refresh_token:
        from google.auth.transport.requests import Request
        creds.refresh(Request())
        st.session_state.gmail_credentials_json = creds.to_json()
    if not creds.valid:
        raise RuntimeError("Gmail authorization expired. Disconnect and connect Gmail again.")
    from googleapiclient.discovery import build
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def complete_oauth_callback():
    code = st.query_params.get("code")
    returned_state = st.query_params.get("state")
    oauth_error = st.query_params.get("error")
    if oauth_error:
        st.session_state.gmail_notice = f"Google authorization was cancelled or denied: {oauth_error}"
        st.query_params.clear()
        return
    if not code and not returned_state:
        return
    if not code or not returned_state:
        st.session_state.gmail_notice = "Google returned an incomplete authorization response. Start Connect Gmail again."
        st.query_params.clear()
        return
    try:
        from google_auth_oauthlib.flow import Flow
        code_verifier = code_verifier_from_state(returned_state)
        flow = Flow.from_client_config(
            oauth_client_config(), scopes=GMAIL_SCOPES,
            state=returned_state, code_verifier=code_verifier
        )
        flow.redirect_uri = APP_URL
        flow.fetch_token(code=code)
        creds = flow.credentials
        st.session_state.gmail_credentials_json = creds.to_json()
        st.session_state.gmail_notice = "Gmail connected successfully. You can create drafts and review recent messages."
    except Exception as exc:
        # Show the exception class for diagnosis, but never expose token/code contents.
        st.session_state.gmail_notice = (
            f"Google authorization failed ({type(exc).__name__}). "
            "Start Connect Gmail again; if it repeats, check the Streamlit logs and OAuth settings."
        )
    finally:
        st.query_params.clear()


def start_oauth():
    from google_auth_oauthlib.flow import Flow
    # Explicit PKCE verifier; encrypted inside OAuth state so it survives a new Streamlit session.
    code_verifier = pysecrets.token_urlsafe(64)
    state = make_signed_state(code_verifier)
    flow = Flow.from_client_config(
        oauth_client_config(), scopes=GMAIL_SCOPES,
        state=state, code_verifier=code_verifier
    )
    flow.redirect_uri = APP_URL
    auth_url, _ = flow.authorization_url(
        access_type="offline", include_granted_scopes="true", prompt="consent"
    )
    return auth_url


def first_value(obj, keys, default=""):
    if not isinstance(obj, dict):
        return default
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
    return str(place)


@st.cache_data(ttl=900, show_spinner=False)
def search_jobs(field, location, max_results):
    results, page_size = [], 25
    pages = min(8, (max_results + page_size - 1) // page_size)
    for page in range(1, pages + 1):
        params = {"was": field, "angebotsart": 4, "page": page, "size": page_size, "pav": "false"}
        if location and location not in ("All Germany", "Other"):
            params["wo"] = location
        response = requests.get(API_URL, headers=API_HEADERS, params=params, timeout=25)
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
    title = str(first_value(job, ["stellenangebotsTitel", "titel", "beruf"], "Ausbildung opportunity"))
    company = str(first_value(job, ["firma", "arbeitgeber"], "Company not specified"))
    published = str(first_value(job, ["datumErsteVeroeffentlichung", "aktuelleVeroeffentlichungsdatum"], "Not specified"))
    url = str(first_value(job, ["externeUrl", "arbeitsagenturUrl"], ""))
    if not url and ref:
        url = "https://www.arbeitsagentur.de/jobsuche/suche?" + urlencode({"was": title})
    return {"id": ref or f"{company}|{title}|{job_location(job)}", "title": title,
            "company": company, "location": job_location(job), "published": published, "url": url}


def csv_bytes(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key, "") for key in CSV_COLUMNS})
    return out.getvalue().encode("utf-8-sig")


def parse_csv_upload(upload):
    decoded = upload.getvalue().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(decoded))
    imported = {}
    for row in reader:
        item_id = (row.get("id") or "").strip()
        if not item_id:
            continue
        imported[item_id] = {key: row.get(key, "") for key in CSV_COLUMNS}
        if imported[item_id].get("status") not in STATUSES:
            imported[item_id]["status"] = "To review"
    return imported


def create_gmail_draft(service, recipient, subject, body):
    message = MIMEText(body, "plain", "utf-8")
    message["to"] = recipient
    message["subject"] = subject
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    return service.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()


def show_notice():
    notice = st.session_state.get("gmail_notice")
    if notice:
        st.info(notice)
        st.session_state.gmail_notice = None


# Process callback before rendering navigation. OAuth state is signed and time-limited,
# so the callback does not depend on Streamlit session_state surviving Google's redirect.
complete_oauth_callback()

st.title("🇩🇪 DE Ausbildung Finder AI 5.6")
st.caption("Germany-wide Ausbildung search · Target intake: 2027 · Gmail drafts only")
show_notice()

with st.sidebar:
    st.title("Navigation")
    page = st.radio("Menu", ["Dashboard", "Find opportunities", "My applications", "Gmail & Settings"])
    st.divider()
    st.caption("Vacancy source: Bundesagentur für Arbeit")

if page == "Dashboard":
    saved = list(st.session_state.saved_jobs.values())
    st.header("Dashboard")
    a, b, c, d = st.columns(4)
    a.metric("Target intake", "2027")
    b.metric("Saved offers", len(saved))
    c.metric("Applications marked sent", sum(x.get("status") == "Applied" for x in saved))
    d.metric("Replies recorded", sum(x.get("status") == "Reply received" for x in saved))
    st.info("Search Ausbildung vacancies, save suitable offers, track each application, and prepare individual Gmail drafts for your review.")
    st.markdown("**Important:** Search results are not guaranteed to be for 2027. Check the start date and employer requirements on every original listing.")
    st.markdown("The app never sends emails automatically or in bulk. You review and send each message yourself in Gmail.")

elif page == "Find opportunities":
    st.header("🔎 Find Ausbildung opportunities")
    with st.form("search_form"):
        left, right = st.columns(2)
        specialty = left.selectbox("Ausbildung field", list(FIELDS))
        region = right.selectbox("Location", CITIES)
        custom_region = st.text_input("German city or region", disabled=region != "Other", placeholder="e.g. Freiburg")
        limit = st.select_slider("Maximum results", options=[25, 50, 75, 100, 150, 200], value=50)
        submitted = st.form_submit_button("Search real vacancies", type="primary")
    if submitted:
        actual_region = custom_region.strip() if region == "Other" else region
        if region == "Other" and not actual_region:
            st.error("Enter a German city or region, or choose another location.")
        else:
            try:
                with st.spinner("Searching Bundesagentur für Arbeit..."):
                    raw = search_jobs(FIELDS[specialty], actual_region, limit)
                    normalized = [normalize_job(x) for x in raw]
                    unique = {x["id"]: x for x in normalized}
                    st.session_state.last_results = list(unique.values())
                st.success(f"Found {len(st.session_state.last_results)} listings. Verify each offer's Ausbildung start date and details.")
            except requests.RequestException:
                st.error("The employment database could not be reached. Please try again later.")
            except (ValueError, TypeError, KeyError, AttributeError):
                st.error("The employment database returned an unexpected response. Try another search later.")
    if st.session_state.last_results:
        st.subheader("Search results")
        for index, item in enumerate(st.session_state.last_results):
            with st.container(border=True):
                st.markdown(f"**{item['title']}**")
                st.write(f"🏢 {item['company']} · 📍 {item['location']}")
                st.caption(f"Published: {item['published']} · Reference: {item['id']}")
                col1, col2 = st.columns([1, 3])
                if col1.button("Save offer", key=f"save_{index}"):
                    st.session_state.saved_jobs[item["id"]] = {
                        **item, "status": "To review", "notes": "", "contact_email": ""
                    }
                    st.toast("Saved to My applications")
                if item["url"]:
                    col2.link_button("Open original vacancy", item["url"])
        st.download_button("Export search results (CSV)", csv_bytes([
            {**x, "status": "To review", "notes": "", "contact_email": ""} for x in st.session_state.last_results
        ]), "ausbildung_search_results.csv", "text/csv")
    else:
        st.caption("Choose a field and location, then search. Search results are sourced from the German Federal Employment Agency API.")

elif page == "My applications":
    st.header("📋 My applications")
    with st.expander("Import a previously exported application tracker"):
        upload = st.file_uploader("Choose your CSV tracker", type=["csv"], key="tracker_upload")
        if upload and st.button("Import tracker", type="primary"):
            try:
                imported = parse_csv_upload(upload)
                st.session_state.saved_jobs.update(imported)
                st.success(f"Imported {len(imported)} applications.")
            except Exception:
                st.error("Could not read this CSV. Upload a tracker exported by this app.")
    saved = list(st.session_state.saved_jobs.values())
    if not saved:
        st.info("No saved offers yet. Open Find opportunities and save relevant vacancies.")
    else:
        st.caption("Update each application below. Export your tracker regularly because Streamlit session data may reset.")
        for item in saved:
            with st.container(border=True):
                st.markdown(f"**{item.get('company', 'Company')} — {item.get('title', 'Ausbildung')}**")
                st.caption(f"{item.get('location', '')} · Published: {item.get('published', 'Not specified')}")
                item_id = item["id"]
                current_status = item.get("status", "To review")
                status_index = STATUSES.index(current_status) if current_status in STATUSES else 0
                st.session_state.saved_jobs[item_id]["status"] = st.selectbox(
                    "Application status", STATUSES, index=status_index, key=f"status_{item_id}"
                )
                st.session_state.saved_jobs[item_id]["contact_email"] = st.text_input(
                    "Employer email", value=item.get("contact_email", ""), key=f"email_{item_id}", placeholder="Use the address from the employer's official website"
                )
                st.session_state.saved_jobs[item_id]["notes"] = st.text_area(
                    "Notes", value=item.get("notes", ""), key=f"notes_{item_id}", height=75
                )
                if item.get("url"):
                    st.link_button("Open vacancy", item["url"])
                with st.expander("Prepare an individual German application draft"):
                    applicant = st.text_input("Your full name", key=f"applicant_{item_id}")
                    role = item.get("title", "Ausbildungsplatz")
                    default_body = (
                        "Sehr geehrte Damen und Herren,\n\n"
                        f"hiermit bewerbe ich mich mit großem Interesse um einen Ausbildungsplatz als {role}. "
                        f"Ihr Unternehmen {item.get('company', '')} interessiert mich besonders.\n\n"
                        "Gerne sende ich Ihnen meine Bewerbungsunterlagen zu und freue mich über Ihre Rückmeldung.\n\n"
                        f"Mit freundlichen Grüßen\n{applicant or '[Vor- und Nachname]'}"
                    )
                    body = st.text_area("Email text (German — review and edit)", value=default_body, key=f"draft_body_{item_id}", height=190)
                    if st.button("Create Gmail draft", key=f"create_draft_{item_id}", disabled=not bool(st.session_state.gmail_credentials_json)):
                        recipient = item.get("contact_email", "").strip()
                        if not recipient or "@" not in recipient:
                            st.error("Add the employer's email address first.")
                        elif not applicant.strip():
                            st.error("Enter your name first.")
                        else:
                            try:
                                service = gmail_service()
                                create_gmail_draft(service, recipient, f"Bewerbung um einen Ausbildungsplatz – {role}", body)
                                st.session_state.saved_jobs[item_id]["status"] = "Draft created"
                                st.success("Draft created in Gmail. Open Gmail to review it and send it yourself if everything is correct.")
                            except Exception:
                                st.error("Could not create the Gmail draft. Reconnect Gmail from Gmail & Settings.")
        st.download_button("Export application tracker (CSV)", csv_bytes(list(st.session_state.saved_jobs.values())), "my_ausbildung_applications.csv", "text/csv")

else:
    st.header("✉️ Gmail & Settings")
    st.write("**Target:** 2027 · **Country:** Germany · **Focus:** Ausbildung")
    st.subheader("Secure Gmail connection")
    st.warning("Never enter your Gmail password or paste OAuth secrets into this app. Gmail access is used only to read recent messages and create drafts. The app does not send emails.")
    if st.session_state.gmail_credentials_json:
        st.success("Gmail is connected in this browser session.")
        if st.button("Disconnect Gmail"):
            st.session_state.gmail_credentials_json = None
            st.session_state.gmail_connected_email = None
            st.success("Gmail disconnected from this app session.")
            st.rerun()
        if st.button("Check Gmail connection"):
            try:
                profile = gmail_service().users().getProfile(userId="me").execute()
                st.session_state.gmail_connected_email = profile.get("emailAddress", "")
                st.success(f"Connected account: {st.session_state.gmail_connected_email}")
            except Exception:
                st.error("Gmail connection check failed. Disconnect and connect again.")
        if st.button("Show recent inbox messages"):
            try:
                service = gmail_service()
                messages = service.users().messages().list(userId="me", labelIds=["INBOX"], maxResults=10).execute().get("messages", [])
                if not messages:
                    st.info("No recent inbox messages found.")
                for message in messages:
                    detail = service.users().messages().get(userId="me", id=message["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"]).execute()
                    headers = {x["name"].lower(): x["value"] for x in detail.get("payload", {}).get("headers", [])}
                    st.markdown(f"**{headers.get('subject', '(No subject)')}**")
                    st.caption(f"From: {headers.get('from', 'Unknown')} · {headers.get('date', '')}")
            except Exception:
                st.error("Could not read the inbox. Reconnect Gmail and check Gmail API permissions.")
    else:
        st.info("Before connecting, complete the Google Cloud setup and Streamlit Secrets shown below.")
        try:
            auth_url = start_oauth()
            st.link_button("Connect Gmail with Google", auth_url, type="primary")
        except Exception as exc:
            st.error("OAuth setup is not complete yet. Check the Secrets values below.")
            st.caption(str(exc))
        st.markdown("**Streamlit Cloud → App settings → Secrets**")
        st.code('''[google_oauth]
client_id = "YOUR_GOOGLE_OAUTH_CLIENT_ID"
client_secret = "YOUR_GOOGLE_OAUTH_CLIENT_SECRET"

[app]
oauth_state_secret = "PASTE_A_LONG_RANDOM_SECRET_HERE"''', language="toml")
        st.markdown("**Google Cloud checklist**")
        st.markdown(
            "1. Enable the **Gmail API** in the same Google Cloud project.\n"
            "2. Configure the OAuth consent screen as **External** for a personal Gmail account.\n"
            "3. While the app is in Testing, add the exact Gmail account you will use under **Audience → Test users**.\n"
            "4. Create an OAuth client with type **Web application**.\n"
            f"5. Add this exact authorized redirect URI: `{APP_URL}`\n"
            "6. Copy the client ID and client secret into Streamlit Secrets, not into GitHub."
        )
        st.caption("Google may show an unverified-app warning while the OAuth app is in Testing. Only continue if the project and OAuth client are yours and you trust this app. For public production use, Google verification may be required for Gmail scopes.")
    st.divider()
    st.caption("Privacy: the app does not send messages or run bulk email campaigns. It creates individual drafts for your review. Gmail authorization is held in the current app session; reconnect if the session resets.")
    st.caption("Version 5.6 · Built " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
