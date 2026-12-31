# DE Ausbildung Finder AI

A Streamlit app for finding Ausbildung vacancies in Germany and tracking selected opportunities.

## Run locally

```bash
python -m pip install -r requirements.txt
streamlit run app.py
```

## Current features

- Search the Bundesagentur für Arbeit job search service.
- Retrieve up to 100 results per search using pagination.
- Filter by Ausbildung occupation and German city/region.
- Save selected vacancies during the current browser session.
- Track application status and notes; export results and tracker as CSV.

Gmail OAuth integration is not included yet. Never store Gmail passwords or OAuth tokens in source code.
