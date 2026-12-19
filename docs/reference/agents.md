# Agents (reference)

An agent turns observations into actions: at every control step it reads
`obs` ([observation reference](observation.md)) and returns zero or more
actions. Source of truth: `src/deltasim/agents/`. Configure agents in the
experiment's `agents` list ([configuration](configuration.md)), say when
they decide with `period_ms` and `decision_ms`
([time model](../explanation/time-model.md)), and write your own with
[Add an agent](../how-to/add-an-agent.md).

## Built-in agents

Each has a file in `configs/agents/` with the same name, to use as `ref` and
override with `params`.

| `kind` | Params | What it does |
| --- | --- | --- |
| `noop` | none | Never acts. The F0 baseline, used to check the loop. |
| `fixed-split` | `lte_fraction` (0 to 1, default 0.5), `per_ue` (`{imsi: fraction}`) | Sets each UE's LTE/NR split the first time it sees the UE, and never again. At 0.5, ns-3's own default, it is the 50/50 baseline: the same network as `noop`. |
| `sinr-threshold` | `threshold_db` (default 12), `hysteresis_db` (≥ 0, default 2), `lte_fraction` (0 to 1, default 0.5), `fallback_lte_fraction` (0 to 1, default 1.0) | Sends a UE's downlink over LTE while its NR SINR is low, and back to the normal split once it recovers. Below. |
| `fixed-placement` | `target` (`device` or a host of `edge.hosts`, default `device`), `per_ue` (`{imsi: target}`) | With the edge on: sets where each UE's tasks run the first time it sees the UE, and never again. With `device`, `mec` and `cloud` it gives the three baselines of the policy mode. |

Ready-made experiments: `f0-noop.yaml`, `f1-fixed-split.yaml`,
`f1-sinr-threshold.yaml` and `f2-fixed-placement.yaml` in `configs/experiments/`.

## Actions

Defined in `deltasim.types`. Each takes effect at t_apply = t_dec + its
`delay_ms`, plus the delays the [time model](../explanation/time-model.md) adds;
`actions.csv` records every one ([outputs](outputs.md#actionscsv--one-row-per-action)).
The environment numbers the actions of an episode 1, 2, ... and sends each
`SetLteSplit` to ns-3 and each `SetPlacement` to the edge model, under that
number.

| Action | Fields | Goes to | Effect |
| --- | --- | --- | --- |
| `SetLteSplit` | `imsi`, `lte_fraction` (0 to 1) | ns-3 (`ControlBridge`) | Share of the UE's downlink packets sent over LTE, at the eNB's PDCP. 0.5 is ns-3's default. |
| `SetPlacement` | `imsi`, `target` (`device` or a host), `task_class` (default `None`: all) | the edge model | Where the UE's tasks (of that class) run. It holds for the tasks that arrive strictly after t_apply; a task already on its way keeps its target. Before any `SetPlacement` every task runs on the device, and when several match a task, the one applied last wins. Needs the edge on. |

The runner checks each action against the episode before sending it: the IMSI
exists, and for `SetPlacement` the target is `device` or a host of
`edge.hosts` and the task class is one of `edge.tasks`. A wrong value stops
the episode with an error naming the agent.

## sinr-threshold

A threshold heuristic of the kind a near-RT RIC xApp runs: one rule per UE,
on one measurement, with no model of the network.

### The rule

For every UE, the agent remembers whether its NR link is good or weak, and
compares each new report of the UE's NR SINR (`ue.nr.sinr_db`) with a band
around `threshold_db`:

| The UE's NR is | and its NR SINR is | then the UE becomes | and the agent sends |
| --- | --- | --- | --- |
| good | below `threshold_db - hysteresis_db` | weak | `SetLteSplit(imsi, fallback_lte_fraction)` |
| weak | above `threshold_db + hysteresis_db` | good | `SetLteSplit(imsi, lte_fraction)` |
| either | inside the band, or not reported | unchanged | nothing |

With the defaults, NR is weak below 10 dB and good again above 14 dB; a weak
UE sends everything over LTE, a good one splits 50/50. The band is the
hysteresis of 3GPP measurement events: leaving it downwards is event A2's
entering condition (Ms + Hys < Thresh) and upwards event A1's (Ms - Hys >
Thresh), TS 38.331, 5.5.4.2 and 5.5.4.3. A SINR that hovers around the
threshold therefore does not switch the UE at every report. There is no
time-to-trigger: the first report outside the band switches.

The first time it sees a UE the agent sends its split, as `fixed-split`
does: the fallback if its NR is already weak, the normal split otherwise.
After that it sends an action only when a UE changes state, so
`actions.csv` lists exactly the switches.

With `threshold_db` so low that no UE is ever weak, the agent sends the same
actions as `fixed-split` and the network is the same, KPM hash included
(`tests/integration/test_sinr_threshold.py`).

### Try it

On the recording, in a second ([tutorial 02](../tutorials/02-agent-without-ns3.md)):

```bash
uv run deltasim run configs/experiments/f1-sinr-threshold.yaml --set backend=replay --set replay.run=data/recordings/scenario-a-noop
```

```bash
d=$(ls -td runs/f1-sinr-threshold/*/ | head -1); cut -d, -f2,5,6,16 "$d"seed-0001/actions.csv | sed -n '1p;8,12p'
```

```text
k,imsi,lte_fraction,status
26,5,1.0,open_loop
32,4,1.0,open_loop
40,4,0.5,open_loop
40,5,0.5,open_loop
42,5,1.0,open_loop
```

At step 26 the NR SINR of UE 5 fell below 10 dB and the agent moved it to
LTE; at step 40 it was above 14 dB and went back to 50/50. In all, 17
actions: one per UE at the first step, then 11 switches. Without the band
(`--set agents.0.params.hysteresis_db=0`) the agent sends 39; with noise of
3 dB on the SINR it sees (`--set 'degradations=[{ref: obs-noise, params:
{field: nr.sinr_db, sigma: 3}}]'`), 37.

In ns-3, where every switch changes the network:

```bash
uv run deltasim run configs/experiments/f1-sinr-threshold.yaml
```

### Choosing the threshold

The defaults come from scenario A at its default load (61 Mb/s): with the
50/50 split, a UE whose NR SINR is above about 10 dB receives practically
every packet in the next period; between 5 and 10 dB it loses packets in half
of the periods, below 5 dB in almost all
([the study](../../studies/f1-calibration/README.md#nr-sinr-as-a-signal),
tables in `studies/f1-calibration/results/sinr.md`).

Where the losses start depends on how much traffic NR carries: around 25 dB
with everything over NR, 15 to 20 dB at 50/50 under 92 Mb/s. A threshold is
right for one scenario, one load and one normal split; choose it again when
any of them changes. `studies/f1-calibration/sinr.py` computes the same
tables from your own runs of the calibration sweep.

### Under degradations

The agent decides on what it receives, so every degradation reaches it:

- **Noise** on `nr.sinr_db` (`obs-noise`) makes it switch when it should
  not, and miss switches it should make. Noise much smaller than the band
  (4 dB wide by default) is mostly absorbed.
- **Quantization** (`obs-quantization`) moves the SINR it compares with the
  band by up to half a step.
- **Lost reports** (`obs-loss`): it judges the last report that arrived, so
  it reacts when the next one gets through. The same report seen again never
  triggers twice.
- **Delays** (`obs-delay`, `decision_ms`, `action-delay`) and a longer
  `period_ms`: each switch takes effect later, while the UE keeps losing
  packets on a weak NR link.

What noise and delay cost, against fixed splits on the same seeds, is
measured in [studies/f1-gate](../../studies/f1-gate/README.md) (gate G1): at
scenario A's default load, little, because the fallback (all LTE) is also the
best fixed split there. What the agent received at each step, next to the truth, is in
`observations.csv` ([output reference](outputs.md)); join it with
`actions.csv` on `k` and `imsi` to see each switch next to the SINR behind it.

### Limits

- **One signal.** Only the NR SINR: this ns-O-RAN build never reports the
  LTE SINR, and the agent reads nothing else.
- **No view of LTE.** It does not check whether LTE can carry the UEs it
  moves there. LTE alone carries about 70 Mb/s in scenario A; when the UEs
  on the fallback need more than that, moving one more makes things worse.
- **Two splits.** A UE is either on the normal split or on the fallback,
  never in between, and each UE is judged on its own.

To change any of this, subclass `SinrThreshold` (or start from
`src/deltasim/agents/sinr_threshold.py`) and register it under a new name,
as in [Add an agent](../how-to/add-an-agent.md).
