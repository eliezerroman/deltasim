/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "task-offload-app.h"

#include "ns3/abort.h"
#include "ns3/inet-socket-address.h"
#include "ns3/log.h"
#include "ns3/simulator.h"
#include "ns3/tcp-socket-factory.h"
#include "ns3/uinteger.h"

#include <sstream>

namespace ns3
{
namespace deltasim
{

NS_LOG_COMPONENT_DEFINE("DeltaSimTaskOffloadApp");
NS_OBJECT_ENSURE_REGISTERED(TaskOffloadApp);

TypeId
TaskOffloadApp::GetTypeId()
{
    static TypeId tid = TypeId("ns3::deltasim::TaskOffloadApp")
                            .SetParent<Application>()
                            .SetGroupName("DeltaSim")
                            .AddConstructor<TaskOffloadApp>();
    return tid;
}

TaskOffloadApp::TaskOffloadApp()
    : m_imsi(0),
      m_segmentSize(0),
      m_dataRetries(0),
      m_started(false)
{
}

TaskOffloadApp::~TaskOffloadApp() = default;

void
TaskOffloadApp::Setup(uint64_t imsi,
                      const std::vector<EdgeHostAddress>& hosts,
                      Ptr<EdgeRecorder> recorder,
                      EdgeNotify notify,
                      uint32_t segmentSize,
                      Time minRto,
                      uint32_t dataRetries)
{
    NS_ABORT_MSG_IF(hosts.empty(), "TaskOffloadApp: no hosts");
    m_imsi = imsi;
    m_hosts = hosts;
    for (size_t h = 0; h < hosts.size(); ++h)
    {
        m_hostIndex[hosts[h].name] = h;
    }
    m_recorder = recorder;
    m_notify = std::move(notify);
    m_segmentSize = segmentSize;
    m_minRto = minRto;
    m_dataRetries = dataRetries;
}

void
TaskOffloadApp::StartApplication()
{
    m_conns.resize(m_hosts.size());
    for (size_t h = 0; h < m_hosts.size(); ++h)
    {
        Ptr<Socket> s = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
        s->SetAttribute("SegmentSize", UintegerValue(m_segmentSize));
        s->SetAttribute("MinRto", TimeValue(m_minRto));
        s->SetAttribute("DataRetries", UintegerValue(m_dataRetries));
        NS_ABORT_MSG_IF(s->Bind() != 0, "TaskOffloadApp: bind failed (UE " << m_imsi << ")");
        s->SetConnectCallback(MakeCallback(&TaskOffloadApp::Connected, this),
                              MakeCallback(&TaskOffloadApp::ConnectFailed, this));
        s->SetRecvCallback(MakeCallback(&TaskOffloadApp::Recv, this));
        s->SetSendCallback(MakeCallback(&TaskOffloadApp::TxSpace, this));
        s->SetCloseCallbacks(MakeCallback(&TaskOffloadApp::Lost, this),
                             MakeCallback(&TaskOffloadApp::Lost, this));
        m_conns[h].socket = s;
        s->Connect(InetSocketAddress(m_hosts[h].address, m_hosts[h].port));
    }
    m_started = true;
}

void
TaskOffloadApp::StopApplication()
{
}

void
TaskOffloadApp::Send(uint64_t taskId, const std::string& host, uint32_t dIn, uint32_t dOut)
{
    NS_ABORT_MSG_IF(!m_started,
                    "TaskOffloadApp: task " << taskId << " sent by UE " << m_imsi
                                            << " before its connections opened (ConnectAt)");
    auto it = m_hostIndex.find(host);
    NS_ABORT_MSG_IF(it == m_hostIndex.end(), "TaskOffloadApp: unknown host " << host);
    Conn& c = m_conns[it->second];
    const std::vector<uint8_t> header = TaskHeader{taskId, dIn, dOut}.Serialize();
    m_recorder->Start(taskId, EdgeRecorder::UP, m_imsi, host, TASK_HEADER_BYTES + uint64_t{dIn});
    c.out.Push(Create<Packet>(header.data(), header.size()));
    c.out.Push(Create<Packet>(dIn));
    if (c.connected)
    {
        c.out.Drain(c.socket);
    }
    NS_LOG_INFO("UE " << m_imsi << " sends task " << taskId << " to " << host);
}

TaskOffloadApp::Conn&
TaskOffloadApp::ConnOf(Ptr<Socket> s)
{
    for (Conn& c : m_conns)
    {
        if (c.socket == s)
        {
            return c;
        }
    }
    NS_FATAL_ERROR("TaskOffloadApp: unknown socket (UE " << m_imsi << ")");
}

void
TaskOffloadApp::Connected(Ptr<Socket> s)
{
    Conn& c = ConnOf(s);
    c.connected = true;
    c.out.Drain(s);
}

void
TaskOffloadApp::ConnectFailed(Ptr<Socket>)
{
    NS_FATAL_ERROR("TaskOffloadApp: UE " << m_imsi << " could not connect to a host");
}

void
TaskOffloadApp::Lost(Ptr<Socket>)
{
    // A task in flight would vanish without a trace, so stop the run.
    NS_FATAL_ERROR("TaskOffloadApp: UE " << m_imsi
                                         << " lost its connection to a host (TCP gave up) at "
                                         << Simulator::Now().GetNanoSeconds() << " ns");
}

void
TaskOffloadApp::TxSpace(Ptr<Socket> s, uint32_t)
{
    Conn& c = ConnOf(s);
    if (c.connected)
    {
        c.out.Drain(s);
    }
}

void
TaskOffloadApp::Recv(Ptr<Socket> s)
{
    Conn& c = ConnOf(s);
    Ptr<Packet> p;
    while ((p = s->Recv()) && p->GetSize() > 0)
    {
        c.parser.Feed(p, [this](const std::vector<uint8_t>& h) {
            const ResultHeader r = ResultHeader::Parse(h);
            m_recorder->End(r.id, EdgeRecorder::DOWN);
            std::ostringstream e;
            e << "result_end," << r.id << ',' << Simulator::Now().GetNanoSeconds();
            m_notify(e.str());
        });
    }
}

void
TaskOffloadApp::DoDispose()
{
    // Drop the callbacks first: sockets torn down with the simulation must
    // not report a lost connection.
    for (Conn& c : m_conns)
    {
        if (c.socket)
        {
            c.socket->SetCloseCallbacks(MakeNullCallback<void, Ptr<Socket>>(),
                                        MakeNullCallback<void, Ptr<Socket>>());
            c.socket->SetRecvCallback(MakeNullCallback<void, Ptr<Socket>>());
            c.socket->SetSendCallback(MakeNullCallback<void, Ptr<Socket>, uint32_t>());
            c.socket = nullptr;
        }
    }
    m_conns.clear();
    m_recorder = nullptr;
    Application::DoDispose();
}

} // namespace deltasim
} // namespace ns3
