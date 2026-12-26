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
    public static function prepare(): void
    {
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
}
