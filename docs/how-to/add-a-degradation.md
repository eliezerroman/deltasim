# Add a degradation

<!-- docs-test: python -->

A degradation changes what passes between the network and the agents. You
will use a built-in one without writing code, write one of your own in a file
outside DeltaSim, check what it did, and write one that delays actions. About
20 minutes. Every run here replays the recording
that comes with DeltaSim (`replay-a`), so it takes a second and needs no ns-3
([tutorial 02](../tutorials/02-agent-without-ns3.md)). The same `--set`
options work on an ns-3 experiment such as `f1-fixed-split.yaml`.

## 1. Without code: a built-in degradation

`obs-loss` loses each UE report with a fixed probability. Add it to an
experiment from the command line:

```bash
uv run deltasim run configs/experiments/replay-a.yaml --set 'degradations=[{ref: obs-loss, params: {probability: 0.3}}]'
```

The seed's `episode.json` counts what it did:

```bash
d=$(ls -td runs/replay-a/*/ | head -1); python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['degradations'])" "$d"seed-0001/episode.json
```

```text
{'obs-loss': {'reports': 594, 'reports_lost': 177}}
```

What the agent received at each step, next to the truth, is in
`observations.csv`. These are the rows where it got an older report than
the newest one:

```bash
awk -F, 'NR == 1 || $4 != $5' "$d"seed-0001/observations.csv | cut -d, -f1,3-5,7,8 | head -5
```

```text
k,imsi,report_t_ms,delivered.report_t_ms,nr.sinr_db,delivered.nr.sinr_db
1,6,100,,29.35135,
2,4,200,100,23.474978,21.010755
2,5,200,100,17.146598,16.403596
3,1,300,200,76.782815,78.059246
```

At step 1 the first report of UE 6 was lost, so the agent knew nothing of
it yet; at step 2 UE 4's report of 200 ms was lost, and the agent still had
the one of 100 ms. There are 177 such rows, one per lost report.

The [degradations reference](../reference/degradations.md) lists the
built-in ones and their parameters. The same seed always loses the same
reports, so these numbers are the same on your machine.

## 2. Your own degradation

This one models a link outage: between `start_ms` and `end_ms` no report
reaches the agent, which keeps the last ones it got. It shows everything a
degradation can define: where it acts, parameters checked at load time, a
reset per episode, the change itself, and counters for `episode.json`.

```bash
mkdir -p my_degradations && cat > my_degradations/outage.py <<'EOF'
"""No report reaches the agent between start_ms and end_ms."""

from dataclasses import replace

from deltasim.degradations import ObservationDegradation, Stage


class Outage(ObservationDegradation):
    stage = Stage.TRANSPORT  # acts on the way to the agent

    @classmethod
    def check_params(cls, params):
        """Problems with the YAML params, reported by `deltasim validate`."""
        problems = [
            f"{name}: required, an integer"
            for name in ("start_ms", "end_ms")
            if not isinstance(params.get(name), int)
        ]
        if not problems and params["end_ms"] <= params["start_ms"]:
            problems.append("end_ms: must be after start_ms")
        return problems

    def reset(self, seed):
        """Called before every episode."""
        super().reset(seed)
        self.last = {}  # the last reports that got through
        self.steps_out = 0

    def degrade(self, obs):
        """Called once per control step with the observation so far."""
        if self.params["start_ms"] <= obs.t_ms < self.params["end_ms"]:
            self.steps_out += 1
            return replace(obs, ues=dict(self.last))
        self.last = dict(obs.ues)
        return obs

    def summary(self):
        """Counters for episode.json."""
        return {"steps_out": self.steps_out}
EOF
```

Its configuration names the class as `module.path:ClassName`; `labels` are
free tags that go to the manifest, for grouping results later:

```bash
cat > configs/degradations/outage.yaml <<'EOF'
schema_version: 1
name: outage
kind: my_degradations.outage:Outage
description: No report reaches the agent during the first second.
params:
  start_ms: 0
  end_ms: 1000
labels: {cause: link-outage}
EOF
```

Run it from the folder that contains `my_degradations/`:

```bash
uv run deltasim run configs/experiments/replay-a.yaml --set 'degradations=[{ref: outage}]'
```

## 3. Check what it did

The experiment's agent, `fixed-split`, sets each UE's split the first time it
sees the UE. Without the outage it acts at step 1; with it, nothing reaches
it until 1000 ms:

```bash
d=$(ls -td runs/replay-a/*/ | head -1); cut -d, -f1-5 "$d"seed-0001/actions.csv | head -3
```

```text
action_id,k,agent,type,imsi
1,10,fixed-split,SetLteSplit,1
2,10,fixed-split,SetLteSplit,2
```

```bash
grep -A2 '"degradations"' "$d"seed-0001/episode.json
```

```text
  "degradations": {
    "outage": {
      "steps_out": 9
```

`manifest.json` lists it with its labels, and `deltasim validate` with a bad
parameter (`--set degradations.0.params.end_ms=0` after the `--set` above)
stops before anything runs, naming the file and the parameter.

## 4. A degradation of actions

An action degradation changes each action on its way from the agents to the
network. This one delays every action by a random time up to `max_ms`, a
different one for each action (jitter):

```bash
cat > my_degradations/jitter.py <<'EOF'
"""Every action reaches the network up to max_ms late."""

from dataclasses import replace

from deltasim.degradations import ActionDegradation, check_number


class Jitter(ActionDegradation):
    @classmethod
    def check_params(cls, params):
        return check_number(params, "max_ms")  # a number, 0 or more

    def degrade(self, action, origin):
        """Called for every action an agent returns, before the network gets it."""
        draw = self.uniform(origin.agent, origin.t_ms, origin.index)  # in [0, 1)
        return replace(action, delay_ms=action.delay_ms + draw * self.params["max_ms"])
EOF
```

```bash
cat > configs/degradations/jitter.yaml <<'EOF'
schema_version: 1
name: jitter
kind: my_degradations.jitter:Jitter
description: Every action reaches the network up to 50 ms late.
params:
  max_ms: 50
labels: {cause: congested-link}
EOF
```

`origin` says where the action comes from (the agent, the step `k`, the time
`t_ms` of the observation and the action's `index` among those the agent
returned), so the key gives every action its own draw. Combine it with a
late observation and a decision time of 20 ms for the agent:

```bash
uv run deltasim validate configs/experiments/replay-a.yaml --set 'degradations=[{ref: jitter}, {ref: obs-delay, params: {delay_ms: 150}}]' --set agents.0.decision_ms=20
```

```text
configs/experiments/replay-a.yaml: ok (1 seed(s), 99 control steps each)
agents, when they decide:
  fixed-split: every 100 ms, taking 20 ms
degradations, in the order they act:
  obs-delay (transport)
  jitter (action)
```

```bash
uv run deltasim run configs/experiments/replay-a.yaml --set 'degradations=[{ref: jitter}, {ref: obs-delay, params: {delay_ms: 150}}]' --set agents.0.decision_ms=20
```

```bash
d=$(ls -td runs/replay-a/*/ | head -1); cut -d, -f1,5,7-11 "$d"seed-0001/actions.csv | head -4
```

```text
action_id,imsi,delay_ms,agent_delay_ms,obs_delay_ms,decision_ms,action_delay_ms
1,1,214.073728,0,150,20,44.073728
2,2,190.69813,0,150,20,20.69813
3,3,194.412758,0,150,20,24.412758
```

`delay_ms` is the sum of the four columns after it: the agent's own delay
(0 here), d_obs, Δ and the jitter. In ns-3 each action takes effect
`delay_ms` after its decision instant
([time model](../explanation/time-model.md)).

## What a degradation can rely on

- `degrade(obs)` is called once per control step, in order, with the
  observation as the previous degradations left it. Return a new one with
  `dataclasses.replace`; observations are immutable.
- It sees typed reports only (`obs.ues`, `obs.cells`): with observation
  degradations, `obs.kpm` and `ue.raw` are empty for everybody, so agents
  cannot read the true value around them.
- `stage` sets its place in the chain: `Stage.MEASURE` (error in the measured
  value), `Stage.ENCODE` (what reporting does to it) or `Stage.TRANSPORT`
  (what happens on the way). The order in the experiment file matters only
  within a stage.
- An action degradation sets no stage: it always acts after the agents, in
  the order of the experiment file. `degrade(action, origin)` is called for
  every action; to delay one, add to its `delay_ms`. It may make an action
  later, never earlier, and the time it adds is `action_delay_ms` in
  `actions.csv`.
- For randomness, use `self.normal(...)` and `self.uniform(...)` with a key
  that names what the draw is for, e.g. `self.uniform(imsi, ue.t_ms)`. A keyed
  draw depends only on the episode seed, the degradation's name and the key,
  so results are reproducible and two levels of a degradation see the same
  draws. `self.rng` is a seeded generator for anything else.
- `self.params` holds the YAML `params`, after the experiment's overrides and
  `--set`. An error raised in `degrade` stops the episode with the
  degradation's name and the simulated time.

To change one numeric field of every UE report, subclass `FieldDegradation`
and write only `degrade_value`. A constant measurement bias, for example:

```python
from deltasim.degradations import FieldDegradation, Stage


class Bias(FieldDegradation):  # params: field, offset
    stage = Stage.MEASURE

    def degrade_value(self, value, report):
        return value + self.params["offset"]
```

`FieldDegradation` checks `field`, leaves missing values missing, keeps the
result at or above the field's minimum and rounds counts.

## Running your degradation in Docker

The container sees `configs/`, `runs/` and `data/` from your folder, but not
`my_degradations/`: mount it.

```bash
docker compose -f docker/compose.yaml run --rm \
    -v "$PWD/my_degradations:/work/my_degradations:ro" \
    deltasim deltasim run configs/experiments/replay-a.yaml --set 'degradations=[{ref: outage}]'
```

To ship a degradation with DeltaSim instead, put the class in
`src/deltasim/degradations/`, decorate it with
`@registry.register("my-name")`, import its module in
`src/deltasim/degradations/__init__.py`, add `configs/degradations/my-name.yaml`
and a row to the [reference](../reference/degradations.md).
`src/deltasim/degradations/loss.py` is a complete example.
