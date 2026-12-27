"""Read company career portals, keep internship/fresher roles, alert on new ones.

Standard library only. Run: python fetch_jobs.py
"""
import html
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
GROUPS = 6  # companies without open roles are read once every 6 runs (about hourly)
INTERN = re.compile(r"\b(interns?|internships?|co-?op|industrial trainee)\b", re.I)
FRESHER = re.compile(
    r"\b(freshers?|fresh grad(uate)?s?|campus|leadership development program(me)?|trainees?|apprentices?|apprenticeship|new grads?|new graduates?|"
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


def matching_places(location, wanted):
    """Keep only the wanted places from 'London; Pune; Delhi'. Empty string = no match."""
    if not wanted:
        return location or "Not stated"
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, wanted)) + r")\b", re.I)
    return "; ".join(p.strip() for p in location.split(";")
                     if pattern.search(p) and not re.search(r"\b(USA|United States|Pakistan)\b", p, re.I))


# --- one reader per portal type: yields id, title, location, url, posted, employment, company

def greenhouse(data):
    for j in data["jobs"]:
        yield (j["id"], j["title"], (j.get("location") or {}).get("name") or "",
               j["absolute_url"], j.get("first_published"), "", j.get("company_name"))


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
               c.get("commitment") or "", None)


def ashby(data):
    for j in data["jobs"]:
        if j.get("isListed") is False:
            continue
        places = [j.get("location") or ""]
        places += [s.get("location") or "" for s in j.get("secondaryLocations") or []]
        yield (j["id"], j["title"], "; ".join(filter(None, places)), j["jobUrl"],
               j.get("publishedAt"), j.get("employmentType") or "", None)


def workday(company):
    """Read the sitemaps Workday publishes for crawlers. Title and place come from the link."""
    found = {}
    for site in company["sites"]:
        server, name = site.split("/")
        try:
            page = http_text(f"https://{company['id']}.{server}.myworkdayjobs.com/{name}/siteMap.xml")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            raise
        for link in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", page):
            link = html.unescape(link)
            m = re.search(r"/job/([^/]+)/([^/?]+)_([^/_?]+)$", link)
            if m:
                place, title, ref = (urllib.parse.unquote(x) for x in m.groups())
                ref = re.sub(r"-\d{1,2}$", "", ref)  # -1, -2 are copies of one job
                found.setdefault(ref, (ref, words(title), words(place), link, None, "", None))
    return found.values()


def words(slug):
    """'India---Pune' -> 'India - Pune'"""
    return re.sub(r"-+", lambda m: " " if len(m[0]) == 1 else " - ", slug).strip(" -")


def amazon(company):
    found = {}
    for query in ("intern", "apprentice", "graduate"):
        data = http_json("https://www.amazon.jobs/en/search.json?country=IND&result_limit=100"
                         f"&sort=recent&base_query={query}")
        for j in data["jobs"]:
            try:
                posted = datetime.strptime(j.get("posted_date") or "", "%B %d, %Y").date().isoformat()
            except ValueError:
                posted = None
            place = (j.get("normalized_location") or j.get("location") or "").replace(", IND", ", India")
            found[j["id_icims"]] = (j["id_icims"], j["title"], place,
                                    "https://www.amazon.jobs" + j["job_path"], posted, "", None)
    return found.values()


def google(company):
    """First page of Google's internship search for India (its robots.txt asks bots to skip later pages)."""
    base = "https://www.google.com/about/careers/applications/jobs/results"
    page = http_text(f"{base}?location=India&target_level=INTERN_AND_APPRENTICE")
    found = {}
    for tag in re.findall(r"<a\b[^>]*jobs/results/\d+-[^>]*>", page):
        jid, slug = re.search(r"jobs/results/(\d+)-([\w-]+)", tag).groups()
        label = re.search(r'aria-label="Learn more about ([^"]+)"', tag)
        title = html.unescape(label[1]) if label else words(slug).title()
        found[jid] = (jid, title, "India", f"{base}/{jid}-{slug}", None, "Intern", None)
    if not found and "Search Jobs" not in page:
        raise ValueError("unexpected Google page")
    return found.values()


SPECIAL = {"workday": workday, "amazon": amazon, "google": google}
PORTALS = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{}/jobs", greenhouse),
    "lever": ("https://api.lever.co/v0/postings/{}?mode=json", lever),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{}", ashby),
}


def http_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "internship-alerts/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def http_json(url, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=body, headers={
        "User-Agent": "internship-alerts/1.0", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120 if body else 40) as r:
        return json.load(r)


def company_key(company):
    return f"{company['portal']}:{company['id']}"


def read_company(company, wanted):
    jobs, name = [], company.get("name")
    if company["portal"] in SPECIAL:
        rows = SPECIAL[company["portal"]](company)
    else:
        url, reader = PORTALS[company["portal"]]
        rows = reader(http_json(url.format(urllib.parse.quote(company["id"]))))
    for jid, title, location, link, posted, employment, employer in rows:
        name = name or " ".join((employer or "").split())
        kind = classify(title, employment)
        location = kind and matching_places(location, wanted)
        if location:
            jobs.append({"id": f"{company_key(company)}:{jid}", "title": " ".join(title.split()),
                         "company": name or company["id"], "location": location, "url": link,
                         "posted": posted, "type": kind})
    return jobs, name or company["id"].replace("-", " ").title()


def send_to_subscribers(jobs, url, secret):
    """Hand new jobs to the Google script, which emails the people who chose those companies.

    Called even with no new jobs, so that emails still waiting there get sent.
    Returns True once the script has accepted the jobs.
    """
    owner, _, repo = os.getenv("GITHUB_REPOSITORY", "").lower().partition("/")
    site = f"https://{owner}.github.io/" + ("" if repo == f"{owner}.github.io" else f"{repo}/")
    body = {"action": "notify", "secret": secret, "site": site if owner else "",
            "jobs": [{**{k: j[k] for k in ("id", "title", "company", "location", "type", "url")},
                      "key": j["id"].rsplit(":", 1)[0]} for j in jobs]}
    try:
        answer = http_json(url, body)
    except Exception as e:
        print(f"::warning::Email alerts: could not reach the Google script ({type(e).__name__}); will retry")
        return False
    if not answer.get("ok"):
        print(f"::warning::Email alerts: {answer.get('message')} Will retry")
        return False
    print(f"Email alerts: sent {answer.get('emails', 0)} email(s)")
    return True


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
            jobs, names[company_key(company)] = read_company(company, config["locations"])
            return company, jobs
        except urllib.error.HTTPError as e:
            if e.code == 404:  # portal closed or moved
                names.pop(company_key(company), None)
                return company, []
            problem = f"HTTP {e.code}"
        except Exception as e:
            problem = type(e).__name__
        print(f"Could not read {company_key(company)} ({problem})")
        return company, None

    everyone = {company_key(c): c for c in load(root / "portals.json", []) + config["companies"]}
    names = {c["key"]: c["name"] for c in load(root / "docs/companies.json", []) if "key" in c}
    has_jobs = {j["id"].rsplit(":", 1)[0] for j in old.values()}
    turn = os.getenv("GITHUB_RUN_NUMBER")
    due = [c for i, (key, c) in enumerate(everyone.items())
           if not turn or i % GROUPS == int(turn) % GROUPS
           or (c["portal"] != "workday" and (key in has_jobs or key not in known))]

    # Companies whose turn it isn't keep the jobs found last time.
    waiting = set(everyone) - {company_key(c) for c in due}
    current, new = [j for j in old.values() if j["id"].rsplit(":", 1)[0] in waiting], []
    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(attempt, due))
    for company, jobs in results:
        key = company_key(company)
        if jobs is None:  # portal down: keep showing its last known jobs
            current += [j for j in old.values() if j["id"].startswith(key + ":")]
            continue
        for j in jobs:
            before = old.get(j["id"], {})
            j["first_seen"] = before.get("first_seen", now)
            if before.get("undated"):
                j["undated"] = True
            if key not in known:
                seen.add(j["id"])  # first read of a company: list its jobs, don't blast alerts
                j["undated"] = not j["posted"]  # we can't know how old these are
            elif j["id"] not in seen:
                new.append(j)
        known.add(key)
        current += jobs

    url, secret = config.get("signup_url"), os.getenv("ALERT_SECRET")
    if not (url and secret):
        print("Email alerts are not set up yet; skipping")
        seen.update(j["id"] for j in new)
    elif send_to_subscribers(new, url, secret):
        seen.update(j["id"] for j in new)

    current.sort(key=lambda j: (j["posted"] or j["first_seen"], j["id"]), reverse=True)
    save(root / "docs/jobs.json", {"signup": url or "",
                                   "watching": len(everyone), "jobs": current})
    save(root / "docs/companies.json", sorted(({"key": k, "name": n} for k, n in names.items() if k in everyone),
                                              key=lambda c: (c["name"].lower(), c["key"])))
    save(root / "state.json", {"companies": sorted(known), "seen": sorted(seen)})
    failed = sum(jobs is None for _, jobs in results)
    print(f"Read {len(due)} of {len(everyone)} portals, {failed} failed")
    if failed > len(due) / 2:
        print("::warning::More than half of the portals could not be read")
    print(f"{len(current)} jobs listed, {len(new)} to alert")
    return new


if __name__ == "__main__":
    run()
