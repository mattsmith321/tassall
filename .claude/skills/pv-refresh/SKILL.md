---
name: pv-refresh
description: >
  Refresh the PortfolioVisualizer reference .xlsx files in data/custom/PV that
  are used to validate TASSALL's TDM/ADM output against PV. Pulls each ticker
  listed in configs/assets.ini from legacy PortfolioVisualizer using the user's
  already-logged-in Chrome session, downloads the Excel export, and saves it as
  <TICKER>.xlsx. Use when the user asks to refresh, update, or re-pull the PV
  data.
---

# pv-refresh

Automates the manual chore of re-pulling PortfolioVisualizer (PV) backtest
exports that back the TDM/ADM cross-check. The user's PV login is required for
full history, so this runs through their own Chrome session via the
`claude-in-chrome` tools rather than any headless script.

## What this does

For every non-synthetic ticker in `configs/assets.ini`, it opens the legacy PV
backtest for that single ticker, downloads the Excel export, and saves it into
`data/custom/PV/<TICKER>.xlsx`, overwriting the existing file.

## Prerequisites

- Chrome open with the user logged in to portfoliovisualizer.com. When logged in
  the navbar shows a "Logout" link plus account items ("Edit Account", "My
  Models"); logged out it shows a login link instead. If not logged in, STOP and
  tell the user to log in; do not proceed, because a logged-out pull silently
  truncates history.
- The `claude-in-chrome` skill/tools loaded (invoke it if not already active).
- PV "Backfill Oldest Share Class" must be OFF. The files in `data/custom/PV/`
  are raw single-ticker feeds for TASSALL's `PV` source; deep history is spliced
  inside TASSALL from `configs/backfills.ini` (e.g. `TLT = TLT>VUSTX>LZP|TLT`),
  not by PV. If PV's backfill is on, TLT.xlsx arrives pre-spliced with VUSTX and
  TASSALL then chains VUSTX behind it again, double-counting the overlap. Before
  starting, confirm the setting is off so each export caps at the ticker's own
  real inception (TLT -> Aug 2002, BND -> May 2007, etc.). Surface each returned
  range (see step 2) so a ticker that unexpectedly runs deep - a sign backfill
  is on - is caught.
- `data/custom/PV/` is fully gitignored, so overwrites produce no git diff and
  there is no commit step. Never touch `configs/private/`.

## Step 1: Build the ticker list

Parse `configs/assets.ini` and take each section's `ticker:` value, skipping the
`CUSTOM|...` synthetic series (those are not PV-fetchable):

```bash
cd /c/Users/matts/Projects/tassall
python - <<'PY'
import configparser
cp = configparser.ConfigParser()
cp.read('configs/assets.ini')
tickers = [cp.get(s, 'ticker') for s in cp.sections()
           if cp.get(s, 'ticker', fallback='') and not cp.get(s, 'ticker').startswith('CUSTOM|')]
print(' '.join(tickers))
PY
```

This is the authoritative source of truth. Do NOT hardcode a ticker list, and do
NOT derive it from the existing filenames in `data/custom/PV`. Tickers present in
the folder but absent from `assets.ini` (e.g. individual stocks) are left alone
by design.

**Before running, uncomment `[CASHX]` in `configs/assets.ini`.** It ships
commented out so normal backtests do not resolve it under the default Tiingo
source (CASHX is not a Tiingo symbol and errors there). CASHX is PV's cash /
risk-free series, so it must be an active section for `configparser` above to
include it in the pull. **Re-comment it when the refresh is done** so normal runs
keep working.

## Step 2: Refresh each ticker, strictly one at a time

The PV Excel download lands in the Downloads folder as
`Portfolio_YYYYMMDDHHMMSS.xlsx` with NO ticker in the filename. The correct
target name therefore comes from the ticker you just requested, not the file.
Because the filename is generic, tickers must be processed sequentially: fully
download and rename one before starting the next.

Pace the requests. Wait a randomized 20-40 seconds between tickers. This keeps
the cadence human so the account is not flagged as a scraper, and it stops
Chrome from batching downloads and popping an "allow multiple downloads" prompt
(which appears when two requests land near-simultaneously). Do not fire tickers
back to back.

For each `<TICKER>`:

1. Navigate to the backtest URL with only the symbol swapped (keep every other
   parameter exactly as-is; `s=y` auto-runs the backtest, and `startYear=1935`
   lets PV auto-cap to the ticker's real start):

   ```
   https://legacy.portfoliovisualizer.com/backtest-portfolio?s=y&initialAmount=10000&allocation1_1=100&timePeriod=2&startYear=1935&firstMonth=1&endYear=&frequency=4&symbol1=<TICKER>
   ```

2. Verify the page and trigger the download in ONE guarded `javascript_tool`
   call. This is more robust than screenshotting and coordinate-clicking: the
   Excel link is a `javascript:void(0)` element with a JS handler, and calling
   `.click()` on it fires that handler. Only click when the results header is
   present, the user is logged in, and there is no error alert; otherwise report the
   ticker as FAILED and move on without renaming anything:

   ```js
   const hdr = Array.from(document.querySelectorAll('h1,h2,h3'))
     .map(h=>h.textContent.trim())
     .find(t=>/Portfolio Analysis Results/i.test(t)) || null;
   const nav = document.querySelector('.navbar') || document.body;
   const loggedIn = !!Array.from(nav.querySelectorAll('a'))
     .find(a=>/log ?out|sign ?out/i.test(a.textContent) || /logout|signout/i.test(a.getAttribute('href')||''));
   const user = loggedIn ? 'logged-in' : 'NOT-logged-in';
   const a = Array.from(document.querySelectorAll('a')).find(a=>a.textContent.trim()==='Excel');
   const err = Array.from(document.querySelectorAll('.alert-danger, .alert-error'))
     .map(e=>e.textContent.trim());
   let clicked='no-excel-link';
   if (hdr && a && err.length===0 && loggedIn){ a.click(); clicked='clicked'; }
   ({hdr, user, err, clicked})
   ```

   The returned `hdr` shows the data range (e.g. "Jan 1987 - Jun 2026"), which is
   a useful sanity check. `user==='NOT-logged-in'` is a hard stop for the whole
   run, not a per-ticker failure.

3. Only if the previous step returned `clicked:'clicked'`, save the download and
   (unless this is the last ticker) pace before the next one, in ONE call to the
   `save_and_pace.sh` helper that ships with this skill:

   ```bash
   bash .claude/skills/pv-refresh/save_and_pace.sh <TICKER> pace   # all but the last
   bash .claude/skills/pv-refresh/save_and_pace.sh <TICKER>        # the final ticker: no pace
   ```

   The helper waits 2s, moves the newest `Portfolio_<TODAY>*.xlsx` out of Downloads
   to `data/custom/PV/<TICKER>.xlsx`, prints `saved <TICKER>.xlsx = <bytes>` (or
   `FAILED <TICKER>: ...` if no download appeared), and with the `pace` argument
   then sleeps a randomized 20-40s. Because each file is moved out of Downloads
   immediately, the newest match is unambiguously the one just produced, and the
   empty-file guard means a failed or slow download never renames an older file.
   If it prints `FAILED`, record that ticker and move on.

   **Why a script instead of inline bash:** every expansion (`$(date ...)`,
   `$(ls ...)`, `$RANDOM`) lives inside the script, so the command line the harness
   sees is static and can be allow-listed. The rule
   `Bash(bash .claude/skills/pv-refresh/save_and_pace.sh:*)` is in
   `.claude/settings.json`, which is what lets a 45-ticker run proceed without a
   permission prompt between every ticker. Do NOT inline the expansions back into
   the command line - that reintroduces the per-ticker prompt.

   The pace sleep can push the call past the default foreground timeout; that is
   harmless (the save already printed, and the sleep is just the inter-ticker gap).
   Pass a slightly longer Bash `timeout` (e.g. 75000ms) to keep it in the
   foreground, or let it finish in the background - either way, wait for it before
   starting the next ticker so the pacing is preserved.

## Step 3: Report

Summarize: count refreshed, and list any FAILED tickers with the reason
(not logged in, symbol not found, no download produced). If nothing was logged
in, that is a hard stop reported at the top, not a per-ticker failure.

## Notes

- The URL template is a fixed contract from the user's manual process. Swap only the
  `symbol1=` value; leave `frequency=4`, `allocation1_1=100`, `initialAmount`,
  and `startYear=1935` untouched.
- A fresh pull differs from the committed file only by having a later end date
  and a few more rows. That is expected, not a red flag.
- Optional sanity check on any single file: it should have one sheet named
  "Portfolio Report" with 10 columns and a "Start Date"/"End Date"/"Initial
  Balance" header block.
