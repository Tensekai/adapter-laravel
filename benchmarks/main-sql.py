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
import tempfile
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
fpm_diagnostic = os.environ.get("LARAVEL_CLASSIC_FPM_DIAGNOSTIC") == "1"
pool_pair = os.environ.get("LARAVEL_CLASSIC_POOL_PAIR") == "1"
if fpm_diagnostic:
    assert mode == "classic"
assert mode in ("classic", "isekai"), mode
if mode == "classic":
    assert os.environ.get("LARAVEL_SQL_PARITY") != "1"
sys.path.insert(0, str(pathlib.Path.cwd() / "experiments/isekai-memory"))
from service_metrics import snapshot, delta

def compact(row):
    return json.dumps(row, separators=(",", ":"), ensure_ascii=True)

cases = [
    ("GET", "/__classic_php_minimal", '{"ok":true}'),
    ("GET", "/__classic_composer", '{"ok":true}'),
    ("GET", "/__classic_no_db", '{"ok":true}'),
    ("GET", "/db/get-pdo", '{"ok":true}'),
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
if mode == "isekai" or pool_pair:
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

    if pool_pair and engine == "mysql":
        pool.update(PHRUNNER_NATIVE_PHYSICAL="1", PHRUNNER_NATIVE_BATCH_RESET="1",
                    PHRUNNER_NATIVE_MYSQL_SYNC_RESET="1", PHRUNNER_NATIVE_MYSQL_POLL_READ="1")
if mode == "isekai":
    manifest = out/"manifest"
    manifest.mkdir()
    neutral = dict(env, APP_RUNNING_IN_CONSOLE="false",
                   APP_PACKAGES_CACHE=str(manifest/"packages.php"), APP_SERVICES_CACHE=str(manifest/"services.php"))
    code = r"""require 'vendor/autoload.php'; $app=require 'bootstrap/app.php';
    $app->instance('request',\Illuminate\Http\Request::create('/')); $app->make(\Illuminate\Contracts\Http\Kernel::class)->bootstrap();"""
    sp.run([str(php), "-n", "-r", code], cwd=candidate, env=neutral, check=True, timeout=60)
    for path in (manifest/"packages.php", manifest/"services.php"):
        assert path.is_file(), path
        path.chmod(0o444)

def call(port, method, path, expect=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
    try:
        c.request(method, path, headers={"Accept": "application/json"})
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
    assert jit["opcache"], jit
    if os.environ.get("LARAVEL_CLASSIC_JIT") == "disable":
        assert not jit["jit"]["on"], jit
    else:
        assert jit["jit"]["on"] and jit["jit"]["kind"] == 5, jit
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
def diagnostic_fpm(arm, folder, port, ini):
    name="tensekai-mysql-franken"  # same accounting endpoint as other Docker references
    target="/bench-fpm/php.sock"
    process=None
    root=classic_app
    with tempfile.TemporaryDirectory(prefix="fpm-diag-") as scratch:
        private=pathlib.Path(scratch).resolve()
        socket_dir=private/"socket"
        socket_dir.mkdir(mode=0o711)
        sock=socket_dir/"php.sock"
        fpm=folder/"fpm.conf"
        base=(pathlib.Path.cwd()/"benchmark-preflight/docker/fpm.conf").read_text()
        assert base.count("listen = 127.0.0.1:19000")==1 and base.count("pm.max_children = 4")==1
        fpm.write_text(base.replace("listen = 127.0.0.1:19000",f"listen = {target}\nlisten.mode = 0666"))
        args=["docker","run","-d","--name",name,"--network","host","--cpuset-cpus="+service,
              "-v",f"{root}:{root}","-v",f"{socket_dir}:/bench-fpm",
              "-v",f"{fpm}:/usr/local/etc/php-fpm.d/zzzz-benchmark.conf:ro",
              "-v",f"{ini}:/usr/local/etc/php/conf.d/zzzz-tensekai.ini:ro"]
        for key in forward:
            args+=["-e",f"{key}={env[key]}"]
        image="tensekai-laravel-fpm"
        if arm=="nginx-fpm":
            cfg=folder/"nginx.conf"
            source=(pathlib.Path.cwd()/"benchmark-preflight/docker/nginx.conf").read_text()
            assert source.count("127.0.0.1:18080")==1 and source.count("127.0.0.1:19000")==1
            cfg.write_text(source.replace("127.0.0.1:18080",f"127.0.0.1:{port}")
                           .replace("127.0.0.1:19000",f"unix:{target}").replace("/app/public",str(root/"public")))
            args+=["-v",f"{cfg}:/etc/nginx/nginx.conf:ro",image]
        else:
            args+=["--entrypoint","php-fpm",image,"-F"]
        try:
            cmd(*args)
            deadline=time.monotonic()+60
            while not sock.is_socket():
                if time.monotonic()>deadline:raise RuntimeError(f"{arm}: FPM Unix socket not ready")
                time.sleep(.1)
            if arm=="tensekai-fpm":
                cfg=folder/"server.toml"
                cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads={workers}\nmax_inflight={workers*32}\n'
                               f'[application]\nroot={json.dumps(str(root))}\npublic="public"\n'
                               f'[php]\nclassic_fpm_socket={json.dumps(str(sock))}\nentrypoints=["/index.php"]\n')
                with (folder/"server.log").open("wb") as log:
                    process=sp.Popen(["taskset","-c",service,str(binary),"--config",str(cfg)],cwd=root,env=env,stdout=log,stderr=sp.STDOUT)
            while True:
                if process is not None and process.poll() is not None:
                    raise RuntimeError((folder/"server.log").read_text()[-4000:])
                try:
                    with socket.create_connection(("127.0.0.1",port),.3):break
                except OSError:
                    if time.monotonic()>deadline:raise RuntimeError(f"{arm} HTTP listener not ready")
                    time.sleep(.1)
            yield port, ("combined",process.pid) if process is not None else None
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                try:process.wait(timeout=15)
                except sp.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            sp.run(["docker","stop","-t","15",name],capture_output=True,timeout=30)
            log=sp.run(["docker","logs",name],capture_output=True,text=True,timeout=30)
            (folder/"fpm.log").write_text(log.stdout+log.stderr)
            sp.run(["docker","rm","-f",name],capture_output=True,timeout=30)

@contextlib.contextmanager
def start(arm, folder, cache_mib=4, pooled=False, variant=""):
    assert cache_mib in (4,8)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    ini = folder / "php.ini"
    ini.write_text(
        "opcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\n"
        "opcache.file_update_protection=0\nopcache.force_restart_timeout=0\nopcache.memory_consumption=128\nopcache.jit=tracing\n"
        "opcache.jit_buffer_size=128M\nmax_execution_time=0\nmax_input_time=-1\n"
        f"realpath_cache_size={cache_mib}M\nrealpath_cache_ttl=120\nvariables_order=GPCS\nmemory_limit=128M\ndisplay_errors=0\nlog_errors=1\n"
    )
    if os.environ.get("LARAVEL_CLASSIC_JIT") == "disable":
        ini.write_text(ini.read_text().replace("opcache.jit=tracing","opcache.jit=disable").replace("opcache.jit_buffer_size=128M","opcache.jit_buffer_size=0"))
    if fpm_diagnostic and arm in ("tensekai-fpm","nginx-fpm"):
        with diagnostic_fpm(arm,folder,port,ini) as ready:
            yield ready
        return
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
            if arm == "cairo-world":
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
                if pooled and variant.startswith("mysqlnd-"):
                    # Thread-affine persistent handles; no Rust protocol pool.
                    settings.update(PHRUNNER_NATIVE_MYSQL="0", SAKER_MYSQL_HANDLE_POOL="1",
                                    SAKER_MYSQL_HANDLE_HOST="127.0.0.1", SAKER_MYSQL_HANDLE_PORT="13306",
                                    SAKER_MYSQL_HANDLE_USER=env["PHRUNNER_BENCH_USER"],
                                    SAKER_MYSQL_HANDLE_DB="phrunner_ci",
                                    SAKER_MYSQL_HANDLE_PASSWORD=env["PHRUNNER_BENCH_PASSWORD"],
                                    SAKER_MYSQL_HANDLE_MAX=str(workers*2),
                                    SAKER_MYSQL_HANDLE_RESET="change-user" if variant=="mysqlnd-change-user" else "command",
                                    SAKER_MYSQL_HANDLE_HEALTH="local" if variant=="mysqlnd-command-local" else "ping")
                elif pooled:
                    settings.update(pool)
                    if variant=="physical-detached":settings["PHRUNNER_NATIVE_MYSQL_SYNC_RESET"]="0"
                    if variant=="physical-async-read":settings["PHRUNNER_NATIVE_MYSQL_POLL_READ"]="0"
                if os.environ.get("LARAVEL_MYSQL_PATH_PROFILE")=="1":
                    # The indexed pool rejects legacy PHRUNNER_PROXY_* settings.
                    settings["PHRUNNER_SAPI_PROFILE"]="1"
                cwd = classic_app
                cfg = folder/"server.toml"
                cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads={workers}\nmax_inflight={workers*32}\n'
                               f'[application]\nroot={json.dumps(str(cwd))}\npublic="public"\n'
                               f'[php]\nini={json.dumps(str(ini))}\npersistent=false\nentrypoints=["/index.php"]\n')
                args = [str(binary), "--config", str(cfg)]
            else:
                settings = dict(neutral, **pool, TENSEKAI_RUNTIME_MODE="isekai", SAKER_FIXTURE_PACKAGED="1")
                app_root = candidate
                if arm == "isekai-internal":
                    app_root = franken  # parity mode passes the identical, unmodified core fixture here
                    settings.pop("SAKER_FIXTURE_PACKAGED")
                    settings.update(SAKER_COMPARE_CALLBACK="1", SAKER_FIXTURE_LOCAL_APP="0",
                                    ISEKAI_NATIVE_WARM="1", ISEKAI_NATIVE_HTTP_DIRECT="1")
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
    if pid is not None and not isinstance(pid,tuple):
        return snapshot(pid)
    raw=cmd("curl","-fsS","--max-time","10","--unix-socket","/var/run/docker.sock",
            "http://localhost/containers/tensekai-mysql-franken/stats?stream=false&one-shot=true")
    stats=json.loads(raw)
    stats={"cpu_ns": stats["cpu_stats"]["cpu_usage"]["total_usage"],
           "cgroup_memory_kib": stats["memory_stats"]["usage"]/1024}
    if isinstance(pid,tuple):
        origin=snapshot(pid[1])
        stats["cpu_ns"]+=origin["cpu_ticks"]*1e9/os.sysconf("SC_CLK_TCK")
        stats["frontend_pss_kib"]=origin["pss_kib"]
    return stats

def db_snapshot():
    if engine == "mysql":
        query = ("SELECT EVENT_NAME,SUM(COUNT_STAR),SUM(SUM_TIMER_WAIT) FROM "
                 "performance_schema.events_statements_summary_by_account_by_event_name "
                 "WHERE USER='phrunner_ci' AND COUNT_STAR>0 GROUP BY EVENT_NAME ORDER BY EVENT_NAME")
        raw = cmd("docker","exec","saker-fixture-mysql","mysql","-uroot","-pphrunner-ci-root-only","-NB","-e",query)
        result = {}
        for line in raw.splitlines():
            name,count,timer=line.split("\t")
            result[name]=int(count)
            result["server_timer_ps:"+name]=int(timer)
        raw = cmd("docker","exec","saker-fixture-mysql","mysql","-uroot","-pphrunner-ci-root-only","-NB","-e",
                  "SHOW GLOBAL STATUS WHERE Variable_name IN ('Connections','Com_reset_connection','Com_stmt_prepare','Com_stmt_execute','Com_stmt_close','Com_select','Com_set_option','Com_change_db','Com_rollback')")
        result.update({"global:"+name:int(value) for name,value in (line.split("\t") for line in raw.splitlines())})
        return result
    time.sleep(1.1)  # pg_stat_database flush is asynchronous; outside timed window
    raw = cmd("docker","exec","saker-fixture-postgres","psql","-p","15432","-U","phrunner_ci","-d","postgres","-XAt","-v","ON_ERROR_STOP=1","-c",
              "SELECT row_to_json(s) FROM (SELECT sessions,xact_commit,xact_rollback,tup_returned,tup_fetched,tup_inserted,tup_updated,tup_deleted FROM pg_stat_database WHERE datname='phrunner_ci') s")
    return json.loads(raw)

def load(port, pid, c, case, seconds, log, measured):
    method,path,want=case
    db_before=db_snapshot() if measured else None
    before=measure_service(pid) if measured else None
    client_script=pathlib.Path(__file__).with_name("drained-http-load.py")
    raw=cmd("taskset","-c",client,sys.executable,str(client_script),str(port),str(c),str(seconds),
            method,path,want,timeout=seconds+35)
    log.write_text(raw)
    m=re.search(r"BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)",raw)
    assert m and "Socket errors:" not in raw and "Non-2xx or 3xx responses:" not in raw, raw
    n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups())
    assert n>0 and checked==n and bad==0 and elapsed>0, raw
    if measured:
        after=measure_service(pid)
        db_after=db_snapshot()
        db_delta={key:db_after.get(key,0)-db_before.get(key,0) for key in sorted(db_before.keys()|db_after.keys())}
        if pid is None or isinstance(pid,tuple):
            metrics=dict(cpu_us_per_response=(after["cpu_ns"]-before["cpu_ns"])/n/1000,
                         cgroup_memory_kib=after["cgroup_memory_kib"], accounting="docker-cgroup")
            if isinstance(pid,tuple):
                metrics.update(frontend_pss_kib=after["frontend_pss_kib"],accounting="php-fpm-cgroup-plus-tensekai-proc-tree")
        else:
            metrics=dict(delta(before,after,n),accounting="proc-tree")
        assert metrics["cpu_us_per_response"]>0, metrics
        return dict(path=path,c=c,requests=n,elapsed_us=elapsed,rps=n*1e6/elapsed,
                    p50_ms=p50/1000,p95_ms=p95/1000,p99_ms=p99/1000,errors=bad,db_delta=db_delta,**metrics)

# No load or competitor builds: verify the ordinary Laravel SQL lifecycle
# first, using an identical app and database on loopback HTTP for both arms.
if os.environ.get("LARAVEL_SQL_PARITY") == "1":
    assert engine == "mysql"
    result = {}
    for arm in ("isekai-internal", "isekai-pool"):
        folder = out / arm
        folder.mkdir()
        try:
            with start(arm, folder) as (port, _):
                for _ in range(5):
                    verify(port)
                    assert json.loads(call(port, "POST", "/__db_pool_isolation"))["clean"] is True
                empty()
            log = (folder / "server.log").read_text()
            for marker in ("TENSEKAI_CORE_DEFAULT_ACTIVE source=native-adapter",
                           "contexts_per_owner=32 mysql_fiber_wait=true", "k128=on",
                           "ISEKAI_WARM_FIXED32_DRAINED"):
                assert marker in log, marker
            assert "SAKER_NATIVE_RECYCLE " not in log, "native lifecycle recycled a worker"
            stats = re.search(r"MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true", log)
            assert stats and int(stats[2]) > 0 and int(stats[3]) > 0 and int(stats[4]) == 0, "native pool reuse/cleanup not verified"
            result[arm] = {"ok": True, "physical_leases_reused": int(stats[2]), "resets": int(stats[3])}
        except (AssertionError, RuntimeError, OSError, ValueError, http.client.HTTPException, sp.SubprocessError) as exc:
            result[arm] = {"ok": False, "reason": str(exc)[:400]}
        print("LARAVEL_SQL_PARITY", arm, compact(result[arm]), flush=True)
    (out / "parity.json").write_text(json.dumps(result, indent=2))
    raise SystemExit(0 if all(item["ok"] for item in result.values()) else 1)

arms = (("tensekai-classic","franken-classic","nginx-fpm") if mode == "classic"
        else ("isekai-pool","franken-octane","cairo-world"))
if fpm_diagnostic:
    arms = ("tensekai-classic","tensekai-fpm","nginx-fpm","franken-classic")
elif mode == "classic" and cairo_classic:
    arms += ("cairo-classic",)
paired=os.environ.get("LARAVEL_CLASSIC_CACHE_PAIR")=="1"
if pool_pair:
    arms=("tensekai-classic@direct","tensekai-classic@native-pool")
    cases=[case for case in cases if case[1] in ("/__classic_no_db","/db/get-pdo","/db/connect","/db/user","/db/search","/db/crud")]
    if os.environ.get("LARAVEL_MYSQL_PATH_PAIR")=="1":
        assert engine=="mysql"
        arms=("tensekai-classic@direct","tensekai-classic@native-pool","tensekai-classic@physical-detached","tensekai-classic@physical-async-read")
    if os.environ.get("LARAVEL_MYSQL_HANDLE_PAIR")=="1":
        assert engine=="mysql"
        arms=("tensekai-classic@direct","tensekai-classic@native-pool",
              "tensekai-classic@mysqlnd-change-user","tensekai-classic@mysqlnd-command-local")
if paired:
    # Full factorial on one binary/runner; rotate to counter time/order effects.
    arms=tuple(f"tensekai-classic@{m}M-{jit}" for m in (4,8) for jit in ("disable","tracing"))
orders = tuple(tuple((i + shift) % len(arms) for i in range(len(arms))) for shift in range(len(arms)))
all_samples=[]
(out/"pinning.json").write_text(json.dumps({"workers":workers,"service_cpus":service,"client_cpus":client,
                                           "available":cpus,"shared_client_service_cpu":bool(set(service.split(",")) & set(client.split(","))),"db_affinity":"unrestricted","orders":orders},indent=2))
for block,order in enumerate(orders):
    if os.environ.get("MYSQL_SCREEN_SMOKE")=="1" and block>0:
        break
    for arm_label in (arms[i] for i in order):
        arm,_,variant=arm_label.partition("@")
        cache_mib=4
        if paired:
            cache, jit=variant.split("-")
            cache_mib=int(cache[:-1])
            os.environ["LARAVEL_CLASSIC_JIT"]=jit
        folder=out/f"{block}-{arm_label}"
        folder.mkdir()
        pooled=pool_pair and variant!="direct"
        with start(arm,folder,cache_mib,pooled,variant) as (port,pid):
            verify(port)
            if paired:
                cache=json.loads(call(port,"GET","/__cache_probe"))
                assert cache["limit"]==f"{cache_mib}M" and 0<cache["used_bytes"]<=cache_mib*1024*1024,cache
                print("LARAVEL_CACHE_EVIDENCE",arm_label,compact(cache),flush=True)
            if arm=="isekai-pool" or pooled:
                for _ in range(8):
                    assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
            for c in ((1,64) if block%2==0 else (64,1)):
                for case in (cases if block%2==0 else cases[::-1]):
                    key=case[1].rsplit("/",1)[1]
                    load(port,pid,c,case,2,folder/f"{c}-{key}-warm.txt",False)
                    row=load(port,pid,c,case,6,folder/f"{c}-{key}.txt",True)
                    row.update(block=block,arm=arm_label,cache_mib=cache_mib,jit=os.environ.get("LARAVEL_CLASSIC_JIT"))
                    all_samples.append(row)
                    (out/"samples.json").write_text(json.dumps(all_samples,indent=2))
                    print(f"LARAVEL_{engine.upper()}_SAMPLE",compact(row),flush=True)
            verify(port)
            if pooled:
                for _ in range(8):
                    assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
            probes=[json.loads(call(port,"GET","/__classic_cost")) for _ in range(24)]
            assert all(p["ok"] for p in probes)
            (folder/"phase-probes.json").write_text(json.dumps(probes,indent=2))
            phases={key:statistics.median(p[key] for p in probes)/1000 for key in probes[0] if key.endswith("_ns")}
            print("CLASSIC_DB_PHASE_US",engine,arm_label,compact(phases),flush=True)
            empty()
        log_path=(folder/"server.log")
        log=log_path.read_text() if log_path.is_file() else ""
        if arm=="tensekai-fpm":
            assert "TENSEKAI_CLASSIC_FPM_ACTIVE transport=unix" in log,log[-4000:]
        if arm=="isekai-pool":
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
            assert "SAKER_NATIVE_RECYCLE " not in log, log[-4000:]
        if pool_pair:
            if engine=="mysql":
                m=re.search(r"MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true",log)
            else:
                m=re.search(r"POSTGRES_LIBPQ_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) saturated=\d+ drained=true",log)
            if pooled and variant.startswith("mysqlnd-"):
                assert not m,log[-4000:]
                h=re.search(r"MYSQL_HANDLE_POOL_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) denied=(\d+) drained=true",log)
                assert h and int(h[2])>0 and int(h[3])==int(h[1])+int(h[2]) and int(h[4])==0 and int(h[5])==0,log[-4000:]
                print("CLASSIC_MYSQLND_POOL_CONFIRMED",arm_label,h[0],flush=True)
            elif pooled:
                assert m and int(m[2])>0 and int(m[3])==int(m[1])+int(m[2]) and int(m[4])==0,log[-4000:]
                print("CLASSIC_NATIVE_POOL_CONFIRMED",arm_label,m[0],flush=True)
                if os.environ.get("LARAVEL_MYSQL_PATH_PROFILE")=="1":
                    acquisition=re.search(r"MYSQL_NATIVE_ACQUISITION ready=(\d+) slow=(\d+) batch_resets=(\d+)",log)
                    assert acquisition and (int(acquisition[1])+int(acquisition[2]))>0,log[-4000:]
                    print("MYSQL_CLASSIC_POOL_COUNTERS",arm_label,acquisition[0],flush=True)
            else:
                assert not m,log[-4000:]
        if arm == "cairo-classic":
            assert "serving scripts with no declaration, as PHP-FPM does" in log,log[-4000:]
        if arm == "tensekai-classic":
            assert "ISEKAI_WARM_FIXED32_READY" not in log, log[-4000:]
            if os.environ.get("LARAVEL_MYSQL_PATH_PROFILE")=="1":
                sapi=[line for line in log.splitlines() if re.search(r"PHRUNNER_SAPI_PROFILE worker=\d+ requests=\d+ samples=[1-9]\d*",line)]
                assert sapi,log[-4000:]
                for line in sapi:print("MYSQL_CLASSIC_SAPI_PHASES",arm_label,line,flush=True)
        (out/"samples.json").write_text(json.dumps(all_samples,indent=2))
expected=len(arms)*len(cases)*2*(1 if os.environ.get("MYSQL_SCREEN_SMOKE")=="1" else len(orders))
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
            data["memory_accounting"] = seq[0]["accounting"]
            for key in ("cgroup_memory_kib", "frontend_pss_kib", "rss_kib", "pss_kib", "rss_bytes", "pss_bytes"):
                if all(key in x for x in seq):
                    data[key] = statistics.median(x[key] for x in seq)
            row["arms"][arm] = data
        baseline = row["arms"][arms[0]]["rps"]
        row["rps_delta_pct"] = {arm: 100*(baseline/row["arms"][arm]["rps"]-1) for arm in arms[1:]}
        summary.append(row)
(out/"summary.json").write_text(json.dumps(summary, indent=2))
for row in summary:
    print("LARAVEL_MAIN_SQL_SUMMARY", compact(row), flush=True)
