# Architecture

DeltaSim is two processes that take turns: ns-3 simulates the network, Python
decides. They meet once per control period T through files and two POSIX
named semaphores. Simulated time stops while Python works, so a slow agent
costs wall time, never simulated time; the *simulated* cost of deciding (Δ)
is added explicitly to the instant each action takes effect. Today Δ is set
per agent in the experiment ([time model](time-model.md)); from F3 it can be
computed for each decision from the tokens of an LLM's answer and the profile
of the hardware the agent runs on
([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md)).

## Components

```mermaid
flowchart LR
    subgraph NS3["ns-3 process (C++, ns-O-RAN)"]
        direction TB
        SCN["scenario program<br/>deltasim-scenario-a"]
        ENB["LteEnbNetDevice<br/>KPM reports, LTE/NR split"]
        MOD["contrib/deltasim module<br/>ControlBridge, OutcomeRecorder (F1),<br/>TaskOffloadApp, TaskServer,<br/>EdgeRecorder (F2)"]
    end
    subgraph RUN["run directory: runs/&lt;exp&gt;/&lt;run&gt;/seed-NNNN/ns3/"]
        direction TB
        KPM[("KPM CSVs<br/>du-cell, cu-up-cell, cu-cp-cell")]
        CTL[("actions file<br/>deltasim_actions.csv")]
        APL[("applied.csv")]
        OCM[("outcome.csv,<br/>outcome_totals.csv")]
        EDG[("edge files (F2)<br/>edge_pause.csv, edge_requests.csv,<br/>edge_transfers.csv")]
        SEM{{"semaphores<br/>/sem_metrics_&lt;dir&gt;<br/>/sem_control_&lt;dir&gt;"}}
    end
    subgraph PY["Python process (package deltasim)"]
        direction TB
        CFG["config<br/>YAML + pydantic"]
        RNR["runner<br/>seeds, timing, manifest"]
        ENV["EdgeAgenticEnv<br/>typed observation, degradations (F1),<br/>action routing (F2)"]
        BCK["backends<br/>Ns3Backend via nsoran (F0)<br/>ReplayBackend (F1)"]
        COS["EdgeCoSim (F2)<br/>SimPy nodes, tasks,<br/>placement table, energy"]
        AGT["agents (plugins)<br/>noop (F0), fixed-split and<br/>sinr-threshold xApp (F1),<br/>fixed-placement (F2), LLM (F3)"]
    end
    LLM["LLM server<br/>OpenAI-compatible API (F3)"]
    OUT[("outputs<br/>manifest.json, summary.csv, steps.csv,<br/>observations.csv, outcome.csv,<br/>actions.csv, episode.json,<br/>tasks.csv, edge_state.csv (F2)")]

    SCN --- ENB
    SCN --- MOD
    ENB -- writes --> KPM
    MOD <-- post / wait --> SEM
    MOD -- reads --> CTL
    MOD -- writes --> APL
    MOD -- writes --> OCM
    MOD -- SetUeQoS --> ENB
    MOD <-- pauses, requests, transfers --> EDG
    BCK <-- every pause --> COS
    COS <--> EDG
    ENV -- SetPlacement --> COS
    BCK -- reads --> KPM
    BCK <-- post / wait --> SEM
    BCK -- writes --> CTL
    CFG --> RNR --> ENV --> BCK
    ENV <--> AGT
    AGT -.-> LLM
    RNR --> OUT
    OCM --> RNR
    APL --> RNR
```

| Block | Lives in | Stable or swappable |
| --- | --- | --- |
| Scenario program | `ns3/scenarios/` | swappable: one `.cc` + one YAML per scenario |
| ns-3 module | `ns3/contrib/deltasim/` | stable core (from F1) |
| Config | `src/deltasim/config/` | stable; files in `configs/` are yours |
| Runner, manifest | `src/deltasim/runner.py`, `outputs/` | stable |
| Sweeps | `src/deltasim/sweep/` | stable; sweep files in `configs/sweeps/` are yours |
| EdgeAgenticEnv, typed observation | `src/deltasim/env.py`, `observation.py` | stable core |
| Backends | `src/deltasim/backends/` | stable protocol, two implementations |
| Edge co-simulation | `src/deltasim/edge/` | stable core; devices, radios and tasks are files in `configs/` |
| Agents, degradations | `src/deltasim/agents/`, `degradations/` | swappable plugins |

## One control step

```mermaid
sequenceDiagram
    autonumber
    participant NS as ns-3 (ControlBridge)
    participant FS as run directory
    participant PY as deltasim (nsoran adapter)
    participant AG as agents
    Note over NS: simulated time reaches t_k = k·T
    NS->>FS: the eNB appends KPM rows for t_k
    Note over NS: decision instant t_dec = t_k + 5 ms
    NS->>PY: post /sem_metrics_dir
    NS->>NS: wait /sem_control_dir (simulated time frozen)
    PY->>FS: read the new KPM rows
    PY->>PY: typed reports per UE and cell (obs.ues, obs.cells)
    PY->>AG: decide(observation at t_k)
    AG-->>PY: actions, each with a delay
    PY->>FS: write deltasim_actions.csv
    PY->>NS: post /sem_control_dir
    NS->>FS: read and empty deltasim_actions.csv
    NS->>NS: schedule each action at t_dec + delay
    Note over NS: simulation runs on; at each t_apply the bridge<br/>calls SetUeQoS and appends a line to applied.csv
```

The 5 ms between `t_k` and `t_dec` is ns-O-RAN's own margin for the reports
of period k to reach their files. The delay of an action is where the
simulated cost of deciding goes: the observation and action delays and the
agent's decision time Δ add to it ([time model](time-model.md)); in F3, Δ can
come from a hardware profile. With delay 0 an action is applied at `t_dec`,
as ns-O-RAN's own control file does. The
eNB's own control path stays off; see the
[module README](../../ns3/contrib/deltasim/README.md) for the file formats.

## What agents observe

The environment reads the KPM files once for everybody. ns-O-RAN writes them
for an E2 termination: 3GPP counter names, every value as text, units of its
own, placeholders for values it does not compute, one file per cell and
report type. A catalog in `src/deltasim/observation.py` ties each field of the
typed observation to its file and column, converts units, and turns
placeholders into `None`; agents read `obs.ues[imsi]` and `obs.cells`. The
same reading serves every backend, and the degradations and the log of F1
start from it. The [observation reference](../reference/observation.md) lists
the fields, and the counters left out with the reason.

Typing a column means checking its unit and meaning in the ns-O-RAN source,
so only the columns an agent of the dissertation needs are typed. The others
are not hidden: every column of a UE's report is also in `ue.raw`, as a
number in ns-O-RAN's own units, and `deltasim kpm-columns` lists the columns
of any run with the values they take ([KPM columns](../reference/kpm-columns.md)).
Typed fields are the trusted part; a raw value that becomes important is
promoted to a field.

## Degradations

Agents do not always see the network as it is, and their actions do not
take effect at once. A degradation changes the observation on its way to the
agents (noise, quantization, lost or late reports) or an action on its way
back (delay). The environment keeps the true observation and hands agents
the degraded copy; `observations.csv` records both, step by step:

```mermaid
flowchart LR
    T["true observation<br/>(typed reports)"] --> M["measure<br/>obs-noise"] --> E["encode<br/>obs-quantization"] --> X["transport<br/>obs-loss, obs-delay"] --> A["agents<br/>period, Δ"] --> C["action<br/>action-delay"] --> N["ns-3<br/>at t_apply"]
```

Delays do not hold anything back: ns-3 waits while the agents decide, so
every delay on the way, and the agent's decision time Δ, is added to the
instant the action takes effect ([time model](time-model.md)).

Three choices keep results comparable and hard to get wrong. The chain runs
by stage, as a measurement chain would, whatever the order in the experiment
file, so a lost report keeps the error it was measured with. Under
degradation agents get the typed fields only, so the true value of a
degraded field cannot be read from the raw rows. And every random draw is
keyed by what it is for (the episode seed, the degradation's name, the UE and
the report time) instead of taken from a stream: the same report always gets
the same draw, two levels of a degradation share their draws, and a change in
the agents' actions, which changes the network, does not shift the draws of
other reports. A degradation is a class with one method, and a stage for
observation degradations ([add a degradation](../how-to/add-a-degradation.md));
the built-in ones are in the [reference](../reference/degradations.md).

## How the outcome is measured

What the agents see and what the experiment is judged by come from different
places. Agents see the KPM reports, which the eNB writes and resets on its
own reporting schedule. The outcome (throughput, delay and delivery of every
UE's downlink) is measured where the packets end: the module's
OutcomeRecorder listens to each UE's receiving application and reads the send
time stamped in every packet, then writes `outcome.csv` per period and
`outcome_totals.csv` when the simulation ends. A change to what agents observe
(a degradation, a different KPM) therefore cannot change how the outcome is
counted, and recording it does not change the simulation: the KPM hashes of
gate G0 are the same with and without it.

After each seed the runner joins `applied.csv` with the actions the agents
returned into `actions.csv`, and turns the recorder's files into the seed's
`outcome.csv` and the `dl_*` columns of `summary.csv`; see the
[output reference](../reference/outputs.md).

## Replaying a recorded run

The ns3 backend is not the only one. The replay backend implements the same
protocol from the KPM files of a run made before: at step k it hands over the
rows with `(k-1)·T < t ≤ k·T`, read by the same code, so an agent sees the
same observations it would have seen in that run. It needs neither ns-3 nor
nsoran and runs an episode in about a second, which is what makes it useful
for writing agents and for CI ([tutorial 02](../tutorials/02-agent-without-ns3.md)).

A replay is open loop: the recording was made without the agent, so its
actions cannot change what comes next. They are logged with status
`open_loop`, the outcome stays empty, and the manifest says `"closed_loop":
false`. Before the run, the configuration loader checks that the recording
describes the same network as the experiment (scenario, program, control
period, ns-3 arguments, a seed it has and enough simulated time).

## The edge (F2)

With an `edge:` section, every UE generates tasks and an agent decides where
they run: on the UE itself or on a host reached over the network. The network
part runs in ns-3: the hosts hang off the core network, and each task and its
result travel over TCP through the UE's radios. Everything else runs in Python,
in `EdgeCoSim`: when tasks arrive, the queue and execution on each node
(SimPy), the placement table the agents set, and the energy
([edge models](../reference/edge-models.md)).

The two meet at pauses ([edge protocol](../reference/edge-protocol.md)). Besides
the grid, ns-3 pauses when a transfer ends and at every instant Python asks
for; the nsoran adapter hands each pause to `EdgeCoSim` and returns to the
agents only at the grid, so agents see the same steps as without the edge.

```mermaid
sequenceDiagram
    autonumber
    participant NS as ns-3 (ControlBridge, TaskOffloadApp, TaskServer)
    participant CS as EdgeCoSim (SimPy)
    participant AG as agents
    Note over NS,AG: grid pause at t_dec: EdgeCoSim first, then the agents
    AG->>CS: SetPlacement(imsi, mec), through the environment
    CS-->>NS: wake at the next arrival
    Note over NS: wake pause at the arrival
    CS->>CS: placement table: mec
    CS-->>NS: send the task (d_in bytes, TCP)
    Note over NS: event pause: upload_end
    CS->>CS: queue on mec, end of execution known at once
    CS-->>NS: return the result at that instant
    Note over NS: event pause: result_end
    CS->>CS: latency of the task
```

A task that runs on the device never touches the network: its node computes
its end when it arrives. The environment numbers every action of an episode,
sends `SetLteSplit` to ns-3 and `SetPlacement` to `EdgeCoSim`, and each
records what it did under that number, so `actions.csv` joins both. After the
episode, `EdgeCoSim` reads `edge_transfers.csv`, splits each transfer between
NR and LTE, and writes `tasks.csv` and `edge_state.csv`
([outputs](../reference/outputs.md)).

## Repository layout

```mermaid
flowchart TD
    R["deltasim/"] --> SRC["src/deltasim/<br/>Python package"]
    R --> NS["ns3/<br/>C++ for ns-3"]
    R --> CF["configs/<br/>YAML: experiments, scenarios,<br/>agents, degradations,<br/>profiles, task classes"]
    R --> TS["tests/<br/>unit, integration, regression"]
    R --> DC["docs/<br/>tutorials, how-to, reference, explanation, adr"]
    R --> DK["docker/<br/>ns-3 base image, DeltaSim image"]
    R --> DT["data/<br/>recordings for replay,<br/>registry of large files"]
    R --> ST["studies/<br/>calibration, gate checks,<br/>figures of the dissertation"]
    NS --> NS1["scenarios/*.cc"]
    NS --> NS2["contrib/deltasim/<br/>ControlBridge, OutcomeRecorder,<br/>edge hosts and transfers"]
    NS --> NS3["scripts/ fetch, patch, link, build"]
    NS --> NS4["upstream.lock"]
    NS --> NS5["patches/<br/>DeltaSim's changes to ns-O-RAN"]
    SRC --> S1["config/ agents/ degradations/"]
    SRC --> S2["backends/ env.py runner.py<br/>observation.py timing.py"]
    SRC --> S4["edge/<br/>tasks, profiles, nodes, radio,<br/>placement, cosim"]
    SRC --> S3["outputs/ kpm.py cli.py"]
    SRC --> S5["sweep/<br/>sweep files, parallel runs, results.csv"]
```

## Why it is built this way

The decisions and the options they beat are in
[ADR-0001](../adr/0001-structural-decisions.md).
