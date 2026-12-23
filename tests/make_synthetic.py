#!/usr/bin/env python3
"""Write SYNTHETIC tide files in NOAA CO-OPS CSV format, for testing build.py offline.

The numbers are made up: a five-constituent tide plus a smooth anomaly, a few storm
bumps and noise. Build with --demo so every chart is stamped as synthetic.

Usage:  python3 tests/make_synthetic.py --out /tmp/tw_raw [--end 2026-12-09]
"""
import argparse
import csv
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
# period (hours), amplitude (ft): M2, S2, N2, K1, O1
CONSTITUENTS = [(12.4206, 1.7), (12.0, 0.45), (12.6583, 0.35), (23.9345, 1.1), (25.8193, 0.7)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--end", default="2026-12-09")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    with open(os.path.join(HERE, "..", "stations.csv"), newline="") as f:
        stations = list(csv.DictReader(f))

    t = pd.date_range("2026-09-01", args.end, freq="6min", tz="UTC", inclusive="left")
    hours = (t - t[0]).total_seconds().to_numpy() / 3600
    days = hours / 24

    for i, s in enumerate(stations):
        rng = np.random.default_rng(i)
        tide = sum(a * np.cos(2 * np.pi * hours / p + rng.uniform(0, 2 * np.pi)) for p, a in CONSTITUENTS)
        pred = tide - 2.6
        north = i / max(1, len(stations) - 1)          # 0 = south, 1 = north
        anomaly = (0.08 + 0.9 * (1 - 0.4 * north) / (1 + np.exp(-(days - 45) / 6))
                   + 0.1 * np.sin(2 * np.pi * days / 28))
        storm = (0.15 + 0.35 * north) * np.exp(-0.5 * ((days - 85.5) / 0.8) ** 2)
        obs = pred + anomaly + storm + rng.normal(0, 0.03, len(t))

        frame = pd.DataFrame({"pred": pred, "obs": obs}, index=t)
        for month, chunk in frame.groupby(frame.index.strftime("%Y%m")):
            stamp = chunk.index.strftime("%Y-%m-%d %H:%M")
            with open(os.path.join(args.out, f"{s['id']}_water_level_{month}.csv"), "w") as f:
                f.write("Date Time, Water Level, Sigma, O or I (for verified), F, R, L, Quality\n")
                for ts, v in zip(stamp, chunk["obs"]):
                    f.write(f"{ts},{v:.3f},0.010,0,0,0,0,p\n")
            with open(os.path.join(args.out, f"{s['id']}_predictions_{month}.csv"), "w") as f:
                f.write("Date Time, Prediction\n")
                for ts, v in zip(stamp, chunk["pred"]):
                    f.write(f"{ts},{v:.3f}\n")
    print(f"wrote synthetic files for {len(stations)} stations to {args.out}")


if __name__ == "__main__":
    main()
