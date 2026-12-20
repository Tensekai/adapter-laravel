#!/usr/bin/env bash
# The runtime remains a statically embedded PHP ZTS 8.5.13 with native request cleanup.
set -euo pipefail
stage=$1
root=$PWD
build=$root/.build-classic-pgo
src=$build/php-8.5.13
prefix=$build/php
prof=$build/gcc-profiles
if [[ $stage == generate ]]; then
  mkdir -p "$build" "$prof"
  curl -fsSL --retry 3 https://www.php.net/distributions/php-8.5.13.tar.xz -o "$build/php.tar.xz"
  printf '%s  %s\n' 607602acaf0c3061818e9916ec44a058e8b3d43959a83862b9cd3ec7bf5b785f "$build/php.tar.xz" | sha256sum -c -
  tar -xJf "$build/php.tar.xz" -C "$build"
  python3 experiments/isekai-tsrm/patch.py "$src"
  python3 experiments/isekai-memory/patch.py "$src"
  python3 scripts/patch-mysqlnd-handle.py "$src"
  flags="-fprofile-generate=$prof -fprofile-update=atomic"
elif [[ $stage == use ]]; then
  test -n "$(find "$prof" -type f -name '*zend_execute.gcda' -size +0c -print -quit)"
  test -n "$(find "$prof" -type f -name '*pdo_mysql.gcda' -size +0c -print -quit)"
  (cd "$src"; make clean)
  flags="-fprofile-use=$prof -fprofile-correction -Wno-error=missing-profile"
else
  exit 2
fi
cd "$src"
# Freeze configure feature tests before enabling any profiling flags.
if [[ $stage == generate ]]; then
  CC=gcc CFLAGS="-g -O2" ./configure --prefix="$prefix" --enable-zts --enable-embed=static --disable-cgi --without-pear \
    --with-openssl --with-curl --with-zlib --enable-mbstring --enable-bcmath --enable-intl \
    --with-mysqli=mysqlnd --with-pdo-mysql=mysqlnd --with-pdo-pgsql --with-pgsql --with-zip --enable-gd \
    --with-jpeg --with-freetype --with-sodium --enable-exif --enable-sockets >"$root/results/php-$stage-configure.log" 2>&1
  sha256sum main/php_config.h > "$build/config-header.sha256"
else
  sha256sum -c "$build/config-header.sha256"
fi
make -j"$(nproc)" PROF_FLAGS="$flags" >"$root/results/php-$stage-make.log" 2>&1 || { tail -120 "$root/results/php-$stage-make.log"; exit 1; }
make install PROF_FLAGS="$flags" >"$root/results/php-$stage-install.log" 2>&1
test -s "$prefix/lib/libphp.a" || test -s "$prefix/lib64/libphp.a"
if [[ $stage == generate ]]; then
  # Drop configure/install noise. The only retained PHP profile comes from HTTP.
  find "$prof" -type f -name '*.gcda' -delete
else
  if grep -Ei 'zend_execute\.c.*(profile count data file not found|coverage-mismatch)' "$root/results/php-use-make.log"; then
    echo 'Hot Zend execution path did not consume its profile' >&2
    exit 1
  fi
  "$prefix/bin/php" -n -r 'exit(PHP_VERSION_ID===80513 && PHP_ZTS && in_array("mysql",PDO::getAvailableDrivers(),true) ? 0 : 1);'
fi
