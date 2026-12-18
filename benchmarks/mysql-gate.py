#!/usr/bin/env python3
"""Correctness only: Laravel CRUD, exact payload and native physical MySQL lease evidence."""
import contextlib,http.client,json,os,pathlib,re,signal,socket,subprocess as sp,sys,time
binary,php,app,fixture,out=map(lambda p:pathlib.Path(p).resolve(),sys.argv[1:])
assert os.environ.get('GITHUB_ACTIONS')=='true'
for p in (app/'vendor/autoload.php',app/'bootstrap/app.php',fixture):
    if not p.is_file():raise FileNotFoundError(f'Laravel qualification input: {p}')
out.mkdir(parents=True,exist_ok=True)
ini=out/'php.ini'
ini.write_text('opcache.enable=1\nopcache.enable_cli=1\nopcache.jit=tracing\nopcache.jit_buffer_size=128M\nrealpath_cache_size=0\nvariables_order=GPCS\ndisplay_errors=0\nlog_errors=1\n')
env={k:v for k,v in os.environ.items() if not k.startswith(('TENSEI_','PHRUNNER_PROXY_','PHRUNNER_NATIVE_','SAKER_'))}
env.update(PHP_INI_SCAN_DIR='',USE_ZEND_ALLOC='1',APP_ENV='testing',APP_DEBUG='false',APP_KEY='base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=',SESSION_DRIVER='array',CACHE_STORE='array',LOG_CHANNEL='stderr',SAKER_FIXTURE_DB='1',SAKER_FIXTURE_LOCAL_APP='1')
pool=dict(PHRUNNER_NATIVE_MYSQL='1',PHRUNNER_NATIVE_BATCH_RESET='1',PHRUNNER_NATIVE_PHYSICAL='1',PHRUNNER_NATIVE_MYSQL_POLL_READ='1',PHRUNNER_PROXY_UPSTREAM='127.0.0.1:13306',PHRUNNER_PROXY_USER='phrunner_ci',PHRUNNER_PROXY_DB='phrunner_ci',PHRUNNER_PROXY_PASSWORD='phrunner-ci-test-only',PHRUNNER_PROXY_UPSTREAM_PASSWORD='phrunner-ci-test-only',PHRUNNER_PROXY_MAX='8')
cases=[
 ('GET','/db/user',{'id':42,'name':'Author 42'}),
 ('GET','/db/search',[{'id':i,'title':f'Post {i}','author':f'Author {(i-1)%100+1}'} for i in range(100,125)]),
 ('POST','/db/crud',{'ok':True}),
]
@contextlib.contextmanager
def server(name,command,settings):
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    log=out/(name+'.log')
    with log.open('wb') as fd:
        proc=sp.Popen(command(port),env=settings,cwd=app,stdout=fd,stderr=sp.STDOUT)
        try:
            for _ in range(120):
                if proc.poll() is not None:raise RuntimeError(name+' stopped before readiness')
                try:
                    with socket.create_connection(('127.0.0.1',port),.5):break
                except OSError:time.sleep(.25)
            else:raise RuntimeError(name+' was not ready')
            yield port
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:proc.wait(timeout=35)
                except sp.TimeoutExpired:proc.kill();proc.wait();raise
    if name!='classic' and proc.returncode!=0:raise RuntimeError(f'{name} exited with {proc.returncode}')
def call(port,method,path):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
    try:
        c.request(method,path,headers={'Accept':'application/json'})
        r=c.getresponse();raw=r.read()
        if r.status!=200:raise AssertionError((method,path,r.status,raw[:300]))
        return raw
    finally:c.close()
def empty():
    status=sp.check_output(['docker','exec','saker-fixture-mysql','mysql','-N','-B','-h127.0.0.1','-P13306','-uphrunner_ci','-pphrunner-ci-test-only','phrunner_ci','-e','SELECT COUNT(*) FROM phrunner_bench_writes'],text=True,timeout=10).strip()
    if status!='0':raise AssertionError('CRUD/rollback left rows behind')
with server('classic',lambda port:[str(php),'-c',str(ini),'-S',f'127.0.0.1:{port}',str(app/'public/index.php')],env) as p:
    baseline={}
    for method,path,want in cases:
        body=call(p,method,path)
        if json.loads(body)!=want:raise AssertionError(('classic',method,path))
        baseline[path]=body
    if json.loads(call(p,'POST','/__db_rollback')).get('rollback') is not True:raise AssertionError('Classic rollback')
    empty()
for label,settings in [('isekai-direct',{}),('isekai-native-pool',pool)]:
    settings=dict(env,**settings,TENSEI_BOOTSTRAP=str(fixture),TENSEI_APP=str(app),TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH='128',TENSEI_SCAN_VEC='128',TENSEI_NATIVE_PREFIX='all',TENSEI_MAP_COPY='block256',SAKER_EXPERIMENTAL_FIXED32_ACCELERATOR='1')
    with server(label,lambda port:[str(binary),str(port),str(ini),'1'],settings) as p:
        for _ in range(44):
            for method,path,_ in cases:
                if call(p,method,path)!=baseline[path]:raise AssertionError((label,method,path,'body mismatch'))
        for _ in range(4):
            if json.loads(call(p,'POST','/__db_rollback')).get('rollback') is not True:raise AssertionError(label+' rollback')
        if label=='isekai-native-pool':
            for _ in range(4):
                if json.loads(call(p,'POST','/__db_pool_isolation')).get('clean') is not True:raise AssertionError('Unclean pooled connection')
        empty()
    log=(out/(label+'.log')).read_text()
    count=140 if label=='isekai-native-pool' else 136
    if not re.search(rf'TENSEI_TRACKED_PROFILE mode=tracked-verified scans={count} checks={count}\b',log):
        raise AssertionError('Incomplete verified restore')
    if not re.search(rf'TENSEI_EPOCH_PROFILE K=128 requests={count}\b[^\n]*\brearms=[1-9]\d*',log):
        raise AssertionError('No K128 rearm')
    if label=='isekai-native-pool':
        counts=re.findall(r'^MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true$',log,re.M)
        leases=re.findall(r'^MYSQL_NATIVE_PHYSICAL leases=(\d+)$',log,re.M)
        if len(counts)!=1 or len(leases)!=1:raise AssertionError('Native pool lifecycle missing')
        created,reused,reset,discarded=map(int,counts[0])
        if not(created>0 and reused>0 and discarded==0 and reset>=int(leases[0])>=count):
            raise AssertionError('Physical pool reuse and clean drain not proven')
        print(f'LARAVEL_NATIVE_POOL_VERIFIED created={created} reused={reused} reset={reset} leases={leases[0]} drained=true')
    elif 'MYSQL_NATIVE_READY' in log:raise AssertionError('Direct control unexpectedly used a pool')
    print(f'LARAVEL_DB_PARITY_OK mode={label} checked={count} K128 user/search/CRUD/rollback',flush=True)
