#!/usr/bin/env python3
"""Local HTTP/1.1 workload: stop issuing on time and drain in-flight requests."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import math
import sys
import threading
import time

port, concurrency, seconds = map(int, sys.argv[1:4])
method, path, expected = sys.argv[4:]
expected = expected.encode()
assert 0 < port < 65536 and 1 <= concurrency <= 64 and 1 <= seconds <= 60
assert method in ("GET", "POST") and (path.startswith("/db/") or path.startswith("/__classic_") or path == "/probe?bench=1")
assert ":" not in path
start = None
cutoff = None

def start_timer():
    global start, cutoff
    start = time.perf_counter_ns()
    cutoff = start + seconds * 1_000_000_000

barrier = threading.Barrier(concurrency, action=start_timer)
halt = threading.Event()

def run_connection():
    samples = []
    conn = HTTPConnection("127.0.0.1", port, timeout=12)
    try:
        barrier.wait(timeout=20)
        while not halt.is_set():
            t0 = time.perf_counter_ns()
            if t0 >= cutoff:
                break
            conn.request(method, path, body=b"" if method == "POST" else None,
                         headers={"Accept": "application/json"})
            resp = conn.getresponse()
            body = resp.read()
            assert resp.status == 200 and body == expected, (resp.status, body[:120])
            samples.append((time.perf_counter_ns() - t0)//1000)
        assert samples, "Connection produced no checked responses"
        return samples
    except BaseException:
        halt.set()
        raise
    finally:
        conn.close()

with ThreadPoolExecutor(max_workers=concurrency) as workers:
    pending = [workers.submit(run_connection) for _ in range(concurrency)]
    samples = sorted(ms for future in pending for ms in future.result())
elapsed = (time.perf_counter_ns() - start)//1000
def percentile(p):
    return samples[max(0, math.ceil(p*len(samples))-1)]
print("BENCH_LOAD_CLIENT drained-http/1.1")
print(f"BENCH_METRIC requests={len(samples)} checked={len(samples)} bad=0 duration_us={elapsed} "
      f"p50_us={percentile(.5)} p95_us={percentile(.95)} p99_us={percentile(.99)}")
