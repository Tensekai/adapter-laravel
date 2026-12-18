<?php
declare(strict_types=1);

namespace Tensekai\Adapters\Laravel;

use Illuminate\Contracts\Http\Kernel;
use Illuminate\Foundation\Application;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

/** @internal Shared framework lifecycle for the managed SAPI and benchmark transports. */
final class Lifecycle
{
    public static function bootstrap(Application $app, Request $neutralRequest): Kernel
    {
        $app->instance('request', $neutralRequest);
        $kernel = $app->make(Kernel::class);
        $kernel->bootstrap();
        return $kernel;
    }

    /** @return array{0:Response,1:int,2:int} */
    public static function dispatch(Kernel $kernel, Request $request, bool $profile = false): array
    {
        if ($profile) $start = hrtime(true);
        $response = $kernel->handle($request);
        if ($profile) $handled = hrtime(true);
        $kernel->terminate($request, $response);
        return [$response, $profile ? $handled - $start : 0, $profile ? hrtime(true) - $handled : 0];
    }

    public static function materializeNeutralServices(Application $app): void
    {
        foreach (['auth', 'view', 'events', 'router'] as $id) {
            if ($app->bound($id)) $app->make($id);
        }
        foreach ([
            \Carbon\Carbon::class, \Carbon\CarbonImmutable::class, \Illuminate\Support\Carbon::class,
            \Illuminate\Http\JsonResponse::class, \Symfony\Component\HttpFoundation\JsonResponse::class,
        ] as $class) {
            (new \ReflectionClass($class))->getStaticProperties();
        }
    }
}
