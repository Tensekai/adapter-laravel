<?php
declare(strict_types=1);
if (getenv('GITHUB_ACTIONS') !== 'true' || getenv('SAKER_FIXTURE_DB') !== '1'
    || getenv('SAKER_COMPARE_OCTANE') !== '1') {
    throw new RuntimeException('CI fixture only');
}
require_once __DIR__.'/vendor/autoload.php';
if (!\Tensekai\Adapters\Laravel\Octane::serve(__DIR__)) {
    throw new RuntimeException('Composer Octane entrypoint was not admitted');
}
