#!/usr/bin/env python3
"""Same-host MySQL comparison: verified Octane Isekai and matched Classic controls."""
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

binary, candidate, classic_app, franken, out = (
    pathlib.Path(p).resolve() for p in sys.argv[1:]
)
if os.environ.get("GITHUB_ACTIONS") != "true":
    raise SystemExit("Disposable GitHub Actions fixture only")
training = os.environ.get("TENSEI_SQL_TRAIN") == "1"
assert binary.name == "tensei-http-probe" and binary.is_file(), binary
assert candidate != classic_app
if not training:
    assert len({candidate, classic_app, franken}) == 3
for app in (candidate, classic_app) if training else (candidate, classic_app, franken):
    assert (app / "vendor/autoload.php").is_file(), app
out.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(pathlib.Path.cwd() / "experiments/isekai-memory"))
from service_metrics import snapshot, delta

def compact(row):
    return json.dumps(row, separators=(",", ":"), ensure_ascii=True)

cases = [
    ("GET", "/probe?bench=1", '{"identity":null,"scope":null,"cookie":null,"header":null,"boot":null,"autoload":null}'),
    ("GET", "/db/connect", '{"ok":true}'),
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
load_driver = pathlib.Path(__file__).with_name("drained-http-load.py").resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(("TENSEI_", "PHRUNNER_PROXY_", "PHRUNNER_NATIVE_", "PHRUNNER_PG_POOL_", "PHRUNNER_MYSQL_POOL_", "PHRUNNER_DB_POOL_", "SAKER_", "OCTANE_"))}
env.update(
    PHP_INI_SCAN_DIR="", USE_ZEND_ALLOC="1", APP_ENV="testing", APP_DEBUG="false",
    APP_KEY="base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", SESSION_DRIVER="array",
    CACHE_STORE="array", LOG_CHANNEL="stderr", APP_RUNNING_IN_CONSOLE="false", SAKER_FIXTURE_DB="1", SAKER_FIXTURE_LOCAL_APP="1"
)
forward = ("GITHUB_ACTIONS", "APP_ENV", "APP_RUNNING_IN_CONSOLE", "APP_DEBUG", "APP_KEY", "SESSION_DRIVER", "CACHE_STORE",
           "LOG_CHANNEL", "SAKER_FIXTURE_DB", "SAKER_FIXTURE_LOCAL_APP", "PHRUNNER_BENCH_DSN",
           "PHRUNNER_BENCH_USER", "PHRUNNER_BENCH_PASSWORD", "PHRUNNER_BENCH_SEED", "PHRUNNER_BENCH_PERSISTENT")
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
        "opcache.file_update_protection=0\nopcache.force_restart_timeout=0\nopcache.memory_consumption=128\nopcache.jit=tracing\n"
        "opcache.jit_buffer_size=128M\nmax_execution_time=0\nmax_input_time=-1\n"
        "realpath_cache_size=0\nvariables_order=GPCS\nmemory_limit=128M\ndisplay_errors=0\nlog_errors=1\n"
    )
    process = None
    docker = arm in ("franken-octane", "franken-classic", "nginx-fpm")
    name = "tensekai-mysql-probe-reference"
    settings = env.copy()
    log = folder / "server.log"
    try:
        if docker:
            if arm == "nginx-fpm":
                cfg = folder / "nginx.conf"
                template = (pathlib.Path.cwd() / "benchmark-preflight/docker/nginx.conf").read_text()
                assert template.count("127.0.0.1:18080") == 1
                cfg.write_text(template.replace("127.0.0.1:18080", f"127.0.0.1:{port}"))
                # The reference image defaults to eight children; match the four
                # PHP owners/workers used by the other arms.
                fpm = folder / "fpm.conf"
                fpm_template = (pathlib.Path.cwd() / "benchmark-preflight/docker/fpm.conf").read_text()
                assert fpm_template.count("pm.max_children = 8") == 1
                fpm.write_text(fpm_template.replace("pm.max_children = 8", f"pm.max_children = {workers}"))
                mount, image, app, extra = "/etc/nginx/nginx.conf", "tensekai-laravel-fpm", classic_app, ()
            else:
                cfg = folder / "Caddyfile"
                octane = arm == "franken-octane"
                threads = " num_threads 1\n max_threads 5\n" if octane else " num_threads 4\n max_threads 4\n"
                worker = " worker /app/public/index.php 4\n" if octane else ""
                cfg.write_text(
                    "{\n auto_https off\n admin off\n frankenphp {\n" + threads + worker + " }\n}\n"
                    f"http://127.0.0.1:{port} {{\n root * /app/public\n php_server\n}}\n"
                )
                mount, image = "/etc/caddy/Caddyfile", "saker-competitive-franken"
                app, extra = (franken if octane else classic_app), ()
                if octane:
                    settings.update(SAKER_COMPARE_OCTANE="1", SAKER_FIXTURE_LOCAL_APP="0",
                                    APP_BASE_PATH="/app", MAX_REQUESTS="10000000", OCTANE_SERVER="frankenphp")
                    extra = ("SAKER_COMPARE_OCTANE", "APP_BASE_PATH", "MAX_REQUESTS", "OCTANE_SERVER")
                else:
                    settings.update(SAKER_COMPARE_OCTANE="0")
                    extra = ("SAKER_COMPARE_OCTANE",)
            args = ["docker","run","-d","--name",name,"--network","host","--cpuset-cpus="+service,
                    "-v",f"{app}:/app","-v",f"{cfg}:{mount}:ro",
                    "-v",f"{ini}:/usr/local/etc/php/conf.d/zzzz-tensekai.ini:ro"]
            if arm == "nginx-fpm":
                args += ["-v", f"{fpm}:/usr/local/etc/php-fpm.d/zzzz-benchmark.conf:ro"]
            for k in (*forward,*extra):
                args += ["-e", f"{k}={settings[k]}"]
            cmd(*args,image)
            pid=None
        else:
            assert arm in ("probe-classic", "isekai-octane"), arm
            # Both probe modes execute this file directly, never public/index.php.
            cwd = candidate if arm == "isekai-octane" else classic_app
            settings.update(TENSEI_BOOTSTRAP=str(fixture), TENSEI_APP=str(cwd))
            if arm == "isekai-octane":
                settings.update(pool)
                settings.update(TENSEI_RESET_MODE="tracked-verified", TENSEI_TRACKED_EPOCH="128",
                                TENSEI_SCAN_VEC="128", SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR="1",
                                TENSEI_NATIVE_PREFIX="all", TENSEI_MAP_COPY="block256",
                                SAKER_ISEKAI_OCTANE="1", SAKER_COMPARE_OCTANE="1", OCTANE_SERVER="tensekai")
            else:
                # Fresh application and ordinary direct PDO per request.
                settings.update(TENSEI_RESET_MODE="disposable")
            args = [str(binary),str(port),str(ini),str(workers)]
            with log.open("wb") as fd:
                process = sp.Popen(["taskset","-c",service,*args],cwd=cwd,env=settings,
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
        if docker:
            sp.run(["docker","stop","-t","15",name],capture_output=True,timeout=30)
            p=sp.run(["docker","logs",name],capture_output=True,text=True,timeout=30)
            log.write_text(p.stdout+p.stderr)
            sp.run(["docker","rm","-f",name],capture_output=True,timeout=30)
        elif process is not None:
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

def measure_service(pid):
    if pid is not None:
        return snapshot(pid)
    raw=cmd("curl","-fsS","--max-time","10","--unix-socket","/var/run/docker.sock",
            "http://localhost/containers/tensekai-mysql-probe-reference/stats?stream=false&one-shot=true")
    stats=json.loads(raw)
    return {"cpu_ns": stats["cpu_stats"]["cpu_usage"]["total_usage"],
            "cgroup_memory_kib": stats["memory_stats"]["usage"]/1024}

def load(port, pid, c, case, seconds, log, measured):
    method,path,want=case
    before_db = mysql_connections() if measured else None
    before=measure_service(pid) if measured else None
    raw=cmd("taskset","-c",client,sys.executable,str(load_driver),str(port),str(c),str(seconds),
            method,path,want,timeout=seconds+35)
    log.write_text(raw)
    m=re.search(r"BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)",raw)
    assert m and "Socket errors:" not in raw and "Non-2xx or 3xx responses:" not in raw, raw
    n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups())
    assert n>0 and checked==n and bad==0 and elapsed>0, raw
    if measured:
        after=measure_service(pid)
        if pid is None:
            metrics=dict(cpu_us_per_response=(after["cpu_ns"]-before["cpu_ns"])/n/1000,
                         cgroup_memory_kib=after["cgroup_memory_kib"], accounting="docker-cgroup")
        else:
            metrics=dict(delta(before,after,n),accounting="proc-tree")
        assert metrics["cpu_us_per_response"]>0, metrics
        metrics["mysql_new_connections"] = mysql_connections() - before_db - 1
        return dict(path=path,c=c,requests=n,elapsed_us=elapsed,rps=n*1e6/elapsed,
                    p50_ms=p50/1000,p95_ms=p95/1000,p99_ms=p99/1000,**metrics)

def mysql_connections():
    rows=cmd("docker","exec","saker-fixture-mysql","mysql","-N","-B","-h127.0.0.1","-P13306",
             "-uphrunner_ci","-p"+env["PHRUNNER_BENCH_PASSWORD"],"phrunner_ci",
             "-e","SHOW GLOBAL STATUS LIKE 'Connections'").split()
    assert len(rows)==2 and rows[0]=="Connections",rows
    return int(rows[1])

arms = ("probe-classic","nginx-fpm","isekai-octane","franken-octane","franken-classic")
orders = ((0,2),) if training else ((0,1,4,2,3),(3,2,4,1,0))
all_samples=[]
(out/"pinning.json").write_text(json.dumps({"workers":workers,"service_cpus":service,"client_cpus":client,
                                           "available":cpus,"orders":orders},indent=2))
for block,order in enumerate(orders):
    if os.environ.get("MYSQL_SCREEN_SMOKE")=="1" and block>0:
        break
    for arm in (arms[i] for i in order):
        folder=out/f"{block}-{arm}"
        folder.mkdir()
        with start(arm,folder) as (port,pid):
            verify(port)
            if arm == "isekai-octane":
                for step in range(12):
                    who = ("synthetic-octane-alpha", "synthetic-octane-beta")[step%2]
                    identity = json.loads(call(port, "GET", "/probe?bench=1", headers={"X-Fixture-Identity": who}))
                    assert all(identity[name] == who for name in ("identity", "scope", "cookie", "header")), identity
                    call(port, *cases[0])
                for _ in range(8):
                    assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
            for c in ((1,64) if block%2==0 else (64,1)):
                for case in (cases if block%2==0 else cases[::-1]):
                    key=case[1].rsplit("/",1)[1].split("?",1)[0]
                    load(port,pid,c,case,1,folder/f"{c}-{key}-warm.txt",False)
                    row=load(port,pid,c,case,2 if training else 4,folder/f"{c}-{key}.txt",True)
                    row.update(block=block,arm=arm)
                    all_samples.append(row)
                    print("LARAVEL_MYSQL_SAMPLE",compact(row),flush=True)
            verify(port)
            if arm in ("probe-classic","isekai-octane"):
                assert call(port,"GET","/__tensei_drain")==b"drained"
            empty()
        log=(folder/"server.log").read_text()
        if arm == "isekai-octane":
            m = re.search(r"MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true",log)
            assert m and int(m[2])>0 and int(m[3])>0 and int(m[4])==0,log[-4000:]
            assert re.search(r"MYSQL_NATIVE_PHYSICAL leases=[1-9]\d*",log),log[-4000:]
            assert log.count("LARAVEL_ISEKAI_OCTANE_BOOT 2.28.0")==workers,log[-4000:]
            verifies = [(int(scans),int(checks)) for scans,checks in re.findall(
                r"TENSEI_TRACKED_PROFILE mode=tracked-verified scans=(\d+) checks=(\d+)",log)]
            assert len(verifies)==workers and all(scans==checks and scans>0 for scans,checks in verifies),verifies
            epochs = [int(n) for n in re.findall(r"TENSEI_EPOCH_PROFILE K=128[^\n]*\brearms=(\d+)",log)]
            assert len(epochs)==workers and sum(epochs)>0,epochs
        if arm == "probe-classic":
            assert "LARAVEL_ISEKAI_OCTANE_BOOT" not in log and "TENSEI_VERIFIED_FIXTURE_READY" not in log
            assert sum(int(n) for n in re.findall(r"TENSEI_DISPOSABLE_PROFILE requests=(\d+)",log)) > 0,log[-4000:]
        if arm in ("probe-classic","isekai-octane"):
            assert f"TENSEI_HTTP_DRAINED owners={workers}" in log,log[-4000:]
        (out/"samples.json").write_text(json.dumps(all_samples,indent=2))
expected = len(cases)*2*sum(len(order) for order in (orders[:1] if os.environ.get("MYSQL_SCREEN_SMOKE")=="1" else orders))
assert len(all_samples)==expected
if not training:
    import statistics
    report={}
    for arm in arms:
        report[arm]={}
        for route in (case[1] for case in cases):
            report[arm][route]={}
            for c in (1,64):
                windows=[s for s in all_samples if s['arm']==arm and s['path']==route and s['c']==c]
                assert windows
                report[arm][route][c]={k:statistics.median(s[k] for s in windows)
                                       for k in ("rps","p95_ms","p99_ms","mysql_new_connections")}
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    print("LARAVEL_PROBE_MYSQL_PAIRED_SUMMARY",compact(report),flush=True)
print("LARAVEL_ISEKAI_OCTANE_COMPARISON_OK",expected,flush=True)
