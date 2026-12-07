# CB Tracker

A self-updating tracker for the **Federal Reserve**, the **ECB** and the **Bank of England**, one page per bank:

- **Who sits at the table**: every policymaker as a seat around the table, coloured from dove (blue) to hawk (red), hollow if they have no vote. Click a seat for the researched stance, an automatic tone score from their latest speeches, their vote record, term dates, speeches and news mentions. Fed voters switch between this year and next year's rotation; ECB voting follows the monthly rotation schedule.
- **Market pricing**: implied rate and move odds for each upcoming meeting, the implied path today against one and four weeks ago, and basis points priced versus today.
- **News**: official releases, outlet RSS feeds and Bing News searches, grouped by story, flagged when a story is a "sources say" scoop, carried by only one outlet so far, or widely covered.
- **Statement redline**, **projections** (dot plot vs market, ECB staff, BoE MPR), **decisions**, **changes ahead** and **alerts**.

The site is static (GitHub Pages). A GitHub Actions workflow runs `python -m scraper.run` every 30 minutes, writes JSON into `data/`, stores state on the `data` branch (one commit, overwritten each run) and redeploys the site.

## Sources

| What | Where it comes from |
|---|---|
| Composition, roles, terms | federalreserve.gov (FOMC page, Board bios, Reserve Bank pages), ecb.europa.eu (Governing Council, voting-rights rotation), bankofengland.co.uk (MPC page, member bios) |
| Votes | FOMC statements; BoE's official MPC voting-history spreadsheet. The ECB does not publish individual votes. |
| Decisions, statements, projections | FOMC calendar, statements and SEP; ECB monetary policy decisions and staff projections; BoE Monetary Policy Summaries and Monetary Policy Report |
| Speeches | Fed, ECB and BoE official feeds; full text is scored for hawk/dove tone |
| Market pricing | [centralbank.watch](https://centralbank.watch) bank pages (data under CC BY 4.0). rateprobability.com blocks automated access from cloud servers, so the site links to it for comparison instead. |
| News | Official feeds, FT, WSJ, MarketWatch, CNBC, investingLive, Guardian, BBC, NYT, Politico Europe, Euronews, Central Banking, Bruegel, and Bing News searches (Reuters, Bloomberg, "sources say" queries) |

## What updates by itself, and what doesn't

- **Automatic**: rosters (new or departed members get flagged), voter rotation, terms, votes, decisions, statements, projections, speeches, tone scores, news, pricing.
- **Researched by hand** (`curated/*.json`): each member's stance placement (-2 dove ... +2 hawk) and short profile. A member who appears on an official roster without a profile shows up as "New on the official roster" until you add one. Edit the JSON and push; the site redeploys.

## Alerts (optional)

Add repository secrets under **Settings → Secrets and variables → Actions → New repository secret**:

- **Email**: `SMTP_USER` = your address and `SMTP_PASSWORD` = an app-specific password. That is all for iCloud, Gmail, Outlook and Yahoo: the server is worked out from the address and alerts go to the same address. For iCloud, create the password at account.apple.com → Sign-In and Security → App-Specific Passwords. For Gmail, use an app password (needs 2-step verification). Other providers: also set `SMTP_HOST` (and `SMTP_PORT` if not 587). `ALERT_EMAIL_TO` sends to a different address.
- **Phone push via ntfy**: `NTFY_TOPIC` = a long random topic name. Install the ntfy app (iOS/Android) and subscribe to the same topic. Anyone who knows the topic name can read it, so make it hard to guess.

To check the setup: **Actions → update → Run workflow**, tick "Send a test alert", run. The Alerts section of the site shows which channels are on.

Alerts fire on: "sources say" scoops, a move of 7bp or more in next-meeting pricing (`ALERT_PRICING_BP` to change), new rate decisions, and roster changes. The first run only sets baselines.

## Run locally

```bash
pip install -r requirements.txt
python -m scraper.run --force        # writes data/*.json
mkdir -p _site && cp -r site/. _site/ && cp -r data _site/data
python -m http.server -d _site 8000  # open http://localhost:8000/fed.html
```

Not investment advice.
