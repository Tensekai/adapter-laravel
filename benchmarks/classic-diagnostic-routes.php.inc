
\Illuminate\Support\Facades\Route::get('/__classic_no_db', static fn() => response()->json(['ok' => true]));
\Illuminate\Support\Facades\Route::get('/__classic_cost', static function () {
    $handler = hrtime(true);
    $db = \Illuminate\Support\Facades\DB::connection();
    if ($db->getRawPdo() instanceof \PDO) {
        throw new \RuntimeException('Expected a fresh PDO for this diagnostic');
    }
    $db->getPdo();
    $opened = hrtime(true);
    $ok = (int) $db->selectOne('SELECT 1 AS ok', [], false)->ok === 1;
    $selected = hrtime(true);
    // Explicit release only in this diagnostic route; ordinary measured routes
    // retain the unmodified request shutdown and acknowledged reset path.
    \Illuminate\Support\Facades\DB::purge($db->getName());
    $released = hrtime(true);
    return response()->json([
        'ok' => $ok, 'to_handler_ns' => $handler - FIXTURE_CLASSIC_START_NS,
        'autoload_ns' => FIXTURE_CLASSIC_AUTOLOAD_NS - FIXTURE_CLASSIC_START_NS,
        'app_construct_ns' => FIXTURE_CLASSIC_APP_NS - FIXTURE_CLASSIC_AUTOLOAD_NS,
        'bootstrap_ns' => FIXTURE_CLASSIC_BOOT_NS - FIXTURE_CLASSIC_APP_NS,
        'route_to_handler_ns' => $handler - FIXTURE_CLASSIC_BOOT_NS,
        'pdo_open_ns' => $opened - $handler, 'select_1_ns' => $selected - $opened, 'pdo_release_ns' => $released - $selected,
        'sapi' => PHP_SAPI, 'zts' => PHP_ZTS, 'php' => PHP_VERSION,
    ]);
});


// Unmeasured probe for effective cache capacity and usage.
\Illuminate\Support\Facades\Route::get('/__cache_probe', static fn()=>response()->json([
    'limit'=>ini_get('realpath_cache_size'), 'used_bytes'=>realpath_cache_size(), 'entries'=>count(realpath_cache_get())
]));

\Illuminate\Support\Facades\Route::get('/db/get-pdo', static function () {
    $pdo = \Illuminate\Support\Facades\DB::connection()->getPdo();
    if (!$pdo instanceof \PDO) throw new \RuntimeException('PDO unavailable');
    return response()->json(['ok' => true]);
});
