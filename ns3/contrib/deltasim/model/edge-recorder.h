/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_EDGE_RECORDER_H
#define DELTASIM_EDGE_RECORDER_H

#include "ns3/lte-common.h"
#include "ns3/mc-ue-net-device.h"
#include "ns3/nstime.h"
#include "ns3/object.h"

#include <array>
#include <cstdint>
#include <fstream>
#include <map>
#include <string>
#include <utility>

namespace ns3
{
namespace deltasim
{

/**
 * \brief Writes edge_transfers.csv: one row per task transfer, with the
 *        bytes each radio carried for the UE while it lasted.
 *
 * The edge's applications call Start when a transfer's bytes are written to
 * the socket and End when its last byte reaches the other side. The row is
 * written at End:
 *
 *   task_id,direction,imsi,host,bytes,t_start_ns,t_end_ns,nr_tb_bytes,lte_tb_bytes,status
 *
 * nr_tb_bytes and lte_tb_bytes are the transport-block bytes the UE's PHY
 * sent (direction up) or received (down) on each radio between t_start and
 * t_end. They say how the transfer was split between the radios; they also
 * count the UE's other traffic in that interval (scenario A's UDP flow on
 * the downlink, TCP ACKs on the uplink) and HARQ retransmissions.
 *
 * The four traces are read at the UE's own PHY, as the F2 spike found
 * necessary: ns-O-RAN's two uplink E2 RLC files get the same traces and
 * cannot tell the radios apart.
 *   NR  up    MmWaveUePhy::ReportUplinkTbSize     (imsi, TB size)
 *   NR  down  MmWaveUePhy::ReportDownlinkTbSize   (imsi, TB size)
 *   LTE up    LteUePhy::UlPhyTransmission         (PhyTransmissionStatParameters)
 *   LTE down  LteSpectrumPhy::DlPhyReception      (PhyReceptionStatParameters; its
 *             m_imsi is 0 at the UE, so the IMSI is bound when connecting)
 * The traces only add to counters: they schedule nothing and draw no random
 * number, so they cannot change the simulation.
 *
 * Transfers still running when the episode ends get a row with an empty
 * t_end_ns and status "unfinished".
 */
class EdgeRecorder : public Object
{
  public:
    enum Direction
    {
        UP = 0,
        DOWN = 1
    };

    static TypeId GetTypeId();
    EdgeRecorder();
    ~EdgeRecorder() override;

    /// Open the output file. Call once, before the simulation runs.
    void Open(const std::string& file);
    /// Count the radio bytes of this UE.
    void Watch(Ptr<mmwave::McUeNetDevice> ue);
    /// A transfer's bytes are written to its socket now.
    void Start(uint64_t taskId,
               Direction dir,
               uint64_t imsi,
               const std::string& host,
               uint64_t bytes);
    /// A transfer's last byte reached the other side now.
    void End(uint64_t taskId, Direction dir);
    /// The IMSI of a task whose upload has started.
    uint64_t ImsiOf(uint64_t taskId) const;

  protected:
    void DoDispose() override;

  private:
    enum Radio
    {
        NR = 0,
        LTE = 1
    };

    using Counters = std::array<std::array<uint64_t, 2>, 2>; // [direction][radio]

    struct Open_
    {
        uint64_t imsi;
        std::string host;
        uint64_t bytes;
        int64_t tStart;
        std::array<uint64_t, 2> tbAtStart; // [radio]
    };

    static void NrUp(EdgeRecorder* self, uint64_t imsi, uint64_t tbBytes);
    static void NrDown(EdgeRecorder* self, uint64_t imsi, uint64_t tbBytes);
    static void LteUp(EdgeRecorder* self, uint64_t imsi, PhyTransmissionStatParameters p);
    static void LteDown(EdgeRecorder* self, uint64_t imsi, PhyReceptionStatParameters p);

    void Write(uint64_t taskId, Direction dir, const Open_& t, const std::string& tEnd,
               const std::string& status);
    void Finish();

    std::map<uint64_t, Counters> m_tb; // imsi -> cumulative TB bytes
    std::map<std::pair<uint64_t, int>, Open_> m_open;
    std::map<uint64_t, uint64_t> m_taskImsi;
    std::ofstream m_out;
    bool m_finished;
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_EDGE_RECORDER_H
