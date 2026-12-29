# Gate G3: results

Written by `analyze.py`; see the README for the method.

| Check | Verdict |
| --- | --- |
| G3.1 | pass |
| G3.2 | pass |
| G3.3 | pass |
| G3.4 | pass |

## Runs

| experiment | seed | status | checked | decisions | skipped_steps | invalid_answers | decision_mean_ms | calls | tasks | tasks_ok | agreement_observation | agreement_model | replay_differences | decisions_failed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| f3-llm-rapp-split | 1 | ok | record | 15 | 15 | 0 | 3807.246199 | 44 |  |  | 1.0 | 1.0 | 0 | 0 |
| f3-llm-rapp-split | 2 | ok | record | 15 | 15 | 0 | 3633.818625 | 45 |  |  | 1.0 | 1.0 | 0 | 0 |
| f3-llm-rapp-split | 3 | ok | record | 15 | 15 | 0 | 3670.1884 | 45 |  |  | 1.0 | 1.0 | 0 | 0 |
| f3-b-rapp-cloud | 1 | ok | record | 7 | 53 | 0 | 17402.2455 | 20 | 705 | 614 | 1.0 | 1.0 | 0 | 0 |
| f3-b-rapp-cloud | 2 | ok | record | 7 | 53 | 0 | 17391.413812 | 20 | 733 | 623 | 0.666667 | 0.857143 | 0 | 0 |
| f3-b-rapp-cloud | 3 | ok | record | 7 | 53 | 0 | 17413.730248 | 20 | 729 | 669 | 1.0 | 1.0 | 0 | 0 |
| f3-b-rapp-mec | 1 | ok | record | 7 | 53 | 0 | 17402.2455 | 20 | 705 | 700 | 1.0 | 1.0 | 0 | 0 |
| f3-b-rapp-mec | 2 | ok | record | 7 | 53 | 0 | 17402.2455 | 20 | 733 | 659 | 1.0 | 1.0 | 0 | 0 |
| f3-b-rapp-mec | 3 | ok | record | 7 | 53 | 0 | 17414.570958 | 20 | 729 | 674 | 1.0 | 1.0 | 0 | 0 |
| f3-b-device | 1 | ok | record | 36 | 0 | 0 | 20655.671553 | 102 | 705 | 29 | 0.866667 | 0.722222 | 0 | 0 |
| f3-b-device | 2 | ok | record | 36 | 0 | 0 | 20629.451069 | 102 | 733 | 28 | 0.766667 | 0.694444 | 0 | 0 |
| f3-b-device | 3 | ok | record | 36 | 0 | 0 | 20649.734742 | 102 | 729 | 30 | 0.866667 | 0.722222 | 0 | 0 |

## G3.2: what may differ between a recording and its replay

- columns of every CSV file: `blocked_us`, `cache`, `cache_hits`, `cache_misses`, `llm_cache_hits`, `llm_cache_misses`, `wall_agents_s`, `wall_backend_s`, `wall_ms`, `wall_per_sim_s`, `wall_time_s`
- fields of llm_calls.jsonl: `cache`, `wall_ms`
- fields of episode.json: `blocked_us`, `wall_agents_s`, `wall_backend_s`, `wall_ms`, `wall_per_sim_s`, `wall_time_s`, `wall_task_decisions_s`, `llm_cache_hits`, `llm_cache_misses`, `llm.cache_hits`, `llm.cache_misses`, `ns3_workdir (the run's folder and nsoran's run id)`, `nsoran_run_id`
- fields of manifest.json: `started_utc`, `finished_utc`, `episodes[].wall_time_s`, `llm.cache_mode`, `llm.cache (its state at the start and the end)`, `llm.cache_hits`, `llm.cache_misses`, `llm.models[].served`, `files[<a file with an excluded column or field>]`
- paths: `the run's folder (<timestamp>-<config>)`, `ns3/<nsoran run id>/`

## G3.4: wait at the MEC of the tasks that arrive during an inference

| Seed | rApp at the MEC: mean wait (ms) | tasks | rApp in the cloud: mean wait (ms) | tasks | jobs that waited, each with its cause |
| --- | --- | --- | --- | --- | --- |
| 1 | 0.926 | 680 | 0.015 | 658 | 62 |
| 2 | 1.308 | 681 | 0.022 | 635 | 73 |
| 3 | 1.062 | 664 | 0.025 | 678 | 69 |
