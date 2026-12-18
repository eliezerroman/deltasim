/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "edge-hosts.h"

#include "ns3/abort.h"
#include "ns3/config.h"
#include "ns3/integer.h"
#include "ns3/internet-stack-helper.h"
#include "ns3/ipv4-address-helper.h"
#include "ns3/ipv4-static-routing-helper.h"
#include "ns3/point-to-point-helper.h"
#include "ns3/uinteger.h"

#include <set>
#include <sstream>

namespace ns3
{
namespace deltasim
{

namespace
{

std::vector<std::string>
Split(const std::string& s, char sep)
{
    std::vector<std::string> out;
    std::stringstream stream(s);
    std::string part;
    while (std::getline(stream, part, sep))
    {
        out.push_back(part);
    }
    return out;
}

/// Same rule as EdgeHost in edge_protocol.py.
bool
ValidName(const std::string& name)
{
    if (name.empty() || name.size() > 32 || name[0] < 'a' || name[0] > 'z')
    {
        return false;
    }
    for (char c : name)
    {
        const bool ok = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (!ok)
        {
            return false;
        }
    }
    return true;
}

} // namespace

std::vector<EdgeHostSpec>
ParseEdgeHosts(const std::string& value)
{
    std::vector<EdgeHostSpec> specs;
    if (value.empty())
    {
        return specs;
    }
    std::set<std::string> names;
    for (const std::string& host : Split(value, ','))
    {
        const std::vector<std::string> f = Split(host, ':');
        NS_ABORT_MSG_IF(f.size() != 3,
                        "edgeHosts: expected name:rate:delay, got '" << host << "' in '" << value
                                                                     << "'");
        NS_ABORT_MSG_IF(!ValidName(f[0]), "edgeHosts: bad host name '" << f[0] << "'");
        NS_ABORT_MSG_IF(!names.insert(f[0]).second, "edgeHosts: host '" << f[0] << "' twice");
        // DataRate and Time stop the program with ns-3's own message on a bad value.
        specs.push_back({f[0], DataRate(f[1]), Time(f[2])});
        NS_ABORT_MSG_IF(specs.back().delay.IsNegative(),
                        "edgeHosts: negative delay for host '" << f[0] << "'");
    }
    NS_ABORT_MSG_IF(specs.size() > 255, "edgeHosts: at most 255 hosts");
    return specs;
}

std::vector<EdgeHostNode>
EdgeHostHelper::Install(Ptr<Node> pgw, const std::vector<EdgeHostSpec>& specs)
{
    std::vector<EdgeHostNode> hosts;
    if (specs.empty())
    {
        return hosts;
    }
    // See the class comment: explicit streams keep scenario A's draws unchanged.
    Config::SetDefault("ns3::RandomVariableStream::Stream", IntegerValue(1000000));
    InternetStackHelper internet;
    Ipv4StaticRoutingHelper routing;
    NodeContainer hostNodes;
    for (size_t h = 0; h < specs.size(); ++h)
    {
        const EdgeHostSpec& spec = specs[h];
        Ptr<Node> node = CreateObject<Node>();
        hostNodes.Add(node);
        internet.Install(node);
        PointToPointHelper link;
        link.SetDeviceAttribute("DataRate", DataRateValue(spec.rate));
        link.SetDeviceAttribute("Mtu", UintegerValue(2500));
        link.SetChannelAttribute("Delay", TimeValue(spec.delay));
        NetDeviceContainer devices = link.Install(pgw, node);
        std::ostringstream network;
        network << "20." << h + 1 << ".0.0";
        Ipv4AddressHelper addresses;
        addresses.SetBase(network.str().c_str(), "255.255.0.0");
        Ipv4InterfaceContainer interfaces = addresses.Assign(devices);
        routing.GetStaticRouting(node->GetObject<Ipv4>())
            ->AddNetworkRouteTo(Ipv4Address("7.0.0.0"), Ipv4Mask("255.0.0.0"), 1);
        hosts.push_back({spec.name, node, interfaces.GetAddress(1)});
    }
    Config::SetDefault("ns3::RandomVariableStream::Stream", IntegerValue(-1));
    internet.AssignStreams(hostNodes, 2000000);
    return hosts;
}

} // namespace deltasim
} // namespace ns3
