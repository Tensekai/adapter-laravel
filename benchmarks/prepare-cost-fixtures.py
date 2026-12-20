#!/usr/bin/env python3
"""Export disjoint native/Octane/Franken entrypoints from the pinned fixture."""
from pathlib import Path
import shutil
import sys

root = Path(sys.argv[1])
octane = root / "candidate-mysql-app"
native = root / "native-mysql-app"
franken = root / "franken-mysql-app"
original = (octane / "public/index.php").read_text()
start = original.index("function fixture_application(")
end = original.index("if (getenv('SAKER_COMPARE_CALLBACK')", start)
factory = original[start:end]
assert factory.count("function fixture_application(") == 1
shutil.copytree(octane, native)
(native / "public/index.php").write_text("""<?php
require_once dirname(__DIR__).'/vendor/autoload.php';
""" + factory + r"""
$id=bin2hex(random_bytes(8));
if (!\Tensekai\Adapters\Laravel\Laravel::serve(static fn()=>fixture_application($id))) {
    throw new \RuntimeException('Composer Isekai entrypoint was not admitted');
}
""")
(octane / "public/index.php").write_text("""<?php
require dirname(__DIR__).'/isekai-native-octane-fixture.php';
""")
(franken / "public/index.php").write_text("""<?php
define('SAKER_FIXTURE_OCTANE_AUTOLOAD',bin2hex(random_bytes(8)));
require dirname(__DIR__).'/vendor/laravel/octane/bin/frankenphp-worker.php';
""")
for app in (native, octane):
    (app / "Madosho").write_text("isekai=true\n")
for app in (native, octane, franken, root / "cairo-mysql-app"):
    routes = app / "routes/database.php"
    with routes.open("a") as stream:
        stream.write(r"""
// Unmeasured evidence of effective INI and realpath usage after Laravel bootstrap.
Route::get('/__cache_probe', static fn()=>response()->json([
    'limit'=>ini_get('realpath_cache_size'), 'used_bytes'=>realpath_cache_size(), 'entries'=>count(realpath_cache_get())
]));
// Matched payloads, no application SQL in the first two routes.
Route::get('/db/no-sql', static fn()=>response()->json(['ok'=>true]));
Route::get('/db/get-pdo', static function () {
    $db=DB::connection();
    $db->reconnectIfMissingConnection();
    if (!$db->getPdo() instanceof \PDO) throw new RuntimeException('PDO missing');
    return response()->json(['ok'=>true]);
});
""")
assert "frankenphp-worker" not in (octane / "public/index.php").read_text()
assert "frankenphp-worker" not in (native / "public/index.php").read_text()
assert "isekai-native-octane-fixture" not in (franken / "public/index.php").read_text()
