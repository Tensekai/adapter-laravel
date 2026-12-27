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
    public static function dispatch(\Illuminate\Foundation\Application $app, \Illuminate\Contracts\Http\Kernel $kernel, string $method,string $uri,string $body,array $headers, ?array $serverMetadata=null, bool $nativeLifecycle=false, bool $canonicalHeaders=false, bool $nativeGlobalRestore=false,bool $nativeShutdown=false):array{
        if($nativeGlobalRestore&&(!$canonicalHeaders||!function_exists('tensekai_snapshot_registration')||!(new \ReflectionFunction('tensekai_snapshot_registration'))->isInternal()||\tensekai_snapshot_registration()))
            throw new \RuntimeException('Native world restoration required');
        if($nativeLifecycle&&!\tensekai_snapshot_cleanup(static fn()=>Lifecycle::releaseDatabase($app)))
            throw new \RuntimeException('Native Laravel cleanup registration failed');
        $previous=null;
        if($serverMetadata===null){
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
        }else{
            // The ingress owns authority, scheme, protocol and CGI normalization.
            // Never derive trusted server fields from a request header.
            $server=$serverMetadata;
            if(($server['REQUEST_METHOD']??null)!==$method||($server['REQUEST_URI']??null)!==$uri)
                throw new \RuntimeException('Invalid snapshot request metadata');
            $contentType=$server['CONTENT_TYPE']??'';
            $type=$contentType===''?'':strtolower(trim(explode(';',$contentType,2)[0]));
            if(str_starts_with($type,'multipart/')&&$type!=='multipart/form-data'){if($nativeShutdown&&\tensekai_snapshot_finalize_shutdown()!==null&&!$nativeLifecycle)Lifecycle::releaseDatabase($app);return [415,[],''];}
            $query=[];
            if(($queryString=$server['QUERY_STRING']??'')!=='')parse_str($queryString,$query);
            $form=[];$files=[];
            if($type==='multipart/form-data'){
                if(!function_exists('request_parse_body')){if($nativeShutdown&&\tensekai_snapshot_finalize_shutdown()!==null&&!$nativeLifecycle)Lifecycle::releaseDatabase($app);return [501,[],'Native multipart parser requires PHP 8.4 or later'];}
                try {[$form,$files]=request_parse_body();}
                catch (\RequestParseBodyException) {if($nativeShutdown&&\tensekai_snapshot_finalize_shutdown()!==null&&!$nativeLifecycle)Lifecycle::releaseDatabase($app);return [400,[],''];}
                // The native parser consumed the multipart input and owns
                // all temporary files until the logical request completes.
                $body='';
            }
            if($type==='application/x-www-form-urlencoded'&&in_array($method,['POST','PUT','PATCH','DELETE'],true))
                parse_str($body,$form);
            $cookies=[];
            if(($cookieHeader=$server['HTTP_COOKIE']??'')!=='')foreach(explode(';',$cookieHeader) as $part){
                $pair=explode('=',trim($part),2);
                if(count($pair)!==2||$pair[0]==='')continue;
                $name=str_replace(['.',' '],'_',rawurldecode($pair[0]));
                if(str_contains($name,'[')){if($nativeShutdown&&\tensekai_snapshot_finalize_shutdown()!==null&&!$nativeLifecycle)Lifecycle::releaseDatabase($app);return [501,[],''];}
                if(!array_key_exists($name,$cookies))$cookies[$name]=rawurldecode($pair[1]);
            }
            $request=new Request($query,$form,[],$cookies,$files,$server,$body);
            // In the native canonical ABI both vectors come from the same
            // Rust ingress map; ServerBag has already normalized these fields.
            // Fall back to the original overlay on any ambiguity or special
            // authorization/CGI alias. The default API remains unchanged.
            if(!$canonicalHeaders||isset($server['HTTP_CONTENT_LENGTH'],$server['CONTENT_LENGTH'])
                ||isset($server['HTTP_CONTENT_TYPE'],$server['CONTENT_TYPE'])
                ||isset($server['HTTP_PHP_AUTH_USER'])||isset($server['HTTP_PHP_AUTH_PW'])
                ||isset($server['HTTP_PHP_AUTH_DIGEST'])||isset($server['PHP_AUTH_USER'])
                ||isset($server['PHP_AUTH_PW'])||isset($server['PHP_AUTH_DIGEST'])
                ||isset($server['REDIRECT_HTTP_AUTHORIZATION'])){
                $fields=[];
                foreach($headers as [$name,$value])$fields[strtolower($name)][]=$value;
                foreach($fields as $name=>$values)$request->headers->set($name,$values);
            }
            // The qualified native world restores these exact arrays and their
            // references before admitting another request. Outside that ABI,
            // retain the original save/restore behavior.
            if(!$nativeGlobalRestore)$previous=[$_SERVER,$_GET,$_POST,$_COOKIE,$_FILES,$_REQUEST];
            $_SERVER=$server;$_GET=$query;$_POST=$method==='POST'?$form:[];$_COOKIE=$cookies;$_FILES=$files;
            $_REQUEST=[];
            foreach(str_split(ini_get('request_order')?:ini_get('variables_order')) as $source){
                $values=match($source){'G'=>$_GET,'P'=>$_POST,'C'=>$_COOKIE,default=>[]};
                if($values!==[])$_REQUEST=$_REQUEST===[]?$values:array_replace_recursive($_REQUEST,$values);
            }
        }
        try {
            static $detail=null;
            $detail??=getenv('TENSEI_DETAIL')==='1';
            $handle=$terminate=0;
            $response=null;
            $streamed=false;
            $streamRejected=false;
            $ok=true;
            try {
                if($detail)$t=hrtime(true);
                $response=$kernel->handle($request);
                if($detail)$handle=hrtime(true)-$t;
                if(!is_string($response->getContent())){
                    $content='';
                    if(!$request->isMethod('HEAD')&&!in_array($response->getStatusCode(),[204,205,304],true)){
                        $out=[];
                        foreach($response->headers->all() as $name=>$values)foreach($values as $value)$out[]=[$name,$value];
                        if(!function_exists('tensekai_snapshot_stream_requested')||!\tensekai_snapshot_stream_requested()||
                            !\tensekai_snapshot_stream_start($response->getStatusCode(),$out)){
                            // Declared route is required before committing bytes.
                            // Application already ran: never replay it in Classic.
                            $streamRejected=true;
                        }else{
                            $streamed=true;
                            try{$response->sendContent();}
                            catch(\Throwable $e){$ok=false;}
                        }
                    }
                }
            } finally {
                try {
                    if($response!==null){
                        if($detail)$t=hrtime(true);
                        $kernel->terminate($request,$response);
                        if($detail)$terminate=hrtime(true)-$t;
                    }
                } finally {
                    if(!$nativeLifecycle)Lifecycle::releaseDatabase($app);
                }
            }

            if(!$streamed){
                $content=$response->getContent();
                if(!is_string($content))$content='';
                $out=[];
                foreach($response->headers->all() as $name=>$values)foreach($values as $value)$out[]=[$name,$value];
            }
            if($nativeShutdown){
                $tail=\tensekai_snapshot_finalize_shutdown();
                if($tail!==null){
                    if($streamed&&$tail!=='')$ok=\tensekai_snapshot_stream_write($tail)&&$ok;
                    elseif(!$streamRejected&&!$request->isMethod('HEAD')&&!in_array($response->getStatusCode(),[204,205,304],true))$content.=$tail;
                    if(!$nativeLifecycle)Lifecycle::releaseDatabase($app);
                }
            }
            if($streamed){\tensekai_snapshot_stream_end($ok);return [$response->getStatusCode(),[],''];}
            if($streamRejected)return [501,[],'Streaming route is not enabled'];
            // Fourth field is the existing C profiling contract. Laravel does not
            // call the Symfony fixture reset hook; report zero, not a fabricated count.
            return $detail?[$response->getStatusCode(),$out,$content,[$handle,$terminate,0]]:[$response->getStatusCode(),$out,$content];
        } finally {
            if(!$nativeLifecycle&&$previous!==null)[$_SERVER,$_GET,$_POST,$_COOKIE,$_FILES,$_REQUEST]=$previous;
        }
    }
}
