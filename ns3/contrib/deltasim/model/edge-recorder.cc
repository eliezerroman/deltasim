/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "edge-recorder.h"

#include "ns3/abort.h"
#include "ns3/callback.h"
#include "ns3/log.h"
#include "ns3/lte-spectrum-phy.h"
#include "ns3/lte-ue-phy.h"
#include "ns3/mmwave-ue-phy.h"
#include "ns3/simulator.h"

namespace ns3
{
namespace deltasim
{

NS_LOG_COMPONENT_DEFINE("DeltaSimEdgeRecorder");
NS_OBJECT_ENSURE_REGISTERED(EdgeRecorder);

namespace
{

const char* const HEADER =
    "task_id,direction,imsi,host,bytes,t_start_ns,t_end_ns,nr_tb_bytes,lte_tb_bytes,status\n";

const char*
DirectionName(EdgeRecorder::Direction dir)
{
    return dir == EdgeRecorder::UP ? "up" : "down";
}

} // namespace

TypeId
EdgeRecorder::GetTypeId()
{
    static TypeId tid = TypeId("ns3::deltasim::EdgeRecorder")
                            .SetParent<Object>()
                            .SetGroupName("DeltaSim")
                            .AddConstructor<EdgeRecorder>();
    return tid;
}

EdgeRecorder::EdgeRecorder()
    : m_finished(false)
{
}

EdgeRecorder::~EdgeRecorder() = default;

void
EdgeRecorder::Open(const std::string& file)
{
    m_out.open(file, std::ios::out | std::ios::trunc);
    NS_ABORT_MSG_IF(!m_out, "EdgeRecorder: cannot write " << file);
    m_out << HEADER << std::flush;
    Simulator::ScheduleDestroy(&EdgeRecorder::Finish, this);
}

void
EdgeRecorder::Watch(Ptr<mmwave::McUeNetDevice> ue)
{
    const uint64_t imsi = ue->GetImsi();
    m_tb[imsi] = Counters{};
    ue->GetMmWavePhy()->TraceConnectWithoutContext("ReportUplinkTbSize",
                                                   MakeBoundCallback(&EdgeRecorder::NrUp, this));
    ue->GetMmWavePhy()->TraceConnectWithoutContext("ReportDownlinkTbSize",
                                                   MakeBoundCallback(&EdgeRecorder::NrDown, this));
    ue->GetLtePhy()->TraceConnectWithoutContext(
        "UlPhyTransmission",
        MakeBoundCallback(&EdgeRecorder::LteUp, this, imsi));
    ue->GetLtePhy()->GetDlSpectrumPhy()->TraceConnectWithoutContext(
        "DlPhyReception",
        MakeBoundCallback(&EdgeRecorder::LteDown, this, imsi));
}

void
EdgeRecorder::NrUp(EdgeRecorder* self, uint64_t imsi, uint64_t tbBytes)
{
    self->m_tb[imsi][UP][NR] += tbBytes;
}

void
EdgeRecorder::NrDown(EdgeRecorder* self, uint64_t imsi, uint64_t tbBytes)
{
    self->m_tb[imsi][DOWN][NR] += tbBytes;
}

void
EdgeRecorder::LteUp(EdgeRecorder* self, uint64_t imsi, PhyTransmissionStatParameters p)
{
    self->m_tb[imsi][UP][LTE] += p.m_size;
}

void
EdgeRecorder::LteDown(EdgeRecorder* self, uint64_t imsi, PhyReceptionStatParameters p)
{
    self->m_tb[imsi][DOWN][LTE] += p.m_size;
}

void
EdgeRecorder::Start(uint64_t taskId,
                    Direction dir,
                    uint64_t imsi,
                    const std::string& host,
                    uint64_t bytes)
{
    auto key = std::make_pair(taskId, static_cast<int>(dir));
    NS_ABORT_MSG_IF(m_open.count(key),
                    "EdgeRecorder: task " << taskId << " " << DirectionName(dir) << " started twice");
    const Counters& c = m_tb[imsi];
    m_open.emplace(key,
                   Open_{imsi,
                         host,
                         bytes,
                         Simulator::Now().GetNanoSeconds(),
                         {c[dir][NR], c[dir][LTE]}});
    if (dir == UP)
    {
        m_taskImsi[taskId] = imsi;
    }
}

void
EdgeRecorder::End(uint64_t taskId, Direction dir)
{
    auto it = m_open.find(std::make_pair(taskId, static_cast<int>(dir)));
    NS_ABORT_MSG_IF(it == m_open.end(),
                    "EdgeRecorder: task " << taskId << " " << DirectionName(dir)
                                          << " ended without starting");
    Write(taskId, dir, it->second, std::to_string(Simulator::Now().GetNanoSeconds()), "ok");
    m_open.erase(it);
}

uint64_t
EdgeRecorder::ImsiOf(uint64_t taskId) const
{
    auto it = m_taskImsi.find(taskId);
    NS_ABORT_MSG_IF(it == m_taskImsi.end(), "EdgeRecorder: unknown task " << taskId);
    return it->second;
}

void
EdgeRecorder::Write(uint64_t taskId,
                    Direction dir,
                    const Open_& t,
                    const std::string& tEnd,
                    const std::string& status)
{
    const Counters& c = m_tb[t.imsi];
    m_out << taskId << ',' << DirectionName(dir) << ',' << t.imsi << ',' << t.host << ','
          << t.bytes << ',' << t.tStart << ',' << tEnd << ',' << c[dir][NR] - t.tbAtStart[NR]
          << ',' << c[dir][LTE] - t.tbAtStart[LTE] << ',' << status << '\n';
}

void
EdgeRecorder::Finish()
{
    if (m_finished)
    {
        return;
    }
    m_finished = true;
    for (const auto& [key, t] : m_open) // ordered by (task id, direction)
    {
        Write(key.first, static_cast<Direction>(key.second), t, "", "unfinished");
    }
    m_open.clear();
    if (m_out.is_open())
    {
        m_out.close();
    }
}

void
EdgeRecorder::DoDispose()
{
    Finish();
    Object::DoDispose();
}

} // namespace deltasim
} // namespace ns3
