/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "outcome-recorder.h"

#include "ns3/log.h"
#include "ns3/seq-ts-header.h"
#include "ns3/simulator.h"
#include "ns3/string.h"
#include "ns3/uinteger.h"

#include <algorithm>
#include <fstream>
#include <iomanip>

namespace ns3
{
namespace deltasim
{

NS_LOG_COMPONENT_DEFINE("DeltaSimOutcomeRecorder");
NS_OBJECT_ENSURE_REGISTERED(OutcomeRecorder);

TypeId
OutcomeRecorder::GetTypeId()
{
    static TypeId tid =
        TypeId("ns3::deltasim::OutcomeRecorder")
            .SetParent<Object>()
            .SetGroupName("DeltaSim")
            .AddConstructor<OutcomeRecorder>()
            .AddAttribute("Period",
                          "Length of each row's period; the control period T",
                          TimeValue(MilliSeconds(100)),
                          MakeTimeAccessor(&OutcomeRecorder::m_period),
                          MakeTimeChecker(NanoSeconds(1)))
            .AddAttribute("OutcomeFile",
                          "Per-period, per-UE file, in the run folder",
                          StringValue("outcome.csv"),
                          MakeStringAccessor(&OutcomeRecorder::m_outcomeFile),
                          MakeStringChecker())
            .AddAttribute("TotalsFile",
                          "Per-UE totals over the episode, in the run folder",
                          StringValue("outcome_totals.csv"),
                          MakeStringAccessor(&OutcomeRecorder::m_totalsFile),
                          MakeStringChecker());
    return tid;
}

OutcomeRecorder::OutcomeRecorder()
    : m_finished(false)
{
}

OutcomeRecorder::~OutcomeRecorder() = default;

void
OutcomeRecorder::Watch(uint64_t imsi, Ptr<PacketSink> sink, Ptr<UdpClient> source)
{
    NS_ABORT_MSG_IF(sink == nullptr || source == nullptr, "OutcomeRecorder: no sink or source");
    NS_ABORT_MSG_IF(m_sources.count(imsi) != 0, "OutcomeRecorder: IMSI " << imsi << " twice");
    if (m_sources.empty())
    {
        Simulator::ScheduleDestroy(&OutcomeRecorder::Finish, this);
    }
    m_sources[imsi] = source;
    sink->TraceConnectWithoutContext("Rx",
                                     MakeBoundCallback(&OutcomeRecorder::RxTrace, this, imsi));
}

void
OutcomeRecorder::RxTrace(OutcomeRecorder* self,
                         uint64_t imsi,
                         Ptr<const Packet> packet,
                         const Address& /* from */)
{
    self->Rx(imsi, packet);
}

void
OutcomeRecorder::Rx(uint64_t imsi, Ptr<const Packet> packet)
{
    SeqTsHeader header;
    NS_ABORT_MSG_IF(packet->GetSize() < header.GetSerializedSize(),
                    "OutcomeRecorder: packet without SeqTsHeader; is the source a UdpClient?");
    packet->PeekHeader(header);
    const Time now = Simulator::Now();
    const int64_t delayNs = (now - header.GetTs()).GetNanoSeconds();
    // Period k covers (k*T - T, k*T]: round up, as the KPM timestamps do.
    const int64_t periodNs = m_period.GetNanoSeconds();
    const int64_t k = (now.GetNanoSeconds() + periodNs - 1) / periodNs;

    Bucket& b = m_buckets[{k, imsi}];
    b.packets += 1;
    b.bytes += packet->GetSize();
    b.delaySumNs += delayNs;
    b.delayMaxNs = std::max(b.delayMaxNs, delayNs);
}

void
OutcomeRecorder::Finish()
{
    if (m_finished || m_sources.empty())
    {
        return;
    }
    m_finished = true;

    const int64_t periodNs = m_period.GetNanoSeconds();
    const int64_t lastPeriod = (Simulator::Now().GetNanoSeconds() + periodNs - 1) / periodNs;
    std::map<uint64_t, Bucket> totals;

    std::ofstream out(m_outcomeFile, std::ios::out | std::ios::trunc);
    NS_ABORT_MSG_IF(!out, "OutcomeRecorder: cannot write " << m_outcomeFile);
    out << "t_ms,imsi,rx_packets,rx_bytes,delay_mean_ms,delay_max_ms\n" << std::fixed;
    for (int64_t k = 1; k <= lastPeriod; ++k)
    {
        for (const auto& [imsi, source] : m_sources)
        {
            out << (k * periodNs) / 1000000 << ',' << imsi << ',';
            auto it = m_buckets.find({k, imsi});
            if (it == m_buckets.end())
            {
                out << "0,0,,\n";
                continue;
            }
            const Bucket& b = it->second;
            totals[imsi].packets += b.packets;
            totals[imsi].bytes += b.bytes;
            out << b.packets << ',' << b.bytes << ',' << std::setprecision(6)
                << static_cast<double>(b.delaySumNs) / static_cast<double>(b.packets) / 1e6
                << ',' << static_cast<double>(b.delayMaxNs) / 1e6 << '\n';
        }
    }
    out.close();

    std::ofstream tot(m_totalsFile, std::ios::out | std::ios::trunc);
    NS_ABORT_MSG_IF(!tot, "OutcomeRecorder: cannot write " << m_totalsFile);
    tot << "imsi,tx_packets,tx_bytes,rx_packets,rx_bytes\n";
    for (const auto& [imsi, source] : m_sources)
    {
        UintegerValue size;
        source->GetAttribute("PacketSize", size);
        const uint64_t txBytes = source->GetTotalTx();
        tot << imsi << ',' << (size.Get() > 0 ? txBytes / size.Get() : 0) << ',' << txBytes << ','
            << totals[imsi].packets << ',' << totals[imsi].bytes << '\n';
    }
}

void
OutcomeRecorder::DoDispose()
{
    Finish();
    m_sources.clear();
    m_buckets.clear();
    Object::DoDispose();
}

} // namespace deltasim
} // namespace ns3
