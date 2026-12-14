/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_CONTROL_BRIDGE_H
#define DELTASIM_CONTROL_BRIDGE_H

#include "ns3/event-id.h"
#include "ns3/lte-enb-net-device.h"
#include "ns3/nstime.h"
#include "ns3/object.h"

#include <cstdint>
#include <fstream>
#include <map>
#include <string>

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
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_CONTROL_BRIDGE_H
