<?php
declare(strict_types=1);

namespace Tensekai\Adapters\Laravel;

use Illuminate\Contracts\Http\Kernel;
use Illuminate\Foundation\Application;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Facade;
use Illuminate\Database\Eloquent\Model;
use Symfony\Component\HttpFoundation\Request as FoundationRequest;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Symfony\Component\HttpFoundation\StreamedResponse;

final class Laravel
{
    /**
     * One-call front-controller integration. The engine, not the adapter,
     * must qualify the deployment and select the Isekai worker beforehand.
     */
    public static function serve(callable $factory, ?callable $neutralWarmup = null): bool
    {
        if (getenv('TENSEKAI_RUNTIME_MODE', true) !== 'classic'
            && function_exists('tensekai_snapshot_registration')
            && (new \ReflectionFunction('tensekai_snapshot_registration'))->isInternal()
            && function_exists('tensekai_snapshot_register')
            && (new \ReflectionFunction('tensekai_snapshot_register'))->isInternal()
            && \tensekai_snapshot_registration()) {
            $app = $factory();
            if (!$app instanceof Application) throw new \UnexpectedValueException('Expected a Laravel application from bootstrap');
            Application::setInstance($app);
            Facade::clearResolvedInstances();
            Facade::setFacadeApplication($app);
            $kernel = Lifecycle::bootstrap($app, Request::create('http://localhost/'));
            Lifecycle::materializeNeutralServices($app);
            // An application may explicitly prepare neutral, read-only services.
            // Never replay an observed real request or guess a warmup URL.
            if ($neutralWarmup !== null) {
                $neutralWarmup($app, $kernel);
                $app->forgetScopedInstances();
                gc_collect_cycles();
            }
            $nativeLifecycle = function_exists('tensekai_snapshot_cleanup') && (new \ReflectionFunction('tensekai_snapshot_cleanup'))->isInternal();
            $canonical = function_exists('tensekai_snapshot_canonical_metadata')
                && (new \ReflectionFunction('tensekai_snapshot_canonical_metadata'))->isInternal()
                && \tensekai_snapshot_canonical_metadata();
            $nativeShutdown=function_exists('tensekai_snapshot_finalize_shutdown')
                && (new \ReflectionFunction('tensekai_snapshot_finalize_shutdown'))->isInternal();
            $handler=static fn(string $method,string $uri,string $body,array $headers,array $server): array =>
                SnapshotDispatcher::dispatch($app,$kernel,$method,$uri,$body,$headers,$server,$nativeLifecycle,$canonical,false,$nativeShutdown);
            $registered=$canonical ? \tensekai_snapshot_register($handler,true) : \tensekai_snapshot_register($handler);
            if (!$registered) {
                throw new \RuntimeException('Snapshot registration failed');
            }
            return true;
        }
        $hooks = NativeRegistration::hooks();
        if ($hooks === null) return false;
        [$once, $register] = $hooks;

        [$app, $kernel, $state] = $once(static function () use ($factory): array {
            $app = $factory();
            if (!$app instanceof Application) {
                throw new \UnexpectedValueException('Expected a Laravel application from bootstrap');
            }
            Application::setInstance($app);
            Facade::clearResolvedInstances();
            Facade::setFacadeApplication($app);
            $kernel = Lifecycle::bootstrap($app, Request::create('http://localhost/'));
            Lifecycle::materializeNeutralServices($app);
            return [$app, $kernel, self::captureNeutralState($app)];
        });

        $register(static function () use ($app, $kernel, $state): void {
            self::handle($app, $kernel, $state);
        }, true);
        return true;
    }

    private static function handle(Application $app, Kernel $kernel, array $state): void
    {
        // The gateway supplies the request through the native SAPI. Do not
        // read deployment configuration or decode request parameters again.
        $request = Request::capture();
        if (str_starts_with(strtolower((string) $request->headers->get('Content-Type')), 'multipart/')
            || session_status() === PHP_SESSION_ACTIVE || headers_sent()) {
            throw new \RuntimeException('Request requires the Classic lifecycle');
        }

        $initialHeaders = headers_list();
        $level = ob_get_level();
        ob_start();
        try {
            [$response] = Lifecycle::dispatch($kernel, $request);
            if ($response instanceof StreamedResponse || $response instanceof BinaryFileResponse
                || $request->hasSession() || session_status() === PHP_SESSION_ACTIVE) {
                throw new \RuntimeException('Response requires the Classic lifecycle');
            }
            $response->prepare($request);
            $body = $response->getContent();
            if (!is_string($body) || ob_get_level() !== $level + 1
                || ob_get_length() !== 0 || headers_list() !== $initialHeaders || headers_sent()) {
                throw new \RuntimeException('Only buffered Laravel responses are supported');
            }
        } finally {
            try {
                try {
                    Lifecycle::releaseDatabase($app, $state[6]);
                } finally {
                    try { self::restoreNeutralState($app, $state); }
                    finally { Facade::clearResolvedInstances(); }
                }
                if (isset($body) && (ob_get_level() !== $level + 1 || ob_get_length() !== 0
                    || headers_list() !== $initialHeaders || headers_sent())) {
                    throw new \RuntimeException('Unexpected output during Laravel cleanup');
                }
            } finally {
                while (ob_get_level() > $level) {
                    if (!ob_end_clean()) {
                        throw new \RuntimeException('Non-removable Laravel output buffer');
                    }
                }
            }
        }
        // Never fall back to Classic once a callback has begun. The engine
        // owns verification, rollback and retirement of a failed worker.
        $response->sendHeaders();
        echo $body;
    }

    /** Retain only the framework registries from the neutral boot, never a live request. */
    /** @internal Shared with the experimental native Octane lifecycle. */
    public static function captureNeutralState(Application $app): array
    {
        // Capture only neutral container registries in this owning world.
        $baseline = (static function (Application $app): array {
            return [
                'resolved'=>$app->resolved, 'bindings'=>$app->bindings,
                'instances'=>$app->instances, 'scopedInstances'=>$app->scopedInstances,
                'aliases'=>$app->aliases, 'abstractAliases'=>$app->abstractAliases,
                'methodBindings'=>$app->methodBindings, 'extenders'=>$app->extenders,
                'tags'=>$app->tags, 'buildStack'=>$app->buildStack, 'with'=>$app->with,
                'contextual'=>$app->contextual, 'contextualAttributes'=>$app->contextualAttributes,
                'reboundCallbacks'=>$app->reboundCallbacks,
                'globalBeforeResolvingCallbacks'=>$app->globalBeforeResolvingCallbacks,
                'globalResolvingCallbacks'=>$app->globalResolvingCallbacks,
                'globalAfterResolvingCallbacks'=>$app->globalAfterResolvingCallbacks,
                'beforeResolvingCallbacks'=>$app->beforeResolvingCallbacks,
                'resolvingCallbacks'=>$app->resolvingCallbacks,
                'afterResolvingCallbacks'=>$app->afterResolvingCallbacks,
                'afterResolvingAttributeCallbacks'=>$app->afterResolvingAttributeCallbacks,
                'environmentResolver'=>$app->environmentResolver,
                'checkedForAttributeBindings'=>$app->checkedForAttributeBindings,
                'checkedForSingletonOrScopedAttributes'=>$app->checkedForSingletonOrScopedAttributes,
            ];
        })->bindTo(null, \Illuminate\Container\Container::class)($app);
        $applicationBaseline = (static function (Application $app): array {
            return [
                'serviceProviders'=>$app->serviceProviders,
                'loadedProviders'=>$app->loadedProviders,
                'deferredServices'=>$app->deferredServices,
                'registeredCallbacks'=>$app->registeredCallbacks,
                'bootingCallbacks'=>$app->bootingCallbacks,
                'bootedCallbacks'=>$app->bootedCallbacks,
                'terminatingCallbacks'=>$app->terminatingCallbacks,
            ];
        })->bindTo(null, Application::class)($app);
        // Rebinding the neutral Request can itself replace its
        // resolvers with closures. Preserve their actual initial values.
        $requestBaseline = (static function (Request $request): array {
            return [$request->userResolver, $request->routeResolver];
        })->bindTo(null, Request::class)($baseline['instances']['request']);
        // Macro registrations and the HTTP foundation's static
        // request configuration belong to the neutral bootstrap.
        $requestStatics = (static function (): array {
            return [
                'macros'=>Request::$macros,
                'formats'=>Request::$formats,
                'trustedProxies'=>Request::$trustedProxies,
                'trustedHostPatterns'=>Request::$trustedHostPatterns,
                'trustedHosts'=>Request::$trustedHosts,
                'httpMethodParameterOverride'=>Request::$httpMethodParameterOverride,
                'allowedHttpMethodOverride'=>Request::$allowedHttpMethodOverride,
                'requestFactory'=>Request::$requestFactory,
            ];
        })->bindTo(null, Request::class)();
        $baseStatics = (static function (): array {
            return [
                'trustedHeaderSet'=>FoundationRequest::$trustedHeaderSet,
                'trustedHostsLiterals'=>FoundationRequest::$trustedHostsLiterals,
                'trustedHostsRegexps'=>FoundationRequest::$trustedHostsRegexps,
                'writingBags'=>FoundationRequest::$writingBags,
            ];
        })->bindTo(null, FoundationRequest::class)();
        // These registries can be populated lazily by Eloquent model boot.
        // Keep the provider-installed baseline and discard request additions.
        $modelBaseline = (static function (): array {
            return [Model::$booting, Model::$booted, Model::$bootedCallbacks,
                Model::$traitInitializers, Model::$globalScopes, Model::$ignoreOnTouch];
        })->bindTo(null, Model::class)();
        $bootConnections = $app->resolved('db') ? $app->make('db')->getConnections() : [];
        return [$baseline, $applicationBaseline, $requestBaseline, $requestStatics, $baseStatics, $modelBaseline, $bootConnections];
    }

    /** @internal Shared with the experimental native Octane lifecycle. */
    public static function restoreNeutralState(Application $app, array $state): void
    {
        [$baseline, $applicationBaseline, $requestBaseline, $requestStatics, $baseStatics, $modelBaseline] = $state;
        if ($app->resolved('auth')) $app->make('auth')->forgetGuards();
        if ($app->resolved('cookie')) $app->make('cookie')->flushQueuedCookies();
        $app->forgetScopedInstances();
        if ($app->resolved('router')) {
            $router = $app->make('router');
            if ($route = $router->current()) {
                $route->flushController();
                foreach (array_keys($route->parameters()) as $p) $route->forgetParameter($p);
            }
            // Version-specific Laravel 13 lifecycle cleanup; guarded by fixture CI.
            (function () { $this->currentRequest = null; $this->current = null; })->call($router);
        }
        $app->forgetInstance('route');
        $app->instance('request', $baseline['instances']['request']);
        if (class_exists(\Illuminate\Support\Once::class, false)) \Illuminate\Support\Once::flush();
        // Restore known Laravel registries after lifecycle and DB
        // cleanup. Native nested object and global guards remain.
        (static function (Application $app, array $baseline): void {
            foreach ($baseline as $name => $value) $app->{$name} = $value;
        })->bindTo(null, \Illuminate\Container\Container::class)($app, $baseline);
        (static function (Application $app, array $baseline): void {
            foreach ($baseline as $name => $value) $app->{$name} = $value;
        })->bindTo(null, Application::class)($app, $applicationBaseline);
        (static function (Request $request, array $baseline): void {
            [$request->userResolver, $request->routeResolver] = $baseline;
        })->bindTo(null, Request::class)($baseline['instances']['request'], $requestBaseline);
        (static function (array $baseline): void {
            foreach ($baseline as $name => $value) Request::${$name} = $value;
        })->bindTo(null, Request::class)($requestStatics);
        (static function (array $baseline): void {
            foreach ($baseline as $name => $value) FoundationRequest::${$name} = $value;
        })->bindTo(null, FoundationRequest::class)($baseStatics);
        (static function (array $baseline): void {
            [Model::$booting, Model::$booted, Model::$bootedCallbacks, Model::$traitInitializers,
                Model::$globalScopes, Model::$ignoreOnTouch] = $baseline;
        })->bindTo(null, Model::class)($modelBaseline);
    }
}
