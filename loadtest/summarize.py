"""Summarize a Locust step-load run per stage.

    python loadtest/summarize.py loadtest/results/<run>_stats_history.csv

Prints a Markdown table: for each user count, requests per second and the 50th,
95th and 99th percentile response times (ms), plus the failure rate. Locust's
history rows hold percentiles over a sliding window of the last ~10 seconds; the
first 20 seconds of each stage (ramp-up) are skipped and the rest averaged.
"""

import csv
import statistics
import sys
from collections import defaultdict


def main(path: str) -> None:
    rows = [r for r in csv.DictReader(open(path, newline="")) if r["Name"] == "Aggregated"]
    by_stage: dict[int, list[dict]] = defaultdict(list)
    stage_start: dict[int, float] = {}
    for r in rows:
        users, ts = int(r["User Count"]), float(r["Timestamp"])
        if users == 0:
            continue
        stage_start.setdefault(users, ts)
        if ts - stage_start[users] >= 20:
            by_stage[users].append(r)

    def num(r: dict, key: str) -> float:
        try:
            return float(r[key])
        except (ValueError, KeyError):
            return float("nan")

    print("| Users | Requests/s | p50 ms | p95 ms | p99 ms | Failures |")
    print("|------:|-----------:|-------:|-------:|-------:|---------:|")
    for users in sorted(by_stage):
        rs = by_stage[users]
        rps = statistics.mean(num(r, "Requests/s") for r in rs)
        fps = statistics.mean(num(r, "Failures/s") for r in rs)
        p = {k: statistics.median(num(r, k) for r in rs) for k in ("50%", "95%", "99%")}
        fail = f"{100 * fps / rps:.1f}%" if rps else "-"
        print(f"| {users} | {rps:.1f} | {p['50%']:.0f} | {p['95%']:.0f} | {p['99%']:.0f} | {fail} |")


if __name__ == "__main__":
    main(sys.argv[1])
