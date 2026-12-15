# DeltaSim

[![CI](https://github.com/eliezerroman/deltasim/actions/workflows/ci.yml/badge.svg)](https://github.com/eliezerroman/deltasim/actions/workflows/ci.yml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25169044.svg)](https://doi.org/10.5281/zenodo.25169044)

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

> **Status: pre-alpha (v0.1.0, phase F0 done).** The lockstep loop, scenario A,
> a do-nothing agent, validated YAML configs and run manifests work. Degradations, the edge
> model, offloading and LLM agents arrive in phases F1–F4, see
> [ROADMAP.md](ROADMAP.md). Interfaces may change before v1.0.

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
`export DELTASIM_IMAGE=ghcr.io/eliezerroman/deltasim:0.1.0` before the command.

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
    ns3["ns-3 / ns-O-RAN<br/>scenario program"] -- "KPM files + metrics semaphore" --> py["deltasim<br/>EdgeAgenticEnv"]
    py -- "observation" --> ag["agents (plugins)"]
    ag -- "actions" --> py
    py -- "control file + control semaphore" --> ns3
```

At every control period T (100 ms by default) ns-3 writes the KPMs and stops.
DeltaSim reads them, asks the agents, writes their actions and lets ns-3
continue. Simulated time does not advance while Python works. See
[docs/explanation/architecture.md](docs/explanation/architecture.md).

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


@registry.register("always-lte")
class AlwaysLte(Agent):
    def decide(self, obs):
        return []  # list of deltasim.types.Action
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
([ns3/upstream.lock](ns3/upstream.lock)), the container digest and the hash of
every output file. The same configuration and seed give the same KPM files,
byte for byte, in the same container image; `tests/regression/` checks this.

## Citing

Cite the release you used. Version 0.1.0 is
[doi:10.5281/zenodo.25169044](https://doi.org/10.5281/zenodo.25169044); every release gets its own DOI on
Zenodo. [CITATION.cff](CITATION.cff) holds the full entry, which GitHub's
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
