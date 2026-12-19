#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
php="$RUNNER_TEMP/laravel-php/bin/php"
composer="$(command -v composer)"
source="$RUNNER_TEMP/laravel-vendor"
engines=(candidate franken cairo)
if [[ "${LARAVEL_SQL_REFERENCE_ONLY:-0}" == 1 ]]; then engines=(franken cairo); fi
for engine in "${engines[@]}"; do
  dir="$RUNNER_TEMP/$engine-mysql-vendor"
  mkdir -p "$dir"
  cp "$source/composer.json" "$source/composer.lock" "$dir/"
  if [[ "$engine" != candidate ]]; then
    "$php" -n "$composer" --working-dir="$dir" remove tensekai/adapter-laravel --no-update --no-interaction
  fi
  "$php" -n "$composer" --working-dir="$dir" require laravel/octane:2.28.0 --no-update --no-interaction
  changes=(laravel/octane)
  if [[ "$engine" == cairo ]]; then
    "$php" -n "$composer" --working-dir="$dir" require cairophp/laravel:0.4.0 --no-update --no-interaction
    changes+=(cairophp/laravel)
  fi
  if [[ "$engine" != candidate ]]; then changes+=(tensekai/adapter-laravel); fi
  "$php" -n "$composer" --working-dir="$dir" update "${changes[@]}" --no-dev --no-interaction --no-scripts --no-plugins --prefer-dist
  "$php" -n "$composer" --working-dir="$dir" check-platform-reqs --no-dev
  cp "$dir/composer.lock" "results/$engine-mysql-composer.lock"
  python3 tests/laravel_native_lifecycle.py --vendor "$dir/vendor" --export-app "$RUNNER_TEMP/$engine-mysql-app" --output "results/$engine-mysql-fixture"
done
python3 - <<'PY'
from pathlib import Path
import json, os

def deps(p):
    return {m['name']:(m['version'],m.get('source',{}).get('reference'),m.get('dist',{}).get('reference'))
            for m in json.loads(Path(p).read_text())['packages']}
base=deps('results/baseline-composer.lock')
with_candidate = os.environ.get('LARAVEL_SQL_REFERENCE_ONLY') != '1'
reference=deps('results/franken-mysql-composer.lock')
for arm in (('candidate','cairo','franken') if with_candidate else ('cairo','franken')):
    actual=deps(f'results/{arm}-mysql-composer.lock')
    assert all(actual.get(p)==row for p,row in base.items()),arm
    assert actual.get('laravel/octane')==reference.get('laravel/octane') and reference['laravel/octane'][0].lstrip('v')=='2.28.0',arm
    assert ('tensekai/adapter-laravel' in actual)==(arm=='candidate'),arm
PY
if [[ "${LARAVEL_SQL_REFERENCE_ONLY:-0}" != 1 ]]; then
  diff -qr "$RUNNER_TEMP/candidate-mysql-app/vendor/tensekai/adapter-laravel/src" "$PWD/_adapter/src"
fi
cairo="$RUNNER_TEMP/cairo-mysql-app"
cp "$cairo/vendor/cairophp/laravel/stubs/server.php" "$cairo/server.php"
cp "$cairo/vendor/cairophp/laravel/config/cairo.php" "$cairo/config/cairo.php"
sed -i "s/'max_requests' => 500/'max_requests' => 0/" "$cairo/config/cairo.php"
grep -q "'max_requests' => 0" "$cairo/config/cairo.php"
if [[ "${LARAVEL_SQL_DEFER_REFERENCE_BUILDS:-0}" != 1 ]]; then
  bash _adapter/benchmarks/prepare-cairo-binary.sh
  bash _adapter/benchmarks/build-mysql-franken.sh
fi
