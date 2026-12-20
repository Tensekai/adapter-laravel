<?php
declare(strict_types=1);
use Illuminate\Http\Request;
use Tensekai\Adapters\Laravel\Lifecycle;
if (getenv('GITHUB_ACTIONS') !== 'true' || getenv('SAKER_FIXTURE_DB') !== '1') throw new RuntimeException('CI fixture only');
$root=getenv('TENSEI_APP');
require $root.'/vendor/autoload.php';
if (!\Composer\InstalledVersions::isInstalled('tensekai/adapter-laravel')) {
    throw new RuntimeException('Packaged candidate not installed');
}
$GLOBALS['tensei_laravel_octane'] = null;
if (getenv('SAKER_ISEKAI_OCTANE') === '1') {
    $version = ltrim(\Composer\InstalledVersions::getPrettyVersion('laravel/octane') ?? '', 'v');
    if ($version !== '2.28.0' || getenv('SAKER_COMPARE_OCTANE') !== '1') {
        throw new RuntimeException('Expected pinned Octane and active service provider');
    }
    require __DIR__.'/isekai-octane-client.php';
    $worker = new \Laravel\Octane\Worker(
        new \Laravel\Octane\ApplicationFactory($root),
        new IsekaiOctaneFixtureClient(),
    );
    $worker->boot();
    $app = $worker->application();
    if (!$app->getProvider(\Laravel\Octane\OctaneServiceProvider::class)) {
        throw new RuntimeException('Octane provider did not boot');
    }
    $GLOBALS['tensei_laravel_octane'] = $worker;
    error_log('LARAVEL_ISEKAI_OCTANE_BOOT '.$version);
    unset($worker, $version);
} else {
    $app=require $root.'/bootstrap/app.php';
    $app->instance('fixture.boot',bin2hex(random_bytes(8)));
    $app->instance('fixture.autoload',bin2hex(random_bytes(8)));
    $app->scoped('fixture.scope',static fn()=>request()->header('X-Fixture-Identity'));
    $GLOBALS['tensei_laravel_kernel']=Lifecycle::bootstrap($app,Request::create('/'));
}
$GLOBALS['tensei_laravel_app']=$app;
unset($app,$root);
define('TENSEI_LARAVEL_DETAIL', getenv('TENSEI_DETAIL') === '1');
function tensei_http_dispatch(string $method,string $uri,string $body,array $headers):array{
    $server=['SERVER_PROTOCOL'=>'HTTP/1.1','SERVER_NAME'=>'localhost','SERVER_PORT'=>80,'HTTP_HOST'=>'localhost','REMOTE_ADDR'=>'127.0.0.1','HTTP_ACCEPT'=>'application/json'];
    $cookies=[];$form=[];
    foreach($headers as [$name,$value]){
        $key=strtoupper(str_replace('-','_',$name));
        if($key==='CONTENT_TYPE'||$key==='CONTENT_LENGTH')$server[$key]=$value;
        else $server['HTTP_'.$key]=$value;
        if($key==='COOKIE')foreach(explode(';',$value) as $part){
            $kv=explode('=',trim($part),2);
            if(count($kv)===2)$cookies[urldecode($kv[0])]=urldecode($kv[1]);
        }
    }
    if($method==='POST'&&str_starts_with($server['CONTENT_TYPE']??'','application/x-www-form-urlencoded'))parse_str($body,$form);
    $request=Request::create($uri,$method,$form,$cookies,[],$server,$body);
    $worker = $GLOBALS['tensei_laravel_octane'];
    if ($worker !== null) {
        $context = new \Laravel\Octane\RequestContext(['request' => $request]);
        [$request, $context] = app(\Laravel\Octane\Contracts\Client::class)->marshalRequest($context);
        try {
            $worker->handle($request, $context);
            if (isset($context->data['error'])) throw $context->data['error'];
            return $context->data['result'] ?? throw new RuntimeException('Octane sent no response');
        } finally {
            unset($context, $request);
            try {
                $worker->operationReleased();
            } finally {
                // Octane owns Laravel's reset. Never remove the existing SQL lease cleanup.
                Lifecycle::releaseDatabase($worker->application());
            }
        }
    }
    $kernel=$GLOBALS['tensei_laravel_kernel'];
    try {
        [$response,$handleNs,$terminateNs]=Lifecycle::dispatch($kernel,$request,TENSEI_LARAVEL_DETAIL);
    } finally {
        Lifecycle::releaseDatabase($GLOBALS['tensei_laravel_app']);
    }
    $content=$response->getContent();
    if(!is_string($content))throw new RuntimeException('Streaming unsupported');
    $out=[];
    foreach($response->headers->all() as $name=>$values)foreach($values as $value)$out[]=[$name,$value];
    $result=[$response->getStatusCode(),$out,$content];
    if (TENSEI_LARAVEL_DETAIL) {
        // http.c expects handle/terminate timings and fixture-owned reset count.
        // This fixture leaves Zend resets to the probe, not the PHP dispatcher.
        $result[]=[$handleNs,$terminateNs,0];
    }
    return $result;
}
if(getenv('TENSEI_RESET_MODE')==='disposable')return;
for($i=0;$i<64;$i++){
    [$status,$headers,$body]=tensei_http_dispatch('GET','/probe?bench=1','',[]);
    if($status!==200||$body!=='{"identity":null,"scope":null,"cookie":null,"header":null,"boot":null,"autoload":null}')throw new RuntimeException('neutral prewarm mismatch '.$status.' '.substr($body,0,300));
}
[$status,$headers,$body]=tensei_http_dispatch('GET','/__sandbox/prewarm','',[]);
$row=json_decode($body,true,512,JSON_THROW_ON_ERROR);
if($status!==200||$row['previous_config']!==null||$row['previous_binding']!==null||$row['identity']!==null||!$row['request_binding']||!$row['application_binding'])throw new RuntimeException('neutral sandbox prewarm mismatch');
tensei_http_dispatch('GET','/__jit','',[]);
// The prewarm must not snapshot a resolved request-scoped identity.
// Explicit experimental neutral metadata/service materialization only.
// No user, guard, rendered view, DB connection or application controller is cached.
if(getenv('TENSEI_LARAVEL_NEUTRAL_SERVICES')==='1'){
    Lifecycle::materializeNeutralServices($GLOBALS['tensei_laravel_app']);
}
$GLOBALS['tensei_laravel_app']->forgetScopedInstances();
unset($i,$status,$headers,$body,$row);
gc_collect_cycles();
