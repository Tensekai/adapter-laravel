# Laravel Maseki for Tensekai

Official independent Composer adapter connecting Laravel to Tensekai's isolated Isekai runtime. One implementation supports the qualified framework series; Classic remains the ordinary framework lifecycle.

Tensekai release status and security scope: [beta evaluation](https://github.com/Tensekai/Tensekai/blob/main/docs/manual/release-security-review.md). Compatibility qualification is not independent security certification.

## Compatibility qualification

| Framework | PHP minors tested in native Tensekai Classic and Isekai |
|---|---|
| Laravel 12 | 8.2, 8.3, 8.4, 8.5 |
| Laravel 13 | 8.3, 8.4, 8.5, 8.6 |

The PHP 8.5 matched comparison resolved Laravel 12.78.0 and 13.49.0. Laravel 12 on PHP 8.6 is currently blocked by an upstream session-handler incompatibility in Classic, before adapter dispatch. Laravel 9–11 could not be qualified because Composer blocked vulnerable dependency versions. We do not bypass advisories.

These are tested series and exact resolved dependency locks, not a claim that every historical patch is safe. PHP security maintenance and framework support windows are separate from technical compatibility. PHP 8.1 and 8.2 are upstream EOL as of 1 January 2027 ([PHP support policy](https://www.php.net/supported-versions.php)). Do not use an EOL runtime for an internet-facing deployment. Composer's PHP and framework constraints are installation constraints, not a substitute for the tested combinations.

Evidence: [PHP 8.1–8.4 PGO](https://github.com/Tensekai/Tensekai/actions/runs/52128117502), [PHP 8.5 PGO](https://github.com/Tensekai/Tensekai/actions/runs/52120289997), [PHP 8.6 PGO](https://github.com/Tensekai/Tensekai/actions/runs/52124446507), [consolidated core gate](https://github.com/Tensekai/Tensekai/actions/runs/52128318792), [same-runner series comparison](https://github.com/Tensekai/Tensekai/actions/runs/52124669013). See the [qualification report](https://github.com/Tensekai/Tensekai/blob/main/docs/manual/php-qualification-checkpoint.md). Version v0.3.1 is the maintenance lifecycle correction; see [Packagist](https://packagist.org/packages/tensekai/adapter-laravel).

## Application setup

Install the published Composer package:

~~~sh
composer require tensekai/adapter-laravel:^0.3.1
~~~

Start in Classic with `isekai=false` in the private application root's case-sensitive `Madosho`. To try Isekai with the following qualified **Laravel 12 and 13 fresh project** recipe, replace the entire normal `public/index.php` after backing it up, then set `isekai=true` and validate your own application. Do not insert a fragment after arbitrary earlier startup statements: the native inspector only admits a restricted registration prefix.

~~~php
<?php
declare(strict_types=1);
require_once dirname(__DIR__).'/vendor/autoload.php';
$factory = static fn () => require dirname(__DIR__).'/bootstrap/app.php';
if (\Tensekai\Adapters\Laravel\Laravel::serve($factory)) return;
define('LARAVEL_START', microtime(true));
if (file_exists($maintenance = dirname(__DIR__).'/storage/framework/maintenance.php')) {
    require $maintenance;
}
$factory()->handleRequest(\Illuminate\Http\Request::capture());
~~~

[Fresh Laravel 13 CI](https://github.com/Tensekai/Tensekai/actions/runs/52313025660/job/161788114384) created the standard Composer project, installed the exact v0.3.0 adapter, used the signed PHP 8.5.14 release and verified repeated requests with distinct synthetic identities, normal Laravel maintenance mode, Classic fallback and the real `TENSEKAI_CORE_DEFAULT_ACTIVE source=registered-snapshot` marker. This covers the tested application and ordinary maintenance mode, not every customization or prerendered maintenance response.

**Laravel 12 maintenance lifecycle correction (v0.3.1):** The stock file-backed maintenance manager is prepared as neutral state before snapshot capture on Laravel 12; the per-request maintenance check remains intact, including live entry into and exit from maintenance mode. [Exact candidate fresh-project CI](https://github.com/Tensekai/Tensekai/actions/runs/52328504128) tested stock Laravel 12 and 13 on the signed PHP 8.5.14 runtime with no extra application callback, 65 synthetic identity requests in each mode, 65 maintenance requests per mode, and live maintenance changes while Isekai was active. [Composer/PHP matrix](https://github.com/Tensekai/adapter-laravel/actions/runs/52328972513) passed all five jobs.

[Matched performance gate](https://github.com/Tensekai/Tensekai/actions/runs/52329385400): identical v0.3.0 runtime, same runner per pair, five counterbalanced repetitions, response-validated NoSQL and PostgreSQL at +5 ms. Median RPS changes relative to the published v0.3.0 adapter:

| Framework / mode | NoSQL | PostgreSQL |
|---|---:|---:|
| Laravel 12 Classic | +1.62% | +0.70% |
| Laravel 12 Isekai | -0.83% | -0.69% |
| Laravel 13 Classic | -0.36% | +0.42% |
| Laravel 13 Isekai | +0.91% | +0.07% |

All eight matched paths satisfied the ≥99% RPS and ≤110% p99 gates with validated responses. The fix does not cache maintenance status or disable any isolation or cleanup checks. The original v0.3.0 benchmark tables below retain their exact historical source reference.

No request is replayed after native dispatch. An HTTP 200 alone is not an admission signal; inspect the actual serving worker and verify distinct identities and application behavior. Do not pass internal flags to force admission.

### Optional neutral initialization

The second argument of `Laravel::serve($factory, $neutralWarmup)` is an
optional developer-supplied callback receiving the application and its booted
HTTP kernel. It runs once per Isekai before snapshot registration, never on
ordinary requests or Classic. Use it only to prepare neutral, immutable
services. Do not use live user data, sessions, writes, or arbitrary HTTP routes;
the engine does not automatically replay application traffic to warm it.
A failure prevents snapshot registration.

## Route cache and the hot Isekai router

No extra routing integration is required for `Laravel::serve()`. Isekai
keeps Laravel's booted application and normal in-memory route collection
warm within each Isekai. The usual routes, middleware, and parameters still
run through Laravel's HTTP kernel. Do not add `php artisan route:cache` just
for Isekai: Laravel's compiled closure routes can involve deserialization
during each ordinary dispatch, which is unnecessary for a warm router.

The default recommendation for a new Isekai deployment is the standard
in-memory Laravel router. If you have already generated a route cache and
want to use the warm-router configuration, run `php artisan route:clear`
in the **staged** release directory before qualifying/activating the new
generation. Do not alter files in a live generation. Tensekai does not
silently remove application-managed caches. Other Laravel deployment caches
and Classic are unaffected; measure your own app, especially controller-based
routes. The optional neutral initializer above is not required for correct
operation.

In the identical qualified K128/Kage+ package on a four-shared-CPU runner,
Laravel 13.46 produced [28,663 versus 17,450 RPS](https://github.com/Tensekai/Tensekai/actions/runs/52208609841)
with the ordinary hot versus compiled route collection, respectively; both
had four repetitions and zero errors using the same validated workload and
explicit neutral fixture initializer. This is a configuration comparison,
not a universal guarantee of application throughput.

### Optional compiled route cache

If your application already uses Laravel's supported route cache, run `php artisan route:cache` from the staged release directory using the
deployment environment before qualifying or activating the new generation.
Laravel loads the generated file during application bootstrap. The adapter
dispatches through Laravel's normal HTTP kernel, including middleware and
route parameters.

Check the cache in a fresh PHP process. Laravel can memoize its pre-compilation
cache state in the process that runs the command. Keep any code required by
cached route handlers available through Composer autoload or application
bootstrap because Laravel skips the original route registration files when
loading the cache.

## Optional Octane integration (not qualified for v0.3.0)

The source contains an experimental Octane integration. The registered-snapshot entrypoint inspector currently qualifies Laravel::serve, not Octane::serve. Do not substitute Octane::serve for the standard official recipe or treat competitor Octane benchmarks as qualification of this integration. Use Classic or an explicitly verified Laravel entrypoint until an exact published-package test proves admission.

## Exact Classic vs Isekai benchmark

On frozen Tensekai core `94bfb2e3c7aabfb1c1f5734f1cc2419aa1bdbd44`, this exact adapter source `bd54f444561ccb7707043dd598c3ba52ebffa2b8` was measured on GitHub Actions using PHP 8.5.14, two dedicated server CPUs, separate loader/database CPUs, C64 and four repetitions on each matched runner. Every response was checked; zero errors across these adapter measurements. SQL rows use +5 ms added database latency. Classic uses the ordinary request lifecycle; Isekai uses the eligible registered adapter. NoSQL = no database access. Compare within each row, not across runner instances. [Exact CI](https://github.com/Tensekai/Tensekai/actions/runs/52237442682) · [Full metrics and methodology](https://github.com/Tensekai/Tensekai/blob/main/docs/benchmark-evidence/2026-12-28/FINAL-MATCHED.md). Numeric RPS are validated successful responses, PSS in MiB.

| Workload | Classic RPS | Isekai RPS | Isekai / Classic | Classic PSS | Isekai PSS | Classic p99 (ms) | Isekai p99 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| mysql Read +5 ms | 146 | 🟢 1,088 | 7.44× | 79.3 | 492.4 | 480.72 | 70.31 |
| mysql Search +5 ms | 148 | 🟢 1,457 | 9.83× | 79.8 | 497.2 | 461.86 | 54.81 |
| mysql CRUD +5 ms | 57 | 🟢 800 | 14.12× | 80.1 | 499.9 | 1143.18 | 108.03 |
| No SQL | 405 | 🟢 8,046 | 19.84× | 75.0 | 467.0 | 180.03 | 9.93 |
| postgres Read +5 ms | 92 | 🟢 1,346 | 14.69× | 79.8 | 503.9 | 718.73 | 59.09 |
| postgres Search +5 ms | 93 | 🟢 1,473 | 15.87× | 80.1 | 505.7 | 710.16 | 53.42 |
| postgres CRUD +5 ms | 40 | 🟢 649 | 16.14× | 80.3 | 506.5 | 1607.83 | 111.83 |

This is an exact candidate measurement, not a throughput guarantee or universal security certification. The adapter is published on Packagist; this benchmark does not claim universal application compatibility.

Historical [verified results and limitations](benchmarks/results/2026-12-21.md).

## Matched comparisons with other servers

These are the exact published successful requests per second from the final matched matrix, not estimates or results from the paired Classic/Isekai table above. PHP 8.5.14, C64, four counterbalanced repetitions, two server CPUs, separate load and database CPUs. Compare each row only within its actual job. Additional database latency is imposed by the fixture. Green = highest of the listed arms; red = lower; ⚠ = comparator errors reported in the artifact; dash = not measured.

### Classic

| Framework | Workload | DB delay | Tensekai | Nginx/FPM | Apache/FPM | FrankenPHP Classic |
|---|---|---|---:|---:|---:|---:|
| Laravel | No SQL | — | 🟢 362 | 355 | 342 | 307 |
| Laravel | mysql Read | 5 ms | 🟢 159 | 98 | 95 | 99 |
| Laravel | mysql Search | 5 ms | 🟢 160 | 96 | 98 | 97 |
| Laravel | mysql CRUD | 5 ms | 🟢 59 | 48 | 48 ⚠ | 48 |
| Laravel | postgres Read | 5 ms | 🟢 98 | 65 | 64 | 64 |
| Laravel | postgres Search | 5 ms | 🟢 98 | 65 | 64 | 63 |
| Laravel | postgres CRUD | 5 ms | 🟢 40 | 33 | 33 ⚠ | 33 |

### Isekai

| Framework | Workload | DB delay | Tensekai | FrankenPHP Worker | RoadRunner |
|---|---|---|---:|---:|---:|
| Laravel | No SQL | — | 🟢 9,767 | 3,454 | — |
| Laravel | mysql Read | 0.5 ms | 🔴 1,567 | 2,150 | — |
| Laravel | mysql Search | 0.5 ms | 🔴 2,060 | 2,127 | — |
| Laravel | mysql CRUD | 0.5 ms | 🟢 1,337 | 566 | — |
| Laravel | mysql Read | 1 ms | 🟢 1,483 | 1,429 | — |
| Laravel | mysql Search | 1 ms | 🟢 1,925 | 1,405 | — |
| Laravel | mysql CRUD | 1 ms | 🟢 1,206 | 306 | — |
| Laravel | mysql Read | 2 ms | 🟢 1,344 | 842 | — |
| Laravel | mysql Search | 2 ms | 🟢 1,746 | 830 | — |
| Laravel | mysql CRUD | 2 ms | 🟢 1,088 | 177 | — |
| Laravel | mysql Read | 5 ms | 🟢 1,427 | 366 | — |
| Laravel | mysql Search | 5 ms | 🟢 1,774 | 365 | — |
| Laravel | mysql CRUD | 5 ms | 🟢 849 | 75 | — |
| Laravel | postgres Read | 0.5 ms | 🟢 1,826 | 1,586 | — |
| Laravel | postgres Search | 0.5 ms | 🟢 2,307 | 1,497 | — |
| Laravel | postgres CRUD | 0.5 ms | 🟢 1,413 | 448 | — |
| Laravel | postgres Read | 1 ms | 🟢 1,266 | 1,016 | — |
| Laravel | postgres Search | 1 ms | 🟢 1,657 | 982 | — |
| Laravel | postgres CRUD | 1 ms | 🟢 863 | 159 | — |
| Laravel | postgres Read | 2 ms | 🟢 1,037 | 565 | — |
| Laravel | postgres Search | 2 ms | 🟢 1,348 | 554 | — |
| Laravel | postgres CRUD | 2 ms | 🟢 867 | 130 | — |
| Laravel | postgres Read | 5 ms | 🟢 1,484 | 249 | — |
| Laravel | postgres Search | 5 ms | 🟢 1,567 | 248 | — |
| Laravel | postgres CRUD | 5 ms | 🟢 671 | 55 | — |
| Laravel (RoadRunner comparison) | No SQL | — | 🟢 16,481 | 5,079 | 2,605 |
| Laravel (RoadRunner comparison) | mysql Read | 5 ms | 🟢 1,590 | 365 | 356 |
| Laravel (RoadRunner comparison) | mysql Search | 5 ms | 🟢 1,888 | 362 | 354 |
| Laravel (RoadRunner comparison) | mysql CRUD | 5 ms | 🟢 874 | 76 | 75 |
| Laravel (RoadRunner comparison) | postgres Read | 5 ms | 🟢 1,255 | 238 | 230 |
| Laravel (RoadRunner comparison) | postgres Search | 5 ms | 🟢 1,430 | 235 | 228 |
| Laravel (RoadRunner comparison) | postgres CRUD | 5 ms | 🟢 641 | 54 | 53 |

[Primary matched CI](https://github.com/Tensekai/Tensekai/actions/runs/52237442682) · [Exact raw evidence and methodology](https://github.com/Tensekai/Tensekai/blob/main/docs/benchmark-evidence/2026-12-28/FINAL-MATCHED.md).

The seven RoadRunner rows come from three of [five supplemental jobs](https://github.com/Tensekai/Tensekai/actions/runs/52241407212), not a different Laravel version. The other two jobs examine Cairo database reset; see the [complete supplemental evidence](https://github.com/Tensekai/Tensekai/blob/main/docs/benchmark-evidence/2026-12-28/SUPPLEMENTAL.md). The primary 0.5 ms MySQL read and search losses remain visible.

## Verification boundary

The [v0.3.0-rc.1 unified engine](https://github.com/Tensekai/Tensekai/releases/tag/v0.3.0-rc.1) qualified this package's registered Laravel path at the exact pinned source. [Actual package lifecycle CI](https://github.com/Tensekai/Tensekai/actions/runs/51961190056) covers native sessions and shutdown callbacks, declared streaming, and mixed applications; separate native upload and dual database pool checks cover the checkpoint. These tests do not certify every middleware, session driver, PHP extension or Octane-specific combination. An admitted application never replays a request in Classic after dispatch.

Normal Isekai APIs are buffered. Declare dynamic streaming routes in Madosho, for example:

~~~toml
isekai = true
streaming_routes = ["/events", "/reports/download"]
~~~

Classic streaming requires no declaration. Static file serving bypasses PHP. Do not use a request header to force streaming. See the [Tensekai manual](https://github.com/Tensekai/Tensekai/tree/main/docs/manual). No automated replay of user requests for warmup; the original v0.3.0 benchmark provenance remains unchanged by the v0.3.1 maintenance correction. MIT attribution retained.
