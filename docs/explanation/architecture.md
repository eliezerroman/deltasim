# Architecture

DeltaSim is two processes that take turns: ns-3 simulates the network, Python
decides. They meet once per control period T through files and two POSIX
named semaphores. Simulated time stops while Python works, so a slow agent
costs wall time, never simulated time; the *simulated* cost of deciding (Δ)
is computed from hardware profiles and applied explicitly (F1–F3).

## Components

```mermaid
flowchart LR
    subgraph NS3["ns-3 process (C++, ns-O-RAN)"]
        direction TB
        SCN["scenario program<br/>deltasim-scenario-a"]
        ENB["LteEnbNetDevice<br/>handshake + control file (F0)"]
        MOD["contrib/deltasim module<br/>ControlBridge (F1), TaskOffloadApp (F2)"]
    end
    subgraph RUN["run directory: runs/&lt;exp&gt;/&lt;run&gt;/seed-NNNN/ns3/"]
        direction TB
        KPM[("KPM CSVs<br/>du-cell, cu-up-cell, cu-cp-cell")]
        CTL[("control file<br/>qos_actions.csv")]
        SEM{{"semaphores<br/>/sem_metrics_&lt;dir&gt;<br/>/sem_control_&lt;dir&gt;"}}
    end
    subgraph PY["Python process (package deltasim)"]
        direction TB
        CFG["config<br/>YAML + pydantic"]
        RNR["runner<br/>seeds, timing, manifest"]
        ENV["EdgeAgenticEnv<br/>degradations (F1), edge model (F2)"]
        BCK["backends<br/>Ns3Backend via nsoran (F0)<br/>ReplayBackend (F1)"]
        AGT["agents (plugins)<br/>noop (F0), xApp (F1), LLM (F3)"]
    end
    LLM["LLM server<br/>OpenAI-compatible API (F3)"]
    OUT[("outputs<br/>manifest.json, summary.csv,<br/>steps.csv, episode.json")]

    SCN --- ENB
    SCN --- MOD
    ENB -- writes --> KPM
    ENB <-- post / wait --> SEM
    ENB -- reads --> CTL
    BCK -- reads --> KPM
    BCK <-- post / wait --> SEM
    BCK -- writes --> CTL
    CFG --> RNR --> ENV --> BCK
    ENV <--> AGT
    AGT -.-> LLM
    RNR --> OUT
```

| Block | Lives in | Stable or swappable |
| --- | --- | --- |
| Scenario program | `ns3/scenarios/` | swappable: one `.cc` + one YAML per scenario |
| ns-3 module | `ns3/contrib/deltasim/` | stable core (from F1) |
| Config | `src/deltasim/config/` | stable; files in `configs/` are yours |
| Runner, manifest | `src/deltasim/runner.py`, `outputs/` | stable |
| EdgeAgenticEnv | `src/deltasim/env.py` | stable core |
| Backends | `src/deltasim/backends/` | stable protocol, two implementations |
| Agents, degradations | `src/deltasim/agents/`, `degradations/` | swappable plugins |

## One control step

```mermaid
sequenceDiagram
    autonumber
    participant NS as ns-3 (LTE eNB device)
    participant FS as run directory
    participant PY as deltasim (nsoran adapter)
    participant AG as agents
    Note over NS: simulated time reaches t_k = k·T
    NS->>FS: append KPM rows for t_k
    NS->>PY: post /sem_metrics_dir
    NS->>NS: wait /sem_control_dir (simulated time frozen)
    PY->>FS: read the new KPM rows
    PY->>AG: decide(observation at t_k)
    AG-->>PY: actions
    PY->>FS: write actions to the control file
    PY->>NS: post /sem_control_dir
    NS->>FS: read and empty the control file
    NS->>NS: apply actions (F0 at once, F1 at t_apply)
    Note over NS: simulation runs until t_(k+1)
```

In F1 the `ControlBridge` takes over steps 2–3 and 10–11 so that each action
is scheduled at `t_apply = t_k + d_obs + Δ + d_action` instead of at once.

## Repository layout

```mermaid
flowchart TD
    R["deltasim/"] --> SRC["src/deltasim/<br/>Python package"]
    R --> NS["ns3/<br/>C++ for ns-3"]
    R --> CF["configs/<br/>YAML: experiments, scenarios, agents"]
    R --> TS["tests/<br/>unit, integration, regression"]
    R --> DC["docs/<br/>tutorials, how-to, reference, explanation, adr"]
    R --> DK["docker/<br/>ns-3 base image, DeltaSim image"]
    R --> DT["data/<br/>registry of large files (Zenodo)"]
    R --> ST["studies/dissertation/<br/>figures of the dissertation"]
    NS --> NS1["scenarios/*.cc"]
    NS --> NS2["contrib/deltasim/ (F1)"]
    NS --> NS3["scripts/ fetch, link, build"]
    NS --> NS4["upstream.lock"]
    SRC --> S1["config/ agents/ degradations/"]
    SRC --> S2["backends/ env.py runner.py"]
    SRC --> S3["outputs/ kpm.py cli.py"]
```

## Why it is built this way

The decisions and the options they beat are in
[ADR-0001](../adr/0001-structural-decisions.md).
