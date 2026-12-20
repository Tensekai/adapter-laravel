# Full server baseline — Laravel

Core `1d4c3336212e7c58494986cb5f1858441d8c5313`, adapter `70840c8727e33cf73012043b276761add154d40b`. [CI 50650039292](https://github.com/Tensekai/adapter-laravel/actions/runs/50650039292): all four jobs passed, including independent Cairo comparisons. The table below is the primary three-arm comparison, not cross-run Cairo data. This is **not the 22k isolated probe result**. All listed samples measured the complete server or FrankenPHP Octane. Three repeats; reported median/RPS range and DB deltas for each row. MySQL and PostgreSQL run on different runners; do not infer DB-only causality across jobs.

## MySQL

| Route | Clients | Runtime | RPS | Range | CPU µs/resp | p50 ms | p95 ms | p99 ms | Errors |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| /probe?bench=1 | 1 | isekai-native | 966.0 | 955.8–969.8 | 989.7 | 1.024 | 1.078 | 1.413 | 0 |
| /probe?bench=1 | 1 | isekai-octane | 613.9 | 603.8–619.8 | 1567.8 | 1.603 | 1.723 | 2.078 | 0 |
| /probe?bench=1 | 1 | franken-octane | 2170.9 | 2159.3–2264.9 | 518.2 | 0.456 | 0.584 | 0.640 | 0 |
| /db/no-sql | 1 | isekai-native | 1134.6 | 1125.1–1166.5 | 828.4 | 0.862 | 0.925 | 1.195 | 0 |
| /db/no-sql | 1 | isekai-octane | 662.8 | 660.7–666.4 | 1437.9 | 1.482 | 1.624 | 1.920 | 0 |
| /db/no-sql | 1 | franken-octane | 2419.4 | 2360.9–2452.4 | 469.8 | 0.408 | 0.536 | 0.590 | 0 |
| /db/get-pdo | 1 | isekai-native | 747.0 | 741.2–763.5 | 1238.0 | 1.304 | 1.427 | 1.742 | 0 |
| /db/get-pdo | 1 | isekai-octane | 510.5 | 503.4–510.7 | 1844.0 | 1.935 | 2.051 | 2.415 | 0 |
| /db/get-pdo | 1 | franken-octane | 2400.4 | 2345.3–2419.9 | 474.4 | 0.412 | 0.543 | 0.596 | 0 |
| /db/connect | 1 | isekai-native | 670.1 | 666.0–688.6 | 1377.8 | 1.468 | 1.576 | 1.893 | 0 |
| /db/connect | 1 | isekai-octane | 471.9 | 468.2–476.3 | 1998.6 | 2.088 | 2.207 | 2.590 | 0 |
| /db/connect | 1 | franken-octane | 1852.9 | 1826.4–1870.5 | 550.7 | 0.533 | 0.653 | 0.738 | 0 |
| /db/user | 1 | isekai-native | 539.9 | 538.4–544.2 | 1714.6 | 1.830 | 1.953 | 2.271 | 0 |
| /db/user | 1 | isekai-octane | 398.4 | 395.3–399.0 | 2342.1 | 2.486 | 2.615 | 3.113 | 0 |
| /db/user | 1 | franken-octane | 1418.6 | 1390.5–1423.5 | 686.0 | 0.696 | 0.813 | 0.892 | 0 |
| /probe?bench=1 | 64 | isekai-native | 3200.5 | 3143.5–3226.8 | 1166.7 | 19.761 | 21.366 | 26.480 | 0 |
| /probe?bench=1 | 64 | isekai-octane | 1941.9 | 1909.7–1947.4 | 1970.8 | 32.589 | 36.349 | 40.439 | 0 |
| /probe?bench=1 | 64 | franken-octane | 6866.1 | 6830.6–7125.1 | 515.9 | 9.293 | 12.252 | 13.929 | 0 |
| /db/no-sql | 64 | isekai-native | 3853.8 | 3714.8–3871.7 | 957.5 | 16.414 | 17.852 | 23.346 | 0 |
| /db/no-sql | 64 | isekai-octane | 2103.6 | 2074.6–2111.8 | 1813.0 | 30.154 | 32.239 | 38.327 | 0 |
| /db/no-sql | 64 | franken-octane | 7907.6 | 7663.0–8013.9 | 441.8 | 8.089 | 11.147 | 12.898 | 0 |
| /db/get-pdo | 64 | isekai-native | 2271.6 | 2263.5–2363.9 | 1446.1 | 24.563 | 68.757 | 78.627 | 0 |
| /db/get-pdo | 64 | isekai-octane | 1400.3 | 1370.4–1441.2 | 2488.2 | 42.346 | 111.397 | 127.977 | 0 |
| /db/get-pdo | 64 | franken-octane | 7764.8 | 7571.8–7890.5 | 450.3 | 8.221 | 11.422 | 13.126 | 0 |
| /db/connect | 64 | isekai-native | 2112.6 | 2099.5–2175.0 | 1523.2 | 24.844 | 78.387 | 95.420 | 0 |
| /db/connect | 64 | isekai-octane | 1326.8 | 1320.2–1350.1 | 2584.0 | 39.517 | 126.981 | 154.462 | 0 |
| /db/connect | 64 | franken-octane | 5116.9 | 5015.2–5149.1 | 619.4 | 12.392 | 14.154 | 15.056 | 0 |
| /db/user | 64 | isekai-native | 1612.8 | 1597.3–1653.4 | 2024.9 | 31.555 | 101.384 | 120.729 | 0 |
| /db/user | 64 | isekai-octane | 1105.3 | 1091.7–1122.8 | 3109.2 | 45.406 | 156.057 | 183.356 | 0 |
| /db/user | 64 | franken-octane | 3998.4 | 3928.0–4009.5 | 790.2 | 15.837 | 18.006 | 18.939 | 0 |
| /db/search | 1 | isekai-native | 579.7 | 575.7–583.1 | 1497.6 | 1.700 | 1.814 | 2.164 | 0 |
| /db/search | 1 | isekai-octane | 420.2 | 418.5–421.6 | 2125.3 | 2.352 | 2.474 | 2.856 | 0 |
| /db/search | 1 | franken-octane | 1293.5 | 1269.2–1300.3 | 681.4 | 0.759 | 0.889 | 0.956 | 0 |
| /db/crud | 1 | isekai-native | 368.2 | 361.9–370.4 | 2162.9 | 2.683 | 2.896 | 3.206 | 0 |
| /db/crud | 1 | isekai-octane | 299.0 | 297.4–302.0 | 2779.9 | 3.319 | 3.584 | 3.960 | 0 |
| /db/crud | 1 | franken-octane | 656.4 | 654.4–658.3 | 963.3 | 1.510 | 1.704 | 1.819 | 0 |
| /db/user-raw | 1 | isekai-native | 686.9 | 682.2–688.1 | 1312.7 | 1.444 | 1.550 | 1.831 | 0 |
| /db/user-raw | 1 | isekai-octane | 468.9 | 464.0–469.4 | 1973.7 | 2.116 | 2.220 | 2.625 | 0 |
| /db/user-raw | 1 | franken-octane | 1753.6 | 1718.3–1759.3 | 555.2 | 0.562 | 0.685 | 0.763 | 0 |
| /db/search-raw | 1 | isekai-native | 630.1 | 629.6–633.3 | 1359.4 | 1.577 | 1.683 | 1.976 | 0 |
| /db/search-raw | 1 | isekai-octane | 439.8 | 438.7–443.1 | 2038.7 | 2.245 | 2.364 | 2.743 | 0 |
| /db/search-raw | 1 | franken-octane | 1451.1 | 1425.3–1458.2 | 598.5 | 0.677 | 0.803 | 0.872 | 0 |
| /db/search | 64 | isekai-native | 1710.8 | 1673.4–1785.3 | 1766.4 | 30.860 | 93.946 | 110.861 | 0 |
| /db/search | 64 | isekai-octane | 1168.5 | 1141.5–1210.5 | 2779.7 | 45.024 | 141.818 | 170.349 | 0 |
| /db/search | 64 | franken-octane | 3559.8 | 3494.0–3578.4 | 795.7 | 17.702 | 20.149 | 21.996 | 0 |
| /db/crud | 64 | isekai-native | 1160.6 | 1153.5–1197.8 | 2337.2 | 47.221 | 123.791 | 146.004 | 0 |
| /db/crud | 64 | isekai-octane | 881.1 | 862.8–906.4 | 3370.3 | 58.393 | 174.848 | 212.087 | 0 |
| /db/crud | 64 | franken-octane | 1287.7 | 1284.7–1290.4 | 1112.1 | 49.361 | 54.632 | 57.791 | 0 |
| /db/user-raw | 64 | isekai-native | 2023.3 | 2023.2–2080.8 | 1544.9 | 25.926 | 80.722 | 97.136 | 0 |
| /db/user-raw | 64 | isekai-octane | 1336.3 | 1294.1–1356.7 | 2521.4 | 41.325 | 120.934 | 146.321 | 0 |
| /db/user-raw | 64 | franken-octane | 4763.3 | 4732.9–4845.0 | 628.5 | 13.289 | 15.138 | 16.072 | 0 |
| /db/search-raw | 64 | isekai-native | 1819.7 | 1796.3–1861.9 | 1643.4 | 29.798 | 86.549 | 104.310 | 0 |
| /db/search-raw | 64 | isekai-octane | 1224.8 | 1191.0–1268.2 | 2635.6 | 41.952 | 134.282 | 157.191 | 0 |
| /db/search-raw | 64 | franken-octane | 3911.9 | 3845.7–3947.2 | 699.1 | 16.176 | 18.224 | 19.323 | 0 |

DB counters: see the immutable job log and its uploaded artifacts for complete per-arm deltas, including the counter collection's own connection/queries. No performance claim against Cairo across these runners.

## PostgreSQL

| Route | Clients | Runtime | RPS | Range | CPU µs/resp | p50 ms | p95 ms | p99 ms | Errors |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| /probe?bench=1 | 1 | isekai-native | 955.0 | 954.9–981.9 | 993.0 | 1.032 | 1.092 | 1.352 | 0 |
| /probe?bench=1 | 1 | isekai-octane | 606.2 | 595.9–608.1 | 1574.4 | 1.625 | 1.793 | 2.089 | 0 |
| /probe?bench=1 | 1 | franken-octane | 2169.6 | 2078.0–2191.4 | 514.2 | 0.458 | 0.591 | 0.643 | 0 |
| /db/no-sql | 1 | isekai-native | 1121.5 | 1109.8–1189.6 | 836.5 | 0.879 | 0.931 | 1.184 | 0 |
| /db/no-sql | 1 | isekai-octane | 651.0 | 644.4–664.3 | 1463.7 | 1.500 | 1.703 | 1.957 | 0 |
| /db/no-sql | 1 | franken-octane | 2358.9 | 2317.7–2383.2 | 478.7 | 0.421 | 0.555 | 0.608 | 0 |
| /db/get-pdo | 1 | isekai-native | 746.0 | 740.5–777.4 | 1224.1 | 1.323 | 1.410 | 1.722 | 0 |
| /db/get-pdo | 1 | isekai-octane | 507.3 | 503.6–507.6 | 1841.8 | 1.946 | 2.049 | 2.417 | 0 |
| /db/get-pdo | 1 | franken-octane | 2320.9 | 2311.6–2361.2 | 486.1 | 0.427 | 0.559 | 0.613 | 0 |
| /db/connect | 1 | isekai-native | 663.2 | 658.3–693.4 | 1366.8 | 1.490 | 1.587 | 1.849 | 0 |
| /db/connect | 1 | isekai-octane | 468.9 | 467.3–469.2 | 1982.9 | 2.108 | 2.218 | 2.626 | 0 |
| /db/connect | 1 | franken-octane | 1749.0 | 1722.6–1780.7 | 552.5 | 0.566 | 0.672 | 0.782 | 0 |
| /db/user | 1 | isekai-native | 534.3 | 526.7–535.2 | 1678.1 | 1.861 | 1.963 | 2.316 | 0 |
| /db/user | 1 | isekai-octane | 391.8 | 389.2–391.8 | 2345.9 | 2.527 | 2.674 | 3.361 | 0 |
| /db/user | 1 | franken-octane | 1336.9 | 1320.9–1343.6 | 690.5 | 0.740 | 0.838 | 0.948 | 0 |
| /probe?bench=1 | 64 | isekai-native | 3182.7 | 3146.7–3195.1 | 1171.7 | 19.897 | 21.510 | 26.056 | 0 |
| /probe?bench=1 | 64 | isekai-octane | 1911.8 | 1901.7–1916.5 | 2004.9 | 33.154 | 36.265 | 40.862 | 0 |
| /probe?bench=1 | 64 | franken-octane | 6981.9 | 6639.4–7131.3 | 508.3 | 9.192 | 12.261 | 14.090 | 0 |
| /db/no-sql | 64 | isekai-native | 3851.7 | 3723.9–3857.8 | 960.2 | 16.464 | 17.826 | 21.759 | 0 |
| /db/no-sql | 64 | isekai-octane | 2071.3 | 2056.3–2077.5 | 1849.6 | 30.719 | 32.715 | 37.597 | 0 |
| /db/no-sql | 64 | franken-octane | 7839.5 | 7757.0–8025.5 | 446.4 | 8.175 | 11.312 | 13.052 | 0 |
| /db/get-pdo | 64 | isekai-native | 2442.8 | 2428.7–2488.1 | 1395.3 | 22.595 | 64.560 | 76.610 | 0 |
| /db/get-pdo | 64 | isekai-octane | 1518.5 | 1480.6–1545.0 | 2360.1 | 34.239 | 105.562 | 127.670 | 0 |
| /db/get-pdo | 64 | franken-octane | 7681.9 | 7639.2–7856.9 | 456.9 | 8.334 | 11.467 | 13.156 | 0 |
| /db/connect | 64 | isekai-native | 2236.9 | 2216.1–2301.2 | 1474.1 | 24.133 | 72.911 | 87.540 | 0 |
| /db/connect | 64 | isekai-octane | 1461.2 | 1368.5–1464.4 | 2400.4 | 37.228 | 108.203 | 135.923 | 0 |
| /db/connect | 64 | franken-octane | 5022.2 | 5021.7–5123.5 | 626.1 | 12.601 | 14.407 | 15.299 | 0 |
| /db/user | 64 | isekai-native | 1699.4 | 1690.1–1733.6 | 1954.5 | 31.942 | 92.015 | 114.082 | 0 |
| /db/user | 64 | isekai-octane | 1186.1 | 1113.4–1196.9 | 2939.9 | 46.322 | 135.626 | 168.404 | 0 |
| /db/user | 64 | franken-octane | 3935.2 | 3909.1–3935.5 | 793.6 | 16.072 | 18.238 | 19.254 | 0 |
| /db/search | 1 | isekai-native | 557.5 | 552.3–564.7 | 1476.4 | 1.781 | 1.882 | 2.155 | 0 |
| /db/search | 1 | isekai-octane | 408.6 | 406.4–408.8 | 2115.6 | 2.421 | 2.550 | 3.214 | 0 |
| /db/search | 1 | franken-octane | 1157.7 | 1148.3–1167.1 | 688.3 | 0.853 | 0.966 | 1.060 | 0 |
| /db/crud | 1 | isekai-native | 411.5 | 408.4–416.4 | 2044.5 | 2.416 | 2.586 | 2.793 | 0 |
| /db/crud | 1 | isekai-octane | 322.6 | 322.3–324.4 | 2677.0 | 3.048 | 3.263 | 3.641 | 0 |
| /db/crud | 1 | franken-octane | 771.4 | 771.4–792.1 | 911.1 | 1.328 | 1.452 | 1.593 | 0 |
| /db/user-raw | 1 | isekai-native | 672.5 | 668.9–674.2 | 1317.4 | 1.484 | 1.569 | 1.790 | 0 |
| /db/user-raw | 1 | isekai-octane | 460.1 | 454.8–462.2 | 1989.7 | 2.156 | 2.256 | 2.648 | 0 |
| /db/user-raw | 1 | franken-octane | 1637.0 | 1631.5–1664.5 | 559.5 | 0.602 | 0.718 | 0.812 | 0 |
| /db/search-raw | 1 | isekai-native | 610.1 | 601.0–610.5 | 1337.7 | 1.636 | 1.742 | 2.009 | 0 |
| /db/search-raw | 1 | isekai-octane | 427.4 | 426.4–431.7 | 1996.9 | 2.310 | 2.423 | 2.779 | 0 |
| /db/search-raw | 1 | franken-octane | 1289.6 | 1279.6–1289.8 | 601.2 | 0.764 | 0.871 | 0.971 | 0 |
| /db/search | 64 | isekai-native | 1765.4 | 1740.9–1797.1 | 1692.2 | 31.299 | 85.750 | 100.199 | 0 |
| /db/search | 64 | isekai-octane | 1228.2 | 1166.8–1243.3 | 2640.4 | 43.200 | 135.091 | 168.891 | 0 |
| /db/search | 64 | franken-octane | 3442.5 | 3436.1–3447.1 | 794.1 | 18.456 | 20.214 | 21.608 | 0 |
| /db/crud | 64 | isekai-native | 1334.1 | 1311.4–1349.4 | 2145.4 | 40.925 | 111.163 | 129.120 | 0 |
| /db/crud | 64 | isekai-octane | 1006.2 | 951.0–1015.4 | 3078.8 | 53.092 | 154.462 | 191.110 | 0 |
| /db/crud | 64 | franken-octane | 2456.1 | 2443.2–2473.9 | 1057.3 | 25.824 | 27.832 | 29.638 | 0 |
| /db/user-raw | 64 | isekai-native | 2190.6 | 2140.7–2234.1 | 1456.9 | 25.306 | 70.701 | 88.824 | 0 |
| /db/user-raw | 64 | isekai-octane | 1433.3 | 1341.9–1436.6 | 2392.0 | 37.321 | 119.271 | 144.817 | 0 |
| /db/user-raw | 64 | franken-octane | 4754.1 | 4713.4–4791.4 | 632.0 | 13.326 | 15.166 | 16.043 | 0 |
| /db/search-raw | 64 | isekai-native | 1905.8 | 1862.1–1936.0 | 1537.5 | 29.392 | 78.341 | 92.652 | 0 |
| /db/search-raw | 64 | isekai-octane | 1294.3 | 1222.8–1308.8 | 2477.6 | 42.259 | 127.263 | 151.413 | 0 |
| /db/search-raw | 64 | franken-octane | 3770.5 | 3753.9–3788.6 | 696.8 | 16.836 | 18.519 | 19.549 | 0 |

DB counters: see the immutable job log and its uploaded artifacts for complete per-arm deltas, including the counter collection's own connection/queries. No performance claim against Cairo across these runners.

