"""Make the SQL fixture's existing ascending order explicit for all arms.

Laravel 13 defaults to the SortDirection enum. Pass the equivalent documented
string to distinguish lazy enum initialization from database work without
changing SQL, disabling guards, or modifying the application dependencies.
"""
from pathlib import Path
import sys

before = "->orderBy('p.id')->limit(25)"
after = "->orderBy('p.id', 'asc')->limit(25)"
for root in map(Path, sys.argv[1:]):
    route = root / 'routes' / 'database.php'
    text = route.read_text()
    if text.count(before) != 1 or after in text:
        raise SystemExit(f"Unexpected SQL order fixture: {route}")
    route.write_text(text.replace(before, after, 1))
    print(f"LARAVEL_SQL_FIXTURE_EXPLICIT_ASC {route}")
