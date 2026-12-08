# Hack The Box progress dashboard

[![Hack The Box stats](https://raw.githubusercontent.com/derryraja/htb-dashboard/main/docs/card.svg)](https://derryraja.github.io/htb-dashboard/)

A GitHub Action pulls my Hack The Box stats every day and publishes:

- **`docs/card.svg`**: a stats card for my GitHub profile README
- **`docs/card.png`** and **`docs/og.png`**: images for LinkedIn
- **[The full dashboard](https://derryraja.github.io/htb-dashboard/)**: rank, points over time, machines by OS, challenge and Sherlock categories, and recent activity

## How it works

```
GitHub Actions (daily) ──> scripts/fetch_htb.py ──> docs/data.json + data/history.csv
                                                        │
                           scripts/render.py  <─────────┘
                                 │
                                 └──> card.svg / card.png / og.png / index.html ──> GitHub Pages
```

- The HTB App Token is stored as an encrypted **Actions secret**. It never appears in the repo or the logs.
- The token is only sent to the HTB API host. A redirect to any other host is refused, so the token can't leak through one.
- Only an allowlist of public profile fields is saved. Private fields such as your email address never reach the public repo.
- The scripts use only the Python standard library. The workflow installs `librsvg` to make the PNGs.

## Setup (about 5 minutes)

1. **Create the repo.** Make a new **public** repo called `htb-dashboard` and push these files to it.
2. **Get a token.** On Hack The Box, open **Profile Settings → App Tokens → Create App Token**. Choose the longest expiry that's offered.
3. **Add the secret.** In the repo, open **Settings → Secrets and variables → Actions → New repository secret**. Name it `HTB_TOKEN` and paste the token in.
4. **Run it once.** In the **Actions** tab, select **Update HTB stats** and click **Run workflow**. It should go green within a minute and commit the generated files.
5. **Turn on Pages.** Open **Settings → Pages**, set **Source: Deploy from a branch**, then choose branch `main` and folder `/docs`. After a minute or two the dashboard appears at `https://derryraja.github.io/htb-dashboard/`.

After that it updates every day at 05:23 UTC. You can also run it by hand from the Actions tab at any time.

## Add it to your GitHub profile

Paste this into `README.md` in the `derryraja/derryraja` repo:

```markdown
[![Hack The Box stats](https://raw.githubusercontent.com/derryraja/htb-dashboard/main/docs/card.svg)](https://derryraja.github.io/htb-dashboard/)
```

## Add it to LinkedIn

- **Featured section (recommended):** open **Add profile section → Recommended → Add featured → Add a link** and paste `https://derryraja.github.io/htb-dashboard/`. LinkedIn builds the preview from `og.png`, so the card appears as the thumbnail.
- **Image:** download `docs/card.png` and add it as media in Featured or in a post. This version won't update by itself.
- LinkedIn caches link previews. If the thumbnail looks stale, refresh it with LinkedIn's Post Inspector.

## Troubleshooting

| What you see | What to do |
|---|---|
| `HTTP 401` in the Action log | The token has expired or been revoked. Create a new one and update the `HTB_TOKEN` secret. |
| `HTTP 403` / "not JSON" | HTB blocked the request. Add a repository **variable** named `HTB_USER_AGENT` with a normal browser user-agent string, then add `HTB_USER_AGENT: ${{ vars.HTB_USER_AGENT }}` under `env:` in the fetch step. |
| A chart says "No data yet" | HTB may have changed that part of the API. Run the workflow with **debug** ticked. The log then lists each response's keys and types, never the values, which shows what needs adjusting. |
| "View profile" link is wrong | Set `HTB_PROFILE_URL` (for example `https://app.hackthebox.com/users/{id}`) as an env var in the workflow. |
| The daily run stopped | GitHub pauses scheduled workflows in repos that have had no activity for 60 days. Re-enable it in the Actions tab. |

## Try it without a token

```bash
python tests/mock_api.py &
HTB_TOKEN=test-token HTB_API_BASE=http://127.0.0.1:8765/api/v4 python scripts/fetch_htb.py
python scripts/render.py --watermark "Preview - sample data"
open docs/index.html
```

The mock serves sample responses in `tests/fixtures`. Before committing, delete the generated `docs/*` and `data/history.csv` so the sample data isn't published.

---
Not affiliated with Hack The Box. Data comes from the HTB Labs API using my own App Token.
