/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "task-server.h"

#include "ns3/abort.h"
#include "ns3/inet-socket-address.h"
#include "ns3/log.h"
#include "ns3/simulator.h"
#include "ns3/tcp-socket-factory.h"
#include "ns3/uinteger.h"

#include <sstream>
#include <string>

namespace ns3
{
namespace deltasim
{

NS_LOG_COMPONENT_DEFINE("DeltaSimTaskServer");
NS_OBJECT_ENSURE_REGISTERED(TaskServer);

TypeId
TaskServer::GetTypeId()
{
    static TypeId tid = TypeId("ns3::deltasim::TaskServer")
                            .SetParent<Application>()
                            .SetGroupName("DeltaSim")
                            .AddConstructor<TaskServer>();
    return tid;
}

TaskServer::TaskServer()
    : m_port(0),
      m_segmentSize(0),
      m_dataRetries(0)
{
}

TaskServer::~TaskServer() = default;

void
TaskServer::Setup(const std::string& name,
                  uint16_t port,
                  Ptr<EdgeRecorder> recorder,
                  EdgeNotify notify,
                  uint32_t segmentSize,
                  Time minRto,
                  uint32_t dataRetries)
{
    m_name = name;
    m_port = port;
    m_recorder = recorder;
    m_notify = std::move(notify);
    m_segmentSize = segmentSize;
    m_minRto = minRto;
    m_dataRetries = dataRetries;
}

void
TaskServer::StartApplication()
{
    m_listen = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
    // Accepted sockets are copies of the listening one (TcpSocketBase's copy
    // constructor keeps the segment size, MinRto and DataRetries), so set
    // them here.
    m_listen->SetAttribute("SegmentSize", UintegerValue(m_segmentSize));
    m_listen->SetAttribute("MinRto", TimeValue(m_minRto));
    m_listen->SetAttribute("DataRetries", UintegerValue(m_dataRetries));
    NS_ABORT_MSG_IF(m_listen->Bind(InetSocketAddress(Ipv4Address::GetAny(), m_port)) != 0,
                    "TaskServer " << m_name << ": cannot bind port " << m_port);
    m_listen->Listen();
    m_listen->SetAcceptCallback(MakeCallback(&TaskServer::Accept, this),
                                MakeCallback(&TaskServer::Accepted, this));
}

void
TaskServer::StopApplication()
{
}

bool
TaskServer::Accept(Ptr<Socket>, const Address&)
{
    return true;
}

void
TaskServer::Accepted(Ptr<Socket> s, const Address&)
{
    m_conns[s];
    s->SetRecvCallback(MakeCallback(&TaskServer::Recv, this));
    s->SetSendCallback(MakeCallback(&TaskServer::TxSpace, this));
    s->SetCloseCallbacks(MakeCallback(&TaskServer::Lost, this),
                         MakeCallback(&TaskServer::Lost, this));
}

void
TaskServer::Lost(Ptr<Socket> s)
{
    // A task in flight would vanish without a trace, so stop the run.
    auto it = m_conns.find(s);
    const uint64_t imsi = it == m_conns.end() ? 0 : it->second.imsi;
    NS_FATAL_ERROR("TaskServer " << m_name << ": lost the connection to "
                                 << (imsi ? "UE " + std::to_string(imsi) : std::string("a UE"))
                                 << " (TCP gave up) at " << Simulator::Now().GetNanoSeconds()
                                 << " ns");
}

void
TaskServer::TxSpace(Ptr<Socket> s, uint32_t)
{
    auto it = m_conns.find(s);
    if (it != m_conns.end())
    {
        it->second.out.Drain(s);
    }
}

void
TaskServer::Recv(Ptr<Socket> s)
{
    Conn& c = m_conns.at(s);
    Ptr<Packet> p;
    while ((p = s->Recv()) && p->GetSize() > 0)
    {
        c.parser.Feed(p, [this, s, &c](const std::vector<uint8_t>& h) {
            const TaskHeader t = TaskHeader::Parse(h);
            if (c.imsi == 0)
            {
                c.imsi = m_recorder->ImsiOf(t.id);
            }
            NS_ABORT_MSG_IF(m_waiting.count(t.id) || m_returning.count(t.id),
                            "TaskServer " << m_name << ": task " << t.id << " arrived twice");
            m_recorder->End(t.id, EdgeRecorder::UP);
            m_waiting[t.id] = {s, t.dOut};
            std::ostringstream e;
            e << "upload_end," << t.id << ',' << m_name << ','
              << Simulator::Now().GetNanoSeconds();
            m_notify(e.str());
        });
    }
}

void
TaskServer::ScheduleReturn(uint64_t taskId, Time at)
{
    const Time now = Simulator::Now();
    NS_ABORT_MSG_IF(!m_waiting.count(taskId),
                    "TaskServer " << m_name << ": return of task " << taskId
                                  << ", which has not arrived here or was already returned");
    NS_ABORT_MSG_IF(at < now,
                    "TaskServer " << m_name << ": return of task " << taskId << " in the past");
    // Moved out of m_waiting now, so a second return of the same task is refused.
    m_returning.emplace(taskId, m_waiting.at(taskId));
    m_waiting.erase(taskId);
    Simulator::Schedule(at - now, &TaskServer::Return, this, taskId);
}

void
TaskServer::Return(uint64_t taskId)
{
    auto it = m_returning.find(taskId);
    NS_ASSERT(it != m_returning.end());
    const Waiting w = it->second;
    m_returning.erase(it);
    const std::vector<uint8_t> header = ResultHeader{taskId, w.dOut}.Serialize();
    m_recorder->Start(taskId,
                      EdgeRecorder::DOWN,
                      m_recorder->ImsiOf(taskId),
                      m_name,
                      RESULT_HEADER_BYTES + uint64_t{w.dOut});
    Conn& c = m_conns.at(w.socket);
    c.out.Push(Create<Packet>(header.data(), header.size()));
    c.out.Push(Create<Packet>(w.dOut));
    c.out.Drain(w.socket);
}

void
TaskServer::DoDispose()
{
    for (auto& [s, c] : m_conns)
    {
        s->SetCloseCallbacks(MakeNullCallback<void, Ptr<Socket>>(),
                             MakeNullCallback<void, Ptr<Socket>>());
        s->SetRecvCallback(MakeNullCallback<void, Ptr<Socket>>());
        s->SetSendCallback(MakeNullCallback<void, Ptr<Socket>, uint32_t>());
    }
    m_conns.clear();
    m_waiting.clear();
    m_returning.clear();
    m_listen = nullptr;
    m_recorder = nullptr;
    Application::DoDispose();
}

} // namespace deltasim
} // namespace ns3
