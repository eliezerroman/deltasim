# Build ns-O-RAN from source (without Docker)

Tested on Ubuntu 22.04 (GCC 11). GCC 13+ fails to compile ns-3.38.

```bash
sudo apt-get install -y build-essential g++-11 cmake ninja-build ccache git \
    libsctp-dev autoconf automake libtool bison flex libboost-all-dev python3
ns3/scripts/fetch-ns3.sh ~/deltasim-deps          # pinned commits, ~200 MB
(cd ~/deltasim-deps/e2sim/e2sim && mkdir -p build && cd build \
    && cmake .. -DDEV_PKG=1 -DLOG_LEVEL=3 && make package \
    && sudo dpkg -i e2sim-dev_*.deb && sudo ldconfig)
ns3/scripts/link-into-ns3.sh ~/deltasim-deps/ns-3
CC=gcc-11 CXX=g++-11 ns3/scripts/build-ns3.sh ~/deltasim-deps/ns-3   # 20-40 min
export DELTASIM_NS3_PATH=~/deltasim-deps/ns-3
uv sync --all-extras && uv run pytest -m ns3
```
