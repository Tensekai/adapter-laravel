#!/usr/bin/env python3
"""Compare MySQL transport policies with Octane active in all Isekai arms."""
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
    ("GET", "/probe?bench=1", '{"identity":null,"scope":null,"cookie":null,"header":null,"boot":null,"autoload":null}'),
    ("GET", "/db/user", compact({"id": 42, "name": "Author 42"})),
    ("GET", "/db/search", compact([
        {"id": i, "title": f"Post {i}", "author": f"Author {(i-1)%100+1}"}
        for i in range(100, 125)
    ])),
    ("POST", "/db/crud", '{"ok":true}'),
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
                        SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR="1", SAKER_ISEKAI_OCTANE="1",
                        SAKER_COMPARE_OCTANE="1", OCTANE_SERVER="tensekai")
        if arm == "octane-native-pool":
            settings.update(pool)
        if arm == "octane-direct-persistent":
            settings["SAKER_FIXTURE_MYSQL_PDO_PERSISTENT"] = "1"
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

# The persistent PDO experiment exhausted MySQL connections in run 50237735900.
# Leave it out of the qualified comparison; a future diagnostic may opt in.
include_persistent = os.environ.get("OCTANE_BENCH_EXPERIMENTAL_PERSISTENT") == "1"
arms = ("octane-native-pool","octane-direct")
orders = ((0,1),(1,0),(0,1),(1,0))
if include_persistent:
    arms += ("octane-direct-persistent",)
    orders = ((0,1,2),(1,2,0),(2,0,1))
all_samples=[]
excluded={} if include_persistent else {
    "octane-direct-persistent": "Not rerun: HTTP errors under load and MySQL 1040 (too many connections) in GitHub Actions run 50237735900.",
}
(out/"pinning.json").write_text(json.dumps({"workers":workers,"service_cpus":service,"client_cpus":client,
                                           "available":cpus,"orders":orders},indent=2))
for block,order in enumerate(orders):
    for arm in (arms[i] for i in order):
        if arm in excluded:
            continue
        folder=out/f"{block}-{arm}"
        folder.mkdir()
        with start(arm,folder) as (port,pid):
            verify(port)
            for _ in range(8):
                who = "synthetic-octane-identity"
                identity=json.loads(call(port,"GET","/probe?bench=1",headers={"X-Fixture-Identity":who}))
                assert all(identity[name]==who for name in ("identity","scope","cookie","header")),identity
                call(port,*cases[0])
            try:
                for _ in range(24):
                    assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
            except AssertionError as failure:
                if arm != "octane-direct-persistent":
                    raise
                excluded[arm]=str(failure)
                print("LARAVEL_OCTANE_DB_MODE_NOT_QUALIFIED",compact(excluded),flush=True)
            if arm not in excluded:
                try:
                    for c in ((1,64) if block%2==0 else (64,1)):
                        for case in (cases if block%2==0 else cases[::-1]):
                            key=case[1].rsplit("/",1)[1].split("?",1)[0]
                            load(port,pid,c,case,1,folder/f"{c}-{key}-warm.txt",False)
                            row=load(port,pid,c,case,4,folder/f"{c}-{key}.txt",True)
                            row.update(block=block,arm=arm)
                            all_samples.append(row)
                            print("LARAVEL_MYSQL_SAMPLE",compact(row),flush=True)
                except InvalidLoadResponse as failure:
                    if arm != "octane-direct-persistent":
                        raise
                    excluded[arm]=str(failure)
                    print("LARAVEL_OCTANE_DB_MODE_NOT_QUALIFIED",compact(excluded),flush=True)
            if arm not in excluded:
                verify(port)
                try:
                    for _ in range(8):
                        assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
                except AssertionError as failure:
                    if arm != "octane-direct-persistent":
                        raise
                    excluded[arm]=str(failure)
                    print("LARAVEL_OCTANE_DB_MODE_NOT_QUALIFIED",compact(excluded),flush=True)
            assert call(port,"GET","/__tensei_drain")==b"drained"
        empty()
        log=(folder/"server.log").read_text()
        if arm=="octane-native-pool":
            m=re.search(r"MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true",log)
            assert m and int(m[2])>0 and int(m[3])>0 and int(m[4])==0,log[-4000:]
            assert re.search(r"MYSQL_NATIVE_PHYSICAL leases=[1-9]\d*",log),log[-4000:]
        else:
            assert "MYSQL_NATIVE_READY" not in log,log[-4000:]
        assert "LARAVEL_ISEKAI_OCTANE_BOOT 2.28.0" in log,log[-4000:]
        assert f"TENSEI_HTTP_DRAINED owners={workers}" in log,log[-4000:]
        (out/"samples.json").write_text(json.dumps([s for s in all_samples if s["arm"] not in excluded],indent=2))
        (out/"excluded.json").write_text(json.dumps(excluded,indent=2))
verified=[s for s in all_samples if s["arm"] not in excluded]
expected=sum(arm not in excluded for arm in arms)*len(cases)*2*len(orders)
assert len(verified)==expected
print("LARAVEL_OCTANE_MYSQL_TRANSPORT_OK",expected,flush=True)
