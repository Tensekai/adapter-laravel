#!/usr/bin/env python3
"""Connect the main-based standalone probe's existing MySQL bridge for CI."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
build = root / "build.rs"
text = build.read_text()
anchor = '    cc.file("mysqlnd_bridge.c");'
assert text.count(anchor) == 1
build.write_text(text.replace(anchor, anchor + '''
    cc.file("isekai_wait.c");
    for path in ["mysqlnd_bridge.c", "isekai_wait.c", "isekai_wait.h"] {
        println!("cargo:rerun-if-changed={path}");
    }''', 1))

main = root / "src/main.rs"
text = main.read_text()
anchor = 'uri.starts_with("/probe")||uri.starts_with("/__sandbox/")||uri=="/__jit"'
assert text.count(anchor) == 1
extra = ''' || (std::env::var("GITHUB_ACTIONS").as_deref()==Ok("true")
        && std::env::var("SAKER_FIXTURE_DB").as_deref()==Ok("1")
        && matches!((parts.method.as_str(), parts.uri.path()),
            ("GET","/db/no-sql" | "/db/connect" | "/db/user" | "/db/search") |
            ("POST","/db/crud" | "/__db_rollback" | "/__db_pool_isolation")))'''
main.write_text(text.replace(anchor, anchor + extra, 1))
