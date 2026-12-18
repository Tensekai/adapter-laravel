#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
php="$RUNNER_TEMP/laravel-php/bin/php"
composer="$(command -v composer)"
source="$RUNNER_TEMP/laravel-vendor"
for engine in candidate franken cairo; do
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
import json

def deps(p):
    return {m['name']:(m['version'],m.get('source',{}).get('reference'),m.get('dist',{}).get('reference'))
            for m in json.loads(Path(p).read_text())['packages']}
base=deps('results/baseline-composer.lock')
candidate=deps('results/candidate-mysql-composer.lock')
for arm in ('candidate','cairo','franken'):
    actual=deps(f'results/{arm}-mysql-composer.lock')
    assert all(actual.get(p)==row for p,row in base.items()),arm
    assert actual.get('laravel/octane')==candidate.get('laravel/octane') and candidate['laravel/octane'][0].lstrip('v')=='2.28.0',arm
    assert ('tensekai/adapter-laravel' in actual)==(arm=='candidate'),arm
PY
diff -qr "$RUNNER_TEMP/candidate-mysql-app/vendor/tensekai/adapter-laravel/src" "$PWD/_adapter/src"
cairo="$RUNNER_TEMP/cairo-mysql-app"
cp "$cairo/vendor/cairophp/laravel/stubs/server.php" "$cairo/server.php"
cp "$cairo/vendor/cairophp/laravel/config/cairo.php" "$cairo/config/cairo.php"
sed -i "s/'max_requests' => 500/'max_requests' => 0/" "$cairo/config/cairo.php"
grep -q "'max_requests' => 0" "$cairo/config/cairo.php"
curl --proto '=https' -fsSL --retry 3 https://github.com/cairophp/cairo/releases/download/v0.16.1/cairo-php8.5-linux-amd64 -o "$RUNNER_TEMP/cairo"
echo "cb60549005fbb5d329b3357c217d48772352d86fc40ee5b262012a218c87a269  $RUNNER_TEMP/cairo" | sha256sum -c -
chmod +x "$RUNNER_TEMP/cairo"
"$RUNNER_TEMP/cairo" version | tee results/cairo-version.txt
"$RUNNER_TEMP/cairo" php -v | tee results/cairo-php.txt
"$RUNNER_TEMP/cairo" php -m | tee results/cairo-modules.txt
grep -qi '^pdo_mysql$' results/cairo-modules.txt
sed -i 's|^FROM dunglas/frankenphp:1.14-php8.5-trixie$|FROM dunglas/frankenphp:1.14-php8.5-trixie@sha256:94e4b93b374810913d093166f516a04622bb93129808e6fa7ebbe1f20a2e6a7b|' benchmark-preflight/docker/franken.Dockerfile
grep -q '94e4b93b374810913d093166f516a04622bb93129808e6fa7ebbe1f20a2e6a7b' benchmark-preflight/docker/franken.Dockerfile
docker build -f benchmark-preflight/docker/franken.Dockerfile -t saker-competitive-franken benchmark-preflight
docker image inspect saker-competitive-franken --format '{{.Id}} {{json .RepoDigests}}' > results/franken-image.txt
docker run --rm --entrypoint frankenphp saker-competitive-franken version | tee results/franken-version.txt
docker run --rm --entrypoint php saker-competitive-franken -v | tee results/franken-php.txt
