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
- The user's PV "Asset Backfills" setting is as they want it for this pull.
  Backfills splice a proxy series behind a ticker's real inception (e.g. TLT is
  mapped to VUSTX, which is why TLT exports history back to the 1980s). This
  changes what lands in the file, so before starting, confirm with the user
  whether the current backfill mappings are the ones they want validated this
  run. Surface each ticker's returned data range (see step 2) so they can
  eyeball surprises.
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

## Step 2: Refresh each ticker, strictly one at a time

The PV Excel download lands in the Downloads folder as
`Portfolio_YYYYMMDDHHMMSS.xlsx` with NO ticker in the filename. The correct
target name therefore comes from the ticker you just requested, not the file.
Because the filename is generic, tickers must be processed sequentially: fully
download and rename one before starting the next.

Pace the requests. Wait a randomized 30-60 seconds between tickers. This keeps
the cadence human so the account is not flagged as a scraper, and it stops
Chrome from batching downloads and popping an "allow multiple downloads" prompt
(which appears when two requests land near-simultaneously). Do not fire tickers
back to back.

For each `<TICKER>`:

1. Navigate to the backtest URL with only the symbol swapped (keep every other
   parameter exactly as-is; `s=y` auto-runs the backtest, and `startYear=1935`
   lets PV auto-cap to the ticker's real start):

   ```
   https://legacy.portfoliovisualizer.com/backtest-portfolio?s=y&initialAmount=10000&allocation1_1=100&startYear=1935&endYear=&frequency=4&symbol1=<TICKER>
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

3. Only if the previous step returned `clicked:'clicked'`, save the download. The
   file lands in Downloads as `Portfolio_${TODAY}*.xlsx`. Because each file is
   moved out of Downloads immediately after its ticker, the newest matching file
   is unambiguously the one just produced. Move and rename it:

   ```bash
   TODAY=$(date +%Y%m%d)
   sleep 2
   NEW=$(ls -t /c/Users/matts/Downloads/Portfolio_${TODAY}*.xlsx 2>/dev/null | head -1)
   if [ -n "$NEW" ]; then
     mv -f "$NEW" /c/Users/matts/Projects/tassall/data/custom/PV/<TICKER>.xlsx
     echo "saved <TICKER>.xlsx = $(stat -c%s /c/Users/matts/Projects/tassall/data/custom/PV/<TICKER>.xlsx) bytes"
   else
     echo "FAILED <TICKER>: no new Portfolio_${TODAY}*.xlsx appeared"
   fi
   ```

   The empty-file guard means a failed or slow download never renames an older
   file. If nothing appears, record the ticker as FAILED and move on.

4. Unless this was the last ticker, pause a randomized 30-60 seconds before the
   next one:

   ```bash
   sleep $(( RANDOM % 31 + 30 ))
   ```

   A long foreground sleep can be run backgrounded if the environment blocks it.
   Skip the pause after the final ticker.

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
