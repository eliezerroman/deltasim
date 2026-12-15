# Data

Large files (DNN replay tables, LLM response caches, reference runs) are not
kept in git. They are published as files of a Zenodo record and listed in
`registry.toml` with their URL and SHA-256; `deltasim data fetch` (F2)
downloads them into `data/cache/` and checks the hash.

One exception: [recordings/](recordings/README.md) keeps a small recorded run
(under 300 KB) in git, so that the replay backend, its tutorial and the CI
test work offline and without ns-3.

Data in this folder and in the registry is licensed CC-BY-4.0
(https://creativecommons.org/licenses/by/4.0/), unless an entry says otherwise
(for example, a dataset with its own license).
