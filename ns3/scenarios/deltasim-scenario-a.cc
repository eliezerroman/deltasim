/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * DeltaSim scenario A: 1 LTE eNB + 1 co-located NR gNB (EN-DC), N UEs with
 * random-walk mobility and a constant UDP downlink flow per UE.
 *
 * The program is a scratch program: ns3/scripts/link-into-ns3.sh links this
 * file into <ns-3>/scratch/, so it builds without --enable-examples.
 *
 * Parameter names follow the conventions of the ns-O-RAN scenarios and of the
 * nsoran Python package (ues, simTime, indicationPeriodicity, useSemaphores,
 * enableE2FileLogging), because nsoran passes every scenario parameter as
 * --name=value and its datalake reads the "ues" parameter.
 * The seed is ns-3's own global value: --RngRun=<n>.
 *
 * Control actions go through DeltaSim's ControlBridge (contrib/deltasim), not
 * through the eNB's own control file: the bridge runs the lockstep handshake
 * and applies each action at its own simulated instant. DeltaSim's
 * OutcomeRecorder measures what each UE receives (outcome.csv).
 *
 * The edge (F2, ADR-0002) is off by default. --edgeHosts turns it on: the
 * hosts it lists are created behind the PGW, every UE gets a TaskOffloadApp
 * and every host a TaskServer, and the ControlBridge also pauses at the
 * edge's events. Tasks leave only when the Python side asks for them.
 *
 * Examples (offline, no Python side):
 *   ./ns3 run "deltasim-scenario-a --simTime=2 --RngRun=1"
 *   ./ns3 run "deltasim-scenario-a --simTime=2 --actionsFileName=deltasim_actions.csv"
 */

#include "ns3/applications-module.h"
#include "ns3/control-bridge.h"
#include "ns3/core-module.h"
#include "ns3/edge-offload.h"
#include "ns3/internet-module.h"
#include "ns3/lte-enb-net-device.h"
#include "ns3/mc-ue-net-device.h"
#include "ns3/mmwave-enb-net-device.h"
#include "ns3/mmwave-helper.h"
#include "ns3/mmwave-point-to-point-epc-helper.h"
#include "ns3/mobility-module.h"
#include "ns3/network-module.h"
#include "ns3/outcome-recorder.h"
#include "ns3/point-to-point-helper.h"

using namespace ns3;
using namespace mmwave;

NS_LOG_COMPONENT_DEFINE("DeltaSimScenarioA");

namespace
{

/* Pin the offset that ns-O-RAN adds to every KPM timestamp. MmWaveHelper sets
 * it from the wall clock, which makes two runs with the same seed differ in
 * the timestamp column only. With 0, timestamps are simulated milliseconds. */
void
PinKpmStartTime(const NetDeviceContainer& lteEnbDevs, const NetDeviceContainer& gnbDevs)
{
    for (uint32_t i = 0; i < lteEnbDevs.GetN(); ++i)
    {
        DynamicCast<LteEnbNetDevice>(lteEnbDevs.Get(i))->SetStartTime(0);
    }
    for (uint32_t i = 0; i < gnbDevs.GetN(); ++i)
    {
        DynamicCast<MmWaveEnbNetDevice>(gnbDevs.Get(i))->SetStartTime(0);
    }
}

} // namespace

int
main(int argc, char* argv[])
{
    // ---- Parameters (names are part of the scenario contract, see configs/scenarios/scenario-a.yaml)
    uint32_t ues = 6;                    // UEs attached to the gNB
    double simTime = 10.0;               // s
    double indicationPeriodicity = 0.1;  // s, E2 KPM period = control period T
    bool enableE2FileLogging = true;     // KPMs to CSV files in the working directory
    bool useSemaphores = false;          // lockstep with the Python side (nsoran)
    std::string actionsFileName = "";    // read by the ControlBridge; empty = no control
    double cellRadius = 200.0;           // m, UEs walk inside [0, 2R] x [0, 2R]
    double minSpeed = 2.0;               // m/s
    double maxSpeed = 4.0;               // m/s
    uint32_t udpIntervalUs = 1000;       // 1280 B every 1 ms ~ 10 Mb/s per UE
    bool fixedStartTime = true;          // KPM timestamps in simulated ms
    std::string e2TermIp = "10.0.2.10";  // only used when enableE2FileLogging=false
    std::string edgeHosts = "";          // name:rate:delay,...; empty = edge off
    uint32_t edgeConnectAtMs = 500;      // the UEs open their TCP connections then
    uint32_t edgeTcpMinRtoMs = 200;      // Linux's TCP_RTO_MIN; ns-3's default is 1 s

    CommandLine cmd(__FILE__);
    cmd.AddValue("ues", "Number of UEs attached to the gNB", ues);
    cmd.AddValue("simTime", "Simulated time (s)", simTime);
    cmd.AddValue("indicationPeriodicity", "E2 KPM period, equal to the control period (s)",
                 indicationPeriodicity);
    cmd.AddValue("enableE2FileLogging", "Write KPMs to CSV instead of sending them to a RIC",
                 enableE2FileLogging);
    cmd.AddValue("useSemaphores", "Run in lockstep with an external controller", useSemaphores);
    cmd.AddValue("actionsFileName",
                 "Actions file read by the ControlBridge at every period (empty: no control)",
                 actionsFileName);
    cmd.AddValue("cellRadius", "Half side of the square where UEs walk (m)", cellRadius);
    cmd.AddValue("minSpeed", "Minimum UE speed (m/s)", minSpeed);
    cmd.AddValue("maxSpeed", "Maximum UE speed (m/s)", maxSpeed);
    cmd.AddValue("udpIntervalUs", "Interval between 1280-byte downlink packets (us)",
                 udpIntervalUs);
    cmd.AddValue("fixedStartTime", "KPM timestamps start at 0 instead of wall-clock time",
                 fixedStartTime);
    cmd.AddValue("e2TermIp", "IP of the RIC E2 termination (online mode only)", e2TermIp);
    cmd.AddValue("edgeHosts",
                 "Edge hosts behind the PGW, name:rate:delay separated by commas "
                 "(empty: no edge)",
                 edgeHosts);
    cmd.AddValue("edgeConnectAtMs",
                 "When the UEs open their TCP connections to the edge hosts (ms)",
                 edgeConnectAtMs);
    cmd.AddValue("edgeTcpMinRtoMs",
                 "Minimum retransmission timeout of the edge's TCP sockets (ms)",
                 edgeTcpMinRtoMs);
    cmd.Parse(argc, argv);

    NS_ABORT_MSG_IF(ues == 0, "ues must be >= 1");
    NS_ABORT_MSG_IF(simTime <= 0.2, "simTime must be > 0.2 s");
    NS_ABORT_MSG_IF(minSpeed > maxSpeed, "minSpeed must be <= maxSpeed");
    NS_ABORT_MSG_IF(useSemaphores && actionsFileName.empty(),
                    "useSemaphores needs actionsFileName: the ControlBridge runs the lockstep");
    NS_ABORT_MSG_IF(!edgeHosts.empty() && actionsFileName.empty(),
                    "edgeHosts needs actionsFileName: the ControlBridge runs the edge's pauses");

    // ---- E2 / KPM reporting
    Config::SetDefault("ns3::MmWaveHelper::E2ModeLte", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveHelper::E2ModeNr", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveHelper::E2TermIp", StringValue(e2TermIp));
    Config::SetDefault("ns3::MmWaveHelper::E2Periodicity", DoubleValue(indicationPeriodicity));
    Config::SetDefault("ns3::LteEnbNetDevice::E2Periodicity", DoubleValue(indicationPeriodicity));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::E2Periodicity",
                       DoubleValue(indicationPeriodicity));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::EnableDuReport", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::EnableCuUpReport", BooleanValue(true));
    Config::SetDefault("ns3::LteEnbNetDevice::EnableCuUpReport", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::EnableCuCpReport", BooleanValue(true));
    Config::SetDefault("ns3::LteEnbNetDevice::EnableCuCpReport", BooleanValue(true));
    Config::SetDefault("ns3::LteEnbNetDevice::EnableE2FileLogging",
                       BooleanValue(enableE2FileLogging));
    Config::SetDefault("ns3::MmWaveEnbNetDevice::EnableE2FileLogging",
                       BooleanValue(enableE2FileLogging));

    // ---- The eNB's own control path stays off; the ControlBridge replaces it
    Config::SetDefault("ns3::LteEnbNetDevice::UseSemaphores", BooleanValue(false));
    Config::SetDefault("ns3::LteEnbNetDevice::ControlFileName", StringValue(""));

    // ---- Radio
    Config::SetDefault("ns3::MmWaveHelper::UseIdealRrc", BooleanValue(true));
    Config::SetDefault("ns3::MmWaveHelper::HarqEnabled", BooleanValue(true));
    Config::SetDefault("ns3::MmWavePhyMacCommon::Bandwidth", DoubleValue(20e6));
    Config::SetDefault("ns3::MmWavePhyMacCommon::CenterFreq", DoubleValue(3.5e9));
    Config::SetDefault("ns3::LteEnbRrc::SecondaryCellHandoverMode", StringValue("DynamicTtt"));
    // 40 HARQ processes instead of the default 20. With 20, uplink traffic
    // (the edge's task uploads) runs ns-O-RAN's NR scheduler out of uplink
    // HARQ processes and stops it at an assertion (F2 spike, ADR-0002). Set
    // always, edge on or off, so that scenario A has one configuration; with
    // no uplink traffic the KPMs are byte for byte those of 20 (checked when
    // this line was added).
    Config::SetDefault("ns3::MmWavePhyMacCommon::NumHarqProcess", UintegerValue(40));

    Ptr<MmWaveHelper> mmwaveHelper = CreateObject<MmWaveHelper>();
    mmwaveHelper->SetPathlossModelType("ns3::ThreeGppUmiStreetCanyonPropagationLossModel");
    mmwaveHelper->SetChannelConditionModelType("ns3::ThreeGppUmiStreetCanyonChannelConditionModel");
    mmwaveHelper->SetUePhasedArrayModelAttribute("NumColumns", UintegerValue(1));
    mmwaveHelper->SetUePhasedArrayModelAttribute("NumRows", UintegerValue(1));
    mmwaveHelper->SetEnbPhasedArrayModelAttribute("NumColumns", UintegerValue(1));
    mmwaveHelper->SetEnbPhasedArrayModelAttribute("NumRows", UintegerValue(1));

    Ptr<MmWavePointToPointEpcHelper> epcHelper = CreateObject<MmWavePointToPointEpcHelper>();
    mmwaveHelper->SetEpcHelper(epcHelper);

    // ---- Nodes
    NodeContainer lteEnbNodes;
    NodeContainer gnbNodes;
    NodeContainer ueNodes;
    lteEnbNodes.Create(1);
    gnbNodes.Create(1);
    ueNodes.Create(ues);

    // ---- Core network: remote host <-> PGW
    Ptr<Node> pgw = epcHelper->GetPgwNode();
    NodeContainer remoteHostContainer;
    remoteHostContainer.Create(1);
    Ptr<Node> remoteHost = remoteHostContainer.Get(0);
    InternetStackHelper internet;
    internet.Install(remoteHostContainer);

    PointToPointHelper p2ph;
    p2ph.SetDeviceAttribute("DataRate", DataRateValue(DataRate("100Gb/s")));
    p2ph.SetDeviceAttribute("Mtu", UintegerValue(2500));
    p2ph.SetChannelAttribute("Delay", TimeValue(MilliSeconds(10)));
    NetDeviceContainer internetDevices = p2ph.Install(pgw, remoteHost);
    Ipv4AddressHelper ipv4h;
    ipv4h.SetBase("1.0.0.0", "255.0.0.0");
    ipv4h.Assign(internetDevices);
    Ipv4StaticRoutingHelper routing;
    routing.GetStaticRouting(remoteHost->GetObject<Ipv4>())
        ->AddNetworkRouteTo(Ipv4Address("7.0.0.0"), Ipv4Mask("255.0.0.0"), 1);

    // ---- Mobility: both base stations at the centre, UEs random walk around them
    const Vector centre(cellRadius, cellRadius, 3);
    Ptr<ListPositionAllocator> bsPos = CreateObject<ListPositionAllocator>();
    bsPos->Add(centre); // LTE eNB
    bsPos->Add(centre); // NR gNB, co-located
    NodeContainer bsNodes(lteEnbNodes, gnbNodes);
    MobilityHelper bsMobility;
    bsMobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    bsMobility.SetPositionAllocator(bsPos);
    bsMobility.Install(bsNodes);

    Ptr<UniformDiscPositionAllocator> uePos = CreateObject<UniformDiscPositionAllocator>();
    uePos->SetX(centre.x);
    uePos->SetY(centre.y);
    uePos->SetRho(cellRadius);
    std::ostringstream speed;
    speed << "ns3::UniformRandomVariable[Min=" << minSpeed << "|Max=" << maxSpeed << "]";
    MobilityHelper ueMobility;
    ueMobility.SetMobilityModel("ns3::RandomWalk2dMobilityModel",
                                "Bounds",
                                RectangleValue(Rectangle(0, 2 * cellRadius, 0, 2 * cellRadius)),
                                "Speed",
                                StringValue(speed.str()));
    ueMobility.SetPositionAllocator(uePos);
    ueMobility.Install(ueNodes);

    // ---- Devices
    NetDeviceContainer lteEnbDevs = mmwaveHelper->InstallLteEnbDevice(lteEnbNodes);
    NetDeviceContainer gnbDevs = mmwaveHelper->InstallEnbDevice(gnbNodes);
    NetDeviceContainer ueDevs = mmwaveHelper->InstallMcUeDevice(ueNodes);
    if (fixedStartTime)
    {
        PinKpmStartTime(lteEnbDevs, gnbDevs);
    }

    internet.Install(ueNodes);
    Ipv4InterfaceContainer ueIps = epcHelper->AssignUeIpv4Address(ueDevs);
    for (uint32_t u = 0; u < ueNodes.GetN(); ++u)
    {
        routing.GetStaticRouting(ueNodes.Get(u)->GetObject<Ipv4>())
            ->SetDefaultRoute(epcHelper->GetUeDefaultGatewayAddress(), 1);
    }
    mmwaveHelper->AddX2Interface(lteEnbNodes, gnbNodes);
    mmwaveHelper->AttachToClosestEnb(ueDevs, gnbDevs, lteEnbDevs);

    // ---- Traffic: one constant UDP downlink flow per UE
    const uint16_t dlPort = 1234;
    ApplicationContainer sinks;
    ApplicationContainer sources;
    for (uint32_t u = 0; u < ueNodes.GetN(); ++u)
    {
        PacketSinkHelper sink("ns3::UdpSocketFactory",
                              InetSocketAddress(Ipv4Address::GetAny(), dlPort));
        sinks.Add(sink.Install(ueNodes.Get(u)));
        UdpClientHelper client(ueIps.GetAddress(u), dlPort);
        client.SetAttribute("Interval", TimeValue(MicroSeconds(udpIntervalUs)));
        client.SetAttribute("MaxPackets", UintegerValue(UINT32_MAX));
        client.SetAttribute("PacketSize", UintegerValue(1280));
        sources.Add(client.Install(remoteHost));
    }
    sinks.Start(Seconds(0));
    sources.Start(MilliSeconds(100));
    sources.Stop(Seconds(simTime - 0.1));

    // ---- Outcome: what each UE receives, measured at the UE, per period T
    auto recorder = CreateObjectWithAttributes<deltasim::OutcomeRecorder>(
        "Period",
        TimeValue(Seconds(indicationPeriodicity)));
    for (uint32_t u = 0; u < ueNodes.GetN(); ++u)
    {
        recorder->Watch(DynamicCast<McUeNetDevice>(ueDevs.Get(u))->GetImsi(),
                        DynamicCast<PacketSink>(sinks.Get(u)),
                        DynamicCast<UdpClient>(sources.Get(u)));
    }

    // ---- Control: lockstep handshake and actions at their own instant
    Ptr<deltasim::ControlBridge> bridge;
    Ptr<deltasim::EdgeOffload> edge;
    if (!actionsFileName.empty())
    {
        bridge = CreateObjectWithAttributes<deltasim::ControlBridge>(
            "ActionsFile",
            StringValue(actionsFileName),
            "UseSemaphores",
            BooleanValue(useSemaphores));
        // ---- Edge (F2): created last, so that everything above is built as
        // without it (see EdgeHostHelper on random streams).
        if (!edgeHosts.empty())
        {
            edge = CreateObjectWithAttributes<deltasim::EdgeOffload>(
                "Hosts",
                StringValue(edgeHosts),
                "ConnectAt",
                TimeValue(MilliSeconds(edgeConnectAtMs)),
                "TcpMinRto",
                TimeValue(MilliSeconds(edgeTcpMinRtoMs)));
            edge->Install(epcHelper->GetPgwNode(), ueDevs, bridge);
        }
        bridge->Install(DynamicCast<LteEnbNetDevice>(lteEnbDevs.Get(0)),
                        Seconds(indicationPeriodicity));
    }

    NS_LOG_UNCOND("deltasim-scenario-a: ues=" << ues << " simTime=" << simTime
                                              << " T=" << indicationPeriodicity
                                              << " useSemaphores=" << useSemaphores
                                              << " actionsFileName=" << actionsFileName
                                              << " edgeHosts=" << edgeHosts);

    Simulator::Stop(Seconds(simTime));
    Simulator::Run();
    Simulator::Destroy();
    return 0;
}
