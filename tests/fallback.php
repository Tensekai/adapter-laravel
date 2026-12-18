<?php
declare(strict_types=1);

use Tensekai\Adapters\Laravel\Laravel;

if (is_file(__DIR__.'/../vendor/autoload.php')) {
    require __DIR__.'/../vendor/autoload.php';
} else {
    foreach (['Http', 'LaravelSandbox', 'Laravel'] as $class) {
        require __DIR__.'/../src/'.$class.'.php';
    }
}

// Stock PHP must not boot Laravel or register callbacks, even if a userland
// function happens to use the same name as an internal runtime command.
function saker_run_once(callable $callback): never { throw new LogicException('Unexpected registration'); }
function saker_on_request(callable $callback): never { throw new LogicException('Unexpected registration'); }

foreach ([[false, false], [true, false], [false, true]] as [$warm, $sandbox]) {
    $factory = static fn () => throw new LogicException('Classic fallback unexpectedly booted Laravel');
    if (Laravel::serve($factory, warm: $warm, sandbox: $sandbox) !== false) {
        throw new RuntimeException('Stock PHP did not return to the Laravel entrypoint');
    }
}
echo "Classic fallback and internal registration detection passed\n";
