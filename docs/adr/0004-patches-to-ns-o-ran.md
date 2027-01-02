# ADR-0004: Patches to ns-O-RAN that change its speed, not its results

- Status: accepted provisionally on 2027-01-01, so that F4 could start; to
  confirm with the advisor. It amends decision 1 of
  [ADR-0001](0001-structural-decisions.md).
- Date: 2027-01-01
- Deciders: Eliezer, advisor

## Context

- ADR-0001, decision 1, keeps ns-O-RAN unpatched: DeltaSim's C++ lives in
  its own contrib module, and `ns3/patches/` was only the fallback if that
  proved impossible. It did not: the `ControlBridge` works with public APIs.
- F4 needs many more episodes. One simulated second of scenario A costs
  about 6 wall seconds on the author's desktop
  ([performance](../explanation/performance.md)).
- callgrind on 0.6 s of scenario A: 54.5% of the instructions are `sin` and
  `cos`. `ThreeGppSpectrumPropagationLossModel::CalcBeamformingGain`
  computes most of them again for every signal, although they do not change
  from one signal to the next: keeping them in that function alone brings
  the share to 4.3%. No public API or contrib module can change how that
  function computes them.
- ns-3.49 made this model "about 8-11x faster per link" (its release
  notes). The current ns-3 code also takes the sub-band frequency as its
  offset from the carrier instead of its absolute value, which would change
  DeltaSim's results, and it is written for an ns-3 much newer than
  ns-O-RAN's 3.38.

## Options

| Option | For | Against |
| --- | --- | --- |
| A numbered patch series in `ns3/patches/`, applied with `git apply` after the fetch | The diff is in the repository, reviewed line by line; one script applies it to any tree; doctor and the manifest can check it | DeltaSim now changes upstream code, and a future bump of ns-O-RAN must carry the patches over |
| A fork of ns-O-RAN | Just a commit to pin | The diff is hidden in another repository, and every upstream update is a rebase (rejected in ADR-0001 for the same reasons) |
| Port the newer ns-3 code | Upstream's own code | Changes the results (another formula) and drags in code written for a newer ns-3 |
| Ask upstream and wait | No patch to keep | The speed-up waits for an upstream change and a new pin, with no date |

## Decision

A patch series in `ns3/patches/`, with these rules:

1. A patch makes ns-O-RAN faster and keeps its results bit for bit: the
   reference KPM hashes of the performance page do not change
   (`tests/regression/test_reference_kpm.py` checks the 10 s ones on every
   pull request), and the ns-3 test suites of the changed code pass.
2. Its header says what it changes, why (a measurement) and how it was
   checked; every comment it adds to ns-O-RAN starts with "DeltaSim patch".
   [`ns3/patches/README.md`](../../ns3/patches/README.md) lists the patches.
3. `fetch-ns3.sh` applies them, and so does the image; `apply-patches.sh`
   applies them to a tree fetched before. `deltasim doctor` warns about a
   patch that is not applied, and `manifest.json` records each one
   (`ns3_tree.patches`).

A change that would alter results is not a patch of this kind: it needs an
ADR of its own.

## Consequences

- Patch 0001 (the beamforming gain) makes scenario A 2.1 to 2.4 times faster,
  with the same hashes ([performance](../explanation/performance.md)).
- Bumping ns-O-RAN now also means carrying the patches over: each must still
  apply, or be dropped if upstream has the same change, and the reference
  hashes are measured again.
- A tree without the patches runs the same experiments with the same results,
  only slower; doctor and the manifest say which patches it has.
