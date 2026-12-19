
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
    return response()->json([
        'ok' => $ok, 'to_handler_ns' => $handler - FIXTURE_CLASSIC_START_NS,
        'pdo_open_ns' => $opened - $handler, 'select_1_ns' => hrtime(true) - $opened,
        'sapi' => PHP_SAPI, 'zts' => PHP_ZTS, 'php' => PHP_VERSION,
    ]);
});
