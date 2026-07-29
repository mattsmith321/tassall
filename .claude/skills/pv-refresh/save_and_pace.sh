#!/usr/bin/env bash
# pv-refresh helper: move the just-downloaded PV Excel export into
# data/custom/PV/<TICKER>.xlsx, then optionally pace before the next ticker.
#
# Keeping every shell expansion ($(...), $RANDOM) inside this fixed script
# means the command line the harness sees is static:
#     bash .claude/skills/pv-refresh/save_and_pace.sh <TICKER> [pace]
# which can be allow-listed so the run does not prompt between tickers.
#
# Usage:
#   save_and_pace.sh <TICKER>        # save only (use for the last ticker)
#   save_and_pace.sh <TICKER> pace   # save, then sleep 20-40s
set -u

TICKER="${1:?usage: save_and_pace.sh <TICKER> [pace]}"
PACE="${2:-}"

DOWNLOADS="/c/Users/matts/Downloads"
DEST_DIR="/c/Users/matts/Projects/tassall/data/custom/PV"
TODAY=$(date +%Y%m%d)

# Give Chrome a moment to finish writing the .xlsx.
sleep 2

NEW=$(ls -t "${DOWNLOADS}"/Portfolio_${TODAY}*.xlsx 2>/dev/null | head -1)
if [ -n "$NEW" ]; then
  mv -f "$NEW" "${DEST_DIR}/${TICKER}.xlsx"
  echo "saved ${TICKER}.xlsx = $(stat -c%s "${DEST_DIR}/${TICKER}.xlsx") bytes"
else
  echo "FAILED ${TICKER}: no new Portfolio_${TODAY}*.xlsx appeared"
fi

if [ "$PACE" = "pace" ]; then
  sleep $(( RANDOM % 21 + 20 ))
  echo "paced"
fi
