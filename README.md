# DeltaSim

<!-- docs-test: image -->

[![CI](https://github.com/eliezerroman/deltasim/actions/workflows/ci.yml/badge.svg)](https://github.com/eliezerroman/deltasim/actions/workflows/ci.yml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25839037.svg)](https://doi.org/10.5281/zenodo.25839037)

DeltaSim lets you test decision-making agents (heuristics, RL policies, LLMs)
on a simulated O-RAN network with edge computing, before you move to a real
testbed. What sets it apart is **Δ, the cost of deciding**: the time and energy
an agent spends on a decision are computed from the profile of the hardware it
runs on and applied in *simulated* time. A slow agent on a weak device
therefore acts later, on staler information, as it would in the field, and the
results do not depend on how fast your machine is.

DeltaSim runs [ns-O-RAN](https://github.com/wineslab/ns-o-ran-ns3-mmwave)
(ns-3 with mmWave and an O-RAN E2 interface) in lockstep with a Python
orchestrator, through the [nsoran](https://github.com/wineslab/ns-o-ran-gym-environment)
package.

> **Status: pre-alpha (v0.4.0, phases F0 to F3 done).** Scenario A runs in
> lockstep with agents that steer each UE's downlink between LTE and NR: typed
> observations, a heuristic xApp, degradations of what agents see and of when
> their actions take effect, a replay backend for writing agents without ns-3,
> and logs of what the agents saw next to the truth. The UEs' tasks run on the
> UE, on a MEC host or in the cloud, placed per UE by policy
> ([tutorial 03](docs/tutorials/03-edge-offloading.md)) or decided per task
> ([agents](docs/reference/agents.md#deciding-per-task)), each logged with its
> latency by part and its energy. LLM agents decide in the simulated time of
> their calls on a hardware profile, from answers recorded once and replayed
> without a server, with shadows that ask their questions again
> ([agents](docs/reference/agents.md#llm-agents)). Scenario B puts an LLM
> rApp at the MEC or in the cloud, or an agent on each UE, and replays from a
> cache with no GPU ([tutorial 04](docs/tutorials/04-scenario-b-from-the-cache.md)).
> Gate G3 passed, and its recorded answers are published; scenario C comes
> next, see [ROADMAP.md](ROADMAP.md).
> Interfaces may change before v1.0.

## Statement of need

Groups working on O-RAN control and on edge AI need to know how an agent
behaves when it runs on constrained hardware: quantised models, small devices,
offloading over a changing radio channel. Real testbeds answer this slowly and
at high cost; network simulators ignore the agent's own computing cost; edge
simulators ignore the radio. DeltaSim joins the two in one clock, so effects
such as stale observations, missed decisions and late actions *emerge* from
the run instead of being injected. It is meant for researchers in O-RAN and
edge computing who want to test a hypothesis before building a testbed.

## Quick start

You need Docker (Linux x86-64, 8 GB of RAM). No local ns-3 build is required.

```bash
git clone https://github.com/eliezerroman/deltasim.git
cd deltasim
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim run configs/experiments/f0-noop.yaml
```

The first command downloads the image with ns-O-RAN already built. The run
writes `runs/f0-noop/<timestamp>-<hash>/` with `manifest.json`,
`summary.csv` and one folder per seed. The
[first tutorial](docs/tutorials/01-first-experiment.md) explains every file.
`latest` follows `main`; to rerun a release exactly, pin its image, e.g.
`export DELTASIM_IMAGE=ghcr.io/eliezerroman/deltasim:0.4.0` before the command.

The same command with `configs/experiments/f1-sinr-threshold.yaml` runs the
heuristic xApp, which sends a UE's traffic over LTE while its NR signal is
weak; `deltasim validate <file>` checks an experiment without running it.
`deltasim sweep configs/sweeps/cell-radius.yaml` runs an experiment over a
grid of values and seeds, several runs at a time, and resumes after a crash
([how-to](docs/how-to/run-a-sweep.md)).

Without Docker, on Ubuntu 22.04 and with or without an ns-O-RAN tree you
already have, see [docs/how-to/build-from-source.md](docs/how-to/build-from-source.md).
`uv run deltasim doctor` checks the setup and prints the fix for anything missing.

To write an agent before installing anything heavy, you need only Python and
[uv](https://docs.astral.sh/uv/): `uv sync` and a recorded run included in the
repository are enough
([tutorial 02](docs/tutorials/02-agent-without-ns3.md)).

## How it works

```mermaid
flowchart LR
    ns3["ns-3 / ns-O-RAN<br/>scenario + ControlBridge"] -- "KPM reports<br/>every T" --> env["deltasim<br/>EdgeAgenticEnv<br/>typed observation"]
    env -- "true observation" --> deg["degradations<br/>noise, loss, delay"]
    deg -- "what agents see" --> ag["agents (plugins)"]
    ag -- "actions" --> env
    env -- "actions, each with<br/>the time it takes effect" --> ns3
```

At every control period T (100 ms by default) ns-3 writes the KPM reports and
stops. DeltaSim reads them into a typed observation, passes it through the
degradations of the experiment, asks the agents, and hands their actions to
ns-3, which applies each one at its own simulated instant: later when the
observation was late, the agent slow or the action delayed. Simulated time
does not advance while Python works. See
[docs/explanation/architecture.md](docs/explanation/architecture.md) and the
[time model](docs/explanation/time-model.md).

## Documentation

| You want to | Read |
| --- | --- |
| run a first experiment and read its outputs | [tutorials/](docs/tutorials/) |
| do a specific task (add an agent, build ns-3) | [how-to/](docs/how-to/) |
| look up a config field or an output column | [reference/](docs/reference/) |
| understand the design and the time model | [explanation/](docs/explanation/), [adr/](docs/adr/) |
| uma visão geral em português | [docs/pt-BR/visao-geral.md](docs/pt-BR/visao-geral.md) |

## Extending DeltaSim

Agents and degradations are Python classes registered by name; hardware
profiles and scenarios are YAML files. A minimal agent:

```python
from deltasim.agents import Agent, registry
from deltasim.types import SetLteSplit


@registry.register("always-lte")
class AlwaysLte(Agent):
    def decide(self, obs):  # once per control step
        # every UE in the observation sends its downlink over LTE only
        return [SetLteSplit(imsi, lte_fraction=1.0) for imsi in obs.ues]
```

A degradation that changes what agents receive, here a constant bias on one
measured field:

```python
from deltasim.degradations import FieldDegradation, Stage


class Bias(FieldDegradation):  # params: field, offset
    stage = Stage.MEASURE

    def degrade_value(self, value, report):
        return value + self.params["offset"]
```

Step by step: [add an agent](docs/how-to/add-an-agent.md),
[add a degradation](docs/how-to/add-a-degradation.md).

## Reproducibility

Every run writes `manifest.json` with the DeltaSim commit, the resolved
configuration and its hash, the pinned upstream commits
([ns3/upstream.lock](ns3/upstream.lock)) and DeltaSim's patches to them
([ns3/patches](ns3/patches/README.md), which make ns-3 faster without
changing its results), the container digest and the hash of every output
file. The same configuration and seed give the same KPM files,
byte for byte, in the same container image; `tests/regression/` checks this.
Random degradations draw from the seed too, so a degraded run is just as
reproducible. Runs of LLM agents replay their answers from a cache keyed by
the request and the model's file, so they need no LLM server and no GPU;
gate G3's answers are on Zenodo
([10.5281/zenodo.25761608](https://doi.org/10.5281/zenodo.25761608)), and a
[how-to](docs/how-to/reproduce-scenario-b-from-the-cache.md) reproduces its
figure from them. The studies behind the project's choices, with their
scripts and results, are in [studies/](studies/).

## Citing

Cite the release you used; every release gets its own DOI on Zenodo:

| Version | DOI |
| --- | --- |
| 0.4.0 | [10.5281/zenodo.25839037](https://doi.org/10.5281/zenodo.25839037) |
| 0.3.0 | [10.5281/zenodo.25503317](https://doi.org/10.5281/zenodo.25503317) |
| 0.2.0 | [10.5281/zenodo.25255652](https://doi.org/10.5281/zenodo.25255652) |
| 0.1.0 | [10.5281/zenodo.25169044](https://doi.org/10.5281/zenodo.25169044) |

[CITATION.cff](CITATION.cff) holds the full entry, which GitHub's
"Cite this repository" button turns into APA or BibTeX.

## Contributing

Bug reports, questions and pull requests are welcome: read
[CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md).

## Use of AI assistants

Parts of the code and documentation were drafted with an AI coding assistant
and reviewed by the authors. Commits produced with assistance carry a
`Co-Authored-By` trailer.

## License

Code: [GPL-2.0-or-later](LICENSE). Data under `data/`: CC-BY-4.0.
DeltaSim builds on ns-3 and ns-O-RAN (GPL-2.0) and imports nsoran (GPL-3.0);
see [docs/adr/0001-structural-decisions.md](docs/adr/0001-structural-decisions.md).

## Acknowledgements

DeltaSim stands on ns-O-RAN and nsoran by the WINES Lab (Northeastern
University) and on the O-RAN Software Community's E2 simulator.
