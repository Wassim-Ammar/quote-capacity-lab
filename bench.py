"""Run a bounded, local-only matrix. Keep the raw client timings for audit."""
from contextlib import contextmanager
from pathlib import Path
from urllib.request import build_opener, ProxyHandler
import argparse
import csv
import json
import math
import os
import re
import subprocess
import tempfile

from report import render

ROOT = Path(__file__).resolve().parent
CLIENT = build_opener(ProxyHandler({}))


def percentile(samples, p):
    return sorted(samples)[math.ceil(len(samples) * p / 100) - 1]


def counters(url, target):
    with CLIENT.open(url + "/metrics", timeout=3) as reply:
        raw = reply.read().decode()
    target.write_text(raw)
    return {int(code): int(n) for code, n in
            re.findall(r'quote_requests_total\{code="(\d+)"\} (\d+)', raw)}


@contextmanager
def service(slots, delay, timeout):
    cmd = ["java", "-Xmx128m", "-cp", "build", "QuoteService", str(slots), str(delay), str(timeout)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
    try:
        port = int(proc.stdout.readline())
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def load(url, concurrency, requests, path):
    args = ["ab", "-q", "-l", "-s", "5", "-c", str(concurrency), "-n", str(requests),
            "-g", str(path), url + "/quote"]
    return subprocess.check_output(args, text=True, timeout=120, env={**os.environ, "LC_ALL": "C"})


def evaluate(slots, clients, timings, elapsed, rejected, budget):
    p95 = percentile(timings, 95)
    errors = 100 * rejected / len(timings)
    return dict(slots=slots, clients=clients, requests=len(timings), rejected=rejected,
                p50=percentile(timings, 50), p95=p95, p99=percentile(timings, 99),
                goodput=round((len(timings) - rejected) / elapsed, 1),
                passed=p95 <= budget["p95_ms"] and errors <= budget["error_pct"])


def measure(url, folder, slots, clients, requests, budget):
    folder.mkdir()
    before = counters(url, folder / "before.txt")
    log = load(url, clients, requests, folder / "requests.tsv")
    (folder / "ab.txt").write_text(log)
    after = counters(url, folder / "after.txt")
    elapsed = float(re.search(r'Time taken for tests:\s+([\d.]+)', log)[1])
    with (folder / "requests.tsv").open() as handle:
        rows = csv.DictReader(handle, delimiter="\t")
        timings = [int(row["ttime"]) for row in rows]
    failures = int(re.search(r'Failed requests:\s+(\d+)', log)[1])
    count = sum(after.values()) - sum(before.values())
    rejected = after[503] - before[503]
    non2xx = re.search(r'Non-2xx responses:\s+(\d+)', log)
    if (failures or count != requests or len(timings) != requests
            or rejected != (int(non2xx[1]) if non2xx else 0)):
        raise RuntimeError(f"Client/server mismatch or transport error. Inspect {folder}")
    return evaluate(slots, clients, timings, elapsed, rejected, budget)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=400)
    parser.add_argument("--delay-ms", type=int, default=20)
    parser.add_argument("--timeout-ms", type=int, default=60)
    parser.add_argument("--gate", type=int, help="Require a passing tested configuration at this concurrency")
    args = parser.parse_args()
    if not (32 <= args.requests <= 2000 and 1 <= args.delay_ms <= 100 and 0 <= args.timeout_ms <= 500):
        parser.error("Use 32–2000 requests, 1–100 ms delay and 0–500 ms timeout")
    os.chdir(ROOT)
    subprocess.run(["javac", "--release", "21", "-d", "build", "src/QuoteService.java"], check=True)
    Path("runs").mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(dir="runs"))
    print(out, flush=True)
    budget = dict(p95_ms=80, error_pct=1)
    data = dict(budget=budget, delay_ms=args.delay_ms, timeout_ms=args.timeout_ms, results=[])
    for slots in [4, 12]:
        with service(slots, args.delay_ms, args.timeout_ms) as url:
            load(url, 4, 80, out / f"warm-{slots}.tsv")
            for clients in [4, 12, 32]:
                row = measure(url, out / f"{slots}-{clients}", slots, clients, args.requests, budget)
                print(row, flush=True)
                data["results"].append(row)
    (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")
    render(data, out)
    if args.gate is not None and not any(r["clients"] == args.gate and r["passed"] for r in data["results"]):
        raise SystemExit("No passing configuration at the requested load")


if __name__ == "__main__":
    main()
