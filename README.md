# Internship alerts

Checks over 1,000 company career portals and lists internship and fresher
roles on a website, and emails new ones to your subscribers.

## Put it online

1. Create a **public** GitHub repository and upload everything in this folder,
   including the hidden `.github` folder.
2. In **Settings > Pages**, set **Source** to **GitHub Actions**.
3. Set up email alerts (next section), or skip them for now.
4. Open **Actions > Check career portals > Run workflow**. The site link appears
   on the finished run.

## Set up email alerts

Visitors enter their email and pick companies on the site. Addresses are kept in your
private Google Sheet, never in this public repository.

1. On a computer, open https://script.new to start a new Apps Script project.
2. Delete what is there and paste in everything from `apps-script/Code.gs`. Check that
   `SITE` near the top is your website link. Save.
3. Choose **setup** in the toolbar and press **Run**. This creates a private sheet named
   "First Role subscribers" in your Google Drive. Allow the permissions. Copy the
   secret from the execution log.
4. **Deploy > New deployment > Web app**. Execute as **Me**, access **Anyone**. Copy the
   web app link, which ends in `/exec`.
5. In GitHub, add a repository secret named `ALERT_SECRET` with the secret from step 3
   (**Settings > Secrets and variables > Actions**).
6. In `config.json`, set `signup_url` to the link from step 4. Run the workflow.

If you change the script later, use **Deploy > Manage deployments > Edit > New version**,
so that the link stays the same.

The first read of each company fills the website without sending alerts. After that,
every new role is emailed once to the people who chose that company.

## Add a company

Open the company's careers page, click a job, and look at the link:

| Link contains | `portal` | `id` |
|---|---|---|
| `greenhouse.io/acme/jobs/...` | `greenhouse` | `acme` |
| `jobs.lever.co/acme/...` | `lever` | `acme` |
| `jobs.ashbyhq.com/acme/...` | `ashby` | `acme` |

Add a line to `companies` in `config.json`. The large built-in list is in `companies.json`. Companies on other portals need their own
reader function in `fetch_jobs.py`; check the site's terms first.

## Subscribers

Everyone confirms by email before getting alerts, and every email has a link that stops
alerts and deletes the address. The list is in the Google Sheet, on the `Subscribers` tab.
To remove someone yourself, delete their row. Keep the sheet private.

## Change the location

Edit `locations` in `config.json`. Use `[]` for worldwide. After widening it, delete
`state.json` so existing roles aren't all sent as new alerts.

## Run on your computer

    python fetch_jobs.py
    python -m http.server -d docs
    python -m unittest discover tests

## Limits

- Companies with open roles are read on every run (about every 10 minutes). The rest take
  turns, about once an hour.
- Covered: Greenhouse, Lever, Ashby, Workday (through its public sitemaps), Google and Amazon.
- Workday sometimes blocks automated visitors. Those companies are skipped, not worked around.
- Meta is not covered: its site requires written permission for automated collection.
- A free Gmail account can send about 100 script emails a day, including confirmations.
  Alerts over the limit wait and go out when it resets, for up to 3 days.
- GitHub can start scheduled runs late, so alerts take minutes and sometimes longer.
- Roles are matched by job title (plus job type on Lever and Ashby), so a fresher role
  with an ordinary title such as "Software Engineer" is missed.

## Credits

The company list was built from https://github.com/Feashliaa/job-board-aggregator
(MIT License, Copyright (c) 2026 Riley Dorrington).
