/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_TASK_OFFLOAD_APP_H
#define DELTASIM_TASK_OFFLOAD_APP_H

#include "edge-recorder.h"
#include "task-wire.h"

#include "ns3/application.h"
#include "ns3/ipv4-address.h"
#include "ns3/nstime.h"
#include "ns3/socket.h"

#include <cstdint>
#include <functional>
#include <map>
#include <string>
#include <vector>

namespace ns3
{
namespace deltasim
{

/// Where a UE reaches one edge host.
struct EdgeHostAddress
{
    std::string name;
    Ipv4Address address;
    uint16_t port;
};

/// Called with one event line for the ControlBridge, e.g. "result_end,7,705000000".
using EdgeNotify = std::function<void(const std::string& event)>;

/**
 * \brief A UE's end of task offloading (ADR-0002, decision 6).
 *
 * When the application starts (its start time is the edge's ConnectAt), it
 * opens one TCP connection to every host and keeps it for the whole
 * episode. Send writes a task (header, then D_in bytes) on the connection to
 * its host; tasks to the same host queue behind each other, as on any TCP
 * connection. When the last byte of a result arrives, the application tells
 * the ControlBridge ("result_end") and the EdgeRecorder.
 *
 * It draws no random number: what to send and when comes from Python
 * through the ControlBridge. Sockets are kept by Ptr for the whole run and
 * never closed inside their own callbacks (the F2 spike saw a crash in
 * ns-3's TCP otherwise).
 */
class TaskOffloadApp : public Application
{
  public:
    static TypeId GetTypeId();
    TaskOffloadApp();
    ~TaskOffloadApp() override;

    /**
     * \param imsi the UE
     * \param hosts the edge hosts, one connection each
     * \param recorder writes edge_transfers.csv
     * \param notify passes events to the ControlBridge
     * \param segmentSize TCP segment size of the connections (bytes)
     * \param minRto TCP minimum retransmission timeout of the connections
     * \param dataRetries TCP retransmission timeouts in a row after which a
     *        connection gives up
     */
    void Setup(uint64_t imsi,
               const std::vector<EdgeHostAddress>& hosts,
               Ptr<EdgeRecorder> recorder,
               EdgeNotify notify,
               uint32_t segmentSize,
               Time minRto,
               uint32_t dataRetries);

    /// Write a task on the connection to \p host now.
    void Send(uint64_t taskId, const std::string& host, uint32_t dIn, uint32_t dOut);

  protected:
    void DoDispose() override;

  private:
    struct Conn
    {
        Ptr<Socket> socket;
        RecordParser parser{RESULT_HEADER_BYTES, 8};
        SendQueue out;
        bool connected = false;
    };

    void StartApplication() override;
    void StopApplication() override;
    void Connected(Ptr<Socket> s);
    void ConnectFailed(Ptr<Socket> s);
    void Lost(Ptr<Socket> s);
    void TxSpace(Ptr<Socket> s, uint32_t available);
    void Recv(Ptr<Socket> s);
    Conn& ConnOf(Ptr<Socket> s);

    uint64_t m_imsi;
    std::vector<EdgeHostAddress> m_hosts;
    std::map<std::string, size_t> m_hostIndex;
    Ptr<EdgeRecorder> m_recorder;
    EdgeNotify m_notify;
    uint32_t m_segmentSize;
    Time m_minRto;
    uint32_t m_dataRetries;
    std::vector<Conn> m_conns; // one per host, same order as m_hosts
    bool m_started;
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_TASK_OFFLOAD_APP_H
