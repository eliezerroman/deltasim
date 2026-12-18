/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_EDGE_HOSTS_H
#define DELTASIM_EDGE_HOSTS_H

#include "ns3/data-rate.h"
#include "ns3/ipv4-address.h"
#include "ns3/node-container.h"
#include "ns3/nstime.h"

#include <string>
#include <vector>

namespace ns3
{
namespace deltasim
{

/// One host as declared by the scenario (ADR-0002, decision 5).
struct EdgeHostSpec
{
    std::string name;
    DataRate rate;
    Time delay;
};

/**
 * Parse the scenario program's --edgeHosts value: hosts separated by
 * commas, each name:rate:delay in ns-3's units, e.g.
 * "mec:10000000000bps:1000000ns,cloud:10000000000bps:20000000ns".
 * Aborts with a message on a bad value. An empty string means no hosts.
 */
std::vector<EdgeHostSpec> ParseEdgeHosts(const std::string& value);

/// A host created by EdgeHostHelper.
struct EdgeHostNode
{
    std::string name;
    Ptr<Node> node;
    Ipv4Address address;
};

/**
 * \brief Creates the edge hosts behind the PGW.
 *
 * Each host is a node with an internet stack and its own point-to-point
 * link to the PGW (the declared rate and delay, MTU 2500 as scenario A's
 * remote host). Host h (from 1) gets network 20.h.0.0/16: 1, 7, 10, 11 and
 * 12.0.0.0 are already used by scenario A and the EPC. Each host has a
 * static route back to 7.0.0.0/8, the UEs' network.
 *
 * Random streams: every random variable created without an explicit stream
 * takes the next number of ns-3's automatic stream counter when it is
 * created. The hosts' internet stacks create some, so with automatic
 * streams every random variable the scenario creates later, during the run,
 * would get another stream and draw other numbers: the KPMs would change
 * with no task at all (F2 spike, ADR-0002). So the hosts are built with an
 * explicit default stream (1000000), which leaves the counter alone, and
 * their stacks then get streams of their own from 2000000 on.
 *
 * Call it after the scenario has created everything else.
 */
class EdgeHostHelper
{
  public:
    std::vector<EdgeHostNode> Install(Ptr<Node> pgw, const std::vector<EdgeHostSpec>& specs);
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_EDGE_HOSTS_H
