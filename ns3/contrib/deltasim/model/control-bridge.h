/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_CONTROL_BRIDGE_H
#define DELTASIM_CONTROL_BRIDGE_H

#include "ns3/event-id.h"
#include "ns3/lte-enb-net-device.h"
#include "ns3/nstime.h"
#include "ns3/object.h"

#include <cstdint>
#include <fstream>
#include <functional>
#include <map>
#include <string>
#include <vector>

namespace ns3
{
namespace deltasim
{

/**
 * \brief Applies DeltaSim's control actions at the simulated instant they are due.
 *
 * ns-O-RAN reads its control file once per E2 period and applies what it
 * finds at that moment, ignoring the timestamp column, so any delay is
 * rounded to the next period. The bridge replaces that path:
 *
 * 1. At every decision instant t_dec = k*T + DecisionOffset (k >= 1) it runs
 *    the lockstep handshake with the Python side: post /sem_metrics_<dir>,
 *    wait /sem_control_<dir>. While it waits, ns-3 is paused, so the time the
 *    agents take does not change the simulation.
 * 2. It reads the actions file, one action per line:
 *       t_obs_ms,action_id,imsi,lte_fraction,delay_ns
 *    and truncates the file.
 * 3. It schedules each action at t_apply = t_dec + delay_ns.
 * 4. At t_apply it sets the UE's LTE/NR split through the public
 *    LteEnbNetDevice::SetUeQoS and writes one line to the applied file.
 *
 * Without lockstep (UseSemaphores=false) steps 2-4 still run, so a test can
 * pre-write the actions file and run ns-3 alone.
 *
 * With the edge on (EnableEdge, F2), ns-3 also pauses at the instant of
 * every edge event (a task reached its host, a result reached its UE) and
 * at every instant Python asked for (ADR-0002, decision 1). Every pause,
 * on the grid or not, runs the same handshake and is preceded by the pause
 * file:
 *       pause,<seq>,<t_ns>,<grid|event|wake>
 *       upload_end,<task_id>,<host>,<t_ns>      (one line per event)
 *       result_end,<task_id>,<t_ns>
 * After it is released, the bridge reads the requests file and empties it:
 *       send,<task_id>,<imsi>,<host>,<d_in>,<d_out>,<t_ns>
 *       return,<task_id>,<t_ns>
 *       wake,<t_ns>
 * Actions are still read on the grid only. The events ns-3 handles at one
 * instant before its pause runs share that pause, and events or wakes at a
 * grid instant handled before the decision point go in the grid pause. ns-3
 * runs the events of one instant in the order they were scheduled, so an
 * event handled at an instant after its pause (rare) gets another pause at
 * the same instant; a wake adds no pause at an instant that has one. Every pause
 * gets a line in the pauses file, with the wall time ns-3 spent blocked in
 * it. With the edge off, nothing of this exists and the bridge does exactly
 * what it did before F2.
 *
 * The eNB's own control path must be off (ControlFileName empty and
 * UseSemaphores false on LteEnbNetDevice), or two readers would wait on the
 * same semaphores.
 */
class ControlBridge : public Object
{
  public:
    static TypeId GetTypeId();
    ControlBridge();
    ~ControlBridge() override;

    /**
     * Start reading actions for this eNB, once per period.
     * \param enb the LTE eNB that owns the UEs' split bearers (EN-DC master)
     * \param period the control period T, equal to the E2 KPM period
     */
    void Install(Ptr<LteEnbNetDevice> enb, Time period);

    /// Python's "send" request: task, UE, host, D_in, D_out, instant.
    using SendFn = std::function<void(uint64_t, uint64_t, const std::string&, uint32_t, uint32_t, Time)>;
    /// Python's "return" request: task, instant.
    using ReturnFn = std::function<void(uint64_t, Time)>;

    /**
     * Turn on the edge's pauses and requests. Call before Install.
     * \param send carries out a "send" request (EdgeOffload::Send)
     * \param ret carries out a "return" request (EdgeOffload::Return)
     */
    void EnableEdge(SendFn send, ReturnFn ret);

    /**
     * An edge event happened now, given as its line of the pause file. ns-3
     * pauses at this instant, once for all the events of the instant.
     */
    void Notify(const std::string& event);

  protected:
    void DoDispose() override;

  private:
    struct PendingAction
    {
        uint64_t id;
        uint64_t imsi;
        double lteFraction;
        int64_t tObsMs;
        Time tDec;
        Time tApply;
        EventId event;
    };

    void DecisionPoint();
    void Handshake();
    void ReadActions();
    void Pause(const std::string& reason);
    void EventPause();
    void WakePause();
    size_t ReadRequests();
    void Apply(uint64_t id);
    void Record(const PendingAction& a, const std::string& tApplied, const std::string& status);
    void Finish();

    Ptr<LteEnbNetDevice> m_enb;
    Time m_period;
    Time m_decisionOffset;
    bool m_useSemaphores;
    std::string m_actionsFile;
    std::string m_appliedFile;
    std::string m_metricsSemaphore;
    std::string m_controlSemaphore;
    std::map<uint64_t, PendingAction> m_pending;
    std::ofstream m_applied;
    bool m_finished;

    // Edge (F2); unused while m_edge is false.
    bool m_edge;
    SendFn m_send;
    ReturnFn m_return;
    std::string m_pauseFile;
    std::string m_requestsFile;
    std::string m_pausesFile;
    std::ofstream m_pauses;
    std::vector<std::string> m_events; // waiting for the pause of their instant
    bool m_eventPauseScheduled;
    uint64_t m_seq;
    Time m_nextGrid;  // instant of the next grid pause
    Time m_lastPause; // instant of the last pause, -1 ns before the first
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_CONTROL_BRIDGE_H
