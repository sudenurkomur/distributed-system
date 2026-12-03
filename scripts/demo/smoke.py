"""Run a bounded, authenticated dashboard smoke test on the local lab."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from statistics import quantiles
from time import monotonic
from urllib.request import Request, urlopen

URL = "http://127.0.0.1:8080/api/v1/snapshot"


def request():
    auth = Request(URL, headers={"Authorization": "Bearer " + os.environ["DASHBOARD_TOKEN"]})
    start = monotonic()
    with urlopen(auth, timeout=5) as response:
        result = json.load(response)
    if len(result["devices"]) < 3 or result["station"]["current_kw"] > 30:
        raise ValueError("station invariant failed")
    return (monotonic() - start) * 1000


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=50, choices=range(2, 201), metavar="2..200")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 9), metavar="1..8")
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        samples = list(pool.map(lambda _: request(), range(args.requests)))
    cuts = quantiles(samples, n=100, method="inclusive")
    print(json.dumps({"successful_requests": len(samples), "rtt_ms": {
        f"p{p}": round(cuts[p - 1], 3) for p in (50, 95, 99)
    }}))
