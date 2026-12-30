/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_TASK_SERVER_H
#define DELTASIM_TASK_SERVER_H

#include "edge-recorder.h"
#include "task-offload-app.h"
#include "task-wire.h"

#include "ns3/application.h"
#include "ns3/nstime.h"
#include "ns3/socket.h"

#include <cstdint>
#include <map>
#include <string>

namespace ns3
{
namespace deltasim
{

/**
 * \brief An edge host's end of task offloading.
 *
 * It accepts the UEs' connections on one TCP port. When the last byte of a
 * task arrives, it tells the ControlBridge ("upload_end") and the
 * EdgeRecorder, and keeps the task until Python says when its result
 * leaves. It does not model the execution: the SimPy side computes when the
 * task ends (ADR-0002, decision 7) and asks for the return at that instant.
 */
class TaskServer : public Application
{
  public:
    static TypeId GetTypeId();
    TaskServer();
    ~TaskServer() override;

    /**
     * \param name the host's name, as in the files
     * \param port TCP port to listen on
     * \param recorder writes edge_transfers.csv
     * \param notify passes events to the ControlBridge
     * \param segmentSize TCP segment size of the accepted connections (bytes)
     * \param minRto TCP minimum retransmission timeout of the accepted connections
     * \param dataRetries TCP retransmission timeouts in a row after which an
     *        accepted connection gives up
     */
    void Setup(const std::string& name,
               uint16_t port,
               Ptr<EdgeRecorder> recorder,
               EdgeNotify notify,
               uint32_t segmentSize,
               Time minRto,
               uint32_t dataRetries);

    /// Send the task's result at \p at (>= now). The task must have arrived.
    void ScheduleReturn(uint64_t taskId, Time at);

  private:
    struct Conn
    {
        RecordParser parser{TASK_HEADER_BYTES, 8};
        SendQueue out;
        uint64_t imsi{0}; // the UE, known once its first task arrives
    };

    struct Waiting
    {
        Ptr<Socket> socket;
        uint32_t dOut;
    };

    void StartApplication() override;
    void StopApplication() override;
    void DoDispose() override;
    bool Accept(Ptr<Socket> s, const Address& from);
    void Accepted(Ptr<Socket> s, const Address& from);
    void Lost(Ptr<Socket> s);
    void TxSpace(Ptr<Socket> s, uint32_t available);
    void Recv(Ptr<Socket> s);
    void Return(uint64_t taskId);

    std::string m_name;
    uint16_t m_port;
    Ptr<EdgeRecorder> m_recorder;
    EdgeNotify m_notify;
    uint32_t m_segmentSize;
    Time m_minRto;
    uint32_t m_dataRetries;
    Ptr<Socket> m_listen;
    std::map<Ptr<Socket>, Conn> m_conns;
    std::map<uint64_t, Waiting> m_waiting; // arrived, return not asked for yet
    std::map<uint64_t, Waiting> m_returning; // return scheduled, not sent yet
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_TASK_SERVER_H
