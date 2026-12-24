# NiralOS 5G Core Service Map & Telemetry Architecture

## Core Network Functions (NFs)

### niralos-upf (User Plane Function — Data Plane)
- **Role**: Handles all user-plane packet forwarding on N3 (GTP-U from gNodeB), N4 (PFCP from SMF), and N6 (Data Network / Internet).
- **Source Code Modules**: `../src/upf/context.c` (URR time threshold callbacks `upf_time_threshold_cb`), `../src/upf/gtp-path.c` (GTP-U tunnel packet path).
- **Key Telemetry**:
  - Logs: `app/upf.log` (`[niralos] [upf] [INFO|ERROR]`).
  - TimescaleDB Hypertables: `n3_n4_n6_stats` (`drops`, `rx_packets`, `tx_packets`, `interface_name`), `upf_latency` (`latency_ms`, `max_latency`).
  - REST APIs (`:9094`): `upf_if_combine_stat`, `upf_if_combine_error`, `upf_avg_latency`.

### niralos-smf (Session Management Function — Control Plane)
- **Role**: Manages PDU sessions, IP allocation, QoS policies, and PFCP N4 control of UPF.
- **Key Telemetry**:
  - TimescaleDB Hypertables: `sess_stats` (`session_status`, `session_fail_reason`, `upf_pfcpip`), `gnb_throughput`, `ue_throughput`.
  - MySQL (`backend_db`): `pfcp_info`, `pfcp_fail_reason1`, `throughput_model`.
  - REST APIs (`:9090`): `smf_pfcp_status`, `smf_pfcp_session_stats`, `smf_throughput`, `smf_alarms`, `smf_slices`.

### niralos-amf (Access & Mobility Management Function — Control Plane)
- **Role**: Manages UE registration, mobility, handovers, and N2 NGAP/SCTP connections to gNodeBs.
- **Key Telemetry**:
  - TimescaleDB Hypertables: `amf_latency`, `ue_stats`, `handover_stats`, `n2_stats`, `security_audit_logs`, `live_data`.
  - MySQL (`backend_db`): `alarm_model`, `gnb_model`, `gnb_stats_model`, `gnb_life_cycle`, `ue_reg_dereg_failure_count`.
  - REST APIs (`:9091`): `amf_gnb_ue_list`, `amf_gnb_ue_total_count`, `amf_alarms`, `amf_ue_stat_info`, `amf_gnb_stat_info`, `amf_latency`, `amf_slices`, `amf_tacs`.

### niralos-sdn (SDN Controller)
- **Role**: Steers transport traffic across Edge/Core paths and executes safe traffic rerouting during UPF or link degradation.
- **Key Telemetry**: MySQL `sdn-audit-logs`, `sdn_model`, MongoDB `sdnaudit_logs`.

### Supporting Control Plane NFs
- **niralos-nrf**: Service discovery (`nrf_nf_info`).
- **niralos-nssf**: Network slice selection (`nssf_slices`, MongoDB `SliceConfigration`).
- **niralos-udm / niralos-udr / niralos-ausf**: Subscriber authentication and profile data stored in MongoDB `niralos.subscribers`.
- **niralos-nwdaf**: Network Data Analytics Function.
