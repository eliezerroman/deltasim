/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * F2 spike (studies/f2-spike): DeltaSim scenario A, unchanged, plus what the
 * edge model of F2 needs from ns-3, behind parameters that are off by default:
 * a MEC host and a cloud host behind the PGW, tasks sent by the UEs over TCP,
 * results sent back, and pauses of ns-3 at the end of each upload and at
 * instants the Python side asks for (ADR-0002, decision 1).
 *
 * Throwaway code: it answers the spike's questions and is not part of the
 * deltasim ns-3 module. PR 2 writes the real code from what it shows. Every
 * line above the "F2 spike" sections is a copy of
 * ns3/scenarios/deltasim-scenario-a.cc at the commit the README names, so
 * with edge=false this program is scenario A.
 *
 * Built as a scratch program: studies/f2-spike/README.md says how to link it.
 */

#include "ns3/applications-module.h"
#include "ns3/control-bridge.h"
#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/lte-common.h"
#include "ns3/lte-enb-net-device.h"
#include "ns3/lte-ue-phy.h"
#include "ns3/mc-ue-net-device.h"
#include "ns3/mmwave-enb-net-device.h"
#include "ns3/mmwave-helper.h"
#include "ns3/mmwave-point-to-point-epc-helper.h"
#include "ns3/mmwave-ue-phy.h"
#include "ns3/mobility-module.h"
#include "ns3/network-module.h"
#include "ns3/outcome-recorder.h"
#include "ns3/point-to-point-helper.h"

#include <cerrno>
#include <chrono>
#include <cstring>
#include <deque>
#include <fcntl.h>
#include <fstream>
#include <functional>
#include <map>
#include <semaphore.h>
#include <sstream>
#include <tuple>
#include <unistd.h>
#include <vector>

using namespace ns3;
using namespace mmwave;

NS_LOG_COMPONENT_DEFINE("DeltaSimScenarioA");

namespace
{

/* Pin the offset that ns-O-RAN adds to every KPM timestamp. MmWaveHelper sets
 * it from the wall clock, which makes two runs with the same seed differ in
 * the timestamp column only. With 0, timestamps are simulated milliseconds. */
void
PinKpmStartTime(const NetDeviceContainer& lteEnbDevs, const NetDeviceContainer& gnbDevs)
{
    for (uint32_t i = 0; i < lteEnbDevs.GetN(); ++i)
    {
        DynamicCast<LteEnbNetDevice>(lteEnbDevs.Get(i))->SetStartTime(0);
    }
    for (uint32_t i = 0; i < gnbDevs.GetN(); ++i)
    {
        DynamicCast<MmWaveEnbNetDevice>(gnbDevs.Get(i))->SetStartTime(0);
    }
}

} // namespace

// ===========================================================================
// F2 spike: edge hosts, tasks over TCP and event-driven pauses.
// Throwaway code for studies/f2-spike. It is not part of the deltasim ns-3
// module, and PR 2 writes the real code from what this spike shows.
// ===========================================================================
namespace spike
{

void
PutU64(std::vector<uint8_t>& b, size_t at, uint64_t v)
{
    for (int i = 7; i >= 0; --i, v >>= 8)
    {
        b[at + i] = static_cast<uint8_t>(v & 0xff);
    }
}

void
PutU32(std::vector<uint8_t>& b, size_t at, uint32_t v)
{
    for (int i = 3; i >= 0; --i, v >>= 8)
    {
        b[at + i] = static_cast<uint8_t>(v & 0xff);
    }
}

uint64_t
GetU64(const std::vector<uint8_t>& b, size_t at)
{
    uint64_t v = 0;
    for (int i = 0; i < 8; ++i)
    {
        v = (v << 8) | b[at + i];
    }
    return v;
}

uint32_t
GetU32(const std::vector<uint8_t>& b, size_t at)
{
    uint32_t v = 0;
    for (int i = 0; i < 4; ++i)
    {
        v = (v << 8) | b[at + i];
    }
    return v;
}

/* Task record on the wire, UE -> host: id (8 bytes), d_in (4), d_out (4),
 * then d_in bytes. Result record, host -> UE: id (8), d_out (4), then d_out
 * bytes. Headers are counted on top of d_in and d_out. */
const uint32_t TASK_HEADER = 16;
const uint32_t RESULT_HEADER = 12;

/* One row per task, written at the end of the run. Times in ns, -1 = never. */
struct TaskRow
{
    uint64_t imsi = 0;
    std::string host;
    int64_t tArrival = -1;    // the task is created at the UE
    int64_t tFirstByte = -1;  // its first byte is accepted by the UE's socket
    int64_t tUploadEnd = -1;  // its last input byte reaches the host
    int64_t tReturnDue = -1;  // instant the result was scheduled to leave
    int64_t tReturnSent = -1; // instant the host handed the result to TCP
    int64_t tDone = -1;       // its last result byte reaches the UE
};

std::map<uint64_t, TaskRow> g_tasks;

void
WriteTasks(const std::string& file, const std::string& connMode, const std::string& returnMode)
{
    std::ofstream out(file, std::ios::trunc);
    out << "task_id,imsi,host,conn_mode,return_mode,t_arrival_ns,t_first_byte_ns,"
           "t_upload_end_ns,t_return_due_ns,t_return_sent_ns,t_done_ns\n";
    for (const auto& [id, r] : g_tasks)
    {
        out << id << ',' << r.imsi << ',' << r.host << ',' << connMode << ',' << returnMode << ','
            << r.tArrival << ',' << r.tFirstByte << ',' << r.tUploadEnd << ',' << r.tReturnDue
            << ',' << r.tReturnSent << ',' << r.tDone << '\n';
    }
}

/* Bytes waiting to enter a TCP socket. A chunk may mark the first byte of a
 * task, so that the time it is accepted can be logged. */
class SendQueue
{
  public:
    void Push(Ptr<Packet> p, uint64_t firstByteOf = 0)
    {
        m_chunks.push_back({p, firstByteOf});
    }

    void Drain(Ptr<Socket> s)
    {
        while (!m_chunks.empty())
        {
            const uint32_t room = s->GetTxAvailable();
            if (room == 0)
            {
                return; // the socket's send callback calls Drain again
            }
            Chunk& c = m_chunks.front();
            if (c.firstByteOf != 0 && g_tasks[c.firstByteOf].tFirstByte < 0)
            {
                g_tasks[c.firstByteOf].tFirstByte = Simulator::Now().GetNanoSeconds();
            }
            c.firstByteOf = 0;
            if (c.p->GetSize() <= room)
            {
                NS_ABORT_MSG_IF(s->Send(c.p) < 0, "spike: TCP Send failed");
                m_chunks.pop_front();
            }
            else
            {
                NS_ABORT_MSG_IF(s->Send(c.p->CreateFragment(0, room)) < 0,
                                "spike: TCP Send failed");
                c.p = c.p->CreateFragment(room, c.p->GetSize() - room);
            }
        }
    }

  private:
    struct Chunk
    {
        Ptr<Packet> p;
        uint64_t firstByteOf;
    };

    std::deque<Chunk> m_chunks;
};

/* Splits a TCP byte stream into [header][body] records. */
class RecordParser
{
  public:
    explicit RecordParser(uint32_t headerSize = TASK_HEADER, uint32_t lengthAt = 8)
        : m_header(headerSize),
          m_lengthAt(lengthAt)
    {
    }

    /* Calls done(header) once per complete record. */
    void Feed(Ptr<Packet> p, const std::function<void(const std::vector<uint8_t>&)>& done)
    {
        const uint32_t size = p->GetSize();
        std::vector<uint8_t> buf(size);
        p->CopyData(buf.data(), size);
        uint32_t i = 0;
        while (i < size)
        {
            if (m_got < m_header.size())
            {
                const uint32_t n =
                    std::min<uint32_t>(static_cast<uint32_t>(m_header.size()) - m_got, size - i);
                std::memcpy(m_header.data() + m_got, buf.data() + i, n);
                m_got += n;
                i += n;
                if (m_got == m_header.size())
                {
                    m_left = GetU32(m_header, m_lengthAt);
                    if (m_left == 0)
                    {
                        Complete(done);
                    }
                }
            }
            else
            {
                const uint32_t n = std::min<uint32_t>(m_left, size - i);
                m_left -= n;
                i += n;
                if (m_left == 0)
                {
                    Complete(done);
                }
            }
        }
    }

  private:
    void Complete(const std::function<void(const std::vector<uint8_t>&)>& done)
    {
        const std::vector<uint8_t> header = m_header;
        m_got = 0;
        done(header);
    }

    std::vector<uint8_t> m_header;
    uint32_t m_lengthAt;
    uint32_t m_got = 0;
    uint32_t m_left = 0;
};

/* Pauses ns-3 for the Python side. Three reasons, one protocol:
 *   grid   every k*T + offset, as DeltaSim's ControlBridge does;
 *   event  as soon as an event happens (the last byte of a task reached its
 *          host); several events at the same instant share one pause;
 *   wake   at an instant the Python side asked for in an earlier pause.
 * At each pause ns-3 writes the events file (a "pause" line, then one line
 * per event), posts /sem_metrics_<dir>, waits /sem_control_<dir>, then reads
 * the requests file:
 *   return,<task_id>,<t_ns>   send the task's result at t_ns (>= now)
 *   send,<task_id>            send the task's result now
 *   wake,<t_ns>               pause again at t_ns (> now)
 * Every pause gets a line in the pauses file, with the wall time ns-3 spent
 * blocked in it. */
class Bridge : public SimpleRefCount<Bridge>
{
  public:
    using ScheduleFn = std::function<void(uint64_t, Time)>;
    using SendFn = std::function<void(uint64_t)>;

    void Install(Time period,
                 Time offset,
                 const std::string& eventsFile,
                 const std::string& requestsFile,
                 const std::string& pausesFile,
                 ScheduleFn scheduleReturn,
                 SendFn sendNow)
    {
        m_period = period;
        m_eventsFile = eventsFile;
        m_requestsFile = requestsFile;
        m_scheduleReturn = std::move(scheduleReturn);
        m_sendNow = std::move(sendNow);
        m_pauses.open(pausesFile, std::ios::trunc);
        m_pauses << "seq,t_ns,reason,events,requests,blocked_us\n" << std::flush;

        std::vector<char> cwd(4096);
        NS_ABORT_MSG_IF(getcwd(cwd.data(), cwd.size()) == nullptr, "spike: getcwd failed");
        std::string dir = cwd.data();
        const std::string folder = dir.substr(dir.find_last_of('/') + 1);
        m_metrics = "/sem_metrics_" + folder;
        m_control = "/sem_control_" + folder;
        Simulator::Schedule(period + offset, &Bridge::Grid, this);
    }

    void Notify(const std::string& event)
    {
        m_events.push_back(event);
        if (!m_eventPauseScheduled)
        {
            m_eventPauseScheduled = true;
            Simulator::ScheduleNow(&Bridge::EventPause, this);
        }
    }

    void Close()
    {
        if (m_pauses.is_open())
        {
            m_pauses.close();
        }
    }

  private:
    void Grid()
    {
        Pause("grid");
        Simulator::Schedule(m_period, &Bridge::Grid, this);
    }

    void EventPause()
    {
        m_eventPauseScheduled = false;
        if (!m_events.empty()) // a grid pause at the same instant may have taken them
        {
            Pause("event");
        }
    }

    void Pause(const std::string& reason)
    {
        const int64_t now = Simulator::Now().GetNanoSeconds();
        {
            std::ofstream ev(m_eventsFile, std::ios::trunc);
            ev << "pause," << ++m_seq << ',' << now << ',' << reason << '\n';
            for (const std::string& e : m_events)
            {
                ev << e << '\n';
            }
        }
        const size_t nEvents = m_events.size();
        m_events.clear();
        const auto t0 = std::chrono::steady_clock::now();
        Handshake();
        const auto blocked = std::chrono::duration_cast<std::chrono::microseconds>(
                                 std::chrono::steady_clock::now() - t0)
                                 .count();
        const size_t nRequests = ReadRequests(now);
        m_pauses << m_seq << ',' << now << ',' << reason << ',' << nEvents << ',' << nRequests
                 << ',' << blocked << '\n'
                 << std::flush;
    }

    void Handshake()
    {
        sem_t* metrics = sem_open(m_metrics.c_str(), 0);
        NS_ABORT_MSG_IF(metrics == SEM_FAILED, "spike: cannot open " << m_metrics);
        NS_ABORT_MSG_IF(sem_post(metrics) == -1, "spike: sem_post " << m_metrics);
        sem_close(metrics);
        sem_t* control = sem_open(m_control.c_str(), 0);
        NS_ABORT_MSG_IF(control == SEM_FAILED, "spike: cannot open " << m_control);
        int rc;
        do
        {
            rc = sem_wait(control);
        } while (rc == -1 && errno == EINTR);
        NS_ABORT_MSG_IF(rc == -1, "spike: sem_wait " << m_control);
        sem_close(control);
    }

    size_t ReadRequests(int64_t now)
    {
        std::ifstream in(m_requestsFile);
        size_t n = 0;
        std::string line;
        while (in && std::getline(in, line))
        {
            if (line.empty())
            {
                continue;
            }
            std::vector<std::string> f;
            std::stringstream ss(line);
            std::string field;
            while (std::getline(ss, field, ','))
            {
                f.push_back(field);
            }
            ++n;
            if (f[0] == "return" && f.size() == 3)
            {
                const int64_t t = std::stoll(f[2]);
                NS_ABORT_MSG_IF(t < now, "spike: return in the past: " << line);
                m_scheduleReturn(std::stoull(f[1]), NanoSeconds(t));
            }
            else if (f[0] == "send" && f.size() == 2)
            {
                m_sendNow(std::stoull(f[1]));
            }
            else if (f[0] == "wake" && f.size() == 2)
            {
                const int64_t t = std::stoll(f[1]);
                NS_ABORT_MSG_IF(t <= now, "spike: wake not in the future: " << line);
                Simulator::Schedule(NanoSeconds(t - now), &Bridge::Pause, this, "wake");
            }
            else
            {
                NS_FATAL_ERROR("spike: bad request '" << line << "'");
            }
        }
        in.close();
        std::ofstream truncate(m_requestsFile, std::ios::trunc);
        return n;
    }

    Time m_period;
    std::string m_eventsFile;
    std::string m_requestsFile;
    std::string m_metrics;
    std::string m_control;
    ScheduleFn m_scheduleReturn;
    SendFn m_sendNow;
    std::ofstream m_pauses;
    std::vector<std::string> m_events;
    bool m_eventPauseScheduled = false;
    uint64_t m_seq = 0;
};

/* Runs tasks on a host: receives each task, then sends its result back on
 * the same connection. When the result leaves depends on the return mode:
 *   internal  t_upload_end + t_exec, decided here (no Python side);
 *   event     the Python side is told at once and sends a "return" request;
 *   wake      the Python side is told at once, asks to wake ns-3 at the end
 *             of the execution and sends a "send" request then. */
class TaskServer : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid = TypeId("ns3::spike::TaskServer")
                                .SetParent<Application>()
                                .AddConstructor<TaskServer>();
        return tid;
    }

    void Setup(const std::string& name,
               uint16_t port,
               const std::string& returnMode,
               Time tExec,
               Ptr<Bridge> bridge)
    {
        m_name = name;
        m_port = port;
        m_returnMode = returnMode;
        m_tExec = tExec;
        m_bridge = bridge;
    }

    static TaskServer* Owner(uint64_t id)
    {
        auto it = s_owner.find(id);
        NS_ABORT_MSG_IF(it == s_owner.end(), "spike: no host has task " << id);
        return it->second;
    }

    void ScheduleReturn(uint64_t id, Time at)
    {
        const Time now = Simulator::Now();
        NS_ABORT_MSG_IF(at < now, "spike: return of task " << id << " in the past");
        g_tasks[id].tReturnDue = at.GetNanoSeconds();
        Simulator::Schedule(at - now, &TaskServer::SendNow, this, id);
    }

    void SendNow(uint64_t id)
    {
        auto it = m_pending.find(id);
        NS_ABORT_MSG_IF(it == m_pending.end(), "spike: task " << id << " not waiting on "
                                                               << m_name);
        const int64_t now = Simulator::Now().GetNanoSeconds();
        TaskRow& row = g_tasks[id];
        if (row.tReturnDue < 0)
        {
            row.tReturnDue = now; // "send" at a wake pause: due now
        }
        row.tReturnSent = now;
        Ptr<Socket> s = it->second.socket;
        std::vector<uint8_t> header(RESULT_HEADER);
        PutU64(header, 0, id);
        PutU32(header, 8, it->second.dOut);
        Conn& c = m_conns[s];
        c.out.Push(Create<Packet>(header.data(), RESULT_HEADER));
        c.out.Push(Create<Packet>(it->second.dOut));
        c.out.Drain(s);
        m_pending.erase(it);
    }

  private:
    struct Conn
    {
        RecordParser parser{TASK_HEADER, 8};
        SendQueue out;
    };

    struct Pending
    {
        Ptr<Socket> socket;
        uint32_t dOut;
    };

    void StartApplication() override
    {
        m_listen = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
        NS_ABORT_MSG_IF(m_listen->Bind(InetSocketAddress(Ipv4Address::GetAny(), m_port)) != 0,
                        "spike: bind failed");
        m_listen->Listen();
        m_listen->SetAcceptCallback(MakeCallback(&TaskServer::Accept, this),
                                    MakeCallback(&TaskServer::Accepted, this));
    }

    void StopApplication() override
    {
        if (m_listen)
        {
            m_listen->Close();
        }
    }

    bool Accept(Ptr<Socket>, const Address&)
    {
        return true;
    }

    void Accepted(Ptr<Socket> s, const Address&)
    {
        m_conns[s];
        s->SetRecvCallback(MakeCallback(&TaskServer::Recv, this));
        s->SetSendCallback(MakeCallback(&TaskServer::TxSpace, this));
        s->SetCloseCallbacks(MakeCallback(&TaskServer::Closed, this),
                             MakeCallback(&TaskServer::Closed, this));
    }

    void Closed(Ptr<Socket> s)
    {
        s->Close();
        Simulator::ScheduleNow(&TaskServer::Forget, this, s);
    }

    void Forget(Ptr<Socket> s)
    {
        m_conns.erase(s);
    }

    void TxSpace(Ptr<Socket> s, uint32_t)
    {
        m_conns[s].out.Drain(s);
    }

    void Recv(Ptr<Socket> s)
    {
        Conn& c = m_conns[s];
        Ptr<Packet> p;
        Address from;
        while ((p = s->RecvFrom(from)) && p->GetSize() > 0)
        {
            c.parser.Feed(p, [this, s](const std::vector<uint8_t>& h) {
                UploadEnd(s, GetU64(h, 0), GetU32(h, 12));
            });
        }
    }

    void UploadEnd(Ptr<Socket> s, uint64_t id, uint32_t dOut)
    {
        const int64_t now = Simulator::Now().GetNanoSeconds();
        g_tasks[id].tUploadEnd = now;
        m_pending[id] = {s, dOut};
        s_owner[id] = this;
        if (m_returnMode == "internal")
        {
            ScheduleReturn(id, Simulator::Now() + m_tExec);
        }
        else
        {
            std::ostringstream e;
            e << "upload_end," << id << ',' << m_name << ',' << now;
            m_bridge->Notify(e.str());
        }
    }

    std::string m_name;
    uint16_t m_port = 0;
    std::string m_returnMode;
    Time m_tExec;
    Ptr<Bridge> m_bridge;
    Ptr<Socket> m_listen;
    std::map<Ptr<Socket>, Conn> m_conns;
    std::map<uint64_t, Pending> m_pending;
    static std::map<uint64_t, TaskServer*> s_owner;
};

std::map<uint64_t, TaskServer*> TaskServer::s_owner;

struct HostAddr
{
    std::string name;
    Ipv4Address address;
    uint16_t port;
};

/* Generates tasks on one UE (Poisson arrivals) and sends them to the hosts.
 *   persistent  one TCP connection per (UE, host), opened when the app starts;
 *   per_task    a new TCP connection per task, closed when its result is in.
 * Targets: mec, cloud, alternate (one task, hosts in turn) or both (two tasks
 * at the same instant, one to each host). */
class TaskClient : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid = TypeId("ns3::spike::TaskClient")
                                .SetParent<Application>()
                                .AddConstructor<TaskClient>();
        return tid;
    }

    void Setup(uint64_t imsi,
               const std::vector<HostAddr>& hosts,
               double rate,
               const std::string& target,
               uint32_t dIn,
               uint32_t dOut,
               bool persistent,
               Time firstArrival,
               Time lastArrival,
               int64_t stream)
    {
        m_imsi = imsi;
        m_hosts = hosts;
        m_target = target;
        m_dIn = dIn;
        m_dOut = dOut;
        m_persistent = persistent;
        m_firstArrival = firstArrival;
        m_lastArrival = lastArrival;
        // An explicit stream does not take a number from ns-3's automatic
        // stream counter, so it does not shift the other random variables.
        m_interval = CreateObjectWithAttributes<ExponentialRandomVariable>(
            "Mean",
            DoubleValue(1.0 / rate),
            "Stream",
            IntegerValue(stream));
    }

  private:
    struct Conn
    {
        RecordParser parser{RESULT_HEADER, 8};
        SendQueue out;
        bool connected = false;
    };

    void StartApplication() override
    {
        if (m_persistent)
        {
            for (size_t h = 0; h < m_hosts.size(); ++h)
            {
                m_hostSocket.push_back(Open(h));
            }
        }
        // Poisson arrivals from firstArrival on: the first one is also a draw.
        Simulator::Schedule(m_firstArrival + Seconds(m_interval->GetValue()) - Simulator::Now(),
                            &TaskClient::Arrival,
                            this);
    }

    void StopApplication() override
    {
    }

    Ptr<Socket> Open(size_t h)
    {
        Ptr<Socket> s = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
        NS_ABORT_MSG_IF(s->Bind() != 0, "spike: bind failed");
        m_conns[s];
        s->SetConnectCallback(MakeCallback(&TaskClient::Connected, this),
                              MakeCallback(&TaskClient::ConnectFailed, this));
        s->SetRecvCallback(MakeCallback(&TaskClient::Recv, this));
        s->SetSendCallback(MakeCallback(&TaskClient::TxSpace, this));
        s->Connect(InetSocketAddress(m_hosts[h].address, m_hosts[h].port));
        return s;
    }

    void Connected(Ptr<Socket> s)
    {
        Conn& c = m_conns[s];
        c.connected = true;
        c.out.Drain(s);
    }

    void ConnectFailed(Ptr<Socket>)
    {
        NS_FATAL_ERROR("spike: TCP connection to a host failed (UE " << m_imsi << ")");
    }

    void TxSpace(Ptr<Socket> s, uint32_t)
    {
        Conn& c = m_conns[s];
        if (c.connected)
        {
            c.out.Drain(s);
        }
    }

    void Arrival()
    {
        if (Simulator::Now() > m_lastArrival)
        {
            return;
        }
        std::vector<size_t> to;
        if (m_target == "mec")
        {
            to = {0};
        }
        else if (m_target == "cloud")
        {
            to = {1};
        }
        else if (m_target == "alternate")
        {
            to = {m_arrivals % m_hosts.size()};
        }
        else
        {
            to = {0, 1}; // both
        }
        ++m_arrivals;
        for (size_t h : to)
        {
            NewTask(h);
        }
        Simulator::Schedule(Seconds(m_interval->GetValue()), &TaskClient::Arrival, this);
    }

    void NewTask(size_t h)
    {
        const uint64_t id = ++s_nextId;
        TaskRow& row = g_tasks[id];
        row.imsi = m_imsi;
        row.host = m_hosts[h].name;
        row.tArrival = Simulator::Now().GetNanoSeconds();
        Ptr<Socket> s = m_persistent ? m_hostSocket[h] : Open(h);
        std::vector<uint8_t> header(TASK_HEADER);
        PutU64(header, 0, id);
        PutU32(header, 8, m_dIn);
        PutU32(header, 12, m_dOut);
        Conn& c = m_conns[s];
        c.out.Push(Create<Packet>(header.data(), TASK_HEADER), id);
        c.out.Push(Create<Packet>(m_dIn));
        if (c.connected)
        {
            c.out.Drain(s);
        }
    }

    void Recv(Ptr<Socket> s)
    {
        Conn& c = m_conns[s];
        Ptr<Packet> p;
        Address from;
        while ((p = s->RecvFrom(from)) && p->GetSize() > 0)
        {
            c.parser.Feed(p, [this, s](const std::vector<uint8_t>& h) {
                const uint64_t id = GetU64(h, 0);
                g_tasks[id].tDone = Simulator::Now().GetNanoSeconds();
                if (!m_persistent)
                {
                    Simulator::ScheduleNow(&TaskClient::Done, this, s);
                }
            });
        }
    }

    void Done(Ptr<Socket> s)
    {
        s->SetRecvCallback(MakeNullCallback<void, Ptr<Socket>>());
        s->SetSendCallback(MakeNullCallback<void, Ptr<Socket>, uint32_t>());
        s->Close();
        m_conns.erase(s);
    }

    uint64_t m_imsi = 0;
    std::vector<HostAddr> m_hosts;
    std::string m_target;
    uint32_t m_dIn = 0;
    uint32_t m_dOut = 0;
    bool m_persistent = true;
    Time m_firstArrival;
    Time m_lastArrival;
    Ptr<ExponentialRandomVariable> m_interval;
    uint64_t m_arrivals = 0;
    std::vector<Ptr<Socket>> m_hostSocket;
    std::map<Ptr<Socket>, Conn> m_conns;
    static uint64_t s_nextId;
};

uint64_t TaskClient::s_nextId = 0;

std::ofstream g_switch;

/* The UE's RRC switches the split bearer between LTE and NR; the uplink
 * follows (McUePdcp sends uplink over NR while NR is in use). */
void
LogSwitch(std::string to, std::string, uint64_t imsi, uint16_t cellId, uint16_t)
{
    g_switch << Simulator::Now().GetNanoSeconds() << ',' << imsi << ',' << cellId << ',' << to
             << '\n';
}

/* Uplink transport blocks per UE and radio, in 100 ms bins. Both come
 * from the UE's own PHY, so they show which radio carried the uplink.
 * NR: MmWaveUePhy::ReportUplinkTbSize fires at each uplink data slot.
 * LTE: LteUePhy::UlPhyTransmission fires at each uplink grant (the
 * transmission follows a few subframes later). Both include HARQ
 * retransmissions. ns-O-RAN's UlE2RlcStats.txt and UlE2RlcStatsLte.txt
 * cannot be used for this: both receive the same traces. */
std::map<std::tuple<int64_t, uint64_t, std::string>, std::pair<uint64_t, uint64_t>> g_ul;

void
CountUl(uint64_t imsi, const std::string& radio, uint64_t bytes)
{
    int64_t bin = Simulator::Now().GetNanoSeconds() / 100000000;
    auto& c = g_ul[std::make_tuple(bin, imsi, radio)];
    c.first += 1;
    c.second += bytes;
}

void
UlNr(uint64_t imsi, uint64_t tbSize)
{
    CountUl(imsi, "nr", tbSize);
}

void
UlLte(uint64_t imsi, PhyTransmissionStatParameters p)
{
    CountUl(imsi, "lte", p.m_size);
}

void
WriteUl(const std::string& file)
{
    std::ofstream f(file, std::ios::trunc);
    f << "t_start_ns,imsi,radio,tbs,bytes\n";
    for (const auto& [key, c] : g_ul)
    {
        f << std::get<0>(key) * 100000000 << ',' << std::get<1>(key) << ',' << std::get<2>(key)
          << ',' << c.first << ',' << c.second << '\n';
    }
}

} // namespace spike

int
main(int argc, char* argv[])
{
    // ---- Parameters (names are part of the scenario contract, see configs/scenarios/scenario-a.yaml)
    uint32_t ues = 6;                    // UEs attached to the gNB
    double simTime = 10.0;               // s
    double indicationPeriodicity = 0.1;  // s, E2 KPM period = control period T
    bool enableE2FileLogging = true;     // KPMs to CSV files in the working directory
    bool useSemaphores = false;          // lockstep with the Python side (nsoran)
    std::string actionsFileName = "";    // read by the ControlBridge; empty = no control
    double cellRadius = 200.0;           // m, UEs walk inside [0, 2R] x [0, 2R]
    double minSpeed = 2.0;               // m/s
    double maxSpeed = 4.0;               // m/s
    uint32_t udpIntervalUs = 1000;       // 1280 B every 1 ms ~ 10 Mb/s per UE
    bool fixedStartTime = true;          // KPM timestamps in simulated ms
    std::string e2TermIp = "10.0.2.10";  // only used when enableE2FileLogging=false

    // ---- F2 spike parameters; all off by default, so the program is scenario A
    bool edge = false;                   // create the MEC and cloud hosts
    std::string edgeStreams = "auto";    // auto or fixed: see the edge section
    double taskRate = 0;                 // tasks per second per UE (0: no tasks)
    std::string taskTarget = "alternate"; // mec, cloud, alternate or both
    uint32_t taskInBytes = 150528;       // D_in: one 224x224x3 image (mobilenetv2-224)
    uint32_t taskOutBytes = 4000;        // D_out: 1000 float32 scores
    std::string connMode = "persistent"; // persistent or per_task
    std::string returnMode = "internal"; // internal, event or wake
    bool spikeLockstep = false;          // pause for the spike driver (spike.py)
    double mecDelayMs = 1;               // one-way delay PGW <-> MEC host (test value)
    double cloudDelayMs = 20;            // one-way delay PGW <-> cloud host (test value)
    uint32_t tExecMecUs = 20000;         // execution time on the MEC (test value)
    uint32_t tExecCloudUs = 5000;        // execution time in the cloud (test value)
    double firstTask = 1.0;              // s, first possible arrival
    double lastTask = -1;                // s, last possible arrival (-1: simTime - 1)
    uint32_t tcpSegmentSize = 1400;      // bytes; ns-3's default is 536

    CommandLine cmd(__FILE__);
    cmd.AddValue("ues", "Number of UEs attached to the gNB", ues);
    cmd.AddValue("simTime", "Simulated time (s)", simTime);
    cmd.AddValue("indicationPeriodicity", "E2 KPM period, equal to the control period (s)",
                 indicationPeriodicity);
    cmd.AddValue("enableE2FileLogging", "Write KPMs to CSV instead of sending them to a RIC",
                 enableE2FileLogging);
    cmd.AddValue("useSemaphores", "Run in lockstep with an external controller", useSemaphores);
    cmd.AddValue("actionsFileName",
                 "Actions file read by the ControlBridge at every period (empty: no control)",
                 actionsFileName);
    cmd.AddValue("cellRadius", "Half side of the square where UEs walk (m)", cellRadius);
    cmd.AddValue("minSpeed", "Minimum UE speed (m/s)", minSpeed);
    cmd.AddValue("maxSpeed", "Maximum UE speed (m/s)", maxSpeed);
    cmd.AddValue("udpIntervalUs", "Interval between 1280-byte downlink packets (us)",
                 udpIntervalUs);
    cmd.AddValue("fixedStartTime", "KPM timestamps start at 0 instead of wall-clock time",
                 fixedStartTime);
    cmd.AddValue("e2TermIp", "IP of the RIC E2 termination (online mode only)", e2TermIp);
    cmd.AddValue("edge", "F2 spike: create the MEC and cloud hosts", edge);
    cmd.AddValue("taskRate", "F2 spike: tasks per second per UE", taskRate);
    cmd.AddValue("taskTarget", "F2 spike: mec, cloud, alternate or both", taskTarget);
    cmd.AddValue("taskInBytes", "F2 spike: D_in (bytes)", taskInBytes);
    cmd.AddValue("taskOutBytes", "F2 spike: D_out (bytes)", taskOutBytes);
    cmd.AddValue("connMode", "F2 spike: persistent or per_task", connMode);
    cmd.AddValue("returnMode", "F2 spike: internal, event or wake", returnMode);
    cmd.AddValue("spikeLockstep", "F2 spike: pause for the spike driver", spikeLockstep);
    cmd.AddValue("mecDelayMs", "F2 spike: one-way delay to the MEC host (ms)", mecDelayMs);
    cmd.AddValue("cloudDelayMs", "F2 spike: one-way delay to the cloud host (ms)", cloudDelayMs);
    cmd.AddValue("tExecMecUs", "F2 spike: execution time on the MEC (us)", tExecMecUs);
    cmd.AddValue("tExecCloudUs", "F2 spike: execution time in the cloud (us)", tExecCloudUs);
    cmd.AddValue("firstTask", "F2 spike: first possible arrival (s)", firstTask);
    cmd.AddValue("lastTask", "F2 spike: last possible arrival (s, -1: simTime - 1)", lastTask);
    cmd.AddValue("tcpSegmentSize", "F2 spike: TCP segment size (bytes)", tcpSegmentSize);
    cmd.AddValue("edgeStreams",
                 "F2 spike: auto (the edge takes numbers from ns-3's automatic stream "
                 "counter) or fixed (it does not)",
                 edgeStreams);
    cmd.Parse(argc, argv);

    NS_ABORT_MSG_IF(ues == 0, "ues must be >= 1");
    NS_ABORT_MSG_IF(simTime <= 0.2, "simTime must be > 0.2 s");
    NS_ABORT_MSG_IF(minSpeed > maxSpeed, "minSpeed must be <= maxSpeed");
    NS_ABORT_MSG_IF(useSemaphores && actionsFileName.empty(),
                    "useSemaphores needs actionsFileName: the ControlBridge runs the lockstep");
    NS_ABORT_MSG_IF(spikeLockstep && (useSemaphores || !actionsFileName.empty()),
                    "spikeLockstep replaces the ControlBridge: no useSemaphores, no actions");
    NS_ABORT_MSG_IF(returnMode != "internal" && !(edge && spikeLockstep),
                    "returnMode event or wake needs edge and spikeLockstep");
    NS_ABORT_MSG_IF(taskRate > 0 && !edge, "tasks need edge=true");
    NS_ABORT_MSG_IF(connMode != "persistent" && connMode != "per_task", "connMode?");
    if (lastTask < 0)
    {
        lastTask = simTime - 1;
    }

    // ---- E2 / KPM reporting
    Config::SetDefault("ns3::MmWaveHelper::E2ModeLte", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveHelper::E2ModeNr", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveHelper::E2TermIp", StringValue(e2TermIp));
    Config::SetDefault("ns3::MmWaveHelper::E2Periodicity", DoubleValue(indicationPeriodicity));
    Config::SetDefault("ns3::LteEnbNetDevice::E2Periodicity", DoubleValue(indicationPeriodicity));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::E2Periodicity",
                       DoubleValue(indicationPeriodicity));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::EnableDuReport", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::EnableCuUpReport", BooleanValue(true));
    Config::SetDefault("ns3::LteEnbNetDevice::EnableCuUpReport", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::EnableCuCpReport", BooleanValue(true));
    Config::SetDefault("ns3::LteEnbNetDevice::EnableCuCpReport", BooleanValue(true));
    Config::SetDefault("ns3::LteEnbNetDevice::EnableE2FileLogging",
                       BooleanValue(enableE2FileLogging));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::EnableE2FileLogging",
                       BooleanValue(enableE2FileLogging));

    // ---- The eNB's own control path stays off; the ControlBridge replaces it
    Config::SetDefault("ns3::LteEnbNetDevice::UseSemaphores", BooleanValue(false));
    Config::SetDefault("ns3::LteEnbNetDevice::ControlFileName", StringValue(""));

    // ---- Radio
    Config::SetDefault("ns3::MmWaveHelper::UseIdealRrc", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveHelper::HarqEnabled", BooleanValue(true));
    Config::SetDefault("ns3::MmWavePhyMacCommon::Bandwidth", DoubleValue(20e6));
    Config::SetDefault("ns3::MmWavePhyMacCommon::CenterFreq", DoubleValue(3.5e9));
    Config::SetDefault("ns3::LteEnbRrc::SecondaryCellHandoverMode", StringValue("DynamicTtt"));

    Ptr<MmWaveHelper> mmwaveHelper = CreateObject<MmWaveHelper>();
    mmwaveHelper->SetPathlossModelType("ns3::ThreeGppUmiStreetCanyonPropagationLossModel");
    mmwaveHelper->SetChannelConditionModelType("ns3::ThreeGppUmiStreetCanyonChannelConditionModel");
    mmwaveHelper->SetUePhasedArrayModelAttribute("NumColumns", UintegerValue(1));
    mmwaveHelper->SetUePhasedArrayModelAttribute("NumRows", UintegerValue(1));
    mmwaveHelper->SetEnbPhasedArrayModelAttribute("NumColumns", UintegerValue(1));
    mmwaveHelper->SetEnbPhasedArrayModelAttribute("NumRows", UintegerValue(1));

    Ptr<MmWavePointToPointEpcHelper> epcHelper = CreateObject<MmWavePointToPointEpcHelper>();
    mmwaveHelper->SetEpcHelper(epcHelper);

    // ---- Nodes
    NodeContainer lteEnbNodes;
    NodeContainer gnbNodes;
    NodeContainer ueNodes;
    lteEnbNodes.Create(1);
    gnbNodes.Create(1);
    ueNodes.Create(ues);

    // ---- Core network: remote host <-> PGW
    Ptr<Node> pgw = epcHelper->GetPgwNode();
    NodeContainer remoteHostContainer;
    remoteHostContainer.Create(1);
    Ptr<Node> remoteHost = remoteHostContainer.Get(0);
    InternetStackHelper internet;
    internet.Install(remoteHostContainer);

    PointToPointHelper p2ph;
    p2ph.SetDeviceAttribute("DataRate", DataRateValue(DataRate("100Gb/s")));
    p2ph.SetDeviceAttribute("Mtu", UintegerValue(2500));
    p2ph.SetChannelAttribute("Delay", TimeValue(MilliSeconds(10)));
    NetDeviceContainer internetDevices = p2ph.Install(pgw, remoteHost);
    Ipv4AddressHelper ipv4h;
    ipv4h.SetBase("1.0.0.0", "255.0.0.0");
    ipv4h.Assign(internetDevices);
    Ipv4StaticRoutingHelper routing;
    routing.GetStaticRouting(remoteHost->GetObject<Ipv4>())
        ->AddNetworkRouteTo(Ipv4Address("7.0.0.0"), Ipv4Mask("255.0.0.0"), 1);

    // ---- Mobility: both base stations at the centre, UEs random walk around them
    const Vector centre(cellRadius, cellRadius, 3);
    Ptr<ListPositionAllocator> bsPos = CreateObject<ListPositionAllocator>();
    bsPos->Add(centre); // LTE eNB
    bsPos->Add(centre); // NR gNB, co-located
    NodeContainer bsNodes(lteEnbNodes, gnbNodes);
    MobilityHelper bsMobility;
    bsMobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    bsMobility.SetPositionAllocator(bsPos);
    bsMobility.Install(bsNodes);

    Ptr<UniformDiscPositionAllocator> uePos = CreateObject<UniformDiscPositionAllocator>();
    uePos->SetX(centre.x);
    uePos->SetY(centre.y);
    uePos->SetRho(cellRadius);
    std::ostringstream speed;
    speed << "ns3::UniformRandomVariable[Min=" << minSpeed << "|Max=" << maxSpeed << "]";
    MobilityHelper ueMobility;
    ueMobility.SetMobilityModel("ns3::RandomWalk2dMobilityModel",
                                "Bounds",
                                RectangleValue(Rectangle(0, 2 * cellRadius, 0, 2 * cellRadius)),
                                "Speed",
                                StringValue(speed.str()));
    ueMobility.SetPositionAllocator(uePos);
    ueMobility.Install(ueNodes);

    // ---- Devices
    NetDeviceContainer lteEnbDevs = mmwaveHelper->InstallLteEnbDevice(lteEnbNodes);
    NetDeviceContainer gnbDevs = mmwaveHelper->InstallEnbDevice(gnbNodes);
    NetDeviceContainer ueDevs = mmwaveHelper->InstallMcUeDevice(ueNodes);
    if (fixedStartTime)
    {
        PinKpmStartTime(lteEnbDevs, gnbDevs);
    }

    internet.Install(ueNodes);
    Ipv4InterfaceContainer ueIps = epcHelper->AssignUeIpv4Address(ueDevs);
    for (uint32_t u = 0; u < ueNodes.GetN(); ++u)
    {
        routing.GetStaticRouting(ueNodes.Get(u)->GetObject<Ipv4>())
            ->SetDefaultRoute(epcHelper->GetUeDefaultGatewayAddress(), 1);
    }
    mmwaveHelper->AddX2Interface(lteEnbNodes, gnbNodes);
    mmwaveHelper->AttachToClosestEnb(ueDevs, gnbDevs, lteEnbDevs);

    // ---- Traffic: one constant UDP downlink flow per UE
    const uint16_t dlPort = 1234;
    ApplicationContainer sinks;
    ApplicationContainer sources;
    for (uint32_t u = 0; u < ueNodes.GetN(); ++u)
    {
        PacketSinkHelper sink("ns3::UdpSocketFactory",
                              InetSocketAddress(Ipv4Address::GetAny(), dlPort));
        sinks.Add(sink.Install(ueNodes.Get(u)));
        UdpClientHelper client(ueIps.GetAddress(u), dlPort);
        client.SetAttribute("Interval", TimeValue(MicroSeconds(udpIntervalUs)));
        client.SetAttribute("MaxPackets", UintegerValue(UINT32_MAX));
        client.SetAttribute("PacketSize", UintegerValue(1280));
        sources.Add(client.Install(remoteHost));
    }
    sinks.Start(Seconds(0));
    sources.Start(MilliSeconds(100));
    sources.Stop(Seconds(simTime - 0.1));

    // ---- Outcome: what each UE receives, measured at the UE, per period T
    auto recorder = CreateObjectWithAttributes<deltasim::OutcomeRecorder>(
        "Period",
        TimeValue(Seconds(indicationPeriodicity)));
    for (uint32_t u = 0; u < ueNodes.GetN(); ++u)
    {
        recorder->Watch(DynamicCast<McUeNetDevice>(ueDevs.Get(u))->GetImsi(),
                        DynamicCast<PacketSink>(sinks.Get(u)),
                        DynamicCast<UdpClient>(sources.Get(u)));
    }

    // ---- F2 spike: edge hosts and tasks. Created after everything else, so
    // that scenario A's nodes, devices and random streams come first.
    Ptr<spike::Bridge> spikeBridge;
    if (spikeLockstep)
    {
        spikeBridge = Create<spike::Bridge>();
    }
    std::vector<Ptr<spike::TaskServer>> taskServers;
    std::vector<spike::HostAddr> edgeHosts;
    const uint16_t taskPort = 9000;
    if (edge)
    {
        Config::SetDefault("ns3::TcpSocket::SegmentSize", UintegerValue(tcpSegmentSize));
        struct HostSpec
        {
            std::string name;
            double delayMs;
            const char* network;
            Time tExec;
        };

        const std::vector<HostSpec> specs = {
            {"mec", mecDelayMs, "2.0.0.0", MicroSeconds(tExecMecUs)},
            {"cloud", cloudDelayMs, "3.0.0.0", MicroSeconds(tExecCloudUs)}};
        NS_ABORT_MSG_IF(edgeStreams != "auto" && edgeStreams != "fixed",
                        "edgeStreams must be auto or fixed");
        // Every random variable created with no explicit stream takes the
        // next number of ns-3's automatic stream counter, when it is created.
        // The hosts' internet stacks create some (ARP, ICMPv6, ...), so every
        // random variable the scenario creates after them, during the run,
        // gets another stream and draws other numbers. "fixed" builds the
        // hosts with an explicit stream as the default, so the counter does
        // not move, and then gives their random variables streams of their own.
        if (edgeStreams == "fixed")
        {
            Config::SetDefault("ns3::RandomVariableStream::Stream", IntegerValue(1000000));
        }
        NodeContainer hostNodes;
        for (const HostSpec& h : specs)
        {
            Ptr<Node> node = CreateObject<Node>();
            hostNodes.Add(node);
            internet.Install(node);
            PointToPointHelper link;
            link.SetDeviceAttribute("DataRate", DataRateValue(DataRate("10Gb/s")));
            link.SetDeviceAttribute("Mtu", UintegerValue(2500));
            link.SetChannelAttribute("Delay", TimeValue(MicroSeconds(h.delayMs * 1000)));
            NetDeviceContainer devs = link.Install(pgw, node);
            Ipv4AddressHelper addresses;
            addresses.SetBase(h.network, "255.0.0.0");
            Ipv4InterfaceContainer ifs = addresses.Assign(devs);
            routing.GetStaticRouting(node->GetObject<Ipv4>())
                ->AddNetworkRouteTo(Ipv4Address("7.0.0.0"), Ipv4Mask("255.0.0.0"), 1);
            Ptr<spike::TaskServer> server = CreateObject<spike::TaskServer>();
            server->Setup(h.name, taskPort, returnMode, h.tExec, spikeBridge);
            node->AddApplication(server);
            server->SetStartTime(Seconds(0));
            taskServers.push_back(server);
            edgeHosts.push_back({h.name, ifs.GetAddress(1), taskPort});
        }
        if (edgeStreams == "fixed")
        {
            Config::SetDefault("ns3::RandomVariableStream::Stream", IntegerValue(-1));
            internet.AssignStreams(hostNodes, 2000000);
        }
        if (taskRate > 0)
        {
            for (uint32_t u = 0; u < ueNodes.GetN(); ++u)
            {
                Ptr<spike::TaskClient> client = CreateObject<spike::TaskClient>();
                client->Setup(DynamicCast<McUeNetDevice>(ueDevs.Get(u))->GetImsi(),
                              edgeHosts,
                              taskRate,
                              taskTarget,
                              taskInBytes,
                              taskOutBytes,
                              connMode == "persistent",
                              Seconds(firstTask),
                              Seconds(lastTask),
                              1000 + u);
                ueNodes.Get(u)->AddApplication(client);
                client->SetStartTime(Seconds(firstTask / 2));
            }
        }
        for (uint32_t u = 0; u < ueDevs.GetN(); ++u)
        {
            Ptr<McUeNetDevice> mc = DynamicCast<McUeNetDevice>(ueDevs.Get(u));
            mc->GetMmWavePhy()->TraceConnectWithoutContext("ReportUplinkTbSize",
                                                           MakeCallback(&spike::UlNr));
            mc->GetLtePhy()->TraceConnectWithoutContext(
                "UlPhyTransmission",
                MakeBoundCallback(&spike::UlLte, mc->GetImsi()));
        }
        spike::g_switch.open("spike_switch.csv", std::ios::trunc);
        spike::g_switch << "t_ns,imsi,cell_id,to\n";
        Config::Connect("/NodeList/*/DeviceList/*/$ns3::McUeNetDevice/LteUeRrc/SwitchToLte",
                        MakeBoundCallback(&spike::LogSwitch, std::string("lte")));
        Config::Connect("/NodeList/*/DeviceList/*/$ns3::McUeNetDevice/LteUeRrc/SwitchToMmWave",
                        MakeBoundCallback(&spike::LogSwitch, std::string("nr")));
    }
    if (spikeLockstep)
    {
        spikeBridge->Install(
            Seconds(indicationPeriodicity),
            MilliSeconds(5),
            "spike_events.csv",
            "spike_requests.csv",
            "spike_pauses.csv",
            [](uint64_t id, Time at) { spike::TaskServer::Owner(id)->ScheduleReturn(id, at); },
            [](uint64_t id) { spike::TaskServer::Owner(id)->SendNow(id); });
    }

    // ---- Control: lockstep handshake and actions at their own instant
    Ptr<deltasim::ControlBridge> bridge;
    if (!actionsFileName.empty())
    {
        bridge = CreateObjectWithAttributes<deltasim::ControlBridge>(
            "ActionsFile",
            StringValue(actionsFileName),
            "UseSemaphores",
            BooleanValue(useSemaphores));
        bridge->Install(DynamicCast<LteEnbNetDevice>(lteEnbDevs.Get(0)),
                        Seconds(indicationPeriodicity));
    }

    NS_LOG_UNCOND("deltasim-scenario-a: ues=" << ues << " simTime=" << simTime
                                              << " T=" << indicationPeriodicity
                                              << " useSemaphores=" << useSemaphores
                                              << " actionsFileName=" << actionsFileName);

    Simulator::Stop(Seconds(simTime));
    Simulator::Run();
    // How many automatic streams the run took, scenario and edge together
    // (read after the run, so that reading it changes nothing).
    NS_LOG_UNCOND("spike: next automatic stream index " << RngSeedManager::GetNextStreamIndex());
    if (edge)
    {
        spike::WriteTasks("spike_tasks.csv", connMode, returnMode);
        spike::WriteUl("spike_ul.csv");
        spike::g_switch.close();
    }
    if (spikeBridge)
    {
        spikeBridge->Close();
    }
    Simulator::Destroy();
    return 0;
}
