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
    if (method_exists(Application::class, 'configure')) {
        file_put_contents($bootstrap, <<<'PHP'
<?php
return \Illuminate\Foundation\Application::configure(basePath: dirname(__DIR__))
        ->withRouting(using: static function (): void {
            \Illuminate\Support\Facades\Route::get('/probe/{value}', static fn (string $value) => response($value));
        })
        ->withExceptions(static function (\Illuminate\Foundation\Configuration\Exceptions $exceptions): void {})
        ->create();
PHP);
    } else {
        mkdir($root.'/config', 0777, true);
        file_put_contents($root.'/config/app.php', <<<'PHP'
<?php
return [
    'env' => 'production', 'debug' => false, 'url' => 'http://localhost',
    'timezone' => 'UTC', 'locale' => 'en', 'fallback_locale' => 'en',
    'providers' => [
        Illuminate\Auth\AuthServiceProvider::class,
        Illuminate\Broadcasting\BroadcastServiceProvider::class,
        Illuminate\Bus\BusServiceProvider::class,
        Illuminate\Cache\CacheServiceProvider::class,
        Illuminate\Foundation\Providers\ConsoleSupportServiceProvider::class,
        Illuminate\Cookie\CookieServiceProvider::class,
        Illuminate\Database\DatabaseServiceProvider::class,
        Illuminate\Encryption\EncryptionServiceProvider::class,
        Illuminate\Filesystem\FilesystemServiceProvider::class,
        Illuminate\Foundation\Providers\FoundationServiceProvider::class,
        Illuminate\Hashing\HashServiceProvider::class,
        Illuminate\Mail\MailServiceProvider::class,
        Illuminate\Notifications\NotificationServiceProvider::class,
        Illuminate\Pagination\PaginationServiceProvider::class,
        Illuminate\Pipeline\PipelineServiceProvider::class,
        Illuminate\Queue\QueueServiceProvider::class,
        Illuminate\Redis\RedisServiceProvider::class,
        Illuminate\Auth\Passwords\PasswordResetServiceProvider::class,
        Illuminate\Session\SessionServiceProvider::class,
        Illuminate\Translation\TranslationServiceProvider::class,
        Illuminate\Validation\ValidationServiceProvider::class,
        Illuminate\View\ViewServiceProvider::class,
        TensekaiFixtureRouteProvider::class,
    ],
    'aliases' => Illuminate\Support\Facades\Facade::defaultAliases()->toArray(),
];
PHP);
        file_put_contents($bootstrap, <<<'PHP'
<?php
if (!class_exists('TensekaiFixtureRouteProvider', false)) {
    class TensekaiFixtureRouteProvider extends \Illuminate\Foundation\Support\Providers\RouteServiceProvider {
        public function boot() {
            $this->routes(static function (): void {
                \Illuminate\Support\Facades\Route::get('/probe/{value}', static fn (string $value) => response($value));
            });
        }
    }
}
$app = new \Illuminate\Foundation\Application(dirname(__DIR__));
$app->singleton(\Illuminate\Contracts\Http\Kernel::class, \Illuminate\Foundation\Http\Kernel::class);
$app->singleton(\Illuminate\Contracts\Console\Kernel::class, \Illuminate\Foundation\Console\Kernel::class);
$app->singleton(\Illuminate\Contracts\Debug\ExceptionHandler::class, \Illuminate\Foundation\Exceptions\Handler::class);
return $app;
PHP);
    }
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
