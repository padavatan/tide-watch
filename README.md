# El Niño Tide Watch: California

A static web page showing how far California's tide gauges are running above NOAA's tide predictions in the 2026/27 El Niño. Bash fetches the data, Python builds the page, GitHub Actions updates it twice a day, and GitHub Pages hosts it for free.

| File | What it does |
| --- | --- |
| `fetch.sh` | Downloads 6-minute water levels and tide predictions (MHHW datum, feet, UTC) from the NOAA CO-OPS API into `data/raw/`, one file per station, product and month |
| `build.py` | Computes daily highs, the residual and its slow and surge parts, and writes `docs/index.html` plus CSV downloads in `docs/data/` |
| `stations.csv` | The gauges to track |
| `records.csv` | NOAA's published records, typed in by hand from NOAA's event page |
| `.github/workflows/update.yml` | Runs fetch and build at 07:23 and 19:23 UTC and commits the result |
| `tests/make_synthetic.py` | Makes fake data in NOAA's format, for testing without the internet |

## Run it on your own machine (Ubuntu)

```bash
pip install pandas          # or: sudo apt install python3-pandas
bash fetch.sh               # first run: about a minute per station
python3 build.py            # prints a check line for every NOAA record
xdg-open docs/index.html
```

Offline test with synthetic data (every chart is stamped "synthetic"):

```bash
python3 tests/make_synthetic.py --out /tmp/tw_raw
python3 build.py --data /tmp/tw_raw --out /tmp/tw_docs --demo
```

## Put it online

1. Create a public repository called `tide-watch` on your own GitHub account.
2. Push these files:

   ```bash
   cd tide-watch
   git init -b main
   git add .
   git commit -m "El Niño Tide Watch"
   git remote add origin git@github.com:YOUR-NAME/tide-watch.git
   git push -u origin main
   ```

3. In the repository, open **Settings → Pages**. Under *Build and deployment*, choose *Deploy from a branch*, branch `main`, folder `/docs`, and save.
4. Open the **Actions** tab, enable workflows, pick **Update Tide Watch** and click **Run workflow**. The first run fetches everything since 1 September and commits the page.
5. The page appears at `https://YOUR-NAME.github.io/tide-watch/` and updates itself twice a day.

If the commit step fails with a permission error, set **Settings → Actions → General → Workflow permissions** to *Read and write permissions*.

**Your own domain, later:** create `docs/CNAME` containing the address (for example `tides.yourdomain.co.za`) and add a CNAME record at your domain registrar pointing to `YOUR-NAME.github.io`. The build never deletes that file.

## What the numbers mean

- **MHHW** (mean higher high water) is the average height of each day's higher high tide. Zero on the charts is a typical high tide; NOAA's record lists use the same datum.
- **Residual** = observed minus predicted water level. The prediction comes from the moon and sun alone.
- **Slow part** = 3-day running mean of the hourly residual. It is mostly the El Niño sea-level anomaly (Kelvin waves and warm-water expansion). **Surge part** = the rest, mostly wind and pressure. This split is a simple filter, not a physical attribution, and the page labels it as an estimate.
- **Preliminary data:** NOAA revises recent data. `fetch.sh` re-downloads the last 45 days on every run (`REFRESH_DAYS`), so the page converges on NOAA's verified values.
- **Records:** `records.csv` is typed in from NOAA's [West Coast high tide flooding event](https://oceanservice.noaa.gov/news/nov26/california-record-water-levels.html) page. Add a line when NOAA posts a new record. Each build compares every record with its own daily peak and flags differences larger than 0.02 ft.

## Changing things

- **Add a station:** add a line to `stations.csv`. Station IDs are on [tidesandcurrents.noaa.gov](https://tidesandcurrents.noaa.gov/).
- **Headline chart:** `HEADLINE` near the top of `build.py` picks its stations (three at most, so the colours stay distinguishable).
- **Season start:** `START` in `fetch.sh` and `SEASON_START` in `build.py`.

## Data, credit and size

- Data: NOAA National Ocean Service, Center for Operational Oceanographic Products and Services (CO-OPS). NOAA data are public-domain US government works; the page credits NOAA in its footer.
- The raw CSVs are committed, so the repository is also your archive of the event: roughly 20 MB per season for seven stations.
- Code: add a licence file of your choice before inviting others to reuse it.
- This is personal work on your own GitHub account, built only on public data.
