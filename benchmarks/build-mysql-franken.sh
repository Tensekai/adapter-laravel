#!/usr/bin/env bash
set -euo pipefail
sed -i 's|^FROM dunglas/frankenphp:1.14-php8.5-trixie$|FROM dunglas/frankenphp:1.14-php8.5-trixie@sha256:94e4b93b374810913d093166f516a04622bb93129808e6fa7ebbe1f20a2e6a7b|' benchmark-preflight/docker/franken.Dockerfile
grep -q '94e4b93b374810913d093166f516a04622bb93129808e6fa7ebbe1f20a2e6a7b' benchmark-preflight/docker/franken.Dockerfile
if [[ "${SAKER_FIXTURE_DB_ENGINE:-mysql}" == postgres ]]; then
  printf '%s\n' "RUN if ! php -m | grep -xi pdo_pgsql; then install-php-extensions pdo_pgsql; fi" >> benchmark-preflight/docker/franken.Dockerfile
fi
docker build -f benchmark-preflight/docker/franken.Dockerfile -t saker-competitive-franken benchmark-preflight
if [[ "${SAKER_FIXTURE_DB_ENGINE:-mysql}" == postgres ]]; then
  docker run --rm --entrypoint php saker-competitive-franken -m | grep -xi pdo_pgsql
fi
docker image inspect saker-competitive-franken --format '{{.Id}} {{json .RepoDigests}}' > results/franken-image.txt
docker run --rm --entrypoint frankenphp saker-competitive-franken version | tee results/franken-version.txt
docker run --rm --entrypoint php saker-competitive-franken -v | tee results/franken-php.txt
