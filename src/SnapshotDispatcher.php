<?php
declare(strict_types=1);

namespace Tensekai\Adapters\Laravel;

use Illuminate\Http\Request;

/** @internal Buffered snapshot ABI: only inside an independently qualified Zend/K128 world.
 * The engine owns admission, verified restoration and retirement on failure.
 * This is not a general persistent PHP loop or the native SAPI serve() path.
 */
final class SnapshotDispatcher
{
    public static function dispatch(\Illuminate\Foundation\Application $app, \Illuminate\Contracts\Http\Kernel $kernel, string $method,string $uri,string $body,array $headers):array{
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
        static $detail=null;
        $detail??=getenv('TENSEI_DETAIL')==='1';
        try {
            [$response,$handle,$terminate]=Lifecycle::dispatch($kernel,$request,$detail);
        } finally {
            Lifecycle::releaseDatabase($app);
        }
        $content=$response->getContent();
        if(!is_string($content))throw new \RuntimeException('Streaming unsupported');
        $out=[];
        foreach($response->headers->all() as $name=>$values)foreach($values as $value)$out[]=[$name,$value];
        // Fourth field is the existing C profiling contract. Laravel does not
        // call the Symfony fixture reset hook; report zero, not a fabricated count.
        return $detail?[$response->getStatusCode(),$out,$content,[$handle,$terminate,0]]:[$response->getStatusCode(),$out,$content];
    }
}
