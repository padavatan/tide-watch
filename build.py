#!/usr/bin/env python3
"""Build the El Nino Tide Watch page from the NOAA CO-OPS files that fetch.sh saved.

Usage:  python3 build.py [--data data/raw] [--out docs] [--demo]
Needs:  pandas (nothing else; the charts are plain SVG written by this script)

What it computes, per station (6-minute data, feet above MHHW):
  residual        observed minus predicted water level
  slow part       3-day running mean of the hourly residual (mostly the El Nino
                  sea-level anomaly; a simple filter, not a physical attribution)
  surge part      hourly residual minus the slow part (weather: wind, pressure)
  daily highs     highest observed and highest predicted level per local day
"""
import argparse
import csv
import glob
import html
import math
import os
import sys
from datetime import date, datetime, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_TZ = "America/Los_Angeles"
SEASON_START = "2026-09-01"
HEADLINE = ["9410170", "9410660", "9414290"]  # stations on the headline chart (at most 3)
AUTHOR = "Jonathan Padavatan"
TITLE = "El Niño Tide Watch: California"
MIN_SAMPLES_PER_DAY = 60  # 6 hours of 6-minute data; the latest day may be incomplete


# ---------------------------------------------------------------- data

def read_csv_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def read_chunks(raw, sid, product):
    """Concatenate one station's monthly CSV chunks into a UTC-indexed series."""
    parts = []
    for path in sorted(glob.glob(os.path.join(raw, f"{sid}_{product}_*.csv"))):
        df = pd.read_csv(path, skipinitialspace=True)
        df.columns = [c.strip() for c in df.columns]
        if "Date Time" not in df.columns or df.shape[1] < 2:
            print(f"  skipped {path}: unexpected header", file=sys.stderr)
            continue
        values = pd.to_numeric(df.iloc[:, 1], errors="coerce").to_numpy()
        index = pd.to_datetime(df["Date Time"], utc=True)
        parts.append(pd.Series(values, index=index))
    if not parts:
        return pd.Series(dtype=float)
    s = pd.concat(parts)
    s = s[~s.index.duplicated(keep="last")].sort_index().dropna()
    return s


def analyse(obs, pred):
    df = pd.concat({"obs": obs, "pred": pred}, axis=1).dropna()
    df = df[df.index >= pd.Timestamp(SEASON_START, tz="UTC")]
    if df.empty:
        return None
    df["resid"] = df["obs"] - df["pred"]

    local = df.tz_convert(LOCAL_TZ)
    g = local.groupby(local.index.date)
    daily = pd.DataFrame({
        "obs_max_ft": g["obs"].max(),
        "pred_max_ft": g["pred"].max(),
        "obs_max_time": g["obs"].idxmax(),
        "samples": g["obs"].size(),
    })
    daily = daily[daily["samples"] >= MIN_SAMPLES_PER_DAY]
    daily = daily[daily.index >= date.fromisoformat(SEASON_START)]  # UTC midnight is the evening before in California

    hourly = df["resid"].resample("1h").mean()
    slow = hourly.rolling("72h", center=True, min_periods=48).mean()
    parts = pd.DataFrame({"slow": slow, "surge": hourly - slow}).tz_convert(LOCAL_TZ)
    gp = parts.groupby(parts.index.date)
    daily["slow_resid_in"] = gp["slow"].mean() * 12
    daily["surge_max_in"] = gp["surge"].max() * 12
    daily["gap_in"] = (daily["obs_max_ft"] - daily["pred_max_ft"]) * 12
    daily.index = pd.to_datetime(daily.index)
    return daily


def last_valid(series):
    s = series.dropna()
    return (s.index[-1], s.iloc[-1]) if len(s) else (None, None)


# ---------------------------------------------------------------- svg helpers

def esc(x):
    return html.escape(str(x), quote=True)


def nice_ticks(lo, hi, n=5):
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = mag
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if span / step <= n:
            break
    v = math.floor(lo / step) * step
    ticks = []
    while v <= hi + step * 0.999:
        ticks.append(round(v, 6))
        v += step
    return ticks


def scale(d0, d1, r0, r1):
    k = (r1 - r0) / (d1 - d0) if d1 != d0 else 0
    return lambda v: r0 + (v - d0) * k


def isnum(v):
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def line_path(points):
    """points: list of (x, y) with None or NaN y for gaps."""
    out, pen = [], False
    for x, y in points:
        if not isnum(y):
            pen = False
            continue
        out.append(f"{'L' if pen else 'M'}{x:.1f},{y:.1f}")
        pen = True
    return " ".join(out)


def band_paths(xs, top, bottom):
    """Closed polygons between two lines, split where either has a gap."""
    polys, seg = [], []
    for x, a, b in list(zip(xs, top, bottom)) + [(None, None, None)]:
        if x is not None and isnum(a) and isnum(b):
            seg.append((x, a, b))
            continue
        if len(seg) > 1:
            fwd = " ".join(f"{x:.1f},{a:.1f}" for x, a, _ in seg)
            back = " ".join(f"{x:.1f},{b:.1f}" for x, _, b in reversed(seg))
            polys.append(f"M{fwd} L{back} Z")
        seg = []
    return polys


def month_ticks(d0, d1):
    out, d = [], date(d0.year, d0.month, 1)
    while d <= d1:
        if d >= d0:
            out.append(d)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def fmt_day(d):
    return f"{d.day} {d.strftime('%b')}"


def demo_mark(w, h):
    return (f'<text x="{w / 2:.0f}" y="{h / 2:.0f}" class="demo-mark" text-anchor="middle">'
            "SYNTHETIC TEST DATA</text>")


# ---------------------------------------------------------------- charts

def short(name):
    return name.split(" (")[0]


def headline_svg(names, dailies, d0, d1, demo, narrow=False):
    W, H = (380, 250) if narrow else (760, 320)
    L, R, T, B = (34, 12, 26, 30) if narrow else (48, 180, 28, 34)
    series = [(sid, dailies[sid]["slow_resid_in"]) for sid in HEADLINE if sid in dailies]
    if not series:
        return '<p class="empty">No data yet.</p>'
    allv = pd.concat([s for _, s in series]).dropna()
    ticks = nice_ticks(min(0.0, allv.min()), max(1.0, allv.max()))
    y = scale(ticks[0], ticks[-1], H - B, T)
    x = scale(0, max(1, (d1 - d0).days), L, W - R)
    dx = lambda d: x((d - d0).days)

    tid = "hl-n" if narrow else "hl-w"
    p = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-labelledby="{tid}" '
         f'class="chart {"narrow" if narrow else "wide"}">',
         f'<title id="{tid}">Slow part of the residual, in inches, by station</title>']
    for t in ticks:
        cls = "zero" if t == 0 else "grid"
        p.append(f'<line class="{cls}" x1="{L}" x2="{W - R}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>')
        p.append(f'<text class="tick" x="{L - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{t:g}</text>')
    for m in month_ticks(d0, d1):
        p.append(f'<line class="grid" x1="{dx(m):.1f}" x2="{dx(m):.1f}" y1="{T}" y2="{H - B}"/>')
        p.append(f'<text class="tick" x="{dx(m) + 4:.1f}" y="{H - B + 18}">{m.strftime("%b")}</text>')
    p.append(f'<text class="axis-label" x="{L - 8}" y="{T - 12}" text-anchor="end">in</text>')

    ends = []
    for i, (sid, s) in enumerate(series, start=1):
        if narrow:
            pts = [(dx(d.date()), y(v) if isnum(v) else None) for d, v in s.items()]
            p.append(f'<path class="series s{i}" d="{line_path(pts)}"/>')
            continue
        pts = [(dx(d.date()), y(v) if isnum(v) else None) for d, v in s.items()]
        p.append(f'<path class="series s{i}" d="{line_path(pts)}"/>')
        when, val = last_valid(s)
        if when is not None:
            ends.append([y(val), dx(when.date()), i, sid, val])
    ends.sort()
    for k in range(1, len(ends)):  # keep end labels 16 px apart
        ends[k][0] = max(ends[k][0], ends[k - 1][0] + 16)
    for ly, lx, i, sid, val in ends:
        p.append(f'<line class="series s{i}" x1="{lx + 6:.1f}" x2="{lx + 18:.1f}" y1="{ly:.1f}" y2="{ly:.1f}"/>')
        p.append(f'<text class="end-label" x="{lx + 22:.1f}" y="{ly + 4:.1f}">{esc(short(names[sid]))} '
                 f'<tspan class="muted">{val:+.1f} in</tspan></text>')

    # hover: one band per day with a native tooltip listing every series
    days = sorted(set().union(*[set(s.dropna().index) for _, s in series]))
    bw = max(2.0, (W - R - L) / max(1, (d1 - d0).days + 1))
    for d in days:
        rows = [f"{names[sid]}: {s.get(d):+.1f} in" for sid, s in series if isnum(s.get(d))]
        tip = esc(f"{fmt_day(d.date())} {d.year}\n" + "\n".join(rows))
        p.append(f'<rect class="hit" x="{dx(d.date()) - bw / 2:.1f}" y="{T}" width="{bw:.1f}" '
                 f'height="{H - B - T}"><title>{tip}</title></rect>')
    if demo:
        p.append(demo_mark(L + W - R, H))
    p.append("</svg>")
    return "\n".join(p)


def station_svg(sid, name, daily, d0, d1, ylo, yhi, records, demo):
    W, H = 380, 220
    L, R, T, B = 40, 14, 14, 28
    if daily is None or daily.empty:
        return f'<p class="empty">No data for {esc(name)} yet.</p>'
    ticks = nice_ticks(ylo, yhi, 4)
    y = scale(ticks[0], ticks[-1], H - B, T)
    x = scale(0, max(1, (d1 - d0).days), L, W - R)
    dx = lambda d: x((d - d0).days)

    p = [f'<svg viewBox="0 0 {W} {H}" role="img" class="chart small" '
         f'aria-label="{esc(name)}: daily highest observed and predicted water level">']
    for t in ticks:
        cls = "zero" if t == 0 else "grid"
        p.append(f'<line class="{cls}" x1="{L}" x2="{W - R}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>')
        p.append(f'<text class="tick" x="{L - 6}" y="{y(t) + 4:.1f}" text-anchor="end">{t:g}</text>')
    for m in month_ticks(d0, d1):
        p.append(f'<line class="grid" x1="{dx(m):.1f}" x2="{dx(m):.1f}" y1="{T}" y2="{H - B}"/>')
        p.append(f'<text class="tick" x="{dx(m) + 3:.1f}" y="{H - B + 16}">{m.strftime("%b")}</text>')

    xs = [dx(d.date()) for d in daily.index]
    yo = [y(v) for v in daily["obs_max_ft"]]
    yp = [y(v) for v in daily["pred_max_ft"]]
    for poly in band_paths(xs, yo, yp):
        p.append(f'<path class="gap" d="{poly}"/>')
    p.append(f'<path class="pred" d="{line_path(list(zip(xs, yp)))}"/>')
    p.append(f'<path class="series s1" d="{line_path(list(zip(xs, yo)))}"/>')

    bw = max(2.0, (W - R - L) / max(1, (d1 - d0).days + 1))
    for d, row in daily.iterrows():
        tip = esc(f"{fmt_day(d.date())} {d.year}\nhighest observed {row.obs_max_ft:.2f} ft\n"
                  f"highest predicted {row.pred_max_ft:.2f} ft\ngap {row.gap_in:+.1f} in")
        p.append(f'<rect class="hit" x="{dx(d.date()) - bw / 2:.1f}" y="{T}" width="{bw:.1f}" '
                 f'height="{H - B - T}"><title>{tip}</title></rect>')
    shown = sorted((r for r in records if d0 <= date.fromisoformat(r["date"]) <= d1), key=lambda r: r["date"])
    for k, r in enumerate(shown):
        rd, hv = date.fromisoformat(r["date"]), float(r["height_ft_mhhw"])
        rx, ry = dx(rd), y(hv)
        latest = k == len(shown) - 1
        tip = esc(f"NOAA: {hv:.2f} ft above MHHW on {fmt_day(rd)} {rd.year}. {r['note']}")
        p.append(f'<circle class="record{"" if latest else " old"}" cx="{rx:.1f}" cy="{ry:.1f}" r="4.5">'
                 f'<title>{tip}</title></circle>')
        if latest:
            anchor, off = ("end", 6) if rx > W - 120 else ("start", -6)
            p.append(f'<text class="rec-label" x="{rx + off:.1f}" y="{ry - 10:.1f}" text-anchor="{anchor}">'
                     f'record {hv:.2f} ft · {fmt_day(rd)}</text>')

    if demo:
        p.append(demo_mark(W, H + 20))
    p.append("</svg>")
    return "\n".join(p)


# ---------------------------------------------------------------- page

CSS = """
:root{color-scheme:light;--bg:#ffffff;--surface:#f6f5f2;--text:#191919;--muted:#666666;
--rule:#e4e2dc;--grid:#ecebe6;--zero:#b9b6ad;--s1:#257de0;--s2:#f47230;--s3:#00b894;
--gap:rgba(37,125,224,.16);--pred:#8f8c84;--hover:rgba(25,25,25,.06);--warn-bg:#fff4e5;--warn:#8a4b00}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){color-scheme:dark;--bg:#191919;
--surface:#222220;--text:#efefef;--muted:#9c9c9c;--rule:#33322f;--grid:#2b2a28;--zero:#5c5a55;
--s1:#338ced;--s2:#e76624;--s3:#00a888;--gap:rgba(51,140,237,.22);--pred:#8a877f;
--hover:rgba(255,255,255,.07);--warn-bg:#3a2a12;--warn:#f5c27a}}
:root[data-theme="dark"]{color-scheme:dark;--bg:#191919;--surface:#222220;--text:#efefef;
--muted:#9c9c9c;--rule:#33322f;--grid:#2b2a28;--zero:#5c5a55;--s1:#338ced;--s2:#e76624;
--s3:#00a888;--gap:rgba(51,140,237,.22);--pred:#8a877f;--hover:rgba(255,255,255,.07);
--warn-bg:#3a2a12;--warn:#f5c27a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1080px;margin:0 auto;padding:32px 16px 64px}
h1{font-size:clamp(1.7rem,4vw,2.5rem);line-height:1.15;margin:0 0 8px;letter-spacing:-.01em}
h2{font-size:1.25rem;margin:48px 0 6px}
p{margin:0 0 12px;max-width:68ch}
a{color:inherit}
.dek{font-size:1.1rem;color:var(--muted);max-width:60ch}
.stamp{font-size:.85rem;color:var(--muted)}
.banner{background:var(--warn-bg);color:var(--warn);border:2px solid currentColor;border-radius:8px;
padding:12px 16px;font-weight:700;margin:16px 0}
.lead{font-size:1.15rem;margin-top:20px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;margin:24px 0}
.tile{background:var(--surface);border-radius:10px;padding:12px 14px}
.tile .name{font-size:.85rem;color:var(--muted)}
.tile .big{font-size:1.6rem;font-weight:650;font-variant-numeric:tabular-nums}
.tile .sub{font-size:.8rem;color:var(--muted)}
.chart{width:100%;height:auto;display:block}
.chart text{fill:var(--text);font-size:12px;font-family:inherit}
.chart .tick,.chart .axis-label,.chart .muted{fill:var(--muted)}
.chart .grid{stroke:var(--grid);stroke-width:1}
.chart .zero{stroke:var(--zero);stroke-width:1.2}
.chart .series{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.chart .s1{stroke:var(--s1)} .chart .s2{stroke:var(--s2)} .chart .s3{stroke:var(--s3)}
.chart .pred{fill:none;stroke:var(--pred);stroke-width:1.5}
.chart .gap{fill:var(--gap);stroke:none}
.chart .record{fill:var(--s1);stroke:var(--bg);stroke-width:2}
.chart .record.old{fill:var(--bg);stroke:var(--s1);stroke-width:2}
.chart.narrow{display:none}
.key.hl-key{display:none}
@media (max-width:620px){.chart.wide{display:none}.chart.narrow{display:block}.key.hl-key{display:flex}}
.hl-key .s1::before{border-top:2px solid var(--s1)}
.hl-key .s2::before{border-top:2px solid var(--s2)}
.hl-key .s3::before{border-top:2px solid var(--s3)}
.chart .rec-label{font-size:11px}
.chart .end-label{font-size:13px}
.chart .hit{fill:transparent}
.chart .hit:hover{fill:var(--hover)}
.chart .demo-mark{font-size:28px;font-weight:800;fill:var(--warn);opacity:.35}
.chart.small text{font-size:11px}
figure{margin:16px 0 0}
figcaption{font-size:.85rem;color:var(--muted);margin-top:6px;max-width:72ch}
.grid-panels{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:20px 24px;margin-top:16px}
.panel h3{font-size:1rem;margin:0 0 2px}
.panel .meta{font-size:.8rem;color:var(--muted);margin:0 0 4px}
.key{display:flex;gap:18px;flex-wrap:wrap;font-size:.85rem;color:var(--muted);margin-top:8px}
.key span::before{content:"";display:inline-block;width:18px;height:0;vertical-align:middle;margin-right:6px}
.key .k-obs::before{border-top:2px solid var(--s1)}
.key .k-pred::before{border-top:1.5px solid var(--pred)}
.key .k-gap::before{height:10px;background:var(--gap);border:0}
.key .k-rec::before{width:9px;height:9px;border-radius:50%;background:var(--s1)}
.key .k-old::before{width:9px;height:9px;border-radius:50%;border:2px solid var(--s1);box-sizing:border-box}
.table-wrap{overflow-x:auto;margin-top:12px}
table{border-collapse:collapse;width:100%;font-size:.9rem;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--rule);vertical-align:top}
th{font-weight:600;color:var(--muted)}
td.num,th.num{text-align:right}
.empty{color:var(--muted)}
footer{margin-top:56px;padding-top:16px;border-top:1px solid var(--rule);font-size:.85rem;color:var(--muted)}
footer p{max-width:80ch}
"""


def build(args):
    stations = read_csv_rows(os.path.join(HERE, "stations.csv"))
    names = {s["id"]: s["name"] for s in stations}
    records = read_csv_rows(os.path.join(HERE, "records.csv"))

    dailies = {}
    for s in stations:
        obs = read_chunks(args.data, s["id"], "water_level")
        pred = read_chunks(args.data, s["id"], "predictions")
        d = analyse(obs, pred)
        if d is not None and not d.empty:
            dailies[s["id"]] = d
        print(f"{s['id']} {s['name']:<24} obs={len(obs):>6} pred={len(pred):>6} "
              f"days={0 if d is None else len(d)}")
    if not dailies:
        sys.exit("No usable data found. Run fetch.sh first (or tests/make_synthetic.py).")

    d0 = date.fromisoformat(SEASON_START)
    d1 = max(d.index.max().date() for d in dailies.values())
    ylo = min(d["pred_max_ft"].min() for d in dailies.values())
    yhi = max(max(d["obs_max_ft"].max() for d in dailies.values()),
              max(float(r["height_ft_mhhw"]) for r in records))

    # summary per station and the check against NOAA's published records
    summary, checks = [], []
    for s in stations:
        sid, d = s["id"], dailies.get(s["id"])
        if d is None:
            continue
        pk = d["obs_max_ft"].idxmax()
        pk_time = d.loc[pk, "obs_max_time"]
        sd, sv = last_valid(d["slow_resid_in"])
        summary.append({"station_id": sid, "name": s["name"],
                        "season_peak_ft_mhhw": round(float(d.loc[pk, "obs_max_ft"]), 2),
                        "season_peak_local": pk_time.strftime("%Y-%m-%d %H:%M"),
                        "latest_slow_resid_in": None if sv is None else round(float(sv), 1),
                        "latest_slow_date": None if sd is None else sd.date().isoformat()})
    for r in records:
        d = dailies.get(r["station_id"])
        mine = None
        if d is not None:
            ts = pd.Timestamp(r["date"])
            if ts in d.index:
                mine = float(d.loc[ts, "obs_max_ft"])
        checks.append({**r, "mine": mine})
        flag = "" if mine is None or abs(mine - float(r["height_ft_mhhw"])) <= 0.02 else "  <-- differs"
        print(f"check {r['station_id']} {r['date']} NOAA {r['height_ft_mhhw']} ft, "
              f"this build {'n/a' if mine is None else f'{mine:.2f}'} ft{flag}")

    # data downloads
    out_data = os.path.join(args.out, "data")
    os.makedirs(out_data, exist_ok=True)
    rows = []
    for sid, d in dailies.items():
        t = d.drop(columns=["samples"]).copy()
        t["obs_max_time"] = t["obs_max_time"].dt.strftime("%Y-%m-%d %H:%M %Z")
        t.insert(0, "station_id", sid)
        t.index.name = "local_date"
        rows.append(t.round(3))
    pd.concat(rows).to_csv(os.path.join(out_data, "daily.csv"))
    pd.DataFrame(summary).to_csv(os.path.join(out_data, "summary.csv"), index=False)

    # page
    built = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    top = max(summary, key=lambda r: r["season_peak_ft_mhhw"])
    head_names = [names[s] for s in HEADLINE if s in dailies]
    latest = [r["latest_slow_resid_in"] for r in summary if r["latest_slow_resid_in"] is not None]
    lo_in, hi_in = round(min(latest)), round(max(latest))
    run_text = f"about {hi_in} inches" if lo_in == hi_in else f"{lo_in} to {hi_in} inches"
    hl_key = "".join(
        f'<span class="s{i}">{esc(short(names[sid]))} {dailies[sid]["slow_resid_in"].dropna().iloc[-1]:+.1f} in</span>'
        for i, sid in enumerate([h for h in HEADLINE if h in dailies], start=1))
    tiles = "\n".join(
        f'<div class="tile"><div class="name">{esc(r["name"])}</div>'
        f'<div class="big">{r["season_peak_ft_mhhw"]:.2f} ft</div>'
        f'<div class="sub">season peak above MHHW, {fmt_day(date.fromisoformat(r["season_peak_local"][:10]))}</div>'
        + (f'<div class="sub">now {r["latest_slow_resid_in"]:+.1f} in above the tide table (3-day mean)</div>'
           if r["latest_slow_resid_in"] is not None else "") + "</div>"
        for r in summary)
    panels = "\n".join(
        f'<div class="panel"><h3>{esc(names[s["id"]])}</h3>'
        f'<p class="meta">NOAA station {s["id"]}</p>'
        + station_svg(s["id"], names[s["id"]], dailies.get(s["id"]), d0, d1, ylo, yhi,
                      [r for r in records if r["station_id"] == s["id"]], args.demo)
        + "</div>" for s in stations)
    def check_row(c):
        mine = "—" if c["mine"] is None else "%.2f" % c["mine"]
        return (f'<tr><td>{esc(names.get(c["station_id"], c["station_id"]))}</td>'
                f'<td>{fmt_day(date.fromisoformat(c["date"]))}</td>'
                f'<td class="num">{float(c["height_ft_mhhw"]):.2f}</td><td class="num">{mine}</td>'
                f'<td>{esc(c["note"])}</td><td><a href="{esc(c["source_url"])}">NOAA</a></td></tr>')
    check_rows = "\n".join(check_row(c) for c in checks)
    banner = ('<div class="banner">Synthetic test data: these charts show made-up numbers '
              'for checking the layout. They are not observations.</div>') if args.demo else ""

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>El Niño Tide Watch</title>
<meta name="description" content="How far California's tide gauges are running above NOAA's tide predictions in the 2026/27 El Niño.">
<style>{CSS}</style></head>
<body><main>
<h1>{esc(TITLE)}</h1>
<p class="dek">How far California's tide gauges are running above NOAA's tide predictions, autumn 2026. Updated twice a day from NOAA's preliminary data.</p>
<p class="stamp">Built {built}. Data from {fmt_day(d0)} {d0.year} to {fmt_day(d1)} {d1.year} (Pacific time).</p>
{banner}
<p class="lead">The highest water this season was <strong>{top["season_peak_ft_mhhw"]:.2f} ft above MHHW</strong> at {esc(top["name"])}, on {fmt_day(date.fromisoformat(top["season_peak_local"][:10]))}. MHHW is the average height of each day's higher high tide, so anything above zero on these charts is higher than a typical high tide.</p>
<div class="tiles">{tiles}</div>

<h2>The sea is running {run_text} above the tide tables</h2>
<p>The tide tables predict the tide from the moon and sun alone. The gap between what the gauge records and what the table predicts is the residual. Its slow part, shown here, is mostly the El Niño sea-level anomaly: warm water and Kelvin waves raising the whole ocean surface for weeks at a time.</p>
<figure>{headline_svg(names, dailies, d0, d1, args.demo)}
{headline_svg(names, dailies, d0, d1, args.demo, narrow=True)}
<div class="key hl-key">{hl_key}</div>
<figcaption>Slow part of the residual at {esc(", ".join(head_names))}, in inches: observed minus predicted water level, averaged over a running three-day window. The filter removes most storm surge. It is a simple filter, not a physical attribution, so read the split as an estimate. Hover for daily values.</figcaption></figure>

<h2>Daily highest water at each gauge</h2>
<p>Each panel shows the day's highest observed water level against the highest level the tide table predicted. The shaded gap is the extra water. Dots mark NOAA's published records; hover a dot for its source note.</p>
<div class="key"><span class="k-obs">Highest observed</span><span class="k-pred">Highest predicted</span><span class="k-gap">Gap</span><span class="k-rec">Current NOAA record</span><span class="k-old">Earlier record</span></div>
<div class="grid-panels">{panels}</div>
<p class="stamp" style="margin-top:8px">Feet above MHHW, same scale in every panel. Hover a panel for daily values.</p>

<h2>Records, checked against this page's own numbers</h2>
<p>NOAA's published records next to the daily peak this page computes from the same gauges. A difference of a few hundredths of a foot is expected while the data are preliminary.</p>
<div class="table-wrap"><table>
<thead><tr><th>Station</th><th>Date</th><th class="num">NOAA, ft above MHHW</th><th class="num">This page, ft</th><th>Note</th><th>Source</th></tr></thead>
<tbody>{check_rows}</tbody></table></div>

<h2>Data and method</h2>
<p>Water levels and tide predictions come from the NOAA CO-OPS data API at 6-minute intervals, on the MHHW datum, in feet. Recent data are preliminary and NOAA revises them; this page re-downloads the last 45 days on every update. Daily values use Pacific local days, and the latest day may be incomplete.</p>
<p>Download the numbers: <a href="data/daily.csv">daily values</a> (one row per station and day) and <a href="data/summary.csv">station summary</a>.</p>

<footer>
<p><strong>Shows what the gauges record, not why it happened.</strong> Records and their dates come from NOAA's <a href="https://oceanservice.noaa.gov/news/nov26/california-record-water-levels.html">West Coast high tide flooding event</a> page. Everything inferred, such as the slow and surge split, is labelled as an estimate.</p>
<p>Data: NOAA National Ocean Service, Center for Operational Oceanographic Products and Services (CO-OPS). NOAA data are public-domain US government works. Page and code by {esc(AUTHOR)}.</p>
</footer>
</main></body></html>
"""
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    open(os.path.join(args.out, ".nojekyll"), "w").close()
    print(f"wrote {os.path.join(args.out, 'index.html')}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default=os.path.join(HERE, "data", "raw"))
    ap.add_argument("--out", default=os.path.join(HERE, "docs"))
    ap.add_argument("--demo", action="store_true", help="stamp every chart as synthetic test data")
    build(ap.parse_args())
