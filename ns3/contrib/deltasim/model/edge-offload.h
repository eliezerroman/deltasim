/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_EDGE_OFFLOAD_H
#define DELTASIM_EDGE_OFFLOAD_H

#include "control-bridge.h"
#include "edge-hosts.h"
#include "edge-recorder.h"
#include "task-offload-app.h"
#include "task-server.h"

#include "ns3/net-device-container.h"
#include "ns3/node-container.h"
#include "ns3/nstime.h"
#include "ns3/object.h"

#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace ns3
{
namespace deltasim
{

/**
 * \brief The edge of one scenario: hosts, their task servers, one
 *        TaskOffloadApp per UE and the EdgeRecorder (ADR-0002).
 *
 * Install builds all of it and connects it to the ControlBridge: the
 * applications report their events to the bridge, and the bridge hands
 * Python's "send" and "return" requests to Send and Return here. Requests
 * that no correct Python side would write stop the program with a message.
 *
 * TCP on the edge's sockets (and only there; scenario A has no other TCP):
 * ns-3's defaults (Cubic, SACK, initial window of 10 segments, delayed ACK
 * every 2 segments) except SegmentSize, 1400 bytes as in the F2 spike
 * (ns-3's default is 536), MinRto and DataRetries, see the attributes.
 */
class EdgeOffload : public Object
{
  public:
    static TypeId GetTypeId();
    EdgeOffload();
    ~EdgeOffload() override;

    /**
     * Create the edge. Call after the scenario has created everything else,
     * and before ControlBridge::Install.
     * \param pgw the PGW node the hosts hang from
     * \param ueDevs the UEs' McUeNetDevices, one TaskOffloadApp each
     * \param bridge the ControlBridge that runs the pauses
     */
    void Install(Ptr<Node> pgw, const NetDeviceContainer& ueDevs, Ptr<ControlBridge> bridge);

    /// Python's "send": UE \p imsi sends a task to \p host at \p at.
    void Send(uint64_t taskId,
              uint64_t imsi,
              const std::string& host,
              uint32_t dIn,
              uint32_t dOut,
              Time at);
    /// Python's "return": the host sends the task's result at \p at.
    void Return(uint64_t taskId, Time at);

  protected:
    void DoDispose() override;

  private:
    std::string m_hosts;
    Time m_connectAt;
    Time m_tcpMinRto;
    uint32_t m_tcpDataRetries;
    uint32_t m_segmentSize;
    uint16_t m_port;
    std::string m_transfersFile;

    Ptr<EdgeRecorder> m_recorder;
    std::map<std::string, Ptr<TaskServer>> m_servers;
    std::map<uint64_t, Ptr<TaskOffloadApp>> m_apps; // by IMSI
    std::map<uint64_t, std::string> m_taskHost;
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_EDGE_OFFLOAD_H
