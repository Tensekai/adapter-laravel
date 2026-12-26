# Tensekai Laravel adapter

Standalone Composer adapter for Laravel 13 and PHP 8.5+. The native and upstream Octane entrypoints are included in the combined production qualification.

## Application setup

1. Install `tensekai/adapter-laravel`.
2. Add `isekai=true` to the **application's** `Madosho`, in the configured Laravel root (normally the directory containing `composer.json` and `bootstrap/app.php`). Do not put it in the public document root. The package does not create or bundle a Madosho.
3. After Composer autoload in the configured front controller, and before Laravel's normal request-handling code, add:

~~~php
if (\Tensekai\Adapters\Laravel\Laravel::serve(fn () => require $appRoot.'/bootstrap/app.php')) return;
~~~

`$appRoot` is the Laravel root, not the webroot or working directory. For the usual `public/index.php` layout, replace it with `dirname(__DIR__)`. A front controller in another directory uses the actual configured application path. Keep the regular Laravel entrypoint below this line for Classic.

The same source declaration is used for Classic and Isekai. No `warm`, `sandbox` or runtime flags are passed at the application level. A compatible Tensekai gateway qualifies the entrypoint and chooses the mode. In a verified Isekai worker the entrypoint (including Composer autoload) and neutral application bootstrap run before the snapshot is sealed. The worker dispatches subsequent requests through the registered handler, not the front controller. In Classic, Laravel owns its normal request lifecycle.

### Optional neutral initialization

By default the snapshot adapter prepares Laravel's framework code using a separate in-memory application and an internal neutral route. It never dispatches an application's actual routes or middleware.

The second argument of `Laravel::serve($factory, $neutralWarmup)` is an
optional replacement developer-supplied callback receiving the application and its booted
HTTP kernel. It runs once per world before snapshot registration, never on
ordinary requests or Classic. Use it only to prepare neutral, immutable
services. Do not use live user data, sessions, writes, or arbitrary HTTP routes;
the engine does not automatically replay application traffic to warm it.
A failure prevents snapshot registration.

## Compile routes at deploy time

Run `php artisan route:cache` from the staged release directory using the
deployment environment before qualifying or activating the new generation.
Laravel loads the generated file during application bootstrap. The adapter
dispatches through Laravel's normal HTTP kernel, including middleware and
route parameters.

Check the cache in a fresh PHP process. Laravel can memoize its pre-compilation
cache state in the process that runs the command. Keep any code required by
cached route handlers available through Composer autoload or application
bootstrap because Laravel skips the original route registration files when
loading the cache.

## Optional Octane worker

For applications that rely on Octane's lifecycle, install the pinned
`laravel/octane:2.28.0` package and register its provider normally. Use
the following **instead of** `Laravel::serve` in the front controller:

~~~php
if (\Tensekai\Adapters\Laravel\Octane::serve($appRoot)) return;
~~~

The adapter uses Octane's upstream Worker and sandbox with the same native
K128 isolation, database release and retirement checks. No separate Octane
HTTP server or FrankenPHP worker is used. Classic retains the ordinary
Laravel entrypoint. Only supported buffered, stateless requests are qualified;
a failed native operation is never replayed. The combined release still requires its package-level HTTP, SQL and drain gates.

## Benchmark evidence

See [verified results and limitations](benchmarks/results/2026-12-21.md).

## Verification boundary

The package check covers API shape and fallback on stock PHP. The engine must still recognize and qualify the Composer-loaded entrypoint, provide the native callbacks in its verified worker, and route only supported requests. Sessions, uploads, streamed/binary responses and incompatible applications must stay on Classic. No failed native dispatch is replayed. The historical standalone gateway benchmark used a pinned earlier package and fixture; do not quote those results for the complete SAPI.

The original bundled callback adapter remains in the engine while this path is qualified; this branch is not a Packagist release. Source attribution and license are retained.
