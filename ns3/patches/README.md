# Patches to ns-O-RAN

DeltaSim builds ns-O-RAN at the commits in [`../upstream.lock`](../upstream.lock)
and then applies the patches in this folder, in name order. Each patch
changes how fast ns-O-RAN runs, not what it computes: DeltaSim's reference
KPM hashes ([performance](../../docs/explanation/performance.md)) are the same
with and without it. Each patch's header says what it changes, why, and how
it was checked. The comments it adds to ns-O-RAN's code start with "DeltaSim
patch".

| Patch | Files | Why |
| --- | --- | --- |
| [0001-three-gpp-beamforming-gain-cache.patch](0001-three-gpp-beamforming-gain-cache.patch) | `src/spectrum/model/three-gpp-spectrum-propagation-loss-model.{h,cc}` | The 3GPP channel computed the same sines and cosines again for every signal. In scenario A, sin and cos were 54.5% of the instructions, 4.3% with the patch; 2.1 to 2.4 times faster. |

## Who applies them

- `ns3/scripts/fetch-ns3.sh` applies them after it checks out ns-O-RAN, so
  the image and a new source build have them.
- An ns-O-RAN tree that was fetched before a patch was added does not. Apply
  them and rebuild:

  ```bash
  ns3/scripts/apply-patches.sh ~/ns-3
  ns3/scripts/build-ns3.sh ~/ns-3
  ```

  The script skips a patch that is already applied, and stops if a patch
  neither applies nor is applied (the tree differs from the commit in
  `upstream.lock`).

`deltasim doctor` warns about a patch that is not applied, and each run's
`manifest.json` records every patch (name, SHA-256, applied) under `ns3_tree`.

## How a patch was checked

- The KPM hashes of scenario A (10 s, seeds 1 and 2; 60 s, seeds 1 to 3)
  are the reference ones in
  [performance](../../docs/explanation/performance.md).
- ns-3's own tests of the changed model pass before and after (for 0001:
  `three-gpp-channel` and the `mmwave-*` suites, in a build with
  `--enable-tests`).
- The ns3 job of CI checks the 10 s hashes on every pull request.

## Removing a patch

```bash
git -C ~/ns-3 apply --reverse "$PWD/ns3/patches/0001-three-gpp-beamforming-gain-cache.patch"
ns3/scripts/build-ns3.sh ~/ns-3
```

`deltasim doctor` then warns that the patch is not applied, and the manifest
records it, so results from such a tree can be told apart.

## Adding a patch

A patch is a `git diff` against the pinned ns-O-RAN tree, with a header that
says what it changes, why (a measurement), and how it was checked, and it
must keep the reference hashes. Number it after the last one. Its comments
in the code start with "DeltaSim patch". The base image is rebuilt when a
file in this folder changes (`.github/workflows/ns3-base.yml`).
