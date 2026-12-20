#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
curl --proto '=https' -fsSL --retry 3 https://github.com/cairophp/cairo/releases/download/v0.16.1/cairo-php8.5-linux-amd64 -o "$RUNNER_TEMP/cairo"
echo "cb60549005fbb5d329b3357c217d48772352d86fc40ee5b262012a218c87a269  $RUNNER_TEMP/cairo" | sha256sum -c -
chmod +x "$RUNNER_TEMP/cairo"
"$RUNNER_TEMP/cairo" version | tee results/cairo-version.txt
"$RUNNER_TEMP/cairo" php -v | tee results/cairo-php.txt
"$RUNNER_TEMP/cairo" php -m | tee results/cairo-modules.txt
driver=pdo_mysql
if [[ "${SAKER_FIXTURE_DB_ENGINE:-mysql}" == postgres ]]; then driver=pdo_pgsql; fi
grep -xi "$driver" results/cairo-modules.txt
