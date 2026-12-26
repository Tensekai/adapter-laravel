<?php
declare(strict_types=1);

namespace Tensekai\Adapters\Laravel;

use Illuminate\Config\Repository;
use Illuminate\Container\Container;
use Illuminate\Foundation\Application;
use Illuminate\Foundation\Http\Kernel;
use Illuminate\Http\JsonResponse;
use Illuminate\Support\Facades\Facade;
use Symfony\Component\HttpFoundation\Request as FoundationRequest;

/** @internal Framework-only code preparation before the actual app factory. */
final class NeutralWarmup
{
    /** Stock Laravel classes commonly first loaded by auth, sessions,
     * cookies and response creation. No user controller/provider is invoked. */
    private const FRAMEWORK_LAZY_CLASSES = [
        \Illuminate\Support\Facades\Auth::class,
        \Illuminate\Auth\SessionGuard::class,
        \Illuminate\Auth\GuardHelpers::class,
        \Illuminate\Contracts\Auth\StatefulGuard::class,
        \Illuminate\Contracts\Auth\Guard::class,
        \Illuminate\Contracts\Auth\SupportsBasicAuth::class,
        \Illuminate\Auth\EloquentUserProvider::class,
        \Illuminate\Contracts\Auth\UserProvider::class,
        \Illuminate\Hashing\HashServiceProvider::class,
        \Illuminate\Hashing\HashManager::class,
        \Illuminate\Support\Manager::class,
        \Illuminate\Contracts\Hashing\Hasher::class,
        \Illuminate\Session\SessionManager::class,
        \Illuminate\Session\ArraySessionHandler::class,
        \Illuminate\Session\Store::class,
        \Illuminate\Contracts\Session\Session::class,
        \Illuminate\Support\Timebox::class,
        \Illuminate\Cookie\CookieJar::class,
        \Illuminate\Contracts\Cookie\QueueingFactory::class,
        \Illuminate\Contracts\Cookie\Factory::class,
        \Illuminate\Support\Facades\Cookie::class,
        \Illuminate\Routing\ResponseFactory::class,
        \Illuminate\Contracts\Routing\ResponseFactory::class,
        \Illuminate\Routing\Redirector::class,
        \Illuminate\Routing\UrlGenerator::class,
        \Illuminate\Contracts\Routing\UrlGenerator::class,
        \Illuminate\View\Component::class,
    ];

    public static function prepare(): void
    {
        foreach (self::FRAMEWORK_LAZY_CLASSES as $class) {
            if (!class_exists($class) && !interface_exists($class, false) && !trait_exists($class, false)) {
                throw new \RuntimeException("Framework warmup class missing: ".$class);
            }
        }
        // No user application exists yet. Keep the pre-existing static
        // framework pointers exactly as they were before this isolated pass.
        $container = (static fn() => Container::$instance)->bindTo(null, Container::class)();
        $facades = (static fn() => [Facade::$app, Facade::$resolvedInstance])->bindTo(null, Facade::class)();
        $methodOverride = (static fn() => FoundationRequest::$httpMethodParameterOverride)->bindTo(null, FoundationRequest::class)();
        try {
            // Only Laravel's built-in base providers; no Application::configure,
            // no app bootstrap/config, user providers, middleware, route files,
            // DB, external service, or existing application event dispatcher.
            $sandbox = new Application(__DIR__);
            $sandbox->instance('config', new Repository(['app'=>['timezone'=>'UTC']]));
            $sandbox->bootstrapWith([]);
            Facade::clearResolvedInstances();
            Facade::setFacadeApplication($sandbox);
            $router = $sandbox->make('router');
            $router->get('/__tensekai_neutral', static fn() => new JsonResponse(['neutral'=>true]));
            $kernel = new Kernel($sandbox, $router);
            for ($i=0; $i<64; $i++) {
                [$status,$headers,$body] = SnapshotDispatcher::dispatch(
                    $sandbox, $kernel, 'GET', '/__tensekai_neutral', '', []
                );
                if ($status!==200 || $body!=='{"neutral":true}') {
                    throw new \RuntimeException('Neutral framework warmup failed');
                }
            }
        } finally {
            // No synthetic application or response state may remain attached
            // to the actual factory or the sealed world.
            unset($kernel,$router,$sandbox,$status,$headers,$body);
            Container::setInstance($container);
            (static function (array $state): void {
                [Facade::$app, Facade::$resolvedInstance] = $state;
            })->bindTo(null, Facade::class)($facades);
            (static function (bool $enabled): void {
                FoundationRequest::$httpMethodParameterOverride = $enabled;
            })->bindTo(null, FoundationRequest::class)($methodOverride);
            gc_collect_cycles();
        }
    }
    // Resolve only framework-owned bindings. A replaced service or custom
    // driver is never guessed or called by automatic initialization.
    private static function stockBinding(Application $app,string $abstract,string $provider): bool
    {
        $binding=$app->getBindings()[$app->getAlias($abstract)]['concrete']??null;
        return $binding instanceof \Closure &&
            (new \ReflectionFunction($binding))->getFileName()===(new \ReflectionClass($provider))->getFileName();
    }

    public static function materializeStockServices(Application $app): void
    {
        if (self::stockBinding($app,'cookie',\Illuminate\Cookie\CookieServiceProvider::class)) {
            $cookie=$app->make('cookie');
            if ($cookie::class===\Illuminate\Cookie\CookieJar::class) {
                for($i=0;$i<64;$i++) $cookie->queued('__tensekai_neutral');
            }
        }
        if (self::stockBinding($app,\Illuminate\Contracts\Routing\ResponseFactory::class,\Illuminate\Routing\RoutingServiceProvider::class)) {
            $factory=$app->make(\Illuminate\Contracts\Routing\ResponseFactory::class);
            if ($factory::class===\Illuminate\Routing\ResponseFactory::class) {
                for($i=0;$i<64;$i++) $factory->json(['neutral'=>true]);
            }
        }
        // The standard in-memory session profile can be materialized without
        // opening a connection or accessing a stored identity. Leave database,
        // Redis, file and custom session/auth providers to explicit initialization.
        $config=$app->make('config');
        if ($config::class!==Repository::class || $config->get('session.driver')!=='array'
            || !self::stockBinding($app,'session',\Illuminate\Session\SessionServiceProvider::class)
            || !self::stockBinding($app,'session.store',\Illuminate\Session\SessionServiceProvider::class)
            || !self::stockBinding($app,'auth',\Illuminate\Auth\AuthServiceProvider::class)
            || !self::stockBinding($app,'cookie',\Illuminate\Cookie\CookieServiceProvider::class)) return;
        $auth=$app->make('auth');
        if ($auth::class!==\Illuminate\Auth\AuthManager::class) return;
        $creators=(static fn($auth)=>[$auth->customCreators,$auth->customProviderCreators])
            ->bindTo(null,\Illuminate\Auth\AuthManager::class)($auth);
        $name=$auth->getDefaultDriver();
        $guardConfig=$config->get('auth.guards.'.$name);
        if ($creators!==[[],[]] || !is_array($guardConfig) || ($guardConfig['driver']??null)!=='session') return;
        $provider=$config->get('auth.providers.'.($guardConfig['provider']??''));
        if (!is_array($provider)||($provider['driver']??null)!=='eloquent') return;
        if (!self::stockBinding($app,'hash',\Illuminate\Hashing\HashServiceProvider::class)
            && ($app->getDeferredServices()['hash']??null)!==\Illuminate\Hashing\HashServiceProvider::class) return;
        $sessions=$app->make('session');
        if ($sessions::class!==\Illuminate\Session\SessionManager::class) return;
        $custom=(static fn($manager)=>$manager->customCreators)->bindTo(null,\Illuminate\Support\Manager::class)($sessions);
        if ($custom!==[]) return;
        $session=$app->make('session.store');
        if ($session::class!==\Illuminate\Session\Store::class
            || $session->getHandler()::class!==\Illuminate\Session\ArraySessionHandler::class
            || $session->all()!==[] || $app->make('request')->cookies->all()!==[]) return;
        $guard=$auth->guard($name);
        if ($guard::class!==\Illuminate\Auth\SessionGuard::class) return;
        for($i=0;$i<64;$i++) {
            if ($guard->id()!==null) throw new \RuntimeException('Neutral auth initialization found an identity');
        }
    }

    /** Compile immutable route structure only; never match/dispatch a real
     * request or instantiate a controller to discover middleware. */
    public static function materializeRouteMetadata(Application $app): void
    {
        if (!$app->resolved('router')) return;
        $router=$app->make('router');
        if ($router::class!==\Illuminate\Routing\Router::class) return;
        $collection=$router->getRoutes();
        if ($collection::class!==\Illuminate\Routing\RouteCollection::class) return;
        $routes=$collection->getRoutes();
        if (count($routes)>4096) return;
        $compile=(static function(\Illuminate\Routing\Route $route):void {
            $route->compileRoute();
        })->bindTo(null,\Illuminate\Routing\Route::class);
        \Illuminate\Routing\Route::getValidators();
        foreach($routes as $route) {
            if ($route::class!==\Illuminate\Routing\Route::class) continue;
            $compile($route);
            // A closure has no controller constructor or custom controller
            // middleware accessor. Cache only its declared middleware names.
            if ($route->getAction('uses') instanceof \Closure) $route->gatherMiddleware();
        }
    }

}
