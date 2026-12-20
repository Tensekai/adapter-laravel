#!/usr/bin/env python3
"""Same-host MySQL: ordinary Classic request lifecycle versus Nginx + PHP-FPM."""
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
tuned = None if training else pathlib.Path(os.environ["TENSEI_CLASSIC_TUNED_BIN"]).resolve()
if tuned:
    assert tuned.is_file() and tuned.name == binary.name and tuned != binary, tuned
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
    for identity in ("classic-a", "classic-b", "classic-a"):
        row = json.loads(call(port, "GET", "/__sandbox/" + identity, headers={"X-Fixture-Identity": identity}))
        assert row["identity"] == row["scope"] == identity, row
        assert row["previous_config"] is None and row["previous_binding"] is None, row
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
    cache = "4M"
    ini.write_text(
        "opcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\n"
        "opcache.file_update_protection=0\nopcache.force_restart_timeout=0\nopcache.memory_consumption=128\nopcache.jit=tracing\n"
        "opcache.jit_buffer_size=128M\nmax_execution_time=0\nmax_input_time=-1\n"
        f"realpath_cache_size={cache}\nvariables_order=GPCS\nmemory_limit=128M\ndisplay_errors=0\nlog_errors=1\n"
    )
    if arm.endswith("-preload"):
        preloader = "/app/classic-zts-preload.php" if arm.startswith("nginx-fpm") else str(classic_app/"classic-zts-preload.php")
        with ini.open("a") as fd:
            fd.write(f"opcache.preload={preloader}\n")
            if arm.startswith("nginx-fpm"):
                fd.write("opcache.preload_user=www-data\n")
    process = None
    docker = arm.startswith("nginx-fpm")
    name = "tensekai-mysql-probe-reference"
    settings = env.copy()
    log = folder / "server.log"
    try:
        if docker:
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
            args = ["docker","run","-d","--name",name,"--network","host","--cpuset-cpus="+service,
                    "-v",f"{app}:/app","-v",f"{cfg}:{mount}:ro",
                    "-v",f"{ini}:/usr/local/etc/php/conf.d/zzzz-tensekai.ini:ro"]
            args += ["-v", f"{fpm}:/usr/local/etc/php-fpm.d/zzzz-benchmark.conf:ro"]
            for k in (*forward,*extra):
                args += ["-e", f"{k}={settings[k]}"]
            cmd(*args,image)
            pid=None
        else:
            assert arm.startswith("probe-classic"), arm
            cwd = classic_app
            settings.update(TENSEI_BOOTSTRAP=str(fixture), TENSEI_APP=str(cwd), TENSEI_RESET_MODE="disposable")
            settings["SAKER_CLASSIC_STOCK_REQUEST"] = "1"
            if "-entry" in arm:
                settings["TENSEI_CLASSIC_DIRECT_ENTRY"] = "1"
            executable = tuned if "-tuned-" in arm else binary
            assert executable is not None
            args = [str(executable),str(port),str(ini),str(workers)]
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

arms = ("probe-classic", "probe-classic-entry", "probe-classic-entry-preload", "nginx-fpm", "nginx-fpm-preload", "probe-classic-entry-tuned-preload")
if training:
    orders = ((2,),) if os.environ.get("TENSEI_CLASSIC_TRAIN_PRELOAD") == "1" else ((0, 1),)
else:
    orders = ((2, 4, 5), (5, 4, 2))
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
            runtime = verify(port)
            assert runtime["realpath"].lower() == "4m", runtime
            assert runtime["zts"] is arm.startswith("probe-classic"), runtime
            assert (runtime["preloaded"] > 0) is arm.endswith("-preload"), runtime
            (folder/"php-runtime.json").write_text(json.dumps(runtime, indent=2))
            for c in ((1,64) if block%2==0 else (64,1)):
                for case in (cases if block%2==0 else cases[::-1]):
                    key=case[1].rsplit("/",1)[1].split("?",1)[0]
                    load(port,pid,c,case,1,folder/f"{c}-{key}-warm.txt",False)
                    row=load(port,pid,c,case,2 if training else 4,folder/f"{c}-{key}.txt",True)
                    row.update(block=block,arm=arm)
                    all_samples.append(row)
                    print("LARAVEL_MYSQL_SAMPLE",compact(row),flush=True)
            verify(port)
            if arm.startswith("probe-classic"):
                assert call(port,"GET","/__tensei_drain")==b"drained"
            empty()
        log=(folder/"server.log").read_text()
        if arm.startswith("probe-classic"):
            assert "LARAVEL_ISEKAI_OCTANE_BOOT" not in log and "TENSEI_VERIFIED_FIXTURE_READY" not in log
            assert sum(int(n) for n in re.findall(r"TENSEI_DISPOSABLE_PROFILE requests=(\d+)",log)) > 0,log[-4000:]
            assert log.count("TENSEI_CLASSIC_DIRECT_ENTRY owner=") == (workers if "-entry" in arm else 0), log[-4000:]
            windows = re.findall(r"TENSEI_RUST_WINDOW [^\n]+ requests=(\d+) ingress_ns=(\d+) queue_ns=(\d+) native_call_ns=(\d+) response_ns=(\d+)",log)
            count = sum(int(row[0]) for row in windows)
            assert count > 0, log[-4000:]
            for idx, label in enumerate(("ingress_us", "queue_us", "native_us", "reply_us"),1):
                mean = sum(int(row[idx]) for row in windows)/count/1000
                print("CLASSIC_RUST_PHASE",arm,block,label,round(mean,3),flush=True)
            profiles = re.findall(r"TENSEI_DISPOSABLE_PROFILE requests=(\d+) boot_us=([\d.]+) shutdown_us=([\d.]+)",log)
            total = sum(int(n) for n, _, _ in profiles)
            for idx, label in enumerate(("boot_us", "shutdown_us"), 1):
                mean = sum(int(row[0])*float(row[idx]) for row in profiles)/total
                print("CLASSIC_NATIVE_PHASE", arm, block, label, round(mean, 3), flush=True)
            assert f"TENSEI_HTTP_DRAINED owners={workers}" in log,log[-4000:]
        (out/"samples.json").write_text(json.dumps(all_samples,indent=2))
expected = len(cases)*2*sum(len(order) for order in (orders[:1] if os.environ.get("MYSQL_SCREEN_SMOKE")=="1" else orders))
assert len(all_samples)==expected
if not training:
    import statistics
    report={}
    for arm in dict.fromkeys(arm["arm"] for arm in all_samples):
        report[arm]={}
        for route in (case[1] for case in cases):
            report[arm][route]={}
            for c in (1,64):
                windows=[s for s in all_samples if s['arm']==arm and s['path']==route and s['c']==c]
                assert windows
                report[arm][route][c]={k:statistics.median(s[k] for s in windows)
                                       for k in ("rps","p95_ms","p99_ms","cpu_us_per_response","mysql_new_connections")}
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    print("LARAVEL_CLASSIC_ZTS_PHP_PGO_SUMMARY",compact(report),flush=True)
print("LARAVEL_CLASSIC_ZTS_PHP_PGO_OK",expected,flush=True)
