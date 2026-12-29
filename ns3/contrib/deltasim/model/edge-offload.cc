/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "edge-offload.h"

#include "ns3/abort.h"
#include "ns3/log.h"
#include "ns3/mc-ue-net-device.h"
#include "ns3/simulator.h"
#include "ns3/string.h"
#include "ns3/uinteger.h"

namespace ns3
{
namespace deltasim
{

NS_LOG_COMPONENT_DEFINE("DeltaSimEdgeOffload");
NS_OBJECT_ENSURE_REGISTERED(EdgeOffload);

TypeId
EdgeOffload::GetTypeId()
{
    static TypeId tid =
        TypeId("ns3::deltasim::EdgeOffload")
            .SetParent<Object>()
            .SetGroupName("DeltaSim")
            .AddConstructor<EdgeOffload>()
            .AddAttribute("Hosts",
                          "The hosts, name:rate:delay separated by commas (see ParseEdgeHosts)",
                          StringValue(""),
                          MakeStringAccessor(&EdgeOffload::m_hosts),
                          MakeStringChecker())
            .AddAttribute("ConnectAt",
                          "When every UE opens its TCP connection to every host. No task may "
                          "leave earlier. 0.5 s is the F2 spike's value.",
                          TimeValue(MilliSeconds(500)),
                          MakeTimeAccessor(&EdgeOffload::m_connectAt),
                          MakeTimeChecker(Time(0)))
            .AddAttribute("TcpMinRto",
                          "Minimum retransmission timeout of the edge's TCP sockets. 200 ms is "
                          "Linux's TCP_RTO_MIN (HZ/5, include/net/tcp.h), what servers and "
                          "Android phones run; ns-3's default is 1 s, the minimum RFC 6298 "
                          "recommends (doi:10.17487/rfc6298).",
                          TimeValue(MilliSeconds(200)),
                          MakeTimeAccessor(&EdgeOffload::m_tcpMinRto),
                          MakeTimeChecker(MilliSeconds(1)))
            // Linux's limit goes with Linux's MinRto. ns-3's default, 6, ran out
            // 9.2 s after the last new ACK on a connection at the MEC, during a
            // radio outage of scenario B (gate G3, ADR-0003): the MEC kept
            // acknowledging the UE's uploads, and each empty segment it sent set
            // ns-3's RTO back from its backoff. A lost connection stops the run
            // (TaskServer).
            .AddAttribute("TcpDataRetries",
                          "Retransmission timeouts in a row, with no new ACK, after which the "
                          "edge's TCP sockets give up on a connection. 15 is Linux's "
                          "tcp_retries2 default (TCP_RETR2, include/net/tcp.h), a hypothetical "
                          "924.6 s with Linux's timers (Documentation/networking/ip-sysctl.rst, "
                          "which notes RFC 1122's at least 100 s). ns-3's default is 6. ns-3 "
                          "doubles the RTO at each timeout but sets it back whenever the socket "
                          "sends an empty segment (SendEmptyPacket), as a server does to "
                          "acknowledge a UE's uploads, so its timeouts can come far faster than "
                          "Linux's.",
                          UintegerValue(15),
                          MakeUintegerAccessor(&EdgeOffload::m_tcpDataRetries),
                          MakeUintegerChecker<uint32_t>())
            .AddAttribute("SegmentSize",
                          "TCP segment size of the edge's sockets (bytes)",
                          UintegerValue(1400),
                          MakeUintegerAccessor(&EdgeOffload::m_segmentSize),
                          MakeUintegerChecker<uint32_t>(1))
            .AddAttribute("Port",
                          "TCP port of the task servers",
                          UintegerValue(9000),
                          MakeUintegerAccessor(&EdgeOffload::m_port),
                          MakeUintegerChecker<uint16_t>(1))
            .AddAttribute("TransfersFile",
                          "Where the EdgeRecorder writes one row per task transfer",
                          StringValue("edge_transfers.csv"),
                          MakeStringAccessor(&EdgeOffload::m_transfersFile),
                          MakeStringChecker());
    return tid;
}

EdgeOffload::EdgeOffload()
    : m_tcpDataRetries(15),
      m_segmentSize(1400),
      m_port(9000)
{
}

EdgeOffload::~EdgeOffload() = default;

void
EdgeOffload::Install(Ptr<Node> pgw, const NetDeviceContainer& ueDevs, Ptr<ControlBridge> bridge)
{
    NS_ABORT_MSG_IF(bridge == nullptr, "EdgeOffload: the edge needs the ControlBridge");
    const std::vector<EdgeHostSpec> specs = ParseEdgeHosts(m_hosts);
    NS_ABORT_MSG_IF(specs.empty(), "EdgeOffload: no hosts");

    EdgeHostHelper helper;
    const std::vector<EdgeHostNode> hosts = helper.Install(pgw, specs);

    m_recorder = CreateObject<EdgeRecorder>();
    m_recorder->Open(m_transfersFile);

    ControlBridge* rawBridge = PeekPointer(bridge);
    EdgeNotify notify = [rawBridge](const std::string& e) { rawBridge->Notify(e); };

    std::vector<EdgeHostAddress> addresses;
    for (const EdgeHostNode& h : hosts)
    {
        Ptr<TaskServer> server = CreateObject<TaskServer>();
        server->Setup(h.name,
                      m_port,
                      m_recorder,
                      notify,
                      m_segmentSize,
                      m_tcpMinRto,
                      m_tcpDataRetries);
        h.node->AddApplication(server);
        server->SetStartTime(Seconds(0));
        m_servers[h.name] = server;
        addresses.push_back({h.name, h.address, m_port});
    }
    for (uint32_t u = 0; u < ueDevs.GetN(); ++u)
    {
        Ptr<mmwave::McUeNetDevice> ue = DynamicCast<mmwave::McUeNetDevice>(ueDevs.Get(u));
        NS_ABORT_MSG_IF(ue == nullptr, "EdgeOffload: UE devices must be McUeNetDevices");
        m_recorder->Watch(ue);
        Ptr<TaskOffloadApp> app = CreateObject<TaskOffloadApp>();
        app->Setup(ue->GetImsi(),
                   addresses,
                   m_recorder,
                   notify,
                   m_segmentSize,
                   m_tcpMinRto,
                   m_tcpDataRetries);
        ue->GetNode()->AddApplication(app);
        app->SetStartTime(m_connectAt);
        m_apps[ue->GetImsi()] = app;
    }

    EdgeOffload* self = this;
    bridge->EnableEdge(
        [self](uint64_t id, uint64_t imsi, const std::string& host, uint32_t dIn, uint32_t dOut,
               Time at) { self->Send(id, imsi, host, dIn, dOut, at); },
        [self](uint64_t id, Time at) { self->Return(id, at); });

    NS_LOG_INFO("EdgeOffload: " << hosts.size() << " hosts, " << m_apps.size()
                                << " UEs, connections at " << m_connectAt.As(Time::MS));
}

void
EdgeOffload::Send(uint64_t taskId,
                  uint64_t imsi,
                  const std::string& host,
                  uint32_t dIn,
                  uint32_t dOut,
                  Time at)
{
    auto app = m_apps.find(imsi);
    NS_ABORT_MSG_IF(app == m_apps.end(), "edge: send of task " << taskId << " by unknown UE "
                                                                << imsi);
    NS_ABORT_MSG_IF(!m_servers.count(host),
                    "edge: send of task " << taskId << " to unknown host '" << host << "'");
    NS_ABORT_MSG_IF(!m_taskHost.emplace(taskId, host).second,
                    "edge: task " << taskId << " sent twice");
    const Time now = Simulator::Now();
    NS_ABORT_MSG_IF(at < now, "edge: send of task " << taskId << " in the past");
    NS_ABORT_MSG_IF(at < m_connectAt,
                    "edge: send of task " << taskId << " before ConnectAt ("
                                          << m_connectAt.As(Time::MS) << ")");
    Simulator::Schedule(at - now, &TaskOffloadApp::Send, app->second, taskId, host, dIn, dOut);
}

void
EdgeOffload::Return(uint64_t taskId, Time at)
{
    auto host = m_taskHost.find(taskId);
    NS_ABORT_MSG_IF(host == m_taskHost.end(), "edge: return of unknown task " << taskId);
    m_servers.at(host->second)->ScheduleReturn(taskId, at);
}

void
EdgeOffload::DoDispose()
{
    m_servers.clear();
    m_apps.clear();
    m_recorder = nullptr;
    Object::DoDispose();
}

} // namespace deltasim
} // namespace ns3
