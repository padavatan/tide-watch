#!/usr/bin/env bash
# Fetch NOAA CO-OPS 6-minute water levels and tide predictions (MHHW datum, feet, UTC)
# for every station in stations.csv, one file per station, product and month.
#
# Usage:  bash fetch.sh
# Env:    START=2026-09-01     first day to fetch
#         REFRESH_DAYS=45      re-download months that ended less than this many days ago,
#                              because NOAA revises preliminary data; older months are kept
#
# Safe to re-run: finished months already on disk are skipped, and a failed or empty
# response never overwrites a good file.

set -euo pipefail
cd "$(dirname "$0")"

START="${START:-2026-09-01}"
REFRESH_DAYS="${REFRESH_DAYS:-45}"
RAW=data/raw
API="https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
mkdir -p "$RAW" logs

today=$(date -u +%F)
log="logs/fetch_$(date -u +%Y%m%dT%H%M%SZ).log"
n_ok=0; n_skip=0; n_fail=0

days_between() {  # whole days from $1 to $2
  echo $(( ( $(date -u -d "$2" +%s) - $(date -u -d "$1" +%s) ) / 86400 ))
}

fetch_chunk() {  # id product begin end outfile
  local id=$1 product=$2 b=$3 e=$4 out=$5 extra="" tmp
  [ "$product" = predictions ] && extra="&interval=6"
  local url="${API}?product=${product}&application=tide_watch&station=${id}&begin_date=${b//-/}&end_date=${e//-/}&datum=MHHW&units=english&time_zone=gmt&format=csv${extra}"
  tmp=$(mktemp)
  if curl -sSf --retry 3 --retry-delay 5 -m 60 "$url" -o "$tmp" \
     && head -1 "$tmp" | grep -q '^Date Time' \
     && [ "$(wc -l < "$tmp")" -gt 1 ]; then
    mv "$tmp" "$out"
    echo "ok    $out ($(( $(wc -l < "$out") - 1 )) rows)" | tee -a "$log"
    n_ok=$((n_ok + 1))
  else
    echo "FAIL  $id $product $b..$e: $(head -c 200 "$tmp" 2>/dev/null | tr '\n' ' ')" | tee -a "$log"
    rm -f "$tmp"
    n_fail=$((n_fail + 1))
  fi
  sleep 1   # be polite to the API
}

while IFS=, read -r id name; do
  [ "$id" = id ] && continue          # header
  [ -z "$id" ] && continue
  month=$(date -u -d "$START" +%Y-%m-01)
  while [[ ! "$month" > "$today" ]]; do
    b=$month; [[ "$b" < "$START" ]] && b=$START
    e=$(date -u -d "$month +1 month -1 day" +%F); [[ "$e" > "$today" ]] && e=$today
    tag=$(date -u -d "$month" +%Y%m)
    age=$(days_between "$e" "$today")
    for product in water_level predictions; do
      out="$RAW/${id}_${product}_${tag}.csv"
      if [ -s "$out" ] && [ "$age" -gt "$REFRESH_DAYS" ]; then
        n_skip=$((n_skip + 1)); continue
      fi
      fetch_chunk "$id" "$product" "$b" "$e" "$out"
    done
    month=$(date -u -d "$month +1 month" +%F)
  done
done < stations.csv

echo "done: $n_ok fetched, $n_skip kept, $n_fail failed (log: $log)" | tee -a "$log"
