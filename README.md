# Internship alerts

Checks company career portals about every 10 minutes, lists internship and fresher
roles on a website, and emails new ones to your subscribers.

## Put it online

1. Create a **public** GitHub repository and upload everything in this folder,
   including the hidden `.github` folder.
2. In **Settings > Pages**, set **Source** to **GitHub Actions**.
3. Use a Gmail account for sending, ideally a new one just for this. Turn on 2-Step
   Verification, then create an app password at https://myaccount.google.com/apppasswords.
4. In **Settings > Secrets and variables > Actions**, add three repository secrets:
   - `EMAIL_ADDRESS`: the Gmail address that sends alerts
   - `EMAIL_APP_PASSWORD`: the app password, not your normal password
   - `ALERT_EMAILS`: who gets alerts, separated by commas
   Keep these out of the files, because the repository is public.
5. Optional: to show a "Get email alerts" button, make a sign-up form (Google Forms
   works) and put its link in `email_signup_url` in `config.json`.
6. Open **Actions > Check career portals > Run workflow**. The site link appears
   on the finished run.

The first read of each company fills the website without sending alerts. After that,
every new role is emailed once (or only those from the companies you choose below).

## Add a company

Open the company's careers page, click a job, and look at the link:

| Link contains | `portal` | `id` |
|---|---|---|
| `greenhouse.io/acme/jobs/...` | `greenhouse` | `acme` |
| `jobs.lever.co/acme/...` | `lever` | `acme` |
| `jobs.ashbyhq.com/acme/...` | `ashby` | `acme` |

Add a line to `companies` in `config.json`. Companies on other portals need their own
reader function in `fetch_jobs.py`; check the site's terms first.

## Add or remove subscribers

Update the `ALERT_EMAILS` secret. GitHub never shows its current value, so keep your own
private copy of the list. Only add people who asked for alerts, and remove anyone who
replies "unsubscribe". Form sign-ups are not added automatically.

## Get alerts for specific companies only

List the company names in `alert_companies` in `config.json`, spelled as in `companies`:

    "alert_companies": ["Paytm", "Stripe"],

Only these send email alerts. The website still lists every company. Use `[]` to get
alerts for all. This applies to everyone on the email list.

## Change the location

Edit `locations` in `config.json`. Use `[]` for worldwide. After widening it, delete
`state.json` so existing roles aren't all sent as new alerts.

## Run on your computer

    python fetch_jobs.py
    python -m http.server -d docs
    python -m unittest discover tests

## Limits

- Gmail caps how many emails an account can send per day. For hundreds of subscribers,
  use an email service; set the `SMTP_HOST` secret if it accepts the same login style.
- GitHub can start scheduled runs late, so alerts take minutes and sometimes longer.
- Roles are matched by job title (plus job type on Lever and Ashby), so a fresher role
  with an ordinary title such as "Software Engineer" is missed.
