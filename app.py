import csv
import io
import requests
import streamlit as st
from datetime import datetime, timezone
from urllib.parse import urlencode

st.set_page_config(page_title="DE Ausbildung Finder AI", page_icon="🇩🇪", layout="wide")

API_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
FIELDS = {
    "Koch / Köchin": "Koch",
    "Hotelfachmann / Hotelfachfrau": "Hotelfachmann",
    "Fachmann/-frau für Restaurants": "Fachmann für Restaurants",
    "Fachkraft für Gastronomie": "Fachkraft für Gastronomie",
    "Fachmann/-frau für Systemgastronomie": "Fachmann für Systemgastronomie",
    "Bäcker/in": "Bäcker",
    "Konditor/in": "Konditor",
}
CITIES = ["All Germany", "Berlin", "Hamburg", "München", "Frankfurt", "Köln", "Bonn", "Stuttgart", "Düsseldorf", "Leipzig", "Dortmund", "Hannover", "Nürnberg", "Other"]
STATUSES = ["Not contacted", "Ready to review", "Applied", "Reply received", "Interview", "Rejected", "Closed"]

if "saved_jobs" not in st.session_state:
    st.session_state.saved_jobs = {}
if "last_results" not in st.session_state:
    st.session_state.last_results = []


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
    results = []
    page_size = 25
    pages = (max_results + page_size - 1) // page_size
    for page in range(1, pages + 1):
        params = {"was": field, "angebotsart": 4, "page": page, "size": page_size, "pav": "false"}
        if location and location != "All Germany" and location != "Other":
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

st.title("🇩🇪 DE Ausbildung Finder AI")
st.caption("Find Ausbildung opportunities across Germany · Target intake: 2027")

with st.sidebar:
    st.title("Navigation")
    page = st.radio("Menu", ["Dashboard", "Find opportunities", "My applications", "Settings"])
    st.divider()
    st.caption("Search data: Bundesagentur für Arbeit job search service")

if page == "Dashboard":
    st.header("Dashboard")
    saved = list(st.session_state.saved_jobs.values())
    c1, c2, c3 = st.columns(3)
    c1.metric("Target year", "2027")
    c2.metric("Saved opportunities", len(saved))
    c3.metric("Applications sent", sum(x.get("status") == "Applied" for x in saved))
    st.info("Start with ‘Find opportunities’. Save relevant vacancies, review each employer's requirements, then track your application here.")
    st.markdown("**Important:** this version does not send bulk emails automatically. It helps you find real vacancies and organize applications so you can review each employer and avoid duplicate or unwanted messages.")

elif page == "Find opportunities":
    st.header("🔎 Find Ausbildung opportunities")
    with st.form("search_form"):
        a, b = st.columns(2)
        specialty_label = a.selectbox("Ausbildung field", list(FIELDS.keys()))
        region = b.selectbox("Location", CITIES)
        if region == "Other":
            region = st.text_input("Enter German city or region")
        max_results = st.select_slider("Maximum results to retrieve", options=[25, 50, 75, 100], value=50)
        submitted = st.form_submit_button("Search real offers", type="primary")
    if submitted:
        try:
            with st.spinner("Searching the German job database..."):
                raw = search_jobs(FIELDS[specialty_label], region, max_results)
                st.session_state.last_results = [normalize_job(j) for j in raw]
            st.success(f"Retrieved {len(st.session_state.last_results)} offers. Search again later to discover newly published vacancies.")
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
                st.write(f"🏢 {item['company']}  ·  📍 {item['location']}")
                st.caption(f"Published: {item['published']} · Reference: {item['id']}")
                left, right = st.columns([1, 3])
                if left.button("Save opportunity", key=f"save_{i}"):
                    st.session_state.saved_jobs[item["id"]] = {**item, "status": "Ready to review", "notes": ""}
                    st.toast("Saved to My applications")
                if item["url"]:
                    right.link_button("Open vacancy", item["url"])
        st.download_button("Download search results (CSV)", csv_bytes([{**x, "status": "Not contacted", "notes": ""} for x in st.session_state.last_results]), "ausbildung_search_results.csv", "text/csv")
    else:
        st.caption("No search results yet. Choose a field and location, then press Search real offers.")

elif page == "My applications":
    st.header("📋 My applications")
    saved = list(st.session_state.saved_jobs.values())
    if not saved:
        st.info("You have not saved any opportunities yet. Go to Find opportunities and save vacancies you want to review.")
    else:
        st.write(f"Saved opportunities: **{len(saved)}**")
        for item in saved:
            with st.container(border=True):
                st.markdown(f"**{item['company']} — {item['title']}**")
                st.caption(f"{item['location']} · Published: {item['published']}")
                new_status = st.selectbox("Application status", STATUSES, index=STATUSES.index(item.get("status", "Ready to review")), key=f"status_{item['id']}")
                new_notes = st.text_area("Notes", value=item.get("notes", ""), key=f"notes_{item['id']}", height=70)
                st.session_state.saved_jobs[item["id"]]["status"] = new_status
                st.session_state.saved_jobs[item["id"]]["notes"] = new_notes
                if item["url"]:
                    st.link_button("Open vacancy", item["url"])
        st.download_button("Export application tracker (CSV)", csv_bytes(list(st.session_state.saved_jobs.values())), "my_ausbildung_applications.csv", "text/csv")
        st.caption("For now, saved items are kept in this browser session. Export the CSV regularly so you keep your tracker.")

else:
    st.header("⚙️ Settings")
    st.write("Target year: **2027**")
    st.write("Country: **Germany**")
    st.write("Search source: **Bundesagentur für Arbeit**")
    st.divider()
    st.subheader("Gmail integration — next development step")
    st.info("Gmail is not connected yet. The next step is a secure Google OAuth connection for reading replies and preparing individual application emails. Do not enter your Gmail password or paste an access token here.")
    st.subheader("Privacy and sending safety")
    st.write("The app will prepare personalized messages for vacancies you select. It will not send hundreds of unsolicited emails automatically. Review each message and the employer's application instructions before sending.")
    st.caption("Build timestamp: " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
