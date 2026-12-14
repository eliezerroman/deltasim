/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_OUTCOME_RECORDER_H
#define DELTASIM_OUTCOME_RECORDER_H

#include "ns3/address.h"
#include "ns3/nstime.h"
#include "ns3/object.h"
#include "ns3/packet-sink.h"
#include "ns3/packet.h"
#include "ns3/udp-client.h"

#include <cstdint>
#include <map>
#include <string>
#include <utility>

namespace ns3
{
namespace deltasim
{

/**
 * \brief Measures what each UE actually receives: the outcome an agent is judged by.
 *
 * ns-O-RAN's own statistics (DlE2PdcpStats.txt, the KPM files) are reset by
 * the eNB and gNB when they build their reports, so their periods follow the
 * reporting schedule, and they are what the agents observe. The recorder is
 * independent of both: it listens to the PacketSink of each UE, reads the
 * sequence number and send time that UdpClient puts in every packet
 * (SeqTsHeader), and counts per control period T:
 *
 *   outcome.csv         t_ms,imsi,rx_packets,rx_bytes,delay_mean_ms,delay_max_ms
 *   outcome_totals.csv  imsi,tx_packets,tx_bytes,rx_packets,rx_bytes
 *
 * A row stamped t_ms covers packets received in (t_ms - T, t_ms], the same
 * convention as the KPM files. Every UE has a row in every period; with no
 * packet received, the delay columns are empty. Delay is one way, from the
 * server's application to the UE's application. Files are written when the
 * simulation is destroyed; the recorder adds no events and draws no random
 * numbers, so it does not change the simulation.
 */
class OutcomeRecorder : public Object
{
  public:
    static TypeId GetTypeId();
    OutcomeRecorder();
    ~OutcomeRecorder() override;

    /**
     * Record one downlink flow.
     * \param imsi the UE that receives it
     * \param sink the PacketSink on the UE
     * \param source the UdpClient on the server that sends to it
     */
    void Watch(uint64_t imsi, Ptr<PacketSink> sink, Ptr<UdpClient> source);

  protected:
    void DoDispose() override;

  private:
    struct Bucket
    {
        uint64_t packets = 0;
        uint64_t bytes = 0;
        int64_t delaySumNs = 0;
        int64_t delayMaxNs = 0;
    };

    static void RxTrace(OutcomeRecorder* self,
                        uint64_t imsi,
                        Ptr<const Packet> packet,
                        const Address& from);
    void Rx(uint64_t imsi, Ptr<const Packet> packet);
    void Finish();

    Time m_period;
    std::string m_outcomeFile;
    std::string m_totalsFile;
    std::map<uint64_t, Ptr<UdpClient>> m_sources;
    std::map<std::pair<int64_t, uint64_t>, Bucket> m_buckets; // (period index, IMSI)
    bool m_finished;
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_OUTCOME_RECORDER_H
