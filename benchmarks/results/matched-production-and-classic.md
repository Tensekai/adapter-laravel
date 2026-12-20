# Previous matched Laravel comparisons (not the combined runtime)

The following raw summary records were retrieved from green CI logs on 2026-12-21. They contain per-route throughput, error counts, CPU/response, p50/p95/p99, dispersion and DB counter deltas where the driver recorded them. Compare arms **within each job**, not across jobs.

- [Four-arm production Isekai MySQL/PostgreSQL](https://github.com/Tensekai/adapter-laravel/actions/runs/50600144969): [MySQL](isekai-mysql-50600144969.json), [PostgreSQL](isekai-postgres-50600144969.json).
- [Classic MySQL matched PDO controls](https://github.com/Tensekai/adapter-laravel/actions/runs/50613833044): [MySQL](classic-mysql-50613833044.json).
- [Classic MySQL and PostgreSQL pool attribution](https://github.com/Tensekai/adapter-laravel/actions/runs/50617404841): [MySQL](classic-mysql-50617404841.json), [PostgreSQL](classic-postgres-50617404841.json).

## Production Isekai, C64, prior four-arm runtime

| Engine | Route | Native | Native + Octane | FrankenPHP + Octane | Cairo diagnostic |
|---|---|---:|---:|---:|---:|
| MySQL | /probe?bench=1 | 2848 | 1783 | 6828 | 13540 |
| MySQL | /db/no-sql | 3347 | 1933 | 7671 | 16767 |
| MySQL | /db/get-pdo | 1946 | 1279 | 7632 | 4292 |
| MySQL | /db/connect | 1817 | 1218 | 5020 | 3757 |
| MySQL | /db/user | 1428 | 1034 | 3911 | 2629 |
| MySQL | /db/search | 1508 | 1078 | 3498 | 2740 |
| MySQL | /db/crud | 1067 | 838 | 1272 | 1688 |
| MySQL | /db/user-raw | 1792 | 1229 | 4714 | 3549 |
| MySQL | /db/search-raw | 1620 | 1164 | 3858 | 3011 |
| PostgreSQL | /probe?bench=1 | 2646 | 1545 | 6051 | 11939 |
| PostgreSQL | /db/no-sql | 3228 | 1680 | 6553 | 13747 |
| PostgreSQL | /db/get-pdo | 1745 | 1119 | 6422 | 295 |
| PostgreSQL | /db/connect | 1555 | 1012 | 4474 | 291 |
| PostgreSQL | /db/user | 1210 | 856 | 3729 | 255 |
| PostgreSQL | /db/search | 1265 | 876 | 3233 | 245 |
| PostgreSQL | /db/crud | 755 | 517 | 815 | 222 |
| PostgreSQL | /db/user-raw | 1519 | 1002 | 4394 | 263 |
| PostgreSQL | /db/search-raw | 1369 | 910 | 3513 | 251 |

## Classic pool selection, C64

| Engine | Route | Direct PDO | Rust pool |
|---|---|---:|---:|
| MySQL | /db/connect | 849 | 936 |
| MySQL | /db/user | 764 | 839 |
| MySQL | /db/search | 779 | 857 |
| MySQL | /db/crud | 662 | 690 |
| PostgreSQL | /db/get-pdo | 230 | 757 |
| PostgreSQL | /db/connect | 222 | 706 |
| PostgreSQL | /db/user | 209 | 624 |
| PostgreSQL | /db/search | 206 | 638 |
| PostgreSQL | /db/crud | 170 | 395 |

The Rust pool is retained for both engines. These paired data do not by themselves establish that Classic is faster than a competing server. The previous production Isekai still loses to FrankenPHP on these routes; the canonical standalone probe is a separate no-SQL reference. Final combined runtime comparison: [50644360547](https://github.com/Tensekai/adapter-laravel/actions/runs/50644360547).
