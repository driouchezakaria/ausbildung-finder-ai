import base64, csv, hashlib, io, json, re, secrets, time
from datetime import datetime, timezone
from email.mime.text import MIMEText
from urllib.parse import urlencode, urljoin, urlparse
import ipaddress, socket
import requests
import streamlit as st

st.set_page_config(page_title="DE Ausbildung Finder AI 6.1", page_icon="🇩🇪", layout="wide")
APP_URL = "https://ausbildung-finder-ai-qdvktmehaxmkhseqlvdyjw.streamlit.app/"
API_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.compose"]
FIELDS = {"Koch / Köchin":"Koch Ausbildung","Hotelfachmann / Hotelfachfrau":"Hotelfachmann Ausbildung","Fachmann/-frau für Restaurants":"Fachmann für Restaurants Ausbildung","Fachkraft für Gastronomie":"Fachkraft für Gastronomie Ausbildung","Fachmann/-frau für Systemgastronomie":"Fachmann für Systemgastronomie Ausbildung","Bäcker/in":"Bäcker Ausbildung","Konditor/in":"Konditor Ausbildung"}
CITIES = ["All Germany","Berlin","Hamburg","München","Frankfurt","Köln","Bonn","Stuttgart","Düsseldorf","Leipzig","Dortmund","Hannover","Nürnberg","Other"]
STATUSES = ["To review","Ready to apply","Draft created","Applied","Reply received","Interview","Rejected","Closed"]
COLS = ["id","title","company","location","published","status","notes","url","contact_email","company_website"]
for k,v in {"saved":{},"results":[],"gmail_json":None,"notice":None,"mail_rows":[]}.items():
    if k not in st.session_state: st.session_state[k]=v

def oauth_secrets():
    try:
        o,a=st.secrets["google_oauth"],st.secrets["app"]
        return o["client_id"],o["client_secret"],a["oauth_state_secret"]
    except Exception as e: raise RuntimeError("Secrets need [google_oauth] client_id/client_secret and [app] oauth_state_secret.") from e

def fernet():
    from cryptography.fernet import Fernet
    _,_,s=oauth_secrets()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(str(s).encode()).digest()))

def start_oauth():
    from google_auth_oauthlib.flow import Flow
    cid,cs,_=oauth_secrets()
    verifier=secrets.token_urlsafe(64)
    payload=json.dumps({"v":verifier,"t":int(time.time()),"n":secrets.token_urlsafe(20)}).encode()
    state=fernet().encrypt(payload).decode()
    cfg={"web":{"client_id":cid,"client_secret":cs,"auth_uri":"https://accounts.google.com/o/oauth2/auth","token_uri":"https://oauth2.googleapis.com/token","redirect_uris":[APP_URL]}}
    flow=Flow.from_client_config(cfg,scopes=SCOPES,state=state,code_verifier=verifier); flow.redirect_uri=APP_URL
    return flow.authorization_url(access_type="offline",include_granted_scopes="true",prompt="consent")[0]

def callback():
    code,state,err=st.query_params.get("code"),st.query_params.get("state"),st.query_params.get("error")
    if err:
        st.session_state.notice=f"Google authorization cancelled: {err}"; st.query_params.clear(); return
    if not code and not state: return
    try:
        from google_auth_oauthlib.flow import Flow
        cid,cs,_=oauth_secrets()
        data=json.loads(fernet().decrypt(state.encode(),ttl=900))
        if time.time()-int(data["t"])>900: raise ValueError("Expired state")
        cfg={"web":{"client_id":cid,"client_secret":cs,"auth_uri":"https://accounts.google.com/o/oauth2/auth","token_uri":"https://oauth2.googleapis.com/token","redirect_uris":[APP_URL]}}
        flow=Flow.from_client_config(cfg,scopes=SCOPES,state=state,code_verifier=data["v"]); flow.redirect_uri=APP_URL
        flow.fetch_token(code=code)
        st.session_state.gmail_json=flow.credentials.to_json()
        st.session_state.notice="Gmail connected successfully."
    except Exception as e: st.session_state.notice=f"OAuth failed ({type(e).__name__}). Check settings and retry."
    finally: st.query_params.clear()

def gmail():
    if not st.session_state.gmail_json: raise RuntimeError("Connect Gmail first.")
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    c=Credentials.from_authorized_user_info(json.loads(st.session_state.gmail_json),SCOPES)
    if c.expired and c.refresh_token:
        c.refresh(Request()); st.session_state.gmail_json=c.to_json()
    if not c.valid: raise RuntimeError("Gmail authorization expired.")
    return build("gmail","v1",credentials=c,cache_discovery=False)

def draft(service,to,subject,body):
    m=MIMEText(body,"plain","utf-8"); m["to"]=to; m["subject"]=subject
    raw=base64.urlsafe_b64encode(m.as_bytes()).decode()
    return service.users().drafts().create(userId="me",body={"message":{"raw":raw}}).execute()

def first(o,keys,default=""):
    if isinstance(o,dict):
        for k in keys:
            if o.get(k) not in (None,"",[]): return o[k]
    return default

def jobloc(j):
    loc=j.get("stellenlokationen") or []
    if isinstance(loc,dict): loc=[loc]
    p=first(loc[0],["ort","region"],"Germany") if loc and isinstance(loc[0],dict) else "Germany"
    return str(first(j.get("arbeitsort"),["ort","region"],p) if isinstance(j.get("arbeitsort"),dict) else p)

@st.cache_data(ttl=900,show_spinner=False)
def search(field,region,maximum):
    out=[]
    for page in range(1,min(8,(maximum+24)//25)+1):
        params={"was":field,"angebotsart":4,"page":page,"size":25,"pav":"false"}
        if region not in ("All Germany","Other"): params["wo"]=region
        r=requests.get(API_URL,headers=HEADERS,params=params,timeout=25); r.raise_for_status()
        data=r.json(); batch=data.get("ergebnisliste",data.get("stellenangebote",[]))
        if isinstance(batch,dict): batch=batch.get("stellenangebote",[])
        if not isinstance(batch,list) or not batch: break
        out+=batch
        if len(batch)<25: break
    return out[:maximum]

def normalize(j):
    ref=str(first(j,["referenznummer","refnr","hashId","id"],""))
    title=str(first(j,["stellenangebotsTitel","titel","beruf"],"Ausbildung opportunity"))
    company=str(first(j,["firma","arbeitgeber"],"Company not specified"))
    url=str(first(j,["externeUrl","arbeitsagenturUrl"],""))
    if not url and ref: url="https://www.arbeitsagentur.de/jobsuche/suche?"+urlencode({"was":title})
    return {"id":ref or f"{company}|{title}|{jobloc(j)}","title":title,"company":company,"location":jobloc(j),"published":str(first(j,["datumErsteVeroeffentlichung","aktuelleVeroeffentlichungsdatum"],"Not specified")),"url":url,"company_website":str(first(j,["arbeitgeberUrl","homepage","website"],""))}

def find_company_website(company):
    """Best-effort free search; the user must verify the result before scanning."""
    company = (company or "").strip()
    if not company or company == "Company not specified":
        return "", "Company name unavailable."

    try:
        from ddgs import DDGS

        query = f'"{company}" official website Germany'
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=8))

        blocked = (
            "wikipedia.org", "facebook.com", "instagram.com", "linkedin.com",
            "youtube.com", "kununu.com", "xing.com", "indeed.com",
            "arbeitsagentur.de", "google.com", "bing.com", "duckduckgo.com",
        )
        # Use meaningful company-name words to reject unrelated search results.
        words = [
            w for w in re.findall(r"[a-z0-9]+", company.lower())
            if len(w) > 3 and w not in {"gmbh", "group", "company", "ug", "kg", "ag"}
        ]
        candidates = []
        for result in results:
            url = result.get("href", "")
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("http", "https") or not host:
                continue
            if any(host == d or host.endswith("." + d) for d in blocked):
                continue
            title = result.get("title", "").lower()
            body = result.get("body", "").lower()
            score = sum(1 for word in words if word in host or word in title or word in body)
            if words and score:
                candidates.append((score, url))

        if candidates:
            candidates.sort(key=lambda item: item[0], reverse=True)
            return candidates[0][1], "Possible official website found — verify the company name and address before scanning."
        return "", "No likely official website found. Search the company name manually."
    except Exception as exc:
        return "", f"Free website search temporarily unavailable ({type(exc).__name__})."


EMAIL_RE=re.compile(r"(?i)(?<![\w.+-])([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})(?![\w.-])")
def find_emails(site):
    site=(site or "").strip()
    if not site: return [],"Enter the employer's official website first."
    if not site.startswith(("http://","https://")): site="https://"+site
    p=urlparse(site)
    if p.scheme not in ("http","https") or not p.netloc: return [],"Invalid website URL."
    if p.username or p.password:
        return [],"Website URL must not contain login credentials."
    host=(p.hostname or "").lower()
    if not host or host=="localhost":
        return [],"Enter a public company website."
    try:
        addresses=socket.getaddrinfo(host,None)
        if not addresses or any(not ipaddress.ip_address(x[4][0]).is_global for x in addresses):
            return [],"Private or local website addresses are not allowed."
    except (OSError,ValueError):
        return [],"Could not verify this website address."
    root=f"{p.scheme}://{host}/"
    found=set(); checked=0
    for path in ["","kontakt","kontakt/","contact","contact/","impressum","imprint","karriere","jobs","ausbildung"]:
        try:
            r=requests.get(urljoin(root,path),timeout=8,headers={"User-Agent":"DE-Ausbildung-Finder-AI/6.1"})
            if r.status_code!=200 or (urlparse(r.url).hostname or "").lower()!=host or "text/html" not in r.headers.get("content-type","").lower(): continue
            checked+=1; found.update(x.strip(".,;:()[]{}<>").lower() for x in EMAIL_RE.findall(r.text[:800000]))
            found.update(x.lower() for x in re.findall(r"(?i)mailto:([^\"'? >]+)",r.text))
        except requests.RequestException: pass
    found=sorted(x for x in found if len(x)<255 and not any(b in x for b in ("example.","sentry","wixpress")))
    return found,(f"Checked {checked} public page(s). Verify the right department." if found else f"No email found on {checked} public page(s); use the official contact form.")

def make_body(item,name,extra):
    extra_text = extra.strip()
    paragraphs = [
        "Sehr geehrte Damen und Herren,",
        f"Mit großem Interesse habe ich Ihre Ausschreibung für einen Ausbildungsplatz als {item['title']} gelesen. Hiermit möchte ich mich gerne bei {item['company']} bewerben.",
        "Ich verfüge über Deutschkenntnisse auf B1-Niveau und bin motiviert, mich fachlich und persönlich weiterzuentwickeln."
    ]
    if extra_text:
        paragraphs.append(extra_text)
    paragraphs.extend([
        "Gerne sende ich Ihnen meinen Lebenslauf und weitere Bewerbungsunterlagen zu. Ich freue mich über Ihre Rückmeldung.",
        "Mit freundlichen Grüßen",
        name.strip()
    ])
    return "\n\n".join(paragraphs)

def classify(subject,sender,snippet):
    t=f"{subject} {sender} {snippet}".lower()
    if any(x in t for x in ("vorstellungsgespräch","interview","gespräch","termin vereinbaren")): return "Interview / Gespräch"
    if any(x in t for x in ("absage","leider","nicht berücksichtigen","abgelehnt")): return "Possible rejection"
    if any(x in t for x in ("bewerbung","unterlagen","lebenslauf","zeugnis","bitte senden")): return "Application / documents"
    if any(x in t for x in ("zusage","willkommen","wir freuen uns","angebot")): return "Possible positive reply"
    return "Needs review"

def csvdata(rows):
    f=io.StringIO(); w=csv.DictWriter(f,fieldnames=COLS,extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    return f.getvalue().encode("utf-8-sig")

callback()
st.title("🇩🇪 DE Ausbildung Finder AI 6.1")
st.caption("Germany-wide Ausbildung search · Target intake 2027 · Personalised Gmail drafts · You approve every send")
if st.session_state.notice: st.info(st.session_state.notice); st.session_state.notice=None
page=st.sidebar.radio("Navigation",["Dashboard","Find opportunities","My applications","Inbox intelligence","Gmail & Settings"])
st.sidebar.caption("Vacancy source: Bundesagentur für Arbeit")

if page=="Dashboard":
    jobs=list(st.session_state.saved.values()); a,b,c,d=st.columns(4)
    a.metric("Target intake","2027"); b.metric("Saved offers",len(jobs)); c.metric("Applied",sum(x.get("status")=="Applied" for x in jobs)); d.metric("Replies",sum(x.get("status")=="Reply received" for x in jobs))
    st.info("Search vacancies → save offers → find public company contacts → prepare German drafts → review replies.")
    st.warning("Verify the 2027 start date, deadlines and requirements on every original listing.")
    st.caption("No automatic or bulk sending. You review and send each message yourself.")

elif page=="Find opportunities":
    st.header("🔎 Find Ausbildung opportunities")
    with st.form("search_form"):
        a,b=st.columns(2); field=a.selectbox("Ausbildung field",list(FIELDS)); region=b.selectbox("Location",CITIES)
        custom=st.text_input("German city or region",disabled=region!="Other",placeholder="e.g. Freiburg")
        maximum=st.select_slider("Maximum results",[25,50,75,100,150,200],value=50)
        go=st.form_submit_button("Search real vacancies",type="primary")
    if go:
        if region=="Other" and not custom.strip(): st.error("Enter a German city or region.")
        else:
            try:
                with st.spinner("Searching Bundesagentur für Arbeit..."):
                    st.session_state.results=list({x["id"]:x for x in map(normalize,search(FIELDS[field],custom.strip() if region=="Other" else region,maximum))}.values())
                st.success(f"Found {len(st.session_state.results)} listings. Verify each offer.")
            except requests.RequestException: st.error("Vacancy database unavailable. Try again later.")
            except Exception as e: st.error(f"Search failed ({type(e).__name__}).")
    for i,item in enumerate(st.session_state.results):
        with st.container(border=True):
            st.markdown(f"**{item['title']}**"); st.write(f"🏢 {item['company']} · 📍 {item['location']}")
            st.caption(f"Published: {item['published']} · Reference: {item['id']}")
            x,y=st.columns([1,3])
            if x.button("Save offer",key=f"save{i}"):
                st.session_state.saved[item["id"]]={**item,"status":"To review","notes":"","contact_email":""}; st.toast("Saved")
            if item["url"]: y.link_button("Open original vacancy",item["url"])
    if st.session_state.results: st.download_button("Export search CSV",csvdata([{**x,"status":"To review"} for x in st.session_state.results]),"search_results.csv","text/csv")

elif page=="My applications":
    st.header("📋 My applications")
    upload=st.file_uploader("Import previous tracker CSV",type=["csv"])
    if upload and st.button("Import tracker"):
        try:
            for row in csv.DictReader(io.StringIO(upload.getvalue().decode("utf-8-sig"))):
                if row.get("id"): st.session_state.saved[row["id"]]={k:row.get(k,"") for k in COLS}
            st.success("Tracker imported.")
        except Exception: st.error("Could not read CSV.")
    if not st.session_state.saved: st.info("No saved offers yet. Search and save a vacancy first.")
    for ident,item in list(st.session_state.saved.items()):
        with st.container(border=True):
            st.markdown(f"**{item.get('company','Company')} — {item.get('title','Ausbildung')}**"); st.caption(item.get("location",""))
            item["status"]=st.selectbox("Application status",STATUSES,index=STATUSES.index(item.get("status")) if item.get("status") in STATUSES else 0,key=f"status{ident}")
            if st.button("🔎 Find official company website",key=f"site{ident}"):
                with st.spinner("Searching for the company website..."):
                    website, note = find_company_website(item.get("company", ""))
                st.session_state[f"site_note{ident}"] = note
                if website:
                    st.session_state[f"website{ident}"] = website
                    item["company_website"] = website
                st.rerun()
            item["company_website"]=st.text_input(
                "Official employer website — verify before scanning",
                value=item.get("company_website",""),
                key=f"website{ident}",
                placeholder="https://www.company.de"
            )
            if st.session_state.get(f"site_note{ident}"):
                st.caption(st.session_state[f"site_note{ident}"])
            if st.button("Find public company emails",key=f"find{ident}"):
                with st.spinner("Checking public contact pages..."):
                    emails,note=find_emails(item["company_website"])
                st.session_state[f"emails{ident}"]=emails; st.session_state[f"note{ident}"]=note
            if st.session_state.get(f"note{ident}"): st.caption(st.session_state[f"note{ident}"])
            options=st.session_state.get(f"emails{ident}",[])
            if options:
                choice=st.selectbox("Found emails — verify department",options,key=f"choice{ident}")
                if st.button("Use selected email",key=f"use{ident}"):
                    st.session_state[f"email{ident}"]=choice
                    item["contact_email"]=choice
            item["contact_email"]=st.text_input("Employer email (confirm/edit)",value=item.get("contact_email",""),key=f"email{ident}")
            item["notes"]=st.text_area("Notes",value=item.get("notes",""),key=f"notes{ident}")
            if item.get("url"): st.link_button("Open vacancy",item["url"])
            with st.expander("Prepare individual German application draft"):
                name=st.text_input("Your full name",key=f"name{ident}")
                extra=st.text_area("Extra details (optional)",key=f"extra{ident}",placeholder="Availability, certificate, experience...")
                content=st.text_area("Review and edit German email",value=make_body(item,name or "[Vor- und Nachname]",extra),key=f"body{ident}",height=220)
                if st.button("Create Gmail draft",key=f"draft{ident}",disabled=not bool(st.session_state.gmail_json),type="primary"):
                    recipient=item["contact_email"].strip()
                    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",recipient):
                        st.error("Enter a valid employer email address first.")
                    elif not name.strip():
                        st.error("Enter your full name.")
                    else:
                        try:
                            service=gmail()
                            own_email=service.users().getProfile(userId="me").execute().get("emailAddress","").lower()
                            if recipient.lower()==own_email:
                                st.error("This is your own Gmail address, not the employer's address. Enter the company's verified email.")
                            else:
                                draft(service,recipient,f"Bewerbung um einen Ausbildungsplatz – {item['title']}",content)
                                item["status"]="Draft created"
                                st.success("Draft created in Gmail. Review recipient and content before sending.")
                        except Exception as e:
                            st.error(f"Draft creation failed ({type(e).__name__}).")
    if st.session_state.saved: st.download_button("Export application tracker CSV",csvdata(list(st.session_state.saved.values())),"my_applications.csv","text/csv")

elif page=="Inbox intelligence":
    st.header("📨 Inbox intelligence")
    if not st.session_state.gmail_json: st.info("Connect Gmail first in Gmail & Settings.")
    else:
        count=st.select_slider("Recent messages",[10,20,30,40,50],value=30)
        if st.button("Analyse recent inbox messages",type="primary"):
            try:
                service=gmail(); data=service.users().messages().list(userId="me",labelIds=["INBOX"],maxResults=count).execute(); rows=[]
                for m in data.get("messages",[]):
                    d=service.users().messages().get(userId="me",id=m["id"],format="metadata",metadataHeaders=["From","Subject","Date"]).execute()
                    h={x["name"].lower():x["value"] for x in d.get("payload",{}).get("headers",[])}
                    sub=h.get("subject","(No subject)"); sender=h.get("from","Unknown"); snip=d.get("snippet","")
                    rows.append({"subject":sub,"sender":sender,"date":h.get("date",""),"snippet":snip,"category":classify(sub,sender,snip)})
                st.session_state.mail_rows=rows
            except Exception as e: st.error(f"Inbox read failed ({type(e).__name__}).")
        if st.session_state.mail_rows:
            cats=["All"]+sorted({x["category"] for x in st.session_state.mail_rows}); chosen=st.selectbox("Filter messages",cats)
            for row in st.session_state.mail_rows:
                if chosen!="All" and row["category"]!=chosen: continue
                with st.container(border=True):
                    st.markdown(f"**{row['subject']}**"); st.caption(f"{row['sender']} · {row['date']}")
                    st.write(f"Category: **{row['category']}**"); st.caption(row["snippet"])
            st.warning("Keyword classification can be wrong. Open and read the original email before updating application status.")

else:
    st.header("✉️ Gmail & Settings")
    st.warning("Never enter your Gmail password or paste OAuth secrets here. The app reads recent inbox metadata/snippets and creates drafts only; it never sends email.")
    if st.session_state.gmail_json:
        st.success("Gmail connected for this active app session. If the session resets, reconnect Gmail.")
        if st.button("Check Gmail connection"):
            try: st.success("Connected account: "+gmail().users().getProfile(userId="me").execute().get("emailAddress",""))
            except Exception as e: st.error(f"Connection check failed ({type(e).__name__}).")
        if st.button("Disconnect Gmail"): st.session_state.gmail_json=None; st.session_state.mail_rows=[]; st.rerun()
    else:
        try: st.link_button("Connect Gmail with Google",start_oauth(),type="primary")
        except Exception as e: st.error("OAuth setup incomplete. Check Streamlit Secrets."); st.caption(str(e))
        st.code("[google_oauth]\nclient_id = \"YOUR_GOOGLE_OAUTH_CLIENT_ID\"\nclient_secret = \"YOUR_GOOGLE_OAUTH_CLIENT_SECRET\"\n\n[app]\noauth_state_secret = \"YOUR_LONG_RANDOM_SECRET\"",language="toml")
        st.caption("Keep OAuth secrets in Streamlit Cloud Secrets only, never in GitHub.")
    st.divider(); st.subheader("Limitations and privacy")
    st.markdown("- Free website search is best-effort; verify every suggested domain. Email discovery checks the selected website and common public contact pages. Some companies publish no email.\n- Inbox sorting is keyword-based, not a definitive AI decision. Read the original email.\n- No bulk or automatic sending; you approve every message.\n- Export your tracker regularly because Streamlit session data can reset.")
    st.caption("Version 6.1 · "+datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))