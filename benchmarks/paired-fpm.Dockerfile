FROM php:8.5.13-fpm-trixie
RUN apt-get update && apt-get install -y --no-install-recommends $PHPIZE_DEPS nginx-light libxml2-dev libssl-dev libcurl4-openssl-dev libonig-dev libpq-dev libsqlite3-dev zlib1g-dev && rm -rf /var/lib/apt/lists/*
COPY compile-fpm-pair.sh /usr/local/bin/compile-fpm-pair
RUN bash /usr/local/bin/compile-fpm-pair
COPY fpm.conf /etc/paired-fpm.pool
RUN printf '[global]\nerror_log = /proc/self/fd/2\npid = /tmp/paired-fpm.pid\ninclude = /etc/paired-fpm.pool\n' >/etc/paired-fpm.conf
RUN test "$(grep -c '^\[www\]
CMD ["sh","-ec","case \"$PHP_PAIRED_VARIANT\" in nts|zts) ;; *) exit 64 ;; esac; export PHP_INI_SCAN_DIR=''; /opt/paired/$PHP_PAIRED_VARIANT/php-fpm -c /usr/local/etc/php/conf.d/zzzz-tensekai.ini -y /etc/paired-fpm.conf -D; exec nginx -g 'daemon off;'"]
 /etc/paired-fpm.pool)" -eq 1 \
    && ! grep -Eq '^[[:space:]]*(user|group)[[:space:]]*=' /etc/paired-fpm.pool \
    && sed -i '/^\[www\]$/a user = www-data\ngroup = www-data' /etc/paired-fpm.pool \
    && for variant in nts zts; do /opt/paired/"$variant"/php-fpm -n -y /etc/paired-fpm.conf -t || exit; done
WORKDIR /app
CMD ["sh","-ec","case \"$PHP_PAIRED_VARIANT\" in nts|zts) ;; *) exit 64 ;; esac; export PHP_INI_SCAN_DIR=''; /opt/paired/$PHP_PAIRED_VARIANT/php-fpm -c /usr/local/etc/php/conf.d/zzzz-tensekai.ini -y /etc/paired-fpm.conf -D; exec nginx -g 'daemon off;'"]
