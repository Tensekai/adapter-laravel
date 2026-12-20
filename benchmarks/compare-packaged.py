#!/usr/bin/env python3
"""Screen the shared optimized runtime on real Laravel without Symfony source patches."""
import json,os,pathlib,statistics,subprocess,sys
fixture=pathlib.Path(__file__).resolve().with_name("laravel.php")
original_fixture=fixture.read_bytes()
packaged_fixture=pathlib.Path(os.environ["TENSEKAI_PACKAGED_FIXTURE"]).read_bytes()
root,app,suite,out=map(lambda x:pathlib.Path(x).resolve(),sys.argv[1:])
here=pathlib.Path(__file__).resolve().parent
out.mkdir(parents=True,exist_ok=True)
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
flags=dict(TENSEI_RESET_MODE='tracked',TENSEI_TRACKED_EPOCH=128,TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC=128,TENSEI_NEUTRAL_BOOT=1,TENSEI_MAP_COPY='block256',TENSEI_OWNERS=4,TENSEI_REPEATS=1,TENSEI_SECONDS=10,TENSEI_MM_SPLIT=0,TENSEI_MM_EXACT=0,TENSEI_MM_CENSUS=0)
def run(label,arm,adaptive,extra):
    dest=out/label;dest.mkdir(exist_ok=True)
    build=root/arm
    env=dict(base,**{k:str(v) for k,v in dict(flags,TENSEI_Z25_ADAPTIVE=int(adaptive),**extra).items()})
    (dest/'flags.json').write_text(json.dumps({k:v for k,v in env.items() if k.startswith('TENSEI_')},indent=2))
    with (dest/'driver.log').open('w') as log:
        p=subprocess.run([sys.executable,'-u',str(here/'laravel-client.py'),str(build/'target/release/tensei-http-probe'),str(build/'php/bin/php'),str(app),str(suite),str(dest)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=300)
    if p.returncode:
        print((dest/'driver.log').read_text()[-20000:],flush=True);raise SystemExit(label+' failed')
    print('TENSEI_LARAVEL_OK',label,flush=True)
    return json.loads((dest/'samples.json').read_text()) if not extra.get('TENSEI_GATE_ONLY') else None
def gate(k,o):
    return dict(TENSEI_GATE_ONLY=1,TENSEI_Z2_LONG_GATE=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k,TENSEI_OWNERS=o)

# Exact historical isolated fixture, same flags, same runner, balanced order.
fixture.write_bytes(packaged_fixture)
names=['combined','rust-pgo-only','php-pgo-only','rustlto']
for arm in names:
    for k in (1,128):
        for o in (1,4):
            run(f'gate-{arm}-{k}-{o}',arm,False,gate(k,o))
raw=[]
for block in range(4):
    rows={}
    order=names[block:]+names[:block]
    for arm in order:
        rows[arm]=run(f'pair-{block}-{arm}',arm,False,dict(TENSEI_Z27_HOLDOUT=1,TENSEI_ORDER=block%2))
    raw.append(rows)
    (out/'raw.json').write_text(json.dumps(raw,indent=2))
report={}
for arm in names:
    report[arm]={}
    for c in (1,64):
        pairs=[(next(x for x in b[arm] if x['concurrency']==c),next(x for x in b['combined'] if x['concurrency']==c)) for b in raw]
        report[arm][str(c)]={m:dict(median=statistics.median(a[m] for a,b in pairs),min=min(a[m] for a,b in pairs),max=max(a[m] for a,b in pairs),ratio=statistics.median(a[m]/b[m] for a,b in pairs)) for m in ('rps','cpu_us_per_response','p99_ms')}
print('HISTORIC_PGO_FACTORIAL',json.dumps(report),flush=True)
(out/'summary.json').write_text(json.dumps(report,indent=2))
