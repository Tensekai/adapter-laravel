#!/usr/bin/env python3
"""Time MySQL protocol phases in the verified Laravel Isekai pool."""
import contextlib
import http.client
import json
import os
import pathlib
import re
import socket
import subprocess as sp
import sys
import time

binary, candidate, out = (
    pathlib.Path(p).resolve() for p in sys.argv[1:]
)
if os.environ.get("GITHUB_ACTIONS") != "true":
    raise SystemExit("Disposable GitHub Actions fixture only")
out.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(pathlib.Path.cwd() / "experiments/isekai-memory"))
from service_metrics import snapshot, delta

def compact(row):
    return json.dumps(row, separators=(",", ":"), ensure_ascii=True)

cases = [
    ("GET", "/db/connect", '{"ok":true}'),
    ("GET", "/db/user-raw", compact({"id": 42, "name": "Author 42"})),
    ("GET", "/db/user", compact({"id": 42, "name": "Author 42"})),
]
workers = 4
cpus = sorted(os.sched_getaffinity(0))
assert len(cpus) >= workers, cpus
service = ",".join(map(str, cpus[:workers]))
client = ",".join(map(str, cpus[workers:workers*2] or cpus[:workers]))
fixture = (pathlib.Path(__file__).parent / "packaged-laravel-mysql-fixture.php").resolve()
wrk_script = (pathlib.Path.cwd() / "benchmark-preflight/scripts/wrk.lua").resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(("TENSEI_", "PHRUNNER_PROXY_", "PHRUNNER_NATIVE_", "SAKER_", "OCTANE_"))}
env.update(
    PHP_INI_SCAN_DIR="", USE_ZEND_ALLOC="1", APP_ENV="testing", APP_DEBUG="false",
    APP_KEY="base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", SESSION_DRIVER="array",
    CACHE_STORE="array", LOG_CHANNEL="stderr", SAKER_FIXTURE_DB="1", SAKER_FIXTURE_LOCAL_APP="1"
)
pool = dict(PHRUNNER_NATIVE_MYSQL="1", PHRUNNER_NATIVE_BATCH_RESET="1", PHRUNNER_NATIVE_PHYSICAL="1",
            PHRUNNER_NATIVE_MYSQL_POLL_READ="1", PHRUNNER_PROXY_UPSTREAM="127.0.0.1:13306",
            PHRUNNER_PROXY_USER="phrunner_ci", PHRUNNER_PROXY_DB="phrunner_ci",
            PHRUNNER_PROXY_PASSWORD=env["PHRUNNER_BENCH_PASSWORD"],
            PHRUNNER_PROXY_UPSTREAM_PASSWORD=env["PHRUNNER_BENCH_PASSWORD"], PHRUNNER_PROXY_MAX="8")

def cmd(*args, timeout=60):
    return sp.check_output(args, text=True, timeout=timeout)

def call(port, method, path, expect=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
    try:
        c.request(method, path, headers={"Accept": "application/json", **(headers or {})})
        r = c.getresponse()
        body = r.read()
        assert r.status == 200, (method, path, r.status, body[:250])
        if expect is not None:
            assert body == expect.encode(), (method, path, body[:250])
        return body
    finally:
        c.close()

def verify(port):
    for method, path, expect in cases:
        call(port, method, path, expect)
    assert json.loads(call(port, "POST", "/__db_rollback"))["rollback"] is True
    jit = json.loads(call(port, "GET", "/__jit"))
    assert jit["opcache"] and jit["jit"]["on"] and jit["jit"]["kind"] == 5, jit
    return jit

def empty():
    cmdline = ("docker", "exec", "saker-fixture-mysql", "mysql", "-N", "-B", "-h127.0.0.1", "-P13306",
               "-uphrunner_ci", "-p"+env["PHRUNNER_BENCH_PASSWORD"], "phrunner_ci",
               "-e", "SELECT COUNT(*) FROM phrunner_bench_writes")
    assert cmd(*cmdline).strip() == "0", "Residual CRUD rows"

@contextlib.contextmanager
def start(arm, folder):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    ini = folder / "php.ini"
    ini.write_text(
        "opcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\n"
        "opcache.file_update_protection=0\nopcache.memory_consumption=128\nopcache.jit=tracing\n"
        "opcache.jit_buffer_size=128M\nmax_execution_time=0\nmax_input_time=-1\n"
        "realpath_cache_size=0\nvariables_order=GPCS\nmemory_limit=128M\ndisplay_errors=0\nlog_errors=1\n"
    )
    process = None
    settings = env.copy()
    log = folder / "server.log"
    try:
        settings.update(TENSEI_BOOTSTRAP=str(fixture), TENSEI_APP=str(candidate),
                        TENSEI_RESET_MODE="tracked-verified", TENSEI_TRACKED_EPOCH="128",
                        TENSEI_SCAN_VEC="128", TENSEI_NATIVE_PREFIX="all", TENSEI_MAP_COPY="block256",
                        SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR="1")
        settings.update(pool)
        settings["PHRUNNER_PROXY_PROFILE"] = "1"
        if arm == "sync-reset":
            settings["PHRUNNER_NATIVE_MYSQL_SYNC_RESET"] = "1"
        if arm == "tokio-read":
            settings["PHRUNNER_NATIVE_MYSQL_POLL_READ"] = "0"
        args = [str(binary),str(port),str(ini),str(workers)]
        with log.open("wb") as fd:
            process = sp.Popen(["taskset","-c",service,*args],cwd=candidate,env=settings,
                                 stdout=fd,stderr=sp.STDOUT)
        pid=process.pid
        until=time.monotonic()+90
        while True:
            if process is not None and process.poll() is not None:
                raise RuntimeError(f"{arm} exited: {log.read_text()[-4000:]}")
            try:
                with socket.create_connection(("127.0.0.1",port),.3):
                    break
            except OSError:
                if time.monotonic()>until:
                    raise RuntimeError(f"{arm} not ready")
                time.sleep(.2)
        yield port, pid
    finally:
        if process is not None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=35)
                except sp.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
            if sys.exc_info()[0] is None:
                assert process.returncode == 0, log.read_text()[-4000:]

class InvalidLoadResponse(AssertionError):
    pass

def load(port, pid, c, case, seconds, log, measured):
    method,path,want=case
    before_db = mysql_stats() if measured else None
    before=snapshot(pid) if measured else None
    raw=cmd("taskset","-c",client,"wrk","-t"+str(min(c,4)),"-c"+str(c),"-d"+str(seconds)+"s",
            "--timeout","12s","--latency","-s",str(wrk_script),f"http://127.0.0.1:{port}{path}",
            "--",method,want,timeout=seconds+35)
    log.write_text(raw)
    m=re.search(r"BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)",raw)
    assert m, raw
    n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups())
    assert n>0 and checked==n and elapsed>0, raw
    if bad or "Socket errors:" in raw or "Non-2xx or 3xx responses:" in raw:
        raise InvalidLoadResponse(f"{method} {path} concurrency={c}: {bad}/{n} invalid responses (see {log.name})\n{raw}")
    if measured:
        after=snapshot(pid)
        metrics=dict(delta(before,after,n),accounting="proc-tree")
        assert metrics["cpu_us_per_response"]>0, metrics
        after_db = mysql_stats()
        metrics["mysql_new_connections"] = after_db["Connections"] - before_db["Connections"] - 1
        assert metrics["mysql_new_connections"] >= 0, metrics
        for counter in ("Com_reset_connection", "Com_change_user"):
            if counter in before_db and counter in after_db:
                metrics[counter] = after_db[counter] - before_db[counter]
        return dict(path=path,c=c,requests=n,elapsed_us=elapsed,rps=n*1e6/elapsed,
                    p50_ms=p50/1000,p95_ms=p95/1000,p99_ms=p99/1000,**metrics)

def mysql_stats():
    rows=cmd("docker","exec","saker-fixture-mysql","mysql","-N","-B","-h127.0.0.1","-P13306",
             "-uphrunner_ci","-p"+env["PHRUNNER_BENCH_PASSWORD"],"phrunner_ci","-e",
             "SHOW GLOBAL STATUS WHERE Variable_name IN ('Connections','Com_reset_connection','Com_change_user')")
    stats={name:int(value) for name,value in map(str.split,rows.splitlines())}
    assert "Connections" in stats, stats
    return stats

# Fresh gateway per workload and arm, so native phase totals do not mix routes.
arms = ("baseline", "sync-reset", "tokio-read")
orders = ((0,1,2),(1,2,0),(2,0,1))
samples=[]
profiles=[]
(out/"pinning.json").write_text(json.dumps({"workers":workers,"service_cpus":service,
                                           "client_cpus":client,"orders":orders},indent=2))
for index, case in enumerate(cases):
    case_key=case[1].rsplit("/",1)[1]
    for number in orders[index]:
        arm=arms[number]
        folder=out/f"{case_key}-{arm}"
        folder.mkdir()
        with start(arm,folder) as (port,pid):
            call(port,*case)
            assert json.loads(call(port,"POST","/__db_rollback"))["rollback"] is True
            jit=json.loads(call(port,"GET","/__jit"))
            assert jit["opcache"] and jit["jit"]["on"] and jit["jit"]["kind"]==5, jit
            for _ in range(8):
                assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
            for c in (1,64):
                load(port,pid,c,case,2,folder/f"{c}-warm.txt",False)
                for repetition in range(2):
                    row=load(port,pid,c,case,5,folder/f"{c}-{repetition}.txt",True)
                    row.update(arm=arm,repetition=repetition)
                    assert row["mysql_new_connections"]==0,row
                    samples.append(row)
                    print("LARAVEL_MYSQL_PROFILE_SAMPLE",compact(row),flush=True)
            call(port,*case)
            assert json.loads(call(port,"POST","/__db_rollback"))["rollback"] is True
            assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
            assert call(port,"GET","/__tensei_drain")==b"drained"
        empty()
        log=(folder/"server.log").read_text()
        m=re.search(r"MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true",log)
        assert m and int(m[2])>0 and int(m[3])>0 and int(m[4])==0,log[-4000:]
        assert re.search(r"MYSQL_NATIVE_PHYSICAL leases=[1-9]\d*",log),log[-4000:]
        assert f"TENSEI_HTTP_DRAINED owners={workers}" in log,log[-4000:]
        assert f"MYSQL_NATIVE_READ_PATH poll={'false' if arm=='tokio-read' else 'true'}" in log
        assert f"MYSQL_NATIVE_RESET_PATH sync={'true' if arm=='sync-reset' else 'false'}" in log
        phases={name:dict(count=int(n),total_ms=float(total),mean_us=float(mean))
                for name,n,total,mean in re.findall(
                    r"MYSQL_PROXY_PROFILE phase=(\w+) count=(\d+) total_ms=([0-9.]+) mean_us=([0-9.]+)",log)}
        assert {"checkout","session","reset_batch"} <= set(phases),phases
        acq=re.search(r"MYSQL_NATIVE_ACQUISITION ready=(\d+) slow=(\d+) batch_resets=(\d+)",log)
        assert acq,log[-4000:]
        summary=dict(arm=arm,path=case[1],phases=phases,ready=int(acq[1]),slow=int(acq[2]),batch_resets=int(acq[3]))
        print("LARAVEL_MYSQL_PHASES",compact(summary),flush=True)
        profiles.append(summary)
        (out/"samples.json").write_text(json.dumps(samples,indent=2))
        (out/"phases.json").write_text(json.dumps(profiles,indent=2))
assert len(samples)==36 and len(profiles)==9
print("LARAVEL_MYSQL_PHASE_PROFILE_OK",len(samples),len(profiles),flush=True)
