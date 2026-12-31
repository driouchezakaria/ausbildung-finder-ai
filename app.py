
import streamlit as st
import requests
from urllib.parse import urlencode

st.set_page_config(
    page_title="Ausbildung Finder AI",
    page_icon="🇩🇪",
    layout="wide"
)

API_URL = (
    "https://rest.arbeitsagentur.de/"
    "jobboerse/jobsuche-service/pc/v6/jobs"
)

HEADERS = {
    "X-API-Key": "jobboerse-jobsuche"
}

FIELDS = {
    "Koch": "Koch",
    "Hotelfachmann": "Hotelfachmann",
    "Fachmann für Restaurants": "Fachmann für Restaurants",
    "Fachkraft für Gastronomie": "Fachkraft für Gastronomie",
    "Fachmann für Systemgastronomie": "Fachmann für Systemgastronomie"
}


@st.cache_data(ttl=900)
def search_jobs(field, location):

    params = {
        "was": field,
        "angebotsart": 4,
        "page": 1,
        "size": 25,
        "pav": "false"
    }

    if location != "All Germany":
        params["wo"] = location

    response = requests.get(
        API_URL,
        headers=HEADERS,
        params=params,
        timeout=25
    )

    response.raise_for_status()

    data = response.json()

    jobs = data.get(
        "ergebnisliste",
        data.get("stellenangebote", [])
    )

    return jobs


st.title("🇩🇪 Ausbildung Finder AI")
st.subheader("Find your Ausbildung in Germany – 2027")

st.sidebar.title("Navigation")

page = st.sidebar.radio(
    "Menu",
    ["Dashboard", "Find Companies", "Applications", "Settings"]
)


if page == "Dashboard":

    st.header("Welcome!")

    col1, col2, col3 = st.columns(3)

    col1.metric("Target Year", "2027")
    col2.metric("German Level", "B1")
    col3.metric("Country", "Germany")

    st.info("Your Ausbildung search assistant.")


elif page == "Find Companies":

    st.header("🔎 Find Ausbildung Opportunities")

    specialty = st.selectbox(
        "Choose your Ausbildung field",
        list(FIELDS.keys())
    )

    region = st.selectbox(
        "Choose your location",
        [
            "All Germany",
            "Berlin",
            "Hamburg",
            "München",
            "Frankfurt",
            "Köln",
            "Bonn",
            "Stuttgart",
            "Düsseldorf"
        ]
    )

    if st.button("🔍 Search Real Offers", type="primary"):

        with st.spinner("Searching German job database..."):

            try:
                jobs = search_jobs(
                    FIELDS[specialty],
                    region
                )

                st.success(
                    f"Found {len(jobs)} results"
                )

                if not jobs:
                    st.warning(
                        "No results found. Try another city or field."
                    )

                for job in jobs:

                    title = (
                        job.get("stellenangebotsTitel")
                        or job.get("titel")
                        or job.get("beruf")
                        or "Ausbildung opportunity"
                    )

                    company = (
                        job.get("firma")
                        or job.get("arbeitgeber")
                        or "Company not specified"
                    )

                    ref = (
                        job.get("referenznummer")
                        or job.get("refnr")
                        or "Not available"
                    )

                    locations = (
                        job.get("stellenlokationen")
                        or []
                    )

                    if isinstance(locations, dict):
                        locations = [locations]

                    place = "Germany"

                    if locations:
                        place = (
                            locations[0].get("ort")
                            or locations[0].get("region")
                            or "Germany"
                        )

                    if isinstance(job.get("arbeitsort"), dict):
                        place = (
                            job["arbeitsort"].get("ort")
                            or place
                        )

                    date = (
                        job.get("datumErsteVeroeffentlichung")
                        or job.get("aktuelleVeroeffentlichungsdatum")
                        or "Not specified"
                    )

                    external_url = job.get("externeUrl")

                    with st.container(border=True):

                        st.subheader(title)

                        st.write("🏢 Company:", company)
                        st.write("📍 Location:", place)
                        st.write("📅 Published:", date)
                        st.caption("Reference: " + str(ref))

                        if external_url:
                            st.link_button(
                                "Open Job Offer",
                                external_url
                            )
                        else:
                            search_url = (
                                "https://www.arbeitsagentur.de/jobsuche/suche?"
                                + urlencode({
                                    "was": specialty,
                                    "wo": place
                                })
                            )

                            st.link_button(
                                "Search on Arbeitsagentur",
                                search_url
                            )

                st.caption(
                    "Check each offer's start date to confirm "
                    "whether it is suitable for 2027."
                )

            except requests.exceptions.RequestException as e:

                st.error(
                    "Could not connect to the job database."
                )

                st.caption(str(e))

            except (ValueError, KeyError, TypeError) as e:

                st.error("Unexpected response from the job database.")
                st.caption(str(e))


elif page == "Applications":

    st.header("📋 My Applications")
    st.info("Application tracking will be added in the next version.")


elif page == "Settings":

    st.header("⚙️ Settings")

    st.write("Target year: 2027")
    st.write("German level: B1")
    st.write("Country: Germany")
