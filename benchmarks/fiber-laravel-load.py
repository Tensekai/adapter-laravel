"""One binary, one host, one PDO pool; only the wire-wait toggle changes."""
import base64, contextlib, http.client, json, os, re, signal, socket, subprocess as sp, sys, time
from pathlib import Path

binary, app, out = map(lambda p: Path(p).resolve(), sys.argv[1:])
assert os.environ.get("GITHUB_ACTIONS") == "true"
out.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(Path.cwd() / "experiments/isekai-memory"))
from service_metrics import snapshot, delta

def run(*args, timeout=15):
    return sp.check_output(args, text=True, timeout=timeout)

service=os.environ["ISEKAI_MYSQL_SERVICE"]
# Match the green single-owner test: parse only the disposable service's
# pinned public key, including a possible NUL suffix, and canonicalize it.
raw=run("docker","exec",service,"cat","/var/lib/mysql/public_key.pem").replace("\x00","").strip()
pem=re.fullmatch(r"-----BEGIN PUBLIC KEY-----\s+([A-Za-z0-9+/=\s]+?)\s+-----END PUBLIC KEY-----",raw)
assert pem, "Invalid disposable MySQL RSA public key"
der=base64.b64decode("".join(pem.group(1).split()),validate=True)
rsa=sp.run(["openssl","rsa","-pubin","-inform","DER","-pubout"],input=der,
           capture_output=True,check=True,timeout=10).stdout.decode("ascii")
def admin(sql):
    return run("docker","exec","-e","MYSQL_PWD=root-ci-password",service,
               "mysql","-uroot","-BN","-e",sql).strip()

def connections():
    return int(admin("SHOW GLOBAL STATUS LIKE 'Connections'").split()[1])

def wait_for(f, timeout):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        value=f()
        if value:return value
        time.sleep(.02)
    raise AssertionError("Expected state not observed before timeout")

base=dict(os.environ,SAKER_EXPERIMENTAL_FIXED32="1",SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR="1",
          SAKER_EXPERIMENTAL_FIXED32_MYSQL_POOL="1", SAKER_COMPARE_CALLBACK="1",SAKER_FIXTURE_DB="1",
          ISEKAI_NATIVE_HTTP_DIRECT="1",PHP_INI_SCAN_DIR="",USE_ZEND_ALLOC="1",APP_ENV="testing",
          APP_DEBUG="false",APP_RUNNING_IN_CONSOLE="false",APP_KEY="base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
          SESSION_DRIVER="array",CACHE_STORE="array",LOG_CHANNEL="stderr",
          PHRUNNER_DB_POOL_MAX_TOTAL="64",PHRUNNER_MYSQL_POOL_COUNT="1",
          PHRUNNER_MYSQL_POOL_1_NAME="benchmark",PHRUNNER_MYSQL_POOL_1_UPSTREAM="127.0.0.1:3306",
          PHRUNNER_MYSQL_POOL_1_USER="phrunner_ci",PHRUNNER_MYSQL_POOL_1_DB="phrunner_ci",
          PHRUNNER_MYSQL_POOL_1_PASSWORD="phrunner-ci-test-only",PHRUNNER_MYSQL_POOL_1_RSA_PUBLIC_KEY=rsa,
          PHRUNNER_MYSQL_POOL_1_MAX="64",PHRUNNER_MYSQL_POOL_1_KEEPALIVE_SECONDS="0",
          PHRUNNER_NATIVE_PHYSICAL="1",PHRUNNER_NATIVE_BATCH_RESET="1",
          PHRUNNER_NATIVE_MYSQL_SYNC_RESET="1",PHRUNNER_NATIVE_MYSQL_POLL_READ="1")

# Same immutable-manifest preflight as the established Fixed32 Laravel gate.
# Runtime-generated manifests must not touch the watched application tree.
manifest=out/"manifest"
manifest.mkdir()
base.update(APP_PACKAGES_CACHE=str(manifest/"packages.php"),APP_SERVICES_CACHE=str(manifest/"services.php"))
php=Path(".build-isekai-tsrm/php/bin/php").resolve()
boot=r"""require 'vendor/autoload.php'; $app=require 'bootstrap/app.php';
$app->instance('request',\Illuminate\Http\Request::create('/')); $app->make(\Illuminate\Contracts\Http\Kernel::class)->bootstrap();"""
sp.run([str(php),"-n","-r",boot],cwd=app,env=base,check=True,timeout=60)
for file in (manifest/"packages.php",manifest/"services.php"):
    assert file.is_file(),file
    file.chmod(0o444)

def compact(x): return json.dumps(x,separators=(",",":"),ensure_ascii=True)
cases=[
    ("GET","/probe?bench=1",'{"identity":null,"scope":null,"cookie":null,"header":null,"boot":null,"autoload":null}'),
    ("GET","/db/user",compact({"id":42,"name":"Author 42"})),
    ("GET","/db/search",compact([{"id":i,"title":f"Post {i}","author":f"Author {(i-1)%100+1}"} for i in range(100,125)])),
    ("POST","/db/crud",'{"ok":true}'),
]
cpus=sorted(os.sched_getaffinity(0))
assert len(cpus)>=4
service_cpus=",".join(map(str,cpus[:4]))
load_cpus=",".join(map(str,cpus[4:8] or cpus[:4]))
wrk=Path.cwd()/"benchmark-preflight/scripts/wrk.lua"
def call(port, method, path, expected=None, identity=None):
    con=http.client.HTTPConnection("127.0.0.1",port,timeout=15)
    try:
        headers={"Accept":"application/json"}
        if identity is not None:headers["X-Fixture-Identity"]=identity
        con.request(method,path,headers=headers)
        r=con.getresponse(); raw=r.read()
        assert r.status==200,(method,path,r.status,raw[:300])
        if expected is not None:assert raw==expected.encode(),(path,raw[:300])
        return json.loads(raw)
    finally:con.close()

@contextlib.contextmanager
def start(arm, folder, owners=4):
    folder.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    ini=folder/"php.ini"; cfg=folder/"server.toml"
    ini.write_text("max_execution_time=0\nmax_input_time=-1\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\n"
                   "opcache.enable=1\nopcache.enable_cli=1\nopcache.validate_timestamps=0\nopcache.file_update_protection=0\n"
                   "opcache.force_restart_timeout=0\nopcache.memory_consumption=128\nopcache.protect_memory=0\n"
                   "opcache.jit=tracing\nopcache.jit_buffer_size=128M\n")
    cfg.write_text(f'[server]\nlisten="127.0.0.1:{port}"\nphp_threads={owners}\nmax_inflight={owners*32}\n'
                   f'[application]\nroot={json.dumps(str(app))}\n[php]\nini={json.dumps(str(ini))}\npersistent=true\n')
    env=dict(base,SAKER_FIXTURE_MYSQL_WAIT_PROBE=str(arm),ISEKAI_FIXTURE_WIRE_MARKER=str(folder/"wire.done"))
    log=folder/"server.log"
    with log.open("w") as handle:
        p=sp.Popen(["taskset","-c",service_cpus,str(binary),"--config",str(cfg)],env=env,
                   stdout=handle,stderr=sp.STDOUT)
        try:
            wait_for(lambda:"PHrunner listening on" in log.read_text(),45)
            yield port,p.pid
        finally:
            if p.poll() is None:p.send_signal(signal.SIGTERM)
            try:p.wait(timeout=35)
            except sp.TimeoutExpired:p.kill();p.wait();raise
            if sys.exc_info()[0] is not None:
                print(log.read_text()[-6000:],flush=True)
            assert p.returncode==0,log.read_text()[-5000:]
    assert "ISEKAI_WARM_FIXED32_DRAINED" in log.read_text(),log.read_text()[-5000:]

def verify(port):
    for case in cases:call(port,*case)
    assert call(port,"POST","/__db_rollback")["rollback"] is True
    for _ in range(4): assert call(port,"POST","/__db_pool_isolation")["clean"] is True
    value=call(port,"GET","/__jit")
    assert value["opcache"] and value["jit"]["on"] and value["jit"]["kind"]==5,value
    for who in ("test-alpha",None,"test-beta",None):
        value=call(port,"GET","/probe?bench=1",identity=who)
        assert all(value[k]==who for k in ("identity","scope","cookie","header")),value

def load(port,c,case,seconds):
    method,path,expected=case
    raw=run("taskset","-c",load_cpus,"wrk","-t"+str(min(c,4)),"-c"+str(c),"-d"+str(seconds)+"s",
            "--timeout","10s","--latency","-s",str(wrk),f"http://127.0.0.1:{port}{path}",
            "--",method,expected,timeout=seconds+25)
    m=re.search(r"BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+) duration_us=(\d+) p50_us=(\d+) p95_us=(\d+) p99_us=(\d+)",raw)
    assert m and "Socket errors:" not in raw and "Non-2xx or 3xx responses:" not in raw,raw
    n,checked,bad,elapsed,p50,p95,p99=map(int,m.groups())
    assert n==checked and n>0 and bad==0 and elapsed>0,raw
    return dict(n=n,rps=n*1e6/elapsed,p95_ms=p95/1000,p99_ms=p99/1000)

# Use an observed in-flight MySQL command, not a timer or file set before PDO.
check=out/"wire-cancellation"
with start(1,check,1) as (port,pid):
    verify(port)
    with socket.create_connection(("127.0.0.1",port),timeout=5) as client:
        client.sendall(b"POST /__fiber_cancel HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        wait_for(lambda:admin("SELECT ID FROM information_schema.PROCESSLIST WHERE DB='phrunner_ci' AND INFO LIKE 'SELECT SLEEP(4)%'"),2)
        client.shutdown(socket.SHUT_RDWR)
    wait_for(lambda:(check/"wire.done").exists(),2)
    assert (check/"wire.done").read_text()=="cancelled"
    wait_for(lambda:admin("SELECT COUNT(*) FROM phrunner_ci.phrunner_bench_writes")=="0",5)
    verify(port)
stats=(check/"server.log").read_text()
assert re.search(r"MYSQL_NATIVE_STATS created=\d+ reused=\d+ reset=\d+ discarded=[1-9]\d* drained=true",stats),stats[-5000:]
assert re.search(r"ISEKAI_WARM_FIXED32_DRAINED admitted=\d+ completed=\d+ abandoned=1",stats),stats[-5000:]
print("LARAVEL_MYSQL_FIBER_QUERY_CANCEL_OK",flush=True)

rows=[]
for block, order in enumerate(((0,1),(1,0),(1,0),(0,1))):
    for arm in order:
        folder=out/f"b{block}-fiber{arm}"
        with start(arm,folder) as (port,pid):
            verify(port)
            for c in ((1,64) if block%2==0 else (64,1)):
                for case in (cases if block%2==0 else cases[::-1]):
                    load(port,c,case,2)
                    a=connections(); before=snapshot(pid)
                    row=load(port,c,case,5)
                    row.update(delta(before,snapshot(pid),row["n"]))
                    row.update(block=block,arm=arm,c=c,path=case[1],mysql_new_connections=connections()-a-1)
                    rows.append(row)
                    print("LARAVEL_FIBER_BENCH_SAMPLE",compact(row),flush=True)
            verify(port)
            assert admin("SELECT COUNT(*) FROM phrunner_ci.phrunner_bench_writes")=="0"
        log=(folder/"server.log").read_text()
        assert re.search(r"MYSQL_NATIVE_STATS created=\d+ reused=[1-9]\d* reset=[1-9]\d* discarded=0 drained=true",log),log[-5000:]
        (out/"samples.json").write_text(json.dumps(rows,indent=2))
assert len(rows)==64
print("LARAVEL_FIBER_BENCH_OK 64",flush=True)
