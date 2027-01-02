# DeltaSim documentation

Organised by what you need ([Diátaxis](https://diataxis.fr/)).

| Section | For | Pages |
| --- | --- | --- |
| Tutorials | learning by doing, start to finish | [01 · First experiment](tutorials/01-first-experiment.md) · [02 · An agent without ns-3](tutorials/02-agent-without-ns3.md) · [03 · Tasks at the edge](tutorials/03-edge-offloading.md) · [04 · Scenario B from the cache](tutorials/04-scenario-b-from-the-cache.md) |
| How-to guides | one task, assuming you know the basics | [Build ns-3 from source](how-to/build-from-source.md) · [Add an agent](how-to/add-an-agent.md) · [Add a degradation](how-to/add-a-degradation.md) · [Configure the edge](how-to/configure-the-edge.md) · [Record and replay LLM answers](how-to/record-llm-answers.md) · [Reproduce a figure of scenario B from the published cache](how-to/reproduce-scenario-b-from-the-cache.md) · [Run a parameter sweep](how-to/run-a-sweep.md) · [planned guides](how-to/README.md) |
| Reference | looking something up | [Configuration](reference/configuration.md) · [Agents](reference/agents.md) · [Prompts](reference/prompts.md) · [Observation](reference/observation.md) · [Degradations](reference/degradations.md) · [KPM columns](reference/kpm-columns.md) · [Output files](reference/outputs.md) · [Sweeps](reference/sweeps.md) · [Edge models](reference/edge-models.md) · [Edge protocol](reference/edge-protocol.md) · [Bibliography (BibTeX)](references.bib) |
| Explanation | understanding the design | [Architecture](explanation/architecture.md) · [Time model](explanation/time-model.md) · [Performance](explanation/performance.md) · [Decisions (ADRs)](adr/) |

Reading order for a newcomer (under an hour): README → Architecture →
Tutorial 01 → ADR-0001 → ADR-0002 (the edge model, from F2) → ADR-0003 (LLM
agents and scenario B, from F3). To write an agent first, Tutorial 02 needs only
Python.

The studies behind the project's choices and gates (calibration of scenario A,
the check of gate G1), with their scripts and results, are in
[studies/](../studies/README.md). What is done and what comes next is in the
[roadmap](../ROADMAP.md).
