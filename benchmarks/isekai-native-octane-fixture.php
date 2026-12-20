<?php
declare(strict_types=1);

use Illuminate\Http\Request;
use Laravel\Octane\ApplicationFactory;
use Laravel\Octane\Events\RequestTerminated;
use Laravel\Octane\Events\WorkerErrorOccurred;
use Laravel\Octane\Worker;
use Laravel\Octane\RequestContext;
use Laravel\Octane\OctaneServiceProvider;
use Tensekai\Adapters\Laravel\Lifecycle;
use Tensekai\Adapters\Laravel\Laravel;
use Tensekai\Adapters\Laravel\OctaneNeutralState;

function isekai_octane_boot_trace(string $stage): void {
    // Never mutate the immutable observed application tree for diagnostics.
    error_log('LARAVEL_ISEKAI_OCTANE_TRACE '.$stage);
}
isekai_octane_boot_trace('fixture loaded');
ini_set('display_errors', 'stderr');
ini_set('log_errors', '1');
try {
if (getenv('GITHUB_ACTIONS') !== 'true' || getenv('SAKER_FIXTURE_DB') !== '1'
    || getenv('SAKER_COMPARE_OCTANE') !== '1') {
    throw new RuntimeException('The native Octane comparison is a CI fixture only');
}
require_once __DIR__.'/vendor/autoload.php';
isekai_octane_boot_trace('Composer loaded');
require_once __DIR__.'/isekai-octane-client.php';

[$worker, $bootConnections, $neutral, $wiring] = phrunner_run_once(static function (): array {
    try {
    $version = ltrim(\Composer\InstalledVersions::getPrettyVersion('laravel/octane') ?? '', 'v');
    if ($version !== '2.28.0' || !\Composer\InstalledVersions::isInstalled('tensekai/adapter-laravel')) {
        throw new RuntimeException('Pinned Octane and adapter required');
    }
    $worker = new Worker(new ApplicationFactory(__DIR__), new IsekaiOctaneFixtureClient());
    isekai_octane_boot_trace('upstream boot starting');
    $worker->boot();
    isekai_octane_boot_trace('upstream boot returned');
    $app = $worker->application();
    if (!$app->getProvider(OctaneServiceProvider::class)) {
        throw new RuntimeException('Octane provider did not boot');
    }
    Lifecycle::materializeNeutralServices($app);
    $bootConnections = $app->resolved('db') ? $app->make('db')->getConnections() : [];
    // Octane flushes its request sandbox before handle() returns. Clean up
    // while its container still owns PDO, after Laravel's terminable middleware.
    // The base app is still cleaned in finally as a defensive fallback.
    $events = $app->make('events');
    $events->listen(RequestTerminated::class, static function (RequestTerminated $event) use ($bootConnections): void {
        Lifecycle::releaseDatabase($event->sandbox, $bootConnections);
        $event->request->attributes->set('tensekai_fixture_database_released', true);
    });
    $events->listen(WorkerErrorOccurred::class, static function (WorkerErrorOccurred $event) use ($bootConnections): void {
        Lifecycle::releaseDatabase($event->sandbox, $bootConnections);
    });
    isekai_octane_boot_trace('worker ready '.$version);
    error_log('LARAVEL_ISEKAI_OCTANE_BOOT '.$version);
    // Octane FlushLogContext resolves the default logger even for no-log
    // requests. Resolve it before snapshot, without emitting any log record.
    if ($app->resolved('log')) $app->make('log')->driver();
    $neutral = Laravel::captureNeutralState($app);
    $wiring = OctaneNeutralState::capture($app);
    return [$worker, $bootConnections, $neutral, $wiring];
    } catch (\Throwable $e) {
        error_log('LARAVEL_ISEKAI_OCTANE_BOOT_ERROR '.get_class($e).' '.$e->getMessage().' at '.basename($e->getFile()).':'.$e->getLine());
        isekai_octane_boot_trace('worker boot exception: '.get_class($e).' '.basename($e->getFile()).':'.$e->getLine());
        throw $e;
    }
});

phrunner_on_request(static function () use ($worker, $bootConnections, $neutral, $wiring): void {
    $request = Request::capture();
    $context = new RequestContext([]);
    try {
        $worker->handle($request, $context);
        if (isset($context->data['error'])) {
            throw $context->data['error'];
        }
        if ($request->attributes->get('tensekai_fixture_database_released') !== true) {
            throw new RuntimeException('Octane sandbox did not complete database cleanup');
        }
        [$status, $headers, $body] = $context->data['result']
            ?? throw new RuntimeException('Octane sent no response');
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
} catch (\Throwable $e) {
    error_log('LARAVEL_ISEKAI_OCTANE_ENTRY_ERROR '.get_class($e).' '.$e->getMessage().' at '.basename($e->getFile()).':'.$e->getLine());
    isekai_octane_boot_trace('native entry exception: '.get_class($e).' '.basename($e->getFile()).':'.$e->getLine());
    throw $e;
}

