<?php
declare(strict_types=1);

use Tensekai\Adapters\Laravel\Laravel;
use Tensekai\Adapters\Laravel\Octane;

require is_file(__DIR__.'/../vendor/autoload.php')
    ? __DIR__.'/../vendor/autoload.php'
    : __DIR__.'/../src/Laravel.php';

function tensekai_once(callable $callback): never { throw new LogicException('Not a native hook'); }
function tensekai_request(callable $callback, bool $native = false): never { throw new LogicException('Not a native hook'); }

$factory = static fn () => throw new LogicException('Unexpected application bootstrap on stock PHP');
foreach (['TENSEKAI_RUNTIME_MODE', 'TENSEKAI_RUNTIME_MODE=classic', 'TENSEKAI_RUNTIME_MODE=isekai'] as $env) {
    putenv($env);
    if (Laravel::serve($factory) !== false || Laravel::serve($factory,static fn()=>throw new LogicException('Unexpected neutral warmup on stock PHP'))!==false || Octane::serve(__DIR__) !== false) {
        throw new RuntimeException('Expected stock PHP to continue the Laravel entrypoint');
    }
}
$method = new ReflectionMethod(Laravel::class, 'serve');
if ($method->getNumberOfRequiredParameters() !== 1 || $method->getNumberOfParameters() !== 2 || !$method->getParameters()[1]->isOptional()) {
    throw new RuntimeException('Expected one required factory and one optional explicit neutral warmup');
}
echo "One-call API and stock PHP fallback passed\n";
