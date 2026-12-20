#!/usr/bin/env python3
"""Same-host four-worker Laravel SQL comparison on a fresh seeded CI database."""
import base64
import contextlib
import statistics
import http.client
import json
import os
import pathlib
import re
import socket
import subprocess as sp
import sys
import time

binary, candidate, franken, cairo, cairo_bin, out = (
    pathlib.Path(p).resolve() for p in sys.argv[1:]
)
if os.environ.get("GITHUB_ACTIONS") != "true":
    raise SystemExit("Disposable GitHub Actions fixture only")
out.mkdir(parents=True, exist_ok=True)
mode = os.environ.get("LARAVEL_SQL_MODE", "isekai")
engine = os.environ.get("SAKER_FIXTURE_DB_ENGINE", "mysql")
assert engine in ("mysql", "postgres"), engine
cairo_classic = os.environ.get("LARAVEL_SQL_CAIRO_CLASSIC") == "1"
assert mode in ("classic", "isekai"), mode
if mode == "classic":
    assert os.environ.get("LARAVEL_SQL_PARITY") != "1"
sys.path.insert(0, str(pathlib.Path.cwd() / "experiments/isekai-memory"))
from service_metrics import snapshot, delta

def route_filename(path):
    # Keep query strings out of artifact filenames (Windows-compatible).
    return re.sub(r"[^A-Za-z0-9_.-]", "_", path.rsplit("/", 1)[1])

def compact(row):
    return json.dumps(row, separators=(",", ":"), ensure_ascii=True)

cases = [
    ("GET", "/probe?bench=1", '{"identity":null,"scope":null,"cookie":null,"header":null,"boot":null,"autoload":null}'),
    ("GET", "/db/no-sql", '{"ok":true}'),
    ("GET", "/db/get-pdo", '{"ok":true}'),
    ("GET", "/db/connect", '{"ok":true}'),
    ("GET", "/db/user", compact({"id": 42, "name": "Author 42"})),
    ("GET", "/db/search", compact([
        {"id": i, "title": f"Post {i}", "author": f"Author {(i-1)%100+1}"}
        for i in range(100, 125)
    ])),
    ("POST", "/db/crud", '{"ok":true}'),
]
# Raw routes must have exactly the same payload as their framework counterparts.
cases += [(method, path+"-raw", expected) for method,path,expected in cases if path in ("/db/user","/db/search")]
screen_paths = {"/probe?bench=1","/db/no-sql","/db/get-pdo","/db/connect","/db/user"}
all_cases = cases[:]
if os.environ.get("LARAVEL_SQL_SCREEN") == "1" or os.environ.get("LARAVEL_SQL_PARITY") == "1":
    cases = [case for case in cases if case[1] in screen_paths]
probe_pair = os.environ.get("LARAVEL_SQL_PROFILE") == "probe-pair" and os.environ.get("LARAVEL_SQL_PARITY") != "1"
restore_factorial = probe_pair and os.environ.get("ISEKAI_RESTORE_FACTORIAL")=="1"
if probe_pair:
    cases=[case for case in cases if case[1] in (("/probe?bench=1","/db/no-sql","/db/get-pdo","/db/connect","/db/user") if restore_factorial else ("/probe?bench=1","/db/no-sql"))]
native = candidate.with_name("native-mysql-app")
candidate_arms = ("isekai-native",) if os.environ.get("LARAVEL_SQL_PROFILE") in ("diagnostic", "native-compare", "cache-pair", "scheduler-pair", "probe-pair") else ("isekai-octane",)
workers = 4
cpus = sorted(os.sched_getaffinity(0))
assert len(cpus) >= workers, cpus
service = ",".join(map(str, cpus[:workers]))
client = ",".join(map(str, cpus[workers:workers*2] or cpus[:workers]))
php = pathlib.Path(os.environ["TENSEKAI_BENCH_PHP"]).resolve()
classic_app = pathlib.Path(os.environ["RUNNER_TEMP"]) / "classic-mysql-app" if mode == "classic" else None
wrk_script = (pathlib.Path.cwd() / "benchmark-preflight/scripts/wrk.lua").resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(("TENSEI_", "PHRUNNER_PROXY_", "PHRUNNER_NATIVE_", "PHRUNNER_PG_POOL_", "PHRUNNER_MYSQL_POOL_", "PHRUNNER_DB_POOL_", "SAKER_", "OCTANE_"))}
env.update(
    PHP_INI_SCAN_DIR="", USE_ZEND_ALLOC="1", APP_ENV="testing", APP_DEBUG="false",
    APP_KEY="base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", SESSION_DRIVER="array",
    CACHE_STORE="array", LOG_CHANNEL="stderr", SAKER_FIXTURE_DB="1", SAKER_FIXTURE_LOCAL_APP="1", SAKER_FIXTURE_DB_ENGINE=engine
)
forward = ("GITHUB_ACTIONS", "APP_ENV", "APP_DEBUG", "APP_KEY", "SESSION_DRIVER", "CACHE_STORE",
           "LOG_CHANNEL", "SAKER_FIXTURE_DB", "SAKER_FIXTURE_DB_ENGINE", "SAKER_FIXTURE_LOCAL_APP", "PHRUNNER_BENCH_DSN",
           "PHRUNNER_BENCH_USER", "PHRUNNER_BENCH_PASSWORD", "PHRUNNER_BENCH_SEED", "PHRUNNER_BENCH_PERSISTENT")
def cmd(*args, timeout=60):
    return sp.check_output(args, text=True, timeout=timeout)

# Reuse the official core MySQL profile. Do not override safety defaults.
if mode == "isekai":
    if engine == "postgres":
        pool = dict(PHRUNNER_PG_POOL_DSN="host=127.0.0.1 port=15432 dbname=phrunner_ci user=phrunner_ci password="
                    +env["PHRUNNER_BENCH_PASSWORD"]+" sslmode=disable connect_timeout=5 client_encoding=utf8",
                    PHRUNNER_PG_POOL_SIZE="64", PHRUNNER_NATIVE_PG_KEEPALIVE_SECONDS="0")
    else:
        key = cmd("docker", "exec", "saker-fixture-mysql", "cat", "/var/lib/mysql/public_key.pem").replace("\x00", "").strip()
        pem = re.fullmatch(r"-----BEGIN PUBLIC KEY-----\s+([A-Za-z0-9+/=\s]+?)\s+-----END PUBLIC KEY-----", key)
        assert pem, "Unexpected MySQL public key"
        der = base64.b64decode("".join(pem.group(1).split()), validate=True)
        rsa = sp.run(["openssl", "rsa", "-pubin", "-inform", "DER", "-pubout"], input=der,
                     capture_output=True, check=True, timeout=10).stdout.decode("ascii")
        pool = dict(PHRUNNER_DB_POOL_MAX_TOTAL="64", PHRUNNER_MYSQL_POOL_COUNT="1",
                    PHRUNNER_MYSQL_POOL_1_NAME="benchmark", PHRUNNER_MYSQL_POOL_1_UPSTREAM="127.0.0.1:13306",
                    PHRUNNER_MYSQL_POOL_1_USER="phrunner_ci", PHRUNNER_MYSQL_POOL_1_DB="phrunner_ci",
                    PHRUNNER_MYSQL_POOL_1_PASSWORD=env["PHRUNNER_BENCH_PASSWORD"],
                    PHRUNNER_MYSQL_POOL_1_RSA_PUBLIC_KEY=rsa, PHRUNNER_MYSQL_POOL_1_MAX="64",
                    PHRUNNER_MYSQL_POOL_1_KEEPALIVE_SECONDS="0")

    manifests = {}
    for arm, app in (("isekai-native", native), ("isekai-octane", candidate)):
        manifest = out/("manifest-"+arm)
        manifest.mkdir()
        neutral = dict(env, APP_RUNNING_IN_CONSOLE="false",
                       APP_PACKAGES_CACHE=str(manifest/"packages.php"), APP_SERVICES_CACHE=str(manifest/"services.php"))
        if arm == "isekai-octane":
            neutral.update(SAKER_COMPARE_OCTANE="1", OCTANE_SERVER="tensekai")
        code = r"""require 'vendor/autoload.php'; $app=require 'bootstrap/app.php';
        $app->instance('request',\Illuminate\Http\Request::create('/')); $app->make(\Illuminate\Contracts\Http\Kernel::class)->bootstrap();"""
        sp.run([str(php), "-n", "-r", code], cwd=app, env=neutral, check=True, timeout=60)
        for path in (manifest/"packages.php", manifest/"services.php"):
            assert path.is_file(), path
            path.chmod(0o444)
        manifests[arm] = neutral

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

def verify(port, probe=False):
    for who in ("tenant-A","tenant-B",None):
        headers = {"X-Fixture-Identity":who} if who else {}
        identity = json.loads(call(port,"GET","/probe?bench=1",headers=headers))
        assert all(identity[key]==who for key in ("identity","scope","cookie","header")), identity
    for method, path, expect in cases:
        call(port, method, path, expect)
    if not probe:
        assert json.loads(call(port, "POST", "/__db_rollback"))["rollback"] is True
    jit = json.loads(call(port, "GET", "/__jit"))
    assert jit["opcache"] and jit["jit"]["on"] and jit["jit"]["kind"] == 5, jit
    return jit

def empty():
    if engine == "postgres":
        count=cmd("docker", "exec", "-e", "PGPASSWORD="+env["PHRUNNER_BENCH_PASSWORD"],
                  "saker-fixture-postgres", "psql", "-h", "127.0.0.1", "-p", "15432", "-U",
                  "phrunner_ci", "-d", "phrunner_ci", "-XAt", "-v", "ON_ERROR_STOP=1",
                  "-c", "SELECT COUNT(*) FROM phrunner_bench_writes")
        assert count.strip()=="0", "Residual CRUD rows"
        return
    cmdline = ("docker", "exec", "saker-fixture-mysql", "mysql", "-N", "-B", "-h127.0.0.1", "-P13306",
               "-uphrunner_ci", "-p"+env["PHRUNNER_BENCH_PASSWORD"], "phrunner_ci",
               "-e", "SELECT COUNT(*) FROM phrunner_bench_writes")
    assert cmd(*cmdline).strip() == "0", "Residual CRUD rows"

@contextlib.contextmanager
def start(arm, folder, cache_mib=4, ready_batch=False, variant=""):
    assert cache_mib in (4,8)
    assert not ready_batch or arm == "isekai-native"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    ini = folder / "php.ini"
    ini.write_text(
        "opcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\n"
        "opcache.file_update_protection=0\nopcache.force_restart_timeout=0\nopcache.memory_consumption=128\nopcache.jit=tracing\n"
        "opcache.jit_buffer_size=64M\nmax_execution_time=0\nmax_input_time=-1\n"
        f"realpath_cache_size={cache_mib}M\nrealpath_cache_ttl=120\nvariables_order=GPCS\nmemory_limit=128M\ndisplay_errors=0\nlog_errors=1\n"
    )
    process = None
    docker = arm in ("franken-octane", "franken-classic", "nginx-fpm")
    name = "tensekai-mysql-franken"
    settings = env.copy()
    log = folder / "server.log"
    try:
        if docker:
            if arm == "nginx-fpm":
                cfg = folder / "nginx.conf"
                tmpl = (pathlib.Path.cwd() / "benchmark-preflight/docker/nginx.conf").read_text()
                assert tmpl.count("127.0.0.1:18080") == 1
                cfg.write_text(tmpl.replace("127.0.0.1:18080", f"127.0.0.1:{port}"))
                mount = "/etc/nginx/nginx.conf"
                image = "tensekai-laravel-fpm"
                root = classic_app
                extra = ()
            else:
                cfg = folder / "Caddyfile"
                worker = " worker /app/public/index.php 4\n" if arm == "franken-octane" else ""
                threads = " num_threads 1\n max_threads 5" if worker else " num_threads 4\n max_threads 4"
                cfg.write_text(
                    "{\n auto_https off\n admin off\n frankenphp {\n"+threads+"\n"+worker+" }\n}\n"
                    f"http://127.0.0.1:{port} {{\n root * /app/public\n php_server\n}}\n"
                )
                mount = "/etc/caddy/Caddyfile"
                image = "saker-competitive-franken"
                root = franken if worker else classic_app
                extra = ()
                if worker:
                    settings.update(SAKER_COMPARE_OCTANE="1", SAKER_FIXTURE_LOCAL_APP="0", APP_BASE_PATH="/app",
                                    MAX_REQUESTS="10000000", OCTANE_SERVER="frankenphp")
                    extra = ("SAKER_COMPARE_OCTANE","APP_BASE_PATH","MAX_REQUESTS","OCTANE_SERVER")
            args = ["docker","run","-d","--name",name,"--network","host","--cpuset-cpus="+service,
                    "-v",f"{root}:/app","-v",f"{cfg}:{mount}:ro",
                    "-v",f"{ini}:/usr/local/etc/php/conf.d/zzzz-tensekai.ini:ro"]
            for k in (*forward,*extra):
                args += ["-e", f"{k}={settings[k]}"]
            cmd(*args,image)
            pid=None
        else:
            if arm == "tensei-probe":
                settings = dict(manifests["isekai-native"], TENSEI_BOOTSTRAP=str(pathlib.Path(__file__).with_name("packaged-laravel-mysql-fixture.php").resolve()),
                    TENSEI_APP=str(native), TENSEI_RESET_MODE="tracked-verified", TENSEI_TRACKED_EPOCH="128",
                    TENSEI_SCAN_VEC="128", TENSEI_NATIVE_PREFIX="all", TENSEI_MAP_COPY="block256",
                    TENSEI_NEUTRAL_BOOT="1", TENSEI_LARAVEL_NEUTRAL_SERVICES="1", SAKER_FIXTURE_LOCAL_APP="0",
                    SAKER_COMPARE_OCTANE="0", SAKER_ISEKAI_OCTANE="0")
                if os.environ.get("PROBE_DIAGNOSTIC")=="1" and os.environ.get("TENSEI_PROBE_TRAIN")!="1":settings.update(TENSEI_DETAIL="1",TENSEI_SCAN_DETAIL="1")
                args=[os.environ["PROBE_BIN"],str(port),str(ini),str(workers)]
                cwd=native
            elif arm == "cairo-world":
                settings.update(SAKER_COMPARE_CAIRO="1", CAIRO_HOST="127.0.0.1", CAIRO_PORT=str(port),
                                CAIRO_THREADS=str(workers), CAIRO_IN_FLIGHT="8", CAIRO_POOL="off",
                                CAIRO_WARM="/probe?bench=1", CAIRO_PHP_INI=str(ini))
                args = [str(cairo_bin),"serve",str(cairo/"server.php"),"--threads",str(workers),"--php-ini",str(ini)]
                cwd = cairo
            elif arm == "cairo-classic":
                cwd = classic_app
                args = [str(cairo_bin), "serve", str(cwd/"public/index.php"),
                        "--listen", f"127.0.0.1:{port}", "--threads", str(workers), "--php-ini", str(ini)]
            elif arm == "tensekai-classic":
                cwd = classic_app
                cfg = folder/"server.toml"
                cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads={workers}\nmax_inflight={workers*32}\n'
                               f'[application]\nroot={json.dumps(str(cwd))}\npublic="public"\n'
                               f'[php]\nini={json.dumps(str(ini))}\npersistent=false\nentrypoints=["/index.php"]\n')
                args = [str(binary), "--config", str(cfg)]
            else:
                assert arm in candidate_arms, arm
                settings = dict(manifests[arm], **pool, TENSEKAI_RUNTIME_MODE="isekai", SAKER_FIXTURE_PACKAGED="1")
                app_root = native if arm == "isekai-native" else candidate
                settings.update(SAKER_FIXTURE_LOCAL_APP="0", SAKER_ISEKAI_READY_BATCH="1" if ready_batch else "0")
                if restore_factorial:
                    settings["SAKER_ISEKAI_CACHE"]="1" if variant in ("metadata","both") else "0"
                    settings["ISEKAI_RESTORE_PLAN"]="1" if variant in ("write-plan","both") else "0"
                if probe_pair and os.environ.get("PROBE_DIAGNOSTIC")=="1":settings["SAKER_ISEKAI_PHASE_PROFILE"]="1"
                if os.environ.get("LARAVEL_SQL_DIAGNOSTIC") == "1" or os.environ.get("LARAVEL_PAIR_PHASE") == "1":
                    settings.update(SAKER_ISEKAI_PHASE_PROFILE="1")
                cfg = folder/"server.toml"
                cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads={workers}\nmax_inflight={workers*32}\n'
                               f'[application]\nroot={json.dumps(str(app_root))}\n'
                               f'[php]\nini={json.dumps(str(ini))}\npersistent=true\n')
                args = [str(binary), "--config", str(cfg)]
                cwd = app_root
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
            "http://localhost/containers/tensekai-mysql-franken/stats?stream=false&one-shot=true")
    stats=json.loads(raw)
    return {"cpu_ns": stats["cpu_stats"]["cpu_usage"]["total_usage"],
            "cgroup_memory_kib": stats["memory_stats"]["usage"]/1024}

def db_snapshot():
    if engine == "mysql":
        query = ("SELECT EVENT_NAME,SUM(COUNT_STAR) FROM "
                 "performance_schema.events_statements_summary_by_account_by_event_name "
                 "WHERE USER='phrunner_ci' AND COUNT_STAR>0 GROUP BY EVENT_NAME ORDER BY EVENT_NAME")
        raw = cmd("docker","exec","saker-fixture-mysql","mysql","-uroot","-pphrunner-ci-root-only","-NB","-e",query)
        result = {name:int(value) for name,value in (line.split("\t") for line in raw.splitlines())}
        raw = cmd("docker","exec","saker-fixture-mysql","mysql","-uroot","-pphrunner-ci-root-only","-NB","-e",
                  "SHOW GLOBAL STATUS WHERE Variable_name IN ('Connections','Com_reset_connection','Com_stmt_prepare','Com_stmt_execute','Com_stmt_close','Com_select','Com_set_option','Com_change_db','Com_rollback')")
        result.update({"global:"+name:int(value) for name,value in (line.split("\t") for line in raw.splitlines())})
        return result
    time.sleep(1.1)  # let PG stats flush outside timed load
    raw = cmd("docker","exec","saker-fixture-postgres","psql","-p","15432","-U","phrunner_ci","-d","postgres","-XAt","-v","ON_ERROR_STOP=1","-c",
              "SELECT row_to_json(s) FROM (SELECT sessions,xact_commit,xact_rollback,tup_returned,tup_fetched,tup_inserted,tup_updated,tup_deleted FROM pg_stat_database WHERE datname='phrunner_ci') s")
    return json.loads(raw)

def load(port, pid, c, case, seconds, log, measured):
    method,path,want=case
    db_before=db_snapshot() if measured else None
    before=measure_service(pid) if measured else None
    if os.environ.get("TENSEKAI_NATIVE_LOAD"):
        raw=cmd("taskset","-c",client,os.environ["TENSEKAI_NATIVE_LOAD"],str(port),str(c),str(seconds),method,path,want,timeout=seconds+35)
    elif os.environ.get("LARAVEL_SQL_DRAIN_LOAD") == "1":
        client_script = pathlib.Path(__file__).with_name("drained-http-load.py")
        raw=cmd("taskset","-c",client,sys.executable,str(client_script),str(port),str(c),str(seconds),
                method,path,want,timeout=seconds+35)
    else:
        raw=cmd("taskset","-c",client,"wrk","-t"+str(min(c,4)),"-c"+str(c),"-d"+str(seconds)+"s",
                "--timeout","12s","--latency","-s",str(wrk_script),f"http://127.0.0.1:{port}{path}",
                "--",method,want,timeout=seconds+35)
    log.write_text(raw)
    m=re.search(r"BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)",raw)
    assert m and "Socket errors:" not in raw and "Non-2xx or 3xx responses:" not in raw, raw
    n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups())
    assert n>0 and checked==n and bad==0 and elapsed>0, raw
    if measured:
        after=measure_service(pid)
        db_after=db_snapshot()
        db_delta={key:db_after.get(key,0)-db_before.get(key,0) for key in sorted(db_before.keys()|db_after.keys())}
        if pid is None:
            metrics=dict(cpu_us_per_response=(after["cpu_ns"]-before["cpu_ns"])/n/1000,
                         cgroup_memory_kib=after["cgroup_memory_kib"], accounting="docker-cgroup")
        else:
            metrics=dict(delta(before,after,n),accounting="proc-tree")
        assert metrics["cpu_us_per_response"]>0, metrics
        return dict(path=path,c=c,requests=n,elapsed_us=elapsed,rps=n*1e6/elapsed,
                    p50_ms=p50/1000,p95_ms=p95/1000,p99_ms=p99/1000, errors=bad, db_delta=db_delta,**metrics)

# Before competitor builds, verify the ordinary Laravel SQL lifecycle
# first, using an identical app and database on loopback HTTP for both arms.
if os.environ.get("LARAVEL_SQL_PARITY") == "1":
    assert mode == "isekai"
    result = {}
    for arm in candidate_arms:
        folder = out / arm
        folder.mkdir()
        try:
            with start(arm, folder) as (port, pid):
                for _ in range(5):
                    verify(port)
                    assert json.loads(call(port, "POST", "/__db_pool_isolation"))["clean"] is True
                # Exercise keep-alive under sustained load too: the prior
                # failure was not visible to the short sequential probes.
                for c in (1, 64):
                    for case in (case for case in cases if case[1] in screen_paths):
                        load(port, pid, c, case, 2, folder/f"{c}-{route_filename(case[1])}.txt", True)
                verify(port)
                empty()
            log = (folder / "server.log").read_text()
            for marker in ("TENSEKAI_CORE_DEFAULT_ACTIVE source=native-adapter",
                           "contexts_per_owner=32", "k128=on",
                           "ISEKAI_WARM_FIXED32_DRAINED"):
                assert marker in log, marker
            if arm == "isekai-octane":
                assert "LARAVEL_ISEKAI_OCTANE_BOOT 2.28.0" in log, "real Octane Worker not verified"
            else:
                assert "LARAVEL_ISEKAI_OCTANE_BOOT" not in log
            assert "SAKER_NATIVE_RECYCLE " not in log, "native lifecycle recycled a worker"
            if engine == "postgres":
                stats = re.search(r"POSTGRES_LIBPQ_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) saturated=\d+ drained=true", log)
            else:
                assert "mysql_fiber_wait=true" in log, "native MySQL suspension not active"
                stats = re.search(r"MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true", log)
            assert stats and int(stats[2]) > 0 and int(stats[3]) > 0 and int(stats[4]) == 0, "native pool reuse/cleanup not verified"
            result[arm] = {"ok": True, "physical_leases_reused": int(stats[2]), "resets": int(stats[3])}
        except (AssertionError, RuntimeError, OSError, ValueError, http.client.HTTPException, sp.SubprocessError) as exc:
            result[arm] = {"ok": False, "reason": str(exc)[:400]}
        print("LARAVEL_SQL_PARITY", arm, compact(result[arm]), flush=True)
    (out / "parity.json").write_text(json.dumps(result, indent=2))
    # The built-in arm is diagnostic. The unmodified benchmark may run only
    # if the Composer package itself passed the same full preflight.
    raise SystemExit(0 if all(result[arm]["ok"] for arm in candidate_arms) else 1)

arms = (("tensekai-classic","franken-classic","nginx-fpm") if mode == "classic"
        else (*candidate_arms,"franken-octane","cairo-world"))
if mode == "classic" and cairo_classic:
    arms += ("cairo-classic",)
if os.environ.get("LARAVEL_SQL_DIAGNOSTIC") == "1":
    arms = candidate_arms
    route = os.environ["LARAVEL_SQL_DIAGNOSTIC_ROUTE"]
    cases = [case for case in cases if case[1] == route]
    assert len(cases) == 1, route
pair_profile=os.environ.get("LARAVEL_SQL_PROFILE")
if pair_profile in ("cache-pair","scheduler-pair"):
    arms = ("isekai-native@4M","isekai-native@8M") if pair_profile=="cache-pair" else ("isekai-native@legacy","isekai-native@ready-batch")
    if os.environ.get("LARAVEL_PAIR_PHASE")=="1":
        cases=[case for case in cases if case[1]==os.environ["LARAVEL_PAIR_ROUTE"]]
        assert len(cases)==1
if probe_pair:
    arms=("tensei-probe",) if os.environ.get("TENSEI_PROBE_TRAIN")=="1" else ("tensei-probe","isekai-native")
    if restore_factorial: arms=tuple("isekai-native@"+v for v in ("baseline","metadata","write-plan","both"))
orders = tuple(tuple((i + shift) % len(arms) for i in range(len(arms))) for shift in range(len(arms)))
all_samples=[]
(out/"pinning.json").write_text(json.dumps({"workers":workers,"service_cpus":service,"client_cpus":client,
                                           "available":cpus,"shared_client_service_cpu":bool(set(service.split(",")) & set(client.split(","))),"db_affinity":"unrestricted","orders":orders},indent=2))
for block,order in enumerate(orders):
    if (os.environ.get("MYSQL_SCREEN_SMOKE")=="1" or os.environ.get("LARAVEL_SQL_SCREEN")=="1") and block>0:
        break
    for arm_label in (arms[i] for i in order):
        arm,_,variant=arm_label.partition("@")
        cache_mib=8 if variant=="8M" else 4
        ready_batch=variant=="ready-batch"
        folder=out/f"{block}-{arm_label}"
        folder.mkdir()
        with start(arm,folder,cache_mib,ready_batch,variant) as (port,pid):
            verify(port,probe=arm=="tensei-probe")
            if pair_profile in ("cache-pair","scheduler-pair"):
                cache=json.loads(call(port,"GET","/__cache_probe"))
                assert cache["limit"]==f"{cache_mib}M" and 0<cache["used_bytes"]<=cache_mib*1024*1024,cache
                print("LARAVEL_CACHE_EVIDENCE",arm_label,compact(cache),flush=True)
            if arm in candidate_arms:
                for _ in range(8):
                    assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
            for c in ((1,64) if block%2==0 else (64,1)):
                for case in (cases if block%2==0 else cases[::-1]):
                    key=route_filename(case[1])
                    load(port,pid,c,case,2,folder/f"{c}-{key}-warm.txt",False)
                    row=load(port,pid,c,case,6,folder/f"{c}-{key}.txt",True)
                    row.update(block=block,arm=arm_label,cache_mib=cache_mib,ready_batch=ready_batch)
                    all_samples.append(row)
                    (out/"samples.json").write_text(json.dumps(all_samples,indent=2))
                    print(f"LARAVEL_{engine.upper()}_SAMPLE",compact(row),flush=True)
            verify(port,probe=arm=="tensei-probe")
            if arm=="tensei-probe":
                assert call(port,"GET","/__tensei_drain")==b"drained"
            empty()
        log=(folder/"server.log").read_text()
        if arm=="tensei-probe":
            assert f"TENSEI_HTTP_DRAINED owners={workers}" in log,log[-4000:]
            counts=[(int(a),int(b)) for a,b in re.findall(r"TENSEI_TRACKED_PROFILE mode=tracked-verified scans=(\d+) checks=(\d+)",log)]
            assert len(counts)==workers and all(a==b and a>0 for a,b in counts),counts
            epochs=[int(n) for n in re.findall(r"TENSEI_EPOCH_PROFILE K=128[^\n]*\brearms=(\d+)",log)]
            assert len(epochs)==workers and sum(epochs)>0,epochs
            for line in log.splitlines():
                if "TENSEI_TRACKED_PROFILE" in line or "TENSEI_EPOCH_PROFILE" in line or (os.environ.get("PROBE_DIAGNOSTIC")=="1" and "TENSEI_" in line and ("DETAIL" in line or "PROFILE" in line)):
                    print("PROBE_RESET_EVIDENCE",line,flush=True)
        if arm in candidate_arms:
            if engine == "postgres":
                m=re.search(r"POSTGRES_LIBPQ_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) saturated=(\d+) drained=true",log)
            else:
                m=re.search(r"MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true",log)
                assert re.search(r"MYSQL_NATIVE_PHYSICAL leases=[1-9]\d*",log),log[-4000:]
                assert "contexts_per_owner=32 mysql_fiber_wait=true" in log,log[-4000:]
            assert m and int(m[2])>0 and int(m[3])>0 and int(m[4])==0,log[-4000:]
            assert "TENSEKAI_CORE_DEFAULT_ACTIVE source=native-adapter" in log,log[-4000:]
            assert "contexts_per_owner=32" in log and "k128=on" in log,log[-4000:]
            assert "ISEKAI_WARM_FIXED32_DRAINED" in log,log[-4000:]
            if arm == "isekai-octane":
                assert "LARAVEL_ISEKAI_OCTANE_BOOT 2.28.0" in log, log[-4000:]
            else:
                assert "LARAVEL_ISEKAI_OCTANE_BOOT" not in log
            assert "SAKER_NATIVE_RECYCLE " not in log, log[-4000:]
            if restore_factorial:
                assert ("ISEKAI_OPTIMIZATION cache=1" in log)==(variant in ("metadata","both")),log[-4000:]
                assert ("ISEKAI_RESTORE_PLAN_ENABLED" in log)==(variant in ("write-plan","both")),log[-4000:]
            if probe_pair and os.environ.get("PROBE_DIAGNOSTIC")=="1":
                assert "ISEKAI_PHASE_PROFILE phase=zend_epoch_restore" in log,log[-4000:]
                for line in log.splitlines():
                    if "ISEKAI_PHASE_PROFILE" in line or "ISEKAI_SCHEDULER_PHASE" in line:print("PROBE_MAIN_PHASE",line,flush=True)
        if pair_profile=="scheduler-pair":
            assert ("ISEKAI_READY_BATCH owner=" in log)==ready_batch,log[-4000:]
        if os.environ.get("LARAVEL_SQL_DIAGNOSTIC") == "1" or os.environ.get("LARAVEL_PAIR_PHASE") == "1":
            assert "ISEKAI_PHASE_PROFILE phase=zend_epoch_restore" in log, log[-4000:]
            assert "ISEKAI_SCHEDULER_PHASE" in log, log[-4000:]
            for line in log.splitlines():
                if "ISEKAI_PHASE_PROFILE phase=" in line or "ISEKAI_SCHEDULER_PHASE" in line or "MYSQL_NATIVE_" in line or "POSTGRES_LIBPQ_POOL_STATS" in line:
                    print("LARAVEL_PHASE_EVIDENCE", arm_label, os.environ.get("LARAVEL_SQL_DIAGNOSTIC_ROUTE",os.environ.get("LARAVEL_PAIR_ROUTE","paired-mixed")), line, flush=True)
        if arm == "cairo-classic":
            assert "serving scripts with no declaration, as PHP-FPM does" in log,log[-4000:]
        if arm == "tensekai-classic":
            assert "ISEKAI_WARM_FIXED32_READY" not in log, log[-4000:]
        (out/"samples.json").write_text(json.dumps(all_samples,indent=2))
expected=len(arms)*len(cases)*2*(1 if os.environ.get("MYSQL_SCREEN_SMOKE")=="1" or os.environ.get("LARAVEL_SQL_SCREEN")=="1" else len(orders))
assert len(all_samples)==expected
print(f"LARAVEL_{engine.upper()}_COMPARISON_OK",expected,flush=True)

summary = []
for c in (1,64):
    for method,path,_ in cases:
        row = {"c": c, "path": path, "arms": {}}
        for arm in arms:
            seq = [x for x in all_samples if x["arm"]==arm and x["c"]==c and x["path"]==path]
            keys = ("rps", "p50_ms", "p95_ms", "p99_ms", "cpu_us_per_response")
            data = {key:statistics.median(x[key] for x in seq) for key in keys}
            data["rps_min"]=min(x["rps"] for x in seq)
            data["rps_max"]=max(x["rps"] for x in seq)
            data["errors"]=sum(x["errors"] for x in seq)
            data["db_delta"]={key:sum(x["db_delta"].get(key,0) for x in seq) for key in sorted(set().union(*(x["db_delta"] for x in seq)))}
            data["memory_accounting"] = seq[0]["accounting"]
            for key in ("cgroup_memory_kib", "rss_kib", "pss_kib", "rss_bytes", "pss_bytes"):
                if all(key in x for x in seq):
                    data[key] = statistics.median(x[key] for x in seq)
            row["arms"][arm] = data
        baseline = row["arms"][arms[0]]["rps"]
        row["rps_delta_pct"] = {arm: 100*(baseline/row["arms"][arm]["rps"]-1) for arm in arms[1:]}
        summary.append(row)
(out/"summary.json").write_text(json.dumps(summary, indent=2))
for row in summary:
    print("LARAVEL_MAIN_SQL_SUMMARY", compact(row), flush=True)
