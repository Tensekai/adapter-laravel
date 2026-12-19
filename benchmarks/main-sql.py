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
topology = os.environ.get("LARAVEL_CLASSIC_TOPOLOGY") == "1"
if topology:
    assert mode == "classic"
assert mode in ("classic", "isekai"), mode
if mode == "classic":
    assert os.environ.get("LARAVEL_SQL_PARITY") != "1"
sys.path.insert(0, str(pathlib.Path.cwd() / "experiments/isekai-memory"))
from service_metrics import snapshot, delta

def compact(row):
    return json.dumps(row, separators=(",", ":"), ensure_ascii=True)

cases = [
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
if mode == "isekai":
    if engine == "postgres":
        pool = dict(PHRUNNER_PG_POOL_DSN="host=127.0.0.1 port=15432 dbname=phrunner_ci user=phrunner_ci password="
                    +env["PHRUNNER_BENCH_PASSWORD"]+" sslmode=disable connect_timeout=5",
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

def listen_port(excluded):
    # Release the ephemeral reservation immediately before the actual listener starts.
    while True:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        if port not in excluded:
            excluded.add(port)
            return port

def wait_for_listener(port, process, label):
    deadline = time.monotonic() + 90
    while True:
        if process.poll() is not None:
            raise RuntimeError(f"{label} exited with {process.returncode}")
        try:
            with socket.create_connection(("127.0.0.1", port), .3):
                return
        except OSError:
            if time.monotonic() > deadline:
                raise RuntimeError(f"{label} not ready on {port}")
            time.sleep(.1)

@contextlib.contextmanager
def start_classic_topology(arm, folder, port, ini):
    # A common HTTP proxy holds frontend behavior constant. One 4-thread
    # server vs four 1-thread copies, identical binary/app/INI/CPU placement.
    counts = [workers] if arm == "tensekai-classic-threads-proxy" else [1]*workers
    ports = {port}
    backends = []
    processes = []
    try:
        with (folder / "server.log").open("wb") as fd:
            for index, threads in enumerate(counts):
                backend_port = listen_port(ports)
                cfg = folder / f"backend-{index}.toml"
                cfg.write_text(f'[server]\nlisten="127.0.0.1:{backend_port}"\nphp_threads={threads}\nmax_inflight={threads*32}\n'
                               f'[application]\nroot={json.dumps(str(classic_app))}\npublic="public"\n'
                               f'[php]\nini={json.dumps(str(ini))}\npersistent=false\nentrypoints=["/index.php"]\n')
                proc = sp.Popen(["taskset","-c",service,str(binary),"--config",str(cfg)],
                                cwd=classic_app,env=env,stdout=fd,stderr=sp.STDOUT)
                processes.append(proc)
                wait_for_listener(backend_port, proc, f"{arm} backend {index}")
                verify(backend_port)
                backends.append(backend_port)

            upstream = "".join(f"server 127.0.0.1:{p};\n" for p in backends)
            cfg = folder / "proxy.conf"
            cfg.write_text(
                "pid proxy.pid;\nworker_processes 2;\nerror_log stderr warn;\n"
                "events { worker_connections 1024; }\nhttp {\n access_log off;\n"
                " client_body_temp_path body;\n proxy_temp_path proxy;\n fastcgi_temp_path fastcgi;\n"
                " uwsgi_temp_path uwsgi;\n scgi_temp_path scgi;\n"
                " upstream origin {\n" + upstream + " keepalive 32;\n }\n"
                f" server {{ listen 127.0.0.1:{port};\n"
                "  location / { proxy_http_version 1.1; proxy_set_header Connection \"\";\n"
                "   proxy_next_upstream off; proxy_pass http://origin; }\n }\n}\n"
            )
            proxy = sp.Popen(["taskset","-c",service,"/usr/sbin/nginx","-p",str(folder)+"/",
                             "-c",str(cfg),"-g","daemon off;"],stdout=fd,stderr=sp.STDOUT)
            processes.append(proxy)
            wait_for_listener(port, proxy, f"{arm} frontend")
        yield port, tuple(p.pid for p in processes)
    finally:
        # Stop frontend first so no new work arrives while origins drain.
        errors = []
        for proc in reversed(processes):
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=20)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            if proc.returncode not in (0, -15):
                errors.append((proc.pid, proc.returncode))
        if errors and sys.exc_info()[0] is None:
            raise RuntimeError(f"{arm} process failures: {errors}")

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
    if topology and arm.startswith("tensekai-classic-"):
        with start_classic_topology(arm, folder, port, ini) as session:
            yield session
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
    if isinstance(pid, tuple):
        samples = [snapshot(root) for root in pid]
        merged = {k: sum(sample[k] for sample in samples)
                  for k in ("cpu_ticks", "minor", "major", "rss_kib", "pss_kib")}
        merged["pids"] = sorted({n for sample in samples for n in sample["pids"]})
        return merged
    if pid is not None:
        return snapshot(pid)
    raw=cmd("curl","-fsS","--max-time","10","--unix-socket","/var/run/docker.sock",
            "http://localhost/containers/tensekai-mysql-franken/stats?stream=false&one-shot=true")
    stats=json.loads(raw)
    return {"cpu_ns": stats["cpu_stats"]["cpu_usage"]["total_usage"],
            "cgroup_memory_kib": stats["memory_stats"]["usage"]/1024}

def load(port, pid, c, case, seconds, log, measured):
    method,path,want=case
    before=measure_service(pid) if measured else None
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
        if pid is None:
            metrics=dict(cpu_us_per_response=(after["cpu_ns"]-before["cpu_ns"])/n/1000,
                         cgroup_memory_kib=after["cgroup_memory_kib"], accounting="docker-cgroup")
        else:
            metrics=dict(delta(before,after,n),accounting="proc-tree")
        assert metrics["cpu_us_per_response"]>0, metrics
        return dict(path=path,c=c,requests=n,elapsed_us=elapsed,rps=n*1e6/elapsed,
                    p50_ms=p50/1000,p95_ms=p95/1000,p99_ms=p99/1000,**metrics)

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
if topology:
    arms = ("tensekai-classic-threads-proxy","tensekai-classic-processes-proxy","nginx-fpm")
elif mode == "classic" and cairo_classic:
    arms += ("cairo-classic",)
orders = tuple(tuple((i + shift) % len(arms) for i in range(len(arms))) for shift in range(len(arms)))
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
            if arm=="isekai-pool":
                for _ in range(8):
                    assert json.loads(call(port,"POST","/__db_pool_isolation"))["clean"] is True
            for c in ((1,64) if block%2==0 else (64,1)):
                for case in (cases if block%2==0 else cases[::-1]):
                    key=case[1].rsplit("/",1)[1]
                    load(port,pid,c,case,2,folder/f"{c}-{key}-warm.txt",False)
                    row=load(port,pid,c,case,6,folder/f"{c}-{key}.txt",True)
                    row.update(block=block,arm=arm)
                    all_samples.append(row)
                    (out/"samples.json").write_text(json.dumps(all_samples,indent=2))
                    print(f"LARAVEL_{engine.upper()}_SAMPLE",compact(row),flush=True)
            verify(port)
            empty()
        log=(folder/"server.log").read_text()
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
        if arm == "cairo-classic":
            assert "serving scripts with no declaration, as PHP-FPM does" in log,log[-4000:]
        if arm.startswith("tensekai-classic"):
            assert "ISEKAI_WARM_FIXED32_READY" not in log, log[-4000:]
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
            keys = ("rps", "p95_ms", "p99_ms", "cpu_us_per_response")
            data = {key:statistics.median(x[key] for x in seq) for key in keys}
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
