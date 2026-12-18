# SPDX-License-Identifier: GPL-2.0-or-later
# ns-3 module "deltasim", linked into <ns-3>/contrib/deltasim by
# ns3/scripts/link-into-ns3.sh. No patches to ns-O-RAN: only public APIs.
build_lib(
  LIBNAME deltasim
  SOURCE_FILES
    model/control-bridge.cc
    model/edge-hosts.cc
    model/edge-offload.cc
    model/edge-recorder.cc
    model/outcome-recorder.cc
    model/task-offload-app.cc
    model/task-server.cc
    model/task-wire.cc
  HEADER_FILES
    model/control-bridge.h
    model/edge-hosts.h
    model/edge-offload.h
    model/edge-recorder.h
    model/outcome-recorder.h
    model/task-offload-app.h
    model/task-server.h
    model/task-wire.h
  LIBRARIES_TO_LINK
    ${libmmwave}
    ${liblte}
    ${libapplications}
    ${libpoint-to-point}
    ${libinternet}
)
