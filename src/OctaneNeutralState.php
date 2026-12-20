<?php
declare(strict_types=1);

namespace Tensekai\Adapters\Laravel;

use Illuminate\Contracts\Http\Kernel;
use Illuminate\Foundation\Application;
use Illuminate\Pagination\AbstractPaginator;
use Illuminate\Pagination\AbstractCursorPaginator;
use ReflectionProperty;

/**
 * @internal Octane 2.28 / Laravel 13 neutral root wiring experiment.
 *
 * The upstream Worker clones the container but its listeners deliberately
 * rebind shared managers/routes to the per-operation sandbox. The root
 * container is then reset by Worker, but those shared references can point
 * at the discarded sandbox. Restore only named framework wiring captured
 * before admission, never arbitrary application objects or validation state.
 * The native Zend graph preflight still validates all restored state.
 */
final class OctaneNeutralState
{
    public static function capture(Application $app): array
    {
        $state = [];
        $capture = static function (object|string $target, array $names) use (&$state): void {
            foreach ($names as $name) {
                if (!property_exists($target, $name)) continue;
                $property = new ReflectionProperty($target, $name);
                $object = is_object($target) ? $target : null;
                if ($property->isStatic() !== ($object === null) || !$property->isInitialized($object)) {
                    throw new \LogicException('Unqualified Octane neutral property '.$name);
                }
                $state[] = [$target, $name, $property->getValue($object)];
            }
        };
        // These are the shared services targeted by upstream Octane's
        // GiveNewApplicationInstanceTo* listeners. Do not resolve lazy services.
        foreach ([
            'router'=>['container'], 'db'=>['app'], 'cache'=>['app'],
            'auth'=>['app'], 'gate'=>['container'], 'broadcast'=>['app'],
            'filesystem'=>['app'], 'log'=>['app'], 'mail.manager'=>['app'],
            'notification'=>['app','container'], 'queue'=>['app'],
            'session'=>['container','app'], 'validator'=>['container'],
            'view'=>['container'], 'pipeline'=>['container'], 'url'=>['request'],
        ] as $binding => $properties) {
            if ($app->resolved($binding)) {
                $service = $app->make($binding);
                if (is_object($service)) $capture($service, $properties);
            }
        }
        if ($app->resolved(Kernel::class)) $capture($app->make(Kernel::class), ['app']);
        if ($app->resolved('router')) {
            foreach ($app->make('router')->getRoutes() as $route) {
                $capture($route, ['container']);
            }
        }
        if ($provider = $app->getProvider(\Carbon\Laravel\ServiceProvider::class)) {
            $capture($provider, ['appGetter']);
        }
        $capture(AbstractPaginator::class, ['currentPathResolver','currentPageResolver','queryStringResolver','viewFactoryResolver']);
        $capture(AbstractCursorPaginator::class, ['currentCursorResolver']);
        return $state;
    }

    public static function restore(array $state): void
    {
        foreach ($state as [$target, $name, $value]) {
            $property = new ReflectionProperty($target, $name);
            $object = is_object($target) ? $target : null;
            if ($property->getValue($object) !== $value) {
                $property->setValue($object, $value);
            }
        }
    }
}
