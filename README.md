# Tensekai Laravel adapter

Experimental Laravel 13 adapter for Tensekai's opt-in native HTTP callback runtime. Requires PHP 8.5 or later. This extraction preserves the request lifecycle and the existing native registration contract; it is not the CI-only K128 benchmark fixture or a production readiness claim.

## Install an untagged checkout

This package is not yet published on Packagist. Clone this repository next to your Laravel app, then run from the app:

~~~sh
composer config repositories.tensekai-laravel path ../adapter-laravel
composer require tensekai/adapter-laravel:dev-main
~~~

In `public/index.php`, after Composer autoload and before bootstrapping the framework:

~~~php
if (\Tensekai\Adapters\Laravel\Laravel::serve(
    fn () => require __DIR__.'/../bootstrap/app.php'
)) {
    return;
}
// Keep the existing Laravel entrypoint unchanged below.
~~~

Without the native callback API, registration returns false and Laravel's normal entrypoint continues. The default keeps an application per request. Resident (`warm: true`) and Octane-backed sandbox (`sandbox: true`) are explicit experimental opt-ins, not general-purpose process isolation. Sandbox requires a compatible Octane 2.x installation and its registered service provider; do not run the Octane HTTP worker as well.

Only audited, buffered endpoints are candidates. Keep sessions, uploads, streams and binary responses on Classic. Do not replay failed requests or bypass request cleanup. Do not reuse this adapter's smoke-test results as evidence of benchmark parity or application-specific isolation.

## Validation and provenance

`composer install`, then `composer test`. The standalone check verifies autoloading and fallback without Tensekai. Full lifecycle and performance still require the native engine and application-specific tests. The original copy in the engine has not been removed.

Source: [Tensekai/Tensekai at 7ea1e32](https://github.com/Tensekai/Tensekai/tree/7ea1e32bbbefa31454fbff0db25255ae8b5fab1c/adapters/php). Extracted `Laravel.php`, `LaravelSandbox.php` and the accompanying HTTP bridge with a package-specific namespace to avoid conflicts with the bundled adapter. MIT license.
