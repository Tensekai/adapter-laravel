#!/usr/bin/env bash
set -euo pipefail
export CFLAGS="$PHP_CFLAGS" CPPFLAGS="$PHP_CPPFLAGS" LDFLAGS="$PHP_LDFLAGS"
test "$PHP_VERSION" = 8.5.13
sha256sum /usr/src/php.tar.xz > /tmp/paired-php-source.sha256
docker-php-source extract
args=(--enable-option-checking=fatal --enable-fpm --with-fpm-user=www-data --with-fpm-group=www-data
      --disable-cgi --disable-phpdbg --enable-mbstring --with-iconv --with-openssl --with-curl --with-zlib
      --with-pdo-mysql=mysqlnd --with-pdo-pgsql --with-libdir="lib/$(dpkg-architecture -qDEB_BUILD_MULTIARCH)")
cd /usr/src/php
for variant in nts zts; do
    flags=()
    if [[ "$variant" == zts ]]; then flags+=(--enable-zts); fi
    # In-source build and same absolute paths for both binaries.
    ./configure "${args[@]}" "${flags[@]}"
    make -j "$(nproc)"
    dst="/opt/paired/$variant"
    install -D -m 0755 sapi/cli/php "$dst/php"
    install -D -m 0755 sapi/fpm/php-fpm "$dst/php-fpm"
    printf '%s\n' "${args[@]}" "${flags[@]}" > "$dst/configure-flags.txt"
    "$dst/php" -n -r 'if (PHP_VERSION_ID !== 80513 || (bool) PHP_ZTS !== ($argv[1] === "zts") || array_diff(["mysql","pgsql"], PDO::getAvailableDrivers()) || !function_exists("opcache_get_status")) exit(1);' "$variant"
    make distclean
done
mkdir -p /opt/paired/provenance
mv /tmp/paired-php-source.sha256 /opt/paired/provenance/source.sha256
cc --version > /opt/paired/provenance/compiler.txt
printf '%s\n' "$CFLAGS" "$CPPFLAGS" "$LDFLAGS" > /opt/paired/provenance/compiler-flags.txt
docker-php-source delete
