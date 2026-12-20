<?php
declare(strict_types=1);

namespace Tensekai\Adapters\Laravel;

use Illuminate\Http\Request;
use Laravel\Octane\ApplicationFactory;
use Laravel\Octane\Events\RequestTerminated;
use Laravel\Octane\Events\WorkerErrorOccurred;
use Laravel\Octane\Worker;
use Laravel\Octane\RequestContext;
use Laravel\Octane\OctaneServiceProvider;

/** Upstream Octane worker on the verified Tensekai native HTTP lifecycle. */
final class Octane
{
    public static function serve(string $root): bool
    {
        if (getenv('TENSEKAI_RUNTIME_MODE', true) !== 'isekai') return false;
        $hooks = ['tensekai_once', 'tensekai_request'];
        if (PHP_SAPI === 'phrunner' && !function_exists($hooks[0])) {
            $hooks = ['phrunner_run_once', 'phrunner_on_request'];
        }
        foreach ($hooks as $hook) {
            if (!function_exists($hook) || !(new \ReflectionFunction($hook))->isInternal()) {
                return false;
            }
        }
        [$once, $register] = $hooks;
        if (!class_exists(Worker::class) || !is_file($root.'/bootstrap/app.php')) {
            throw new \RuntimeException('Octane and an application root are required');
        }
        [$worker, $bootConnections, $neutral, $wiring, $marker] = $once(static function () use ($root): array {
            $version = ltrim(\Composer\InstalledVersions::getPrettyVersion('laravel/octane') ?? '', 'v');
            if ($version !== '2.28.0') {
                throw new \RuntimeException('Isekai Octane 2.28.0 required');
            }
            $worker = new Worker(new ApplicationFactory($root), new OctaneClient());
            $worker->boot();
            $app = $worker->application();
            if (!$app->getProvider(OctaneServiceProvider::class)) {
                throw new \RuntimeException('Octane provider did not boot');
            }
            Lifecycle::materializeNeutralServices($app);
            $bootConnections = $app->resolved('db') ? $app->make('db')->getConnections() : [];
            // Octane flushes its request sandbox before handle() returns. Clean up
            // while its container still owns PDO, after Laravel's terminable middleware.
            // The base app is still cleaned in finally as a defensive fallback.
            $marker = new \stdClass();
            $events = $app->make('events');
            $events->listen(RequestTerminated::class, static function (RequestTerminated $event) use ($bootConnections, $marker): void {
                Lifecycle::releaseDatabase($event->sandbox, $bootConnections);
                $event->request->attributes->set('tensekai_octane_database_released', $marker);
            });
            $events->listen(WorkerErrorOccurred::class, static function (WorkerErrorOccurred $event) use ($bootConnections): void {
                Lifecycle::releaseDatabase($event->sandbox, $bootConnections);
            });
            error_log('LARAVEL_ISEKAI_OCTANE_BOOT '.$version);
            // Keep Monolog's DateTimeZone and stream resources request-local.
            // FlushLogContext still runs upstream; channels return to baseline.
            $app->make('log');
            $neutral = Laravel::captureNeutralState($app);
            $wiring = OctaneNeutralState::capture($app);
            return [$worker, $bootConnections, $neutral, $wiring, $marker];
        });

        $register(static function () use ($worker, $bootConnections, $neutral, $wiring, $marker): void {
            $request = Request::capture();
            if (str_starts_with(strtolower((string) $request->headers->get('Content-Type')), 'multipart/')
                || session_status() === PHP_SESSION_ACTIVE || headers_sent()) {
                throw new \RuntimeException('Request requires the Classic lifecycle');
            }
            $context = new RequestContext([]);
            try {
                $worker->handle($request, $context);
                if (isset($context->data['error'])) {
                    throw $context->data['error'];
                }
                if ($request->hasSession() || session_status() === PHP_SESSION_ACTIVE) {
                    throw new \RuntimeException('Stateful requests require Classic');
                }
                if ($request->attributes->get('tensekai_octane_database_released') !== $marker) {
                    throw new \RuntimeException('Octane sandbox did not complete database cleanup');
                }
                [$status, $headers, $body] = $context->data['result']
                    ?? throw new \RuntimeException('Octane sent no response');
            } finally {
                unset($context, $request);
                try {
                    $worker->operationReleased();
                } finally {
                    $app = $worker->application();
                    try {
                        Lifecycle::releaseDatabase($app, $bootConnections);
                    } finally {
                        try { Laravel::restoreNeutralState($app, $neutral); }
                        finally {
                            OctaneNeutralState::restore($wiring);
                            \Illuminate\Support\Facades\Facade::clearResolvedInstances();
                        }
                    }
                }
            }
            http_response_code($status);
            foreach ($headers as [$name, $value]) {
                header($name.': '.$value, false);
            }
            echo $body;
        }, true);
        return true;
    }
}
