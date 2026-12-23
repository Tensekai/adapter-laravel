<?php
declare(strict_types=1);

use Illuminate\Contracts\Console\Kernel;
use Illuminate\Foundation\Application;
use Illuminate\Http\Request;
use Illuminate\Routing\CompiledRouteCollection;
use Tensekai\Adapters\Laravel\Lifecycle;
use Tensekai\Adapters\Laravel\SnapshotDispatcher;

require dirname(__DIR__).'/vendor/autoload.php';

[, $mode, $root] = $argv;
$bootstrap = $root.'/bootstrap/app.php';
if ($mode === 'compile') {
    mkdir($root.'/bootstrap/cache', 0777, true);
    symlink(dirname(__DIR__).'/vendor', $root.'/vendor');
    file_put_contents($root.'/composer.json', '{}');
    file_put_contents($bootstrap, <<<'PHP'
<?php
return \Illuminate\Foundation\Application::configure(basePath: dirname(__DIR__))
    ->withRouting(using: static function (): void {
        \Illuminate\Support\Facades\Route::get('/probe/{value}', static fn (string $value) => response($value));
    })
    ->create();
PHP);
    $app = require $bootstrap;
    $console = $app->make(Kernel::class);
    if ($console->call('route:cache') !== 0) throw new RuntimeException($console->output());
    exit(0);
}

/** @var Application $app */
$app = require $bootstrap;
$path = $app->getCachedRoutesPath();
if (!is_file($path)) throw new RuntimeException('Missing deploy-time route cache');
$hash = hash_file('sha256', $path);
if ($hash === false) throw new RuntimeException('Cannot read deploy-time route cache');
$kernel = Lifecycle::bootstrap($app, Request::create('/'));
if (!($app->make('router')->getRoutes() instanceof CompiledRouteCollection)) {
    throw new RuntimeException('Laravel did not load the compiled route collection');
}
[$status, , $body] = SnapshotDispatcher::dispatch($app, $kernel, 'GET', '/probe/cache', '', []);
if ($status !== 200 || $body !== 'cache' || hash_file('sha256', $path) !== $hash) {
    throw new RuntimeException('The packaged adapter did not dispatch the cached route');
}
echo "LARAVEL_DEPLOY_ROUTE_CACHE_OK $hash\n";
