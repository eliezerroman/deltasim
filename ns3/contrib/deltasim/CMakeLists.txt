# SPDX-License-Identifier: GPL-2.0-or-later
# ns-3 module "deltasim", linked into <ns-3>/contrib/deltasim by
# ns3/scripts/link-into-ns3.sh. No patches to ns-O-RAN: only public APIs.
build_lib(
  LIBNAME deltasim
  SOURCE_FILES model/control-bridge.cc
  HEADER_FILES model/control-bridge.h
  LIBRARIES_TO_LINK ${liblte}
)
