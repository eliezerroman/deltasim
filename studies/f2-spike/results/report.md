# F2 spike: results

Runs: 51; failed: 1. Simulated time 6.0 s.

| Variant | Seed | Exit code | Message |
| --- | --- | --- | --- |
| harq-20 | 2 | -6 | `NS_ASSERT failed, cond="dci.m_harqProcess < m_phyMacConfig->GetNumHarqProcess()", +0.505250000s -1 file=src/mmwave/model/mmwave-flex-tti-mac-scheduler.cc, line=1619` |

## 1. KPMs

| Variant | Seed | Automatic RNG streams | KPM SHA-256 (first 12) | Same KPMs as |
| --- | --- | --- | --- | --- |
| both-event | 1 | 188 | `5a8d04c76d2b` | - |
| edge-off | 1 | 188 | `57f16271099d` | hosts-idle, idle-ref, idle-tick, scenario-a |
| harq-20 | 1 | 188 | `f51c1d50c35f` | persistent-r1, tasks-event, tasks-grid, tasks-internal, tasks-wake |
| hosts-idle | 1 | 188 | `57f16271099d` | edge-off, idle-ref, idle-tick, scenario-a |
| hosts-idle-auto | 1 | 206 | `c498dd344149` | - |
| idle-ref | 1 | 188 | `57f16271099d` | edge-off, hosts-idle, idle-tick, scenario-a |
| idle-tick | 1 | 188 | `57f16271099d` | edge-off, hosts-idle, idle-ref, scenario-a |
| lte-uplink | 1 | 188 | `7c6aa46109da` | - |
| persistent-r1 | 1 | 188 | `f51c1d50c35f` | harq-20, tasks-event, tasks-grid, tasks-internal, tasks-wake |
| persistent-r3 | 1 | 188 | `708dce1eeb5c` | - |
| pertask-r1 | 1 | 188 | `a0edc372ac72` | - |
| pertask-r3 | 1 | 188 | `e607521773da` | - |
| scenario-a | 1 | - | `57f16271099d` | edge-off, hosts-idle, idle-ref, idle-tick |
| tasks-event | 1 | 188 | `f51c1d50c35f` | harq-20, persistent-r1, tasks-grid, tasks-internal, tasks-wake |
| tasks-grid | 1 | 188 | `f51c1d50c35f` | harq-20, persistent-r1, tasks-event, tasks-internal, tasks-wake |
| tasks-internal | 1 | 188 | `f51c1d50c35f` | harq-20, persistent-r1, tasks-event, tasks-grid, tasks-wake |
| tasks-wake | 1 | 188 | `f51c1d50c35f` | harq-20, persistent-r1, tasks-event, tasks-grid, tasks-internal |
| both-event | 2 | 188 | `b6267e6c6396` | - |
| edge-off | 2 | 188 | `221e5947cbac` | hosts-idle, idle-ref, idle-tick, scenario-a |
| hosts-idle | 2 | 188 | `221e5947cbac` | edge-off, idle-ref, idle-tick, scenario-a |
| hosts-idle-auto | 2 | 206 | `9fcef3a924a4` | - |
| idle-ref | 2 | 188 | `221e5947cbac` | edge-off, hosts-idle, idle-tick, scenario-a |
| idle-tick | 2 | 188 | `221e5947cbac` | edge-off, hosts-idle, idle-ref, scenario-a |
| lte-uplink | 2 | 188 | `4a86bc3a8f4f` | - |
| persistent-r1 | 2 | 188 | `cd264adfa992` | tasks-event, tasks-grid, tasks-internal, tasks-wake |
| persistent-r3 | 2 | 188 | `20d138712764` | - |
| pertask-r1 | 2 | 188 | `0c08d786528e` | - |
| pertask-r3 | 2 | 188 | `7f15ed1f62e8` | - |
| scenario-a | 2 | - | `221e5947cbac` | edge-off, hosts-idle, idle-ref, idle-tick |
| tasks-event | 2 | 188 | `cd264adfa992` | persistent-r1, tasks-grid, tasks-internal, tasks-wake |
| tasks-grid | 2 | 188 | `cd264adfa992` | persistent-r1, tasks-event, tasks-internal, tasks-wake |
| tasks-internal | 2 | 188 | `cd264adfa992` | persistent-r1, tasks-event, tasks-grid, tasks-wake |
| tasks-wake | 2 | 188 | `cd264adfa992` | persistent-r1, tasks-event, tasks-grid, tasks-internal |
| both-event | 3 | 188 | `92fc86154df9` | - |
| edge-off | 3 | 188 | `0056b456577e` | hosts-idle, idle-ref, idle-tick, scenario-a |
| harq-20 | 3 | 188 | `63d29b69c4bc` | persistent-r1, tasks-event, tasks-grid, tasks-internal, tasks-wake |
| hosts-idle | 3 | 188 | `0056b456577e` | edge-off, idle-ref, idle-tick, scenario-a |
| hosts-idle-auto | 3 | 206 | `c792a76ffb4e` | - |
| idle-ref | 3 | 188 | `0056b456577e` | edge-off, hosts-idle, idle-tick, scenario-a |
| idle-tick | 3 | 188 | `0056b456577e` | edge-off, hosts-idle, idle-ref, scenario-a |
| lte-uplink | 3 | 188 | `308d40bebfeb` | - |
| persistent-r1 | 3 | 188 | `63d29b69c4bc` | harq-20, tasks-event, tasks-grid, tasks-internal, tasks-wake |
| persistent-r3 | 3 | 188 | `ecb85842f7c1` | - |
| pertask-r1 | 3 | 188 | `df82c8d1a3e3` | - |
| pertask-r3 | 3 | 188 | `a2c79afc9b67` | - |
| scenario-a | 3 | - | `0056b456577e` | edge-off, hosts-idle, idle-ref, idle-tick |
| tasks-event | 3 | 188 | `63d29b69c4bc` | harq-20, persistent-r1, tasks-grid, tasks-internal, tasks-wake |
| tasks-grid | 3 | 188 | `63d29b69c4bc` | harq-20, persistent-r1, tasks-event, tasks-internal, tasks-wake |
| tasks-internal | 3 | 188 | `63d29b69c4bc` | harq-20, persistent-r1, tasks-event, tasks-grid, tasks-wake |
| tasks-wake | 3 | 188 | `63d29b69c4bc` | harq-20, persistent-r1, tasks-event, tasks-grid, tasks-internal |

## 2. Tasks and the instant each result leaves

| Variant | Seed | Tasks | Done | Result left at its due instant | Due = upload end + t_exec | Task times SHA-256 (first 12) |
| --- | --- | --- | --- | --- | --- | --- |
| both-event | 1 | 50 | 39 | 40 of 40 | 40 of 40 | `b8716697b104` |
| harq-20 | 1 | 25 | 23 | 24 of 24 | 24 of 24 | `921188d0d750` |
| hosts-idle | 1 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| hosts-idle-auto | 1 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| idle-ref | 1 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| idle-tick | 1 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| lte-uplink | 1 | 25 | 20 | 20 of 20 | 20 of 20 | `83f64285d769` |
| persistent-r1 | 1 | 25 | 23 | 24 of 24 | 24 of 24 | `921188d0d750` |
| persistent-r3 | 1 | 69 | 43 | 49 of 49 | 49 of 49 | `c200902df4aa` |
| pertask-r1 | 1 | 25 | 20 | 20 of 20 | 20 of 20 | `349dcdca40f2` |
| pertask-r3 | 1 | 69 | 32 | 40 of 40 | 40 of 40 | `77ca0162d035` |
| tasks-event | 1 | 25 | 23 | 24 of 24 | 24 of 24 | `921188d0d750` |
| tasks-grid | 1 | 25 | 23 | 24 of 24 | 24 of 24 | `921188d0d750` |
| tasks-internal | 1 | 25 | 23 | 24 of 24 | 24 of 24 | `921188d0d750` |
| tasks-wake | 1 | 25 | 23 | 24 of 24 | 24 of 24 | `921188d0d750` |
| both-event | 2 | 36 | 17 | 20 of 20 | 20 of 20 | `559e0ba1a6f3` |
| hosts-idle | 2 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| hosts-idle-auto | 2 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| idle-ref | 2 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| idle-tick | 2 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| lte-uplink | 2 | 18 | 13 | 16 of 16 | 16 of 16 | `7ba2593bb283` |
| persistent-r1 | 2 | 18 | 11 | 13 of 13 | 13 of 13 | `e9aa1af95b49` |
| persistent-r3 | 2 | 67 | 17 | 24 of 24 | 24 of 24 | `dd2541e174a5` |
| pertask-r1 | 2 | 18 | 13 | 14 of 14 | 14 of 14 | `aabaf2a15795` |
| pertask-r3 | 2 | 67 | 25 | 28 of 28 | 28 of 28 | `941f086c5224` |
| tasks-event | 2 | 18 | 11 | 13 of 13 | 13 of 13 | `e9aa1af95b49` |
| tasks-grid | 2 | 18 | 11 | 13 of 13 | 13 of 13 | `e9aa1af95b49` |
| tasks-internal | 2 | 18 | 11 | 13 of 13 | 13 of 13 | `e9aa1af95b49` |
| tasks-wake | 2 | 18 | 11 | 13 of 13 | 13 of 13 | `e9aa1af95b49` |
| both-event | 3 | 40 | 20 | 21 of 21 | 21 of 21 | `78f2a36feaca` |
| harq-20 | 3 | 20 | 15 | 15 of 15 | 15 of 15 | `5e1d74c68cdd` |
| hosts-idle | 3 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| hosts-idle-auto | 3 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| idle-ref | 3 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| idle-tick | 3 | 0 | 0 | 0 of 0 | 0 of 0 | `4f53cda18c2b` |
| lte-uplink | 3 | 20 | 17 | 17 of 17 | 17 of 17 | `14f6ae841f84` |
| persistent-r1 | 3 | 20 | 15 | 15 of 15 | 15 of 15 | `5e1d74c68cdd` |
| persistent-r3 | 3 | 56 | 31 | 31 of 31 | 31 of 31 | `a54eb8081233` |
| pertask-r1 | 3 | 20 | 14 | 14 of 14 | 14 of 14 | `787d23a8092a` |
| pertask-r3 | 3 | 56 | 31 | 34 of 34 | 34 of 34 | `d8e1ee593bd9` |
| tasks-event | 3 | 20 | 15 | 15 of 15 | 15 of 15 | `5e1d74c68cdd` |
| tasks-grid | 3 | 20 | 15 | 15 of 15 | 15 of 15 | `5e1d74c68cdd` |
| tasks-internal | 3 | 20 | 15 | 15 of 15 | 15 of 15 | `5e1d74c68cdd` |
| tasks-wake | 3 | 20 | 15 | 15 of 15 | 15 of 15 | `5e1d74c68cdd` |

### Two hosts at once (both-event)

| Seed | Arrivals (two tasks each) | Uploads overlapping in time | Both results back |
| --- | --- | --- | --- |
| 1 | 25 | 9 | 14 |
| 2 | 18 | 4 | 5 |
| 3 | 20 | 5 | 6 |

## 3. Latency per task (ms), from its arrival at the UE

| Variant | Host | Tasks done | First byte sent, mean | p95 | Upload end, mean | p50 | p95 | Result at the UE, mean | p95 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| tasks-internal | cloud | 20 | 12.9 | 0.0 | 853.0 | 780.9 | 1288.8 | 985.0 | 1612.4 |
| tasks-internal | mec | 29 | 0.0 | 0.0 | 265.4 | 231.3 | 420.1 | 330.0 | 605.5 |
| tasks-grid | cloud | 20 | 12.9 | 0.0 | 853.0 | 780.9 | 1288.8 | 985.0 | 1612.4 |
| tasks-grid | mec | 29 | 0.0 | 0.0 | 265.4 | 231.3 | 420.1 | 330.0 | 605.5 |
| tasks-event | cloud | 20 | 12.9 | 0.0 | 853.0 | 780.9 | 1288.8 | 985.0 | 1612.4 |
| tasks-event | mec | 29 | 0.0 | 0.0 | 265.4 | 231.3 | 420.1 | 330.0 | 605.5 |
| tasks-wake | cloud | 20 | 12.9 | 0.0 | 853.0 | 780.9 | 1288.8 | 985.0 | 1612.4 |
| tasks-wake | mec | 29 | 0.0 | 0.0 | 265.4 | 231.3 | 420.1 | 330.0 | 605.5 |
| both-event | cloud | 25 | 288.4 | 987.8 | 2230.4 | 2072.8 | 3241.6 | 2294.1 | 3275.5 |
| both-event | mec | 51 | 15.0 | 67.5 | 402.8 | 340.3 | 930.7 | 534.0 | 1994.4 |
| persistent-r1 | cloud | 20 | 12.9 | 0.0 | 853.0 | 780.9 | 1288.8 | 985.0 | 1612.4 |
| persistent-r1 | mec | 29 | 0.0 | 0.0 | 265.4 | 231.3 | 420.1 | 330.0 | 605.5 |
| pertask-r1 | cloud | 19 | 54.1 | 71.2 | 900.7 | 856.4 | 1404.2 | 989.3 | 1927.0 |
| pertask-r1 | mec | 28 | 17.4 | 39.1 | 561.1 | 299.3 | 1598.3 | 626.1 | 1632.0 |
| persistent-r3 | cloud | 31 | 139.2 | 898.8 | 1308.9 | 1179.6 | 2274.8 | 1341.6 | 2307.5 |
| persistent-r3 | mec | 60 | 69.4 | 408.4 | 785.8 | 641.7 | 1716.5 | 938.2 | 2522.4 |
| pertask-r3 | cloud | 35 | 57.9 | 73.7 | 1479.9 | 1139.8 | 2560.3 | 1606.0 | 3049.6 |
| pertask-r3 | mec | 53 | 26.9 | 46.2 | 1145.0 | 872.7 | 3054.4 | 1280.4 | 3135.2 |
| lte-uplink | cloud | 21 | 11.7 | 0.0 | 1374.5 | 1117.6 | 2101.9 | 1512.4 | 2474.6 |
| lte-uplink | mec | 29 | 31.8 | 0.0 | 651.6 | 355.9 | 1934.9 | 680.1 | 1965.0 |
| harq-20 | cloud | 16 | 16.2 | 0.0 | 869.4 | 780.9 | 1288.8 | 964.1 | 1324.2 |
| harq-20 | mec | 22 | 0.0 | 0.0 | 240.4 | 220.2 | 376.8 | 269.7 | 405.0 |

## 4. Uplink path: transport-block bytes per radio, and RAT switches

| Variant | Seed | Task bytes uploaded | UL bytes on NR | UL bytes on LTE | NR share | Switches to LTE | Switches to NR |
| --- | --- | --- | --- | --- | --- | --- | --- |
| both-event | 1 | 6021760 | 8686057 | 0 | 1.000 | 0 | 6 |
| harq-20 | 1 | 3613056 | 5119897 | 0 | 1.000 | 0 | 6 |
| hosts-idle | 1 | 0 | 0 | 0 | - | 0 | 6 |
| hosts-idle-auto | 1 | 0 | 0 | 0 | - | 0 | 6 |
| idle-ref | 1 | 0 | 0 | 0 | - | 0 | 6 |
| idle-tick | 1 | 0 | 0 | 0 | - | 0 | 6 |
| lte-uplink | 1 | 3010880 | 0 | 9028534 | 0.000 | 0 | 6 |
| persistent-r1 | 1 | 3613056 | 5119897 | 0 | 1.000 | 0 | 6 |
| persistent-r3 | 1 | 7527200 | 12249587 | 0 | 1.000 | 0 | 6 |
| pertask-r1 | 1 | 3010880 | 4946618 | 0 | 1.000 | 0 | 6 |
| pertask-r3 | 1 | 6172304 | 12974341 | 0 | 1.000 | 0 | 6 |
| tasks-event | 1 | 3613056 | 5119897 | 0 | 1.000 | 0 | 6 |
| tasks-grid | 1 | 3613056 | 5119897 | 0 | 1.000 | 0 | 6 |
| tasks-internal | 1 | 3613056 | 5119897 | 0 | 1.000 | 0 | 6 |
| tasks-wake | 1 | 3613056 | 5119897 | 0 | 1.000 | 0 | 6 |
| both-event | 2 | 3161424 | 5339666 | 47110 | 0.991 | 5 | 10 |
| hosts-idle | 2 | 0 | 0 | 0 | - | 3 | 9 |
| hosts-idle-auto | 2 | 0 | 0 | 0 | - | 0 | 6 |
| idle-ref | 2 | 0 | 0 | 0 | - | 3 | 9 |
| idle-tick | 2 | 0 | 0 | 0 | - | 3 | 9 |
| lte-uplink | 2 | 2408704 | 0 | 6665030 | 0.000 | 8 | 14 |
| persistent-r1 | 2 | 1957072 | 3186026 | 37688 | 0.988 | 1 | 7 |
| persistent-r3 | 2 | 3763600 | 7639349 | 0 | 1.000 | 0 | 6 |
| pertask-r1 | 2 | 2107616 | 2996315 | 0 | 1.000 | 4 | 10 |
| pertask-r3 | 2 | 4215232 | 8715741 | 942200 | 0.902 | 1 | 7 |
| tasks-event | 2 | 1957072 | 3186026 | 37688 | 0.988 | 1 | 7 |
| tasks-grid | 2 | 1957072 | 3186026 | 37688 | 0.988 | 1 | 7 |
| tasks-internal | 2 | 1957072 | 3186026 | 37688 | 0.988 | 1 | 7 |
| tasks-wake | 2 | 1957072 | 3186026 | 37688 | 0.988 | 1 | 7 |
| both-event | 3 | 3161424 | 4743644 | 0 | 1.000 | 0 | 6 |
| harq-20 | 3 | 2258160 | 3088144 | 103642 | 0.968 | 8 | 14 |
| hosts-idle | 3 | 0 | 0 | 0 | - | 0 | 6 |
| hosts-idle-auto | 3 | 0 | 0 | 0 | - | 0 | 6 |
| idle-ref | 3 | 0 | 0 | 0 | - | 0 | 6 |
| idle-tick | 3 | 0 | 0 | 0 | - | 0 | 6 |
| lte-uplink | 3 | 2559248 | 0 | 7871070 | 0.000 | 0 | 6 |
| persistent-r1 | 3 | 2258160 | 3088144 | 103642 | 0.968 | 8 | 14 |
| persistent-r3 | 3 | 4666864 | 7289807 | 188440 | 0.975 | 2 | 8 |
| pertask-r1 | 3 | 2107616 | 3463457 | 9422 | 0.997 | 5 | 11 |
| pertask-r3 | 3 | 5118496 | 11012771 | 0 | 1.000 | 0 | 6 |
| tasks-event | 3 | 2258160 | 3088144 | 103642 | 0.968 | 8 | 14 |
| tasks-grid | 3 | 2258160 | 3088144 | 103642 | 0.968 | 8 | 14 |
| tasks-internal | 3 | 2258160 | 3088144 | 103642 | 0.968 | 8 | 14 |
| tasks-wake | 3 | 2258160 | 3088144 | 103642 | 0.968 | 8 | 14 |

## 5. Pauses and wall time

| Variant | Seed | Wall (s) | Grid pauses | Event pauses | Wake pauses | Events per event pause | ns-3 blocked per pause, mean (us) | p95 (us) | Python per pause, mean (us) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| both-event | 1 | 68.174 | 59 | 40 | 0 | 1.00 | 356 | 470 | 221 |
| edge-off | 1 | 54.112 | - | - | - | - | - | - | - |
| harq-20 | 1 | 62.726 | - | - | - | - | - | - | - |
| hosts-idle | 1 | 52.984 | - | - | - | - | - | - | - |
| hosts-idle-auto | 1 | 51.246 | - | - | - | - | - | - | - |
| idle-ref | 1 | 57.509 | - | - | - | - | - | - | - |
| idle-tick | 1 | 121.111 | 59 | 0 | 58949 | - | 385 | 580 | 202 |
| lte-uplink | 1 | 53.667 | - | - | - | - | - | - | - |
| persistent-r1 | 1 | 62.059 | - | - | - | - | - | - | - |
| persistent-r3 | 1 | 80.768 | - | - | - | - | - | - | - |
| pertask-r1 | 1 | 68.326 | - | - | - | - | - | - | - |
| pertask-r3 | 1 | 92.386 | - | - | - | - | - | - | - |
| scenario-a | 1 | 52.437 | - | - | - | - | - | - | - |
| tasks-event | 1 | 68.56 | 59 | 24 | 0 | 1.00 | 639 | 913 | 315 |
| tasks-grid | 1 | 63.174 | 59 | 0 | 0 | - | 636 | 870 | 302 |
| tasks-internal | 1 | 61.804 | - | - | - | - | - | - | - |
| tasks-wake | 1 | 67.275 | 59 | 24 | 24 | 1.00 | 703 | 1043 | 349 |
| both-event | 2 | 75.729 | 59 | 21 | 0 | 1.00 | 391 | 541 | 228 |
| edge-off | 2 | 55.192 | - | - | - | - | - | - | - |
| harq-20 | 2 | 4.992 | - | - | - | - | - | - | - |
| hosts-idle | 2 | 55.279 | - | - | - | - | - | - | - |
| hosts-idle-auto | 2 | 58.923 | - | - | - | - | - | - | - |
| idle-ref | 2 | 56.022 | - | - | - | - | - | - | - |
| idle-tick | 2 | 114.556 | 59 | 0 | 58949 | - | 344 | 526 | 187 |
| lte-uplink | 2 | 60.152 | - | - | - | - | - | - | - |
| persistent-r1 | 2 | 70.223 | - | - | - | - | - | - | - |
| persistent-r3 | 2 | 84.357 | - | - | - | - | - | - | - |
| pertask-r1 | 2 | 63.593 | - | - | - | - | - | - | - |
| pertask-r3 | 2 | 74.414 | - | - | - | - | - | - | - |
| scenario-a | 2 | 55.392 | - | - | - | - | - | - | - |
| tasks-event | 2 | 75.079 | 59 | 13 | 0 | 1.00 | 601 | 758 | 280 |
| tasks-grid | 2 | 72.397 | 59 | 0 | 0 | - | 635 | 816 | 284 |
| tasks-internal | 2 | 69.692 | - | - | - | - | - | - | - |
| tasks-wake | 2 | 75.981 | 59 | 13 | 13 | 1.00 | 628 | 855 | 318 |
| both-event | 3 | 65.359 | 59 | 21 | 0 | 1.00 | 372 | 514 | 226 |
| edge-off | 3 | 54.183 | - | - | - | - | - | - | - |
| harq-20 | 3 | 56.164 | - | - | - | - | - | - | - |
| hosts-idle | 3 | 54.223 | - | - | - | - | - | - | - |
| hosts-idle-auto | 3 | 56.395 | - | - | - | - | - | - | - |
| idle-ref | 3 | 52.903 | - | - | - | - | - | - | - |
| idle-tick | 3 | 111.999 | 59 | 0 | 58949 | - | 347 | 531 | 186 |
| lte-uplink | 3 | 55.385 | - | - | - | - | - | - | - |
| persistent-r1 | 3 | 57.628 | - | - | - | - | - | - | - |
| persistent-r3 | 3 | 65.586 | - | - | - | - | - | - | - |
| pertask-r1 | 3 | 57.948 | - | - | - | - | - | - | - |
| pertask-r3 | 3 | 82.675 | - | - | - | - | - | - | - |
| scenario-a | 3 | 54.773 | - | - | - | - | - | - | - |
| tasks-event | 3 | 56.589 | 59 | 15 | 0 | 1.00 | 603 | 810 | 301 |
| tasks-grid | 3 | 58.809 | 59 | 0 | 0 | - | 639 | 783 | 286 |
| tasks-internal | 3 | 55.134 | - | - | - | - | - | - | - |
| tasks-wake | 3 | 61.733 | 59 | 15 | 15 | 1.00 | 590 | 784 | 301 |

## 6. Cost per pause, from wall time (runs one at a time)

| Variant | Against | Seed | Pauses | Extra wall time (s) | Per pause (us) | ns-3 blocked, total (s) |
| --- | --- | --- | --- | --- | --- | --- |
| idle-tick | idle-ref | 1 | 59008 | 63.6 | 1078 | 22.70 |
| idle-tick | idle-ref | 2 | 59008 | 58.5 | 992 | 20.33 |
| idle-tick | idle-ref | 3 | 59008 | 59.1 | 1001 | 20.46 |
| tasks-grid | tasks-internal | 1 | 59 | 1.4 | 23220 | 0.04 |
| tasks-grid | tasks-internal | 2 | 59 | 2.7 | 45847 | 0.04 |
| tasks-grid | tasks-internal | 3 | 59 | 3.7 | 62288 | 0.04 |
| tasks-event | tasks-internal | 1 | 83 | 6.8 | 81398 | 0.05 |
| tasks-event | tasks-internal | 2 | 72 | 5.4 | 74819 | 0.04 |
| tasks-event | tasks-internal | 3 | 74 | 1.5 | 19662 | 0.04 |
| tasks-wake | tasks-internal | 1 | 107 | 5.5 | 51131 | 0.08 |
| tasks-wake | tasks-internal | 2 | 85 | 6.3 | 73988 | 0.05 |
| tasks-wake | tasks-internal | 3 | 89 | 6.6 | 74146 | 0.05 |
