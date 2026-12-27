"""Read company career portals, keep internship/fresher roles, alert on new ones.

Standard library only. Run: python fetch_jobs.py
"""
import html
import json
import os
import re
import smtplib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

ROOT = Path(__file__).parent
INTERN = re.compile(r"\b(interns?|internships?|co-?op|industrial trainee)\b", re.I)
FRESHER = re.compile(
    r"\b(freshers?|trainees?|apprentices?|apprenticeship|new grads?|new graduates?|"
    r"recent graduates?|graduate (engineer|program(me)?|analyst|associate|developer)|"
    r"university grad(uate)?s?|campus hire|entry[- ]level)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr|staff|principal|director|head|lead|manager|recruiter)\b", re.I)
# People who RUN internship programmes, e.g. "Internship Program Manager".
RUNS_PROGRAM = re.compile(
    r"\binterns?(hips?)? program(me)?s?\b.*\b(manager|lead|head|coordinator|recruiter)\b|"
    r"\b(manager|lead|head|coordinator|recruiter)\b.*\binterns?(hips?)? program", re.I)


def classify(title, employment=""):
    """Return 'Internship', 'Fresher' or None."""
    if RUNS_PROGRAM.search(title):
        return None
    if INTERN.search(title) or INTERN.search(employment):
        return "Internship"
    if FRESHER.search(title) and not SENIOR.search(title):
        return "Fresher"
    return None


def location_ok(location, wanted):
    if not wanted or location.strip().lower() == "remote":
        return True
    return any(re.search(rf"\b{re.escape(w)}\b", location, re.I) for w in wanted)


# --- one reader per portal type: yields id, title, location, url, posted, employment

def greenhouse(data):
    for j in data["jobs"]:
        yield (j["id"], j["title"], (j.get("location") or {}).get("name") or "",
               j["absolute_url"], j.get("first_published"), "")


def lever(data):
    if not isinstance(data, list):
        raise ValueError("unexpected Lever response")
    for j in data:
        c = j.get("categories") or {}
        places = c.get("allLocations") or [c.get("location") or ""]
        posted = j.get("createdAt")
        if posted:
            posted = datetime.fromtimestamp(posted / 1000, timezone.utc).isoformat()
        yield (j["id"], j["text"], "; ".join(places), j["hostedUrl"], posted,
               c.get("commitment") or "")


def ashby(data):
    for j in data["jobs"]:
        if j.get("isListed") is False:
            continue
        places = [j.get("location") or ""]
        places += [s.get("location") or "" for s in j.get("secondaryLocations") or []]
        yield (j["id"], j["title"], "; ".join(filter(None, places)), j["jobUrl"],
               j.get("publishedAt"), j.get("employmentType") or "")


PORTALS = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{}/jobs", greenhouse),
    "lever": ("https://api.lever.co/v0/postings/{}?mode=json", lever),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{}", ashby),
}


def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "internship-alerts/1.0"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def company_key(company):
    return f"{company['portal']}:{company['id']}"


def read_company(company, wanted):
    url, reader = PORTALS[company["portal"]]
    jobs = []
    for jid, title, location, link, posted, employment in reader(http_json(url.format(company["id"]))):
        kind = classify(title, employment)
        if kind and location_ok(location, wanted):
            jobs.append({"id": f"{company_key(company)}:{jid}", "title": title.strip(),
                         "company": company["name"], "location": location, "url": link,
                         "posted": posted, "type": kind})
    return jobs


def send_email(jobs, sender, password, recipients):
    """Email all new jobs in one message. Returns True once it is accepted.

    Recipients never see each other: addresses go in the envelope, not the headers.
    Error details are not printed because they can contain subscribers' addresses.
    """
    first = " ".join(f"{jobs[0]['title']} at {jobs[0]['company']}".split())
    msg = EmailMessage()
    msg["Subject"] = first if len(jobs) == 1 else f"{first} and {len(jobs) - 1} more"
    msg["From"] = formataddr(("First Role", sender))
    msg["To"] = sender
    msg["List-Unsubscribe"] = f"<mailto:{sender}?subject=unsubscribe>"
    footer = "To stop these emails, reply with the word unsubscribe."
    msg.set_content("\n\n".join(
        f"{j['title']}\n{j['company']} | {j['location']} | {j['type']}\nApply: {j['url']}"
        for j in jobs) + f"\n\n{footer}\n")
    esc = html.escape
    msg.add_alternative('<div style="font-family:sans-serif;max-width:560px">' + "".join(
        f'<p style="margin:0 0 20px"><strong>{esc(j["title"])}</strong><br>'
        f'{esc(j["company"])} · {esc(j["location"])} · {j["type"]}<br>'
        f'<a href="{esc(j["url"])}">Apply on company site</a></p>' for j in jobs)
        + f'<p style="color:#666;font-size:13px">{footer}</p></div>', subtype="html")
    accepted = False
    try:
        with smtplib.SMTP_SSL(os.getenv("SMTP_HOST") or "smtp.gmail.com", 465, timeout=40) as smtp:
            smtp.login(sender, password)
            for i in range(0, len(recipients), 90):
                refused = smtp.send_message(msg, to_addrs=recipients[i:i + 90])
                accepted = True
                if refused:
                    print(f"::warning::{len(refused)} email address(es) were refused")
    except Exception as e:
        after = "some subscribers were missed" if accepted else "will retry next run"
        print(f"::warning::Email problem ({type(e).__name__}); {after}")
    return accepted


def load(path, default):
    return json.loads(path.read_text("utf-8")) if path.exists() else default


def save(path, data):
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", "utf-8")


def run(root=ROOT):
    config = load(root / "config.json", {})
    old = {j["id"]: j for j in load(root / "docs/jobs.json", {"jobs": []})["jobs"]}
    state = load(root / "state.json", {"companies": [], "seen": []})
    seen, known = set(state["seen"]), set(state["companies"])
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def attempt(company):
        try:
            return company, read_company(company, config["locations"])
        except Exception as e:
            print(f"::warning::{company['name']}: could not read portal ({type(e).__name__}: {e})")
            return company, None

    # Empty list = alert for every company. Names ignore capital letters.
    alert_for = {n.strip().lower() for n in config.get("alert_companies", [])}
    for name in sorted(alert_for - {c["name"].lower() for c in config["companies"]}):
        print(f"::warning::alert_companies has '{name}', which is not in companies")

    current, new = [], []
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(attempt, config["companies"]))
    for company, jobs in results:
        key = company_key(company)
        if jobs is None:  # portal down: keep showing its last known jobs
            current += [j for j in old.values() if j["id"].startswith(key + ":")]
            continue
        for j in jobs:
            j["first_seen"] = old.get(j["id"], {}).get("first_seen", now)
            muted = alert_for and company["name"].lower() not in alert_for
            if key not in known or muted:
                seen.add(j["id"])  # first read, or not chosen for alerts: list only
            elif j["id"] not in seen:
                new.append(j)
        known.add(key)
        current += jobs
        print(f"{company['name']}: {len(jobs)} matching")

    sender, password = os.getenv("EMAIL_ADDRESS"), os.getenv("EMAIL_APP_PASSWORD")
    recipients = sorted(set(re.split(r"[\s,;]+", os.getenv("ALERT_EMAILS") or "")) - {""})
    if not (sender and password and recipients):
        print("Email is not set up; skipping alerts")
        seen.update(j["id"] for j in new)
    elif new and send_email(new, sender, password, recipients):
        seen.update(j["id"] for j in new)

    current.sort(key=lambda j: (j["posted"] or j["first_seen"], j["id"]), reverse=True)
    save(root / "docs/jobs.json", {"signup": config.get("email_signup_url", ""), "jobs": current})
    save(root / "state.json", {"companies": sorted(known), "seen": sorted(seen)})
    print(f"{len(current)} jobs listed, {len(new)} to alert")
    return new


if __name__ == "__main__":
    run()
