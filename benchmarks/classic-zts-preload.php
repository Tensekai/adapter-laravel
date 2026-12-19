<?php
declare(strict_types=1);

// Benchmark-only. Load trusted vendor declarations, not a Laravel app,
// routes, request, container, DB handle, or user data.
require __DIR__.'/vendor/autoload.php';
foreach ([
    \Symfony\Component\HttpFoundation\Request::class,
    \Symfony\Component\HttpFoundation\Response::class,
    \Symfony\Component\HttpFoundation\JsonResponse::class,
    \Illuminate\Http\Request::class,
    \Illuminate\Http\Response::class,
    \Illuminate\Http\JsonResponse::class,
    \Illuminate\Container\Container::class,
    \Illuminate\Foundation\Application::class,
    \Illuminate\Foundation\Http\Kernel::class,
    \Illuminate\Routing\Router::class,
    \Illuminate\Routing\Route::class,
    \Illuminate\Database\DatabaseManager::class,
    \Illuminate\Database\Eloquent\Model::class,
    \Illuminate\Database\Eloquent\Builder::class,
    \Illuminate\Database\Query\Builder::class,
] as $class) {
    if (!class_exists($class)) {
        throw new RuntimeException('Missing preload class: '.$class);
    }
}
unset($class);
