<?php
declare(strict_types=1);

use Illuminate\Http\Request;
use Laravel\Octane\ApplicationFactory;
use Laravel\Octane\Worker;
use Laravel\Octane\RequestContext;
use Laravel\Octane\OctaneServiceProvider;
use Tensekai\Adapters\Laravel\Lifecycle;

if (getenv('GITHUB_ACTIONS') !== 'true' || getenv('SAKER_FIXTURE_DB') !== '1'
    || getenv('SAKER_COMPARE_OCTANE') !== '1') {
    throw new RuntimeException('The native Octane comparison is a CI fixture only');
}
require_once __DIR__.'/vendor/autoload.php';
require_once __DIR__.'/isekai-octane-client.php';

[$worker, $bootConnections] = phrunner_run_once(static function (): array {
    $version = ltrim(\Composer\InstalledVersions::getPrettyVersion('laravel/octane') ?? '', 'v');
    if ($version !== '2.28.0' || !\Composer\InstalledVersions::isInstalled('tensekai/adapter-laravel')) {
        throw new RuntimeException('Pinned Octane and adapter required');
    }
    $worker = new Worker(new ApplicationFactory(__DIR__), new IsekaiOctaneFixtureClient());
    $worker->boot();
    $app = $worker->application();
    if (!$app->getProvider(OctaneServiceProvider::class)) {
        throw new RuntimeException('Octane provider did not boot');
    }
    Lifecycle::materializeNeutralServices($app);
    $bootConnections = $app->resolved('db') ? $app->make('db')->getConnections() : [];
    error_log('LARAVEL_ISEKAI_OCTANE_BOOT '.$version);
    return [$worker, $bootConnections];
});

phrunner_on_request(static function () use ($worker, $bootConnections): void {
    $request = Request::capture();
    $context = new RequestContext([]);
    try {
        $worker->handle($request, $context);
        if (isset($context->data['error'])) {
            throw $context->data['error'];
        }
        [$status, $headers, $body] = $context->data['result']
            ?? throw new RuntimeException('Octane sent no response');
    } finally {
        unset($context, $request);
        try {
            $worker->operationReleased();
        } finally {
            Lifecycle::releaseDatabase($worker->application(), $bootConnections);
        }
    }
    http_response_code($status);
    foreach ($headers as [$name, $value]) {
        header($name.': '.$value, false);
    }
    echo $body;
}, true);
