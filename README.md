# Quote Capacity Lab

How many downstream pricing slots does a quote service need for 32 concurrent clients? This experiment measures latency, successful throughput and load shedding together. A fast HTTP 503 can make a saturated service look deceptively responsive.

![Measured latency and rejection dashboard](examples/dashboard.svg)

## Reproduce the experiment

Use Linux, JDK 21, Python 3.10+ and ApacheBench (`ab`, in Ubuntu's `apache2-utils`). The program starts its own service on a random loopback port. It accepts no external target.

```bash
python3 -m unittest discover -s tests
python3 bench.py
python3 bench.py --gate 32
python3 bench.py --delay-ms 40 --timeout-ms 60 --requests 400
```

Each run prints a new directory under `runs/`. Open `dashboard.svg` locally, or inspect `results.json`, raw ApacheBench timings and the metrics before and after each stage. Regenerate the example with `python3 report.py examples/results.json`. The optional gate exits unsuccessfully if no tested pool passes at the specified client count. CI checks measurement consistency without imposing timing thresholds on shared runners.

## Test design

```text
ApacheBench  ── HTTP ──► Java virtual thread per request
                              │
                              ├── /metrics   counters, occupancy, histogram
                              └── /quote     fair semaphore
                                               ├── slot granted → 20 ms simulated pricing → 200
                                               └── 60 ms wait expires → 503
```

* Test 4 and 12 slots. Warm each JVM with 80 requests, then run 400 requests at each of 4, 12 and 32 concurrent clients.
* Compute nearest-rank percentiles from client total times for **all** responses. Divide HTTP 200s by wall time for successful throughput. Require p95 at most 80 ms and at most 1% rejected requests.
* Reconcile ApacheBench response totals and non-2xx counts with server counter deltas. Abort on transport failures or inconsistent samples. Variable response lengths are expected for rejections.
* The server histogram measures queueing and simulated pricing in seconds. It excludes network transfer. Client timing includes connection setup and response transfer.

## Sizing decision

In the [sample run](examples/results.json), four slots handled 12 clients at 194 successful requests/s. With 32 clients, ApacheBench reported 433.7 responses/s, but 226 of 400 were rejections. Successful throughput fell to 188.7/s. The four-slot model predicts a ceiling near 4 / 0.020 = 200 successes/s before overhead.

Twelve slots passed at 32 clients with p95 of 66 ms, 550.2 successful requests/s and zero rejections. **Choose twelve for the next staging test** if the downstream system can accept that concurrency. Intermediate sizes remain untested. Keep the admission timeout and back out the change if downstream saturation or timeouts rise.

This is a local, closed-loop test with fixed service time and a synthetic EUR/USD quote. Slowing responses also slow new arrivals. Repeat with production-like arrival rates, service-time variation, warm-up and long soaks before using the numbers for hardware purchases.

## Monitoring exercise

Run a longer-lived instance for manual inspection. Arguments are slot count, simulated pricing time in ms and maximum waiting time in ms. The first printed line is the port.

```bash
javac --release 21 -d build src/QuoteService.java
java -cp build QuoteService 4 20 60
```

Point a local Prometheus scrape target at the printed loopback port and `/metrics`. These panels are useful under sustained traffic.

| Panel | PromQL |
|---|---|
| Successful quotes per second | `sum(rate(quote_requests_total{code="200"}[1m]))` |
| Rejected fraction | `sum(rate(quote_requests_total{code="503"}[1m])) / sum(rate(quote_requests_total[1m]))` |
| Busy slots | `quote_inflight` |
| Server p95 in seconds | `histogram_quantile(0.95, sum by (le) (rate(quote_duration_seconds_bucket[1m])))` |

Read rejections alongside latency. During idle windows the fraction can be undefined. The histogram estimate depends on bucket width. The dashboard above uses the raw client samples instead.
