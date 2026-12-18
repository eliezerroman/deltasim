/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "control-bridge.h"

#include "ns3/boolean.h"
#include "ns3/log.h"
#include "ns3/lte-enb-rrc.h"
#include "ns3/simulator.h"
#include "ns3/string.h"

#include <cerrno>
#include <chrono>
#include <cstring>
#include <fcntl.h>
#include <semaphore.h>
#include <sstream>
#include <unistd.h>
#include <vector>

namespace ns3
{
namespace deltasim
{

NS_LOG_COMPONENT_DEFINE("DeltaSimControlBridge");
NS_OBJECT_ENSURE_REGISTERED(ControlBridge);

namespace
{

const char* const APPLIED_HEADER =
    "action_id,imsi,lte_fraction,t_obs_ms,t_dec_ns,t_apply_ns,t_applied_ns,status\n";
const char* const PAUSES_HEADER = "seq,t_ns,reason,events,requests,blocked_us\n";

/* Folder name used in the semaphore names. nsoran names them after the last
 * component of the run folder, and ns-O-RAN reads that folder from path.txt
 * (written by nsoran); do the same, falling back to the working directory. */
std::string
RunFolderName()
{
    std::string path;
    std::ifstream pathFile("path.txt");
    if (!pathFile || !std::getline(pathFile, path) || path.empty())
    {
        std::vector<char> buffer(4096);
        NS_ABORT_MSG_IF(getcwd(buffer.data(), buffer.size()) == nullptr,
                        "ControlBridge: getcwd failed: " << std::strerror(errno));
        path = buffer.data();
    }
    while (path.size() > 1 && path.back() == '/')
    {
        path.pop_back();
    }
    const size_t slash = path.find_last_of('/');
    return slash == std::string::npos ? path : path.substr(slash + 1);
}

std::vector<std::string>
SplitCsv(const std::string& line)
{
    std::vector<std::string> fields;
    std::stringstream stream(line);
    std::string field;
    while (std::getline(stream, field, ','))
    {
        fields.push_back(field);
    }
    return fields;
}

} // namespace

TypeId
ControlBridge::GetTypeId()
{
    static TypeId tid =
        TypeId("ns3::deltasim::ControlBridge")
            .SetParent<Object>()
            .SetGroupName("DeltaSim")
            .AddConstructor<ControlBridge>()
            .AddAttribute("ActionsFile",
                          "File the Python side writes actions to, in the run folder",
                          StringValue("deltasim_actions.csv"),
                          MakeStringAccessor(&ControlBridge::m_actionsFile),
                          MakeStringChecker())
            .AddAttribute("AppliedFile",
                          "File where every action is recorded when applied or dropped",
                          StringValue("applied.csv"),
                          MakeStringAccessor(&ControlBridge::m_appliedFile),
                          MakeStringChecker())
            .AddAttribute("UseSemaphores",
                          "Run the lockstep handshake with the Python side",
                          BooleanValue(false),
                          MakeBooleanAccessor(&ControlBridge::m_useSemaphores),
                          MakeBooleanChecker())
            .AddAttribute("DecisionOffset",
                          "Time after each period boundary k*T at which agents decide. "
                          "5 ms, as in ns-O-RAN, leaves time for the KPM reports of the "
                          "period to reach their files.",
                          TimeValue(MilliSeconds(5)),
                          MakeTimeAccessor(&ControlBridge::m_decisionOffset),
                          MakeTimeChecker(Time(0)))
            .AddAttribute("EdgePauseFile",
                          "Edge only: file written at every pause, before the handshake",
                          StringValue("edge_pause.csv"),
                          MakeStringAccessor(&ControlBridge::m_pauseFile),
                          MakeStringChecker())
            .AddAttribute("EdgeRequestsFile",
                          "Edge only: file the Python side writes requests to during a pause",
                          StringValue("edge_requests.csv"),
                          MakeStringAccessor(&ControlBridge::m_requestsFile),
                          MakeStringChecker())
            .AddAttribute("PausesFile",
                          "Edge only: one line per pause, with the wall time spent in it",
                          StringValue("pauses.csv"),
                          MakeStringAccessor(&ControlBridge::m_pausesFile),
                          MakeStringChecker());
    return tid;
}

ControlBridge::ControlBridge()
    : m_useSemaphores(false),
      m_finished(false),
      m_edge(false),
      m_eventPauseScheduled(false),
      m_seq(0),
      m_lastPause(NanoSeconds(-1))
{
}

ControlBridge::~ControlBridge() = default;

void
ControlBridge::Install(Ptr<LteEnbNetDevice> enb, Time period)
{
    NS_ABORT_MSG_IF(enb == nullptr, "ControlBridge: no eNB");
    NS_ABORT_MSG_IF(!period.IsStrictlyPositive(), "ControlBridge: period must be > 0");

    StringValue enbControlFile;
    BooleanValue enbSemaphores;
    enb->GetAttribute("ControlFileName", enbControlFile);
    enb->GetAttribute("UseSemaphores", enbSemaphores);
    NS_ABORT_MSG_IF(!enbControlFile.Get().empty() || enbSemaphores.Get(),
                    "ControlBridge: turn off the eNB's own control path "
                    "(LteEnbNetDevice::ControlFileName empty, UseSemaphores false)");

    m_enb = enb;
    m_period = period;

    m_applied.open(m_appliedFile, std::ios::out | std::ios::trunc);
    NS_ABORT_MSG_IF(!m_applied, "ControlBridge: cannot write " << m_appliedFile);
    m_applied << APPLIED_HEADER << std::flush;

    if (m_useSemaphores)
    {
        const std::string folder = RunFolderName();
        m_metricsSemaphore = "/sem_metrics_" + folder;
        m_controlSemaphore = "/sem_control_" + folder;
        // nsoran creates both before it starts ns-3; fail early with names if not.
        for (const std::string& name : {m_metricsSemaphore, m_controlSemaphore})
        {
            sem_t* sem = sem_open(name.c_str(), 0);
            NS_ABORT_MSG_IF(sem == SEM_FAILED,
                            "ControlBridge: semaphore " << name << " does not exist ("
                                                        << std::strerror(errno)
                                                        << "); is the Python side running?");
            sem_close(sem);
        }
    }

    if (m_edge)
    {
        m_pauses.open(m_pausesFile, std::ios::out | std::ios::trunc);
        NS_ABORT_MSG_IF(!m_pauses, "ControlBridge: cannot write " << m_pausesFile);
        m_pauses << PAUSES_HEADER << std::flush;
        std::ofstream requests(m_requestsFile, std::ios::out | std::ios::trunc);
        NS_ABORT_MSG_IF(!requests, "ControlBridge: cannot write " << m_requestsFile);
        m_nextGrid = m_period + m_decisionOffset;
    }

    Simulator::Schedule(m_period + m_decisionOffset, &ControlBridge::DecisionPoint, this);
    Simulator::ScheduleDestroy(&ControlBridge::Finish, this);
    NS_LOG_INFO("ControlBridge installed: T=" << m_period.As(Time::MS) << ", decisions at k*T+"
                                              << m_decisionOffset.As(Time::MS)
                                              << ", lockstep=" << m_useSemaphores
                                              << ", edge=" << m_edge);
}

void
ControlBridge::EnableEdge(SendFn send, ReturnFn ret)
{
    NS_ABORT_MSG_IF(m_enb != nullptr, "ControlBridge: call EnableEdge before Install");
    NS_ABORT_MSG_IF(!send || !ret, "ControlBridge: EnableEdge needs both functions");
    m_edge = true;
    m_send = std::move(send);
    m_return = std::move(ret);
}

void
ControlBridge::DecisionPoint()
{
    if (m_edge)
    {
        m_nextGrid = Simulator::Now() + m_period;
        Pause("grid");
    }
    else
    {
        // Exactly what the bridge did before F2.
        if (m_useSemaphores)
        {
            Handshake();
        }
        ReadActions();
    }
    Simulator::Schedule(m_period, &ControlBridge::DecisionPoint, this);
}

void
ControlBridge::Notify(const std::string& event)
{
    NS_ABORT_MSG_IF(!m_edge, "ControlBridge: edge event with the edge off: " << event);
    m_events.push_back(event);
    if (!m_eventPauseScheduled)
    {
        // After the other events of this instant: they share the pause.
        m_eventPauseScheduled = true;
        Simulator::ScheduleNow(&ControlBridge::EventPause, this);
    }
}

void
ControlBridge::EventPause()
{
    m_eventPauseScheduled = false;
    if (m_events.empty())
    {
        return; // another pause at this instant took them
    }
    if (Simulator::Now() == m_nextGrid)
    {
        return; // the grid pause of this instant, still to come, takes them
    }
    Pause("event");
}

void
ControlBridge::WakePause()
{
    const Time now = Simulator::Now();
    if (now == m_nextGrid || now == m_lastPause)
    {
        return; // a pause at this instant, before or after, already gives Python control
    }
    Pause("wake");
}

void
ControlBridge::Pause(const std::string& reason)
{
    const Time now = Simulator::Now();
    ++m_seq;
    {
        std::ofstream pause(m_pauseFile, std::ios::out | std::ios::trunc);
        NS_ABORT_MSG_IF(!pause, "ControlBridge: cannot write " << m_pauseFile);
        pause << "pause," << m_seq << ',' << now.GetNanoSeconds() << ',' << reason << '\n';
        for (const std::string& e : m_events)
        {
            pause << e << '\n';
        }
    }
    const size_t nEvents = m_events.size();
    m_events.clear();
    m_lastPause = now;

    const auto t0 = std::chrono::steady_clock::now();
    if (m_useSemaphores)
    {
        Handshake();
    }
    const auto blockedUs = std::chrono::duration_cast<std::chrono::microseconds>(
                               std::chrono::steady_clock::now() - t0)
                               .count();
    if (reason == "grid")
    {
        ReadActions();
    }
    const size_t nRequests = ReadRequests();
    m_pauses << m_seq << ',' << now.GetNanoSeconds() << ',' << reason << ',' << nEvents << ','
             << nRequests << ',' << blockedUs << '\n'
             << std::flush;
}

size_t
ControlBridge::ReadRequests()
{
    std::ifstream in(m_requestsFile);
    if (!in)
    {
        return 0;
    }
    const Time now = Simulator::Now();
    size_t n = 0;
    std::string line;
    while (std::getline(in, line))
    {
        if (line.empty())
        {
            continue;
        }
        const std::vector<std::string> f = SplitCsv(line);
        ++n;
        try
        {
            if (f.size() == 7 && f[0] == "send")
            {
                const int64_t t = std::stoll(f[6]);
                const unsigned long long dIn = std::stoull(f[4]);
                const unsigned long long dOut = std::stoull(f[5]);
                NS_ABORT_MSG_IF(t < now.GetNanoSeconds(),
                                "ControlBridge: send in the past: '" << line << "'");
                NS_ABORT_MSG_IF(dIn > UINT32_MAX || dOut > UINT32_MAX,
                                "ControlBridge: d_in and d_out must fit 32 bits: '" << line
                                                                                    << "'");
                m_send(std::stoull(f[1]),
                       std::stoull(f[2]),
                       f[3],
                       static_cast<uint32_t>(dIn),
                       static_cast<uint32_t>(dOut),
                       NanoSeconds(t));
            }
            else if (f.size() == 3 && f[0] == "return")
            {
                const int64_t t = std::stoll(f[2]);
                NS_ABORT_MSG_IF(t < now.GetNanoSeconds(),
                                "ControlBridge: return in the past: '" << line << "'");
                m_return(std::stoull(f[1]), NanoSeconds(t));
            }
            else if (f.size() == 2 && f[0] == "wake")
            {
                const int64_t t = std::stoll(f[1]);
                NS_ABORT_MSG_IF(t <= now.GetNanoSeconds(),
                                "ControlBridge: wake not in the future: '" << line << "'");
                Simulator::Schedule(NanoSeconds(t) - now, &ControlBridge::WakePause, this);
            }
            else
            {
                NS_FATAL_ERROR("ControlBridge: bad request '" << line << "' in "
                                                              << m_requestsFile);
            }
        }
        catch (const std::logic_error&)
        {
            NS_FATAL_ERROR("ControlBridge: cannot parse '" << line << "' in " << m_requestsFile);
        }
    }
    in.close();
    std::ofstream truncate(m_requestsFile, std::ios::out | std::ios::trunc);
    return n;
}

void
ControlBridge::Handshake()
{
    sem_t* metrics = sem_open(m_metricsSemaphore.c_str(), 0);
    NS_ABORT_MSG_IF(metrics == SEM_FAILED,
                    "ControlBridge: cannot open " << m_metricsSemaphore << ": "
                                                  << std::strerror(errno));
    NS_ABORT_MSG_IF(sem_post(metrics) == -1,
                    "ControlBridge: sem_post " << m_metricsSemaphore << ": "
                                               << std::strerror(errno));
    sem_close(metrics);

    sem_t* control = sem_open(m_controlSemaphore.c_str(), 0);
    NS_ABORT_MSG_IF(control == SEM_FAILED,
                    "ControlBridge: cannot open " << m_controlSemaphore << ": "
                                                  << std::strerror(errno));
    int rc;
    do
    {
        rc = sem_wait(control); // ns-3 is paused here while the agents decide
    } while (rc == -1 && errno == EINTR);
    NS_ABORT_MSG_IF(rc == -1,
                    "ControlBridge: sem_wait " << m_controlSemaphore << ": "
                                               << std::strerror(errno));
    sem_close(control);
}

void
ControlBridge::ReadActions()
{
    std::ifstream in(m_actionsFile);
    if (!in)
    {
        return; // nothing written yet
    }
    const Time tDec = Simulator::Now();
    std::string line;
    while (std::getline(in, line))
    {
        if (line.empty())
        {
            continue;
        }
        const std::vector<std::string> f = SplitCsv(line);
        NS_ABORT_MSG_IF(f.size() != 5,
                        "ControlBridge: expected t_obs_ms,action_id,imsi,lte_fraction,delay_ns "
                        "in " << m_actionsFile << ", got '" << line << "'");
        PendingAction a{};
        int64_t delayNs = 0;
        try
        {
            a.tObsMs = std::stoll(f[0]);
            a.id = std::stoull(f[1]);
            a.imsi = std::stoull(f[2]);
            a.lteFraction = std::stod(f[3]);
            delayNs = std::stoll(f[4]);
        }
        catch (const std::exception&)
        {
            NS_FATAL_ERROR("ControlBridge: cannot parse '" << line << "' in " << m_actionsFile);
        }
        NS_ABORT_MSG_IF(a.lteFraction < 0 || a.lteFraction > 1,
                        "ControlBridge: lte_fraction must be in [0, 1]: '" << line << "'");
        NS_ABORT_MSG_IF(delayNs < 0, "ControlBridge: delay_ns must be >= 0: '" << line << "'");
        NS_ABORT_MSG_IF(m_pending.count(a.id), "ControlBridge: duplicate action_id " << a.id);

        a.tDec = tDec;
        a.tApply = tDec + NanoSeconds(delayNs);
        a.event = Simulator::Schedule(NanoSeconds(delayNs), &ControlBridge::Apply, this, a.id);
        m_pending.emplace(a.id, a);
        NS_LOG_INFO("action " << a.id << " imsi " << a.imsi << " lte_fraction "
                              << a.lteFraction << " due at " << a.tApply.As(Time::MS));
    }
    in.close();
    std::ofstream truncate(m_actionsFile, std::ios::out | std::ios::trunc);
}

void
ControlBridge::Apply(uint64_t id)
{
    auto it = m_pending.find(id);
    NS_ASSERT(it != m_pending.end());
    const PendingAction a = it->second;
    m_pending.erase(it);

    const std::string now = std::to_string(Simulator::Now().GetNanoSeconds());
    Ptr<LteEnbRrc> rrc = m_enb->GetRrc();
    const uint16_t rnti = rrc->GetRntiFromImsi(a.imsi);
    if (rnti == 0 || !rrc->HasUeManager(rnti))
    {
        Record(a, now, "unknown_ue");
        return;
    }
    m_enb->SetUeQoS(rnti, a.lteFraction);
    Record(a, now, "applied");
}

void
ControlBridge::Record(const PendingAction& a,
                      const std::string& tApplied,
                      const std::string& status)
{
    std::ostringstream fraction;
    fraction.precision(15);
    fraction << a.lteFraction;
    m_applied << a.id << ',' << a.imsi << ',' << fraction.str() << ',' << a.tObsMs << ','
              << a.tDec.GetNanoSeconds() << ',' << a.tApply.GetNanoSeconds() << ',' << tApplied
              << ',' << status << '\n'
              << std::flush;
}

void
ControlBridge::Finish()
{
    if (m_finished)
    {
        return;
    }
    m_finished = true;
    // Actions due after the end of the episode are recorded, not silently lost.
    for (auto& [id, a] : m_pending)
    {
        Simulator::Cancel(a.event);
        Record(a, "", "episode_ended");
    }
    m_pending.clear();
    if (m_applied.is_open())
    {
        m_applied.close();
    }
    if (m_pauses.is_open())
    {
        m_pauses.close();
    }
}

void
ControlBridge::DoDispose()
{
    Finish();
    m_enb = nullptr;
    m_send = nullptr;
    m_return = nullptr;
    Object::DoDispose();
}

} // namespace deltasim
} // namespace ns3
