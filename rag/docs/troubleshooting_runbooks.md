# NiralOS 5G Core Troubleshooting Runbooks

## Runbook 1: Silent UPF GTP-U Packet Drops (Pod Green / Running, Data Plane Degraded)
- **Detection Pattern**:
  - Kubernetes/Docker reports `niralos-upf-01` as `Running` (Healthy).
  - TimescaleDB `n3_n4_n6_stats` shows rising `drops` or `drop_rate_pct > 1.0%` on `N3` or `N6`, OR `upf_latency` exceeds `20 ms`.
  - `gnb_throughput` drops sharply while active UEs remain attached.
- **Investigation Steps**:
  1. Check `db_plugin.run_db_metric("n3_n4_n6_interface_health")` and `upf_latency_health`.
  2. Check `api_plugin.fetch_api_stats("smf_pfcp_status")` to verify `PFCP_Associated` state.
  3. Check `logs_plugin.fetch_file_logs()` or `fetch_service_logs("niralos-upf-01")` for `gtp-path.c` or buffer overflow errors.
- **Recommended Safe Remediation**:
  - **Primary**: Trigger SDN traffic reroute (`sdn_reroute`) to shift GTP-U N3 traffic to standby path, or restart `niralos-upf-01` (`restart_service`) after operator approval.
  - **Follow-up**: Increase GTP-U socket/ring buffer limits on the UPF N3 interface.

## Runbook 2: UPF C-Module Crash, Assertion Failure & Binary Log Corruption
- **Detection Pattern**:
  - `logs_plugin` reports `crash_detected: true` with `CRASH_SIGNATURE` (`../src/upf/context.c:855`, `../src/upf/gtp-path.c`, `segmentation fault`, `assert`) or `BINARY_DATA` (`<BINARY_CORRUPTION nul_bytes=...>`) in `app/upf.log`.
  - Rapid burst of `upf_time_threshold_cb() triggered!` followed by `error in upf_time_crash`.
- **Root Cause**:
  - Memory corruption or use-after-free in URR timer callback (`context.c:855`) or GTP-U buffer handling (`gtp-path.c`), causing the UPF worker process to write null bytes / truncate log frames before crashing.
- **Recommended Safe Remediation**:
  - Immediately capture recent crash trace and `crash_locations`.
  - Execute approved `restart_service("niralos-upf-01")` to restore clean URR/GTP-U memory pools.
  - Verify SMF re-establishes PFCP association (`smf_pfcp_status` == `PFCP_Associated`).

## Runbook 3: AMF Critical Alarm ID 37 & gNodeB Connectivity Loss
- **Detection Pattern**:
  - MySQL `backend_db.alarm_model` (`recent_alarms`) logs repeated `alarm_level: critical`, `alarm_id: 37` on `niralos-amf-1` for gNodeB `destination_ip` (e.g., `192.168.0.156`, `192.168.0.157`).
  - `amf_gnb_ue_total_count` drops to `0` connected gNodeBs or `gnb_life_cycle` shows rapid deregistrations.
- **Root Cause**:
  - N2 NGAP/SCTP transport link flap between gNodeB and AMF, or AMF signaling overload causing SCTP heartbeat timeouts.
- **Recommended Safe Remediation**:
  - Verify AMF resource stats (`runtime_driver.get_resource_stats("niralos-amf-01")`) and `amf_latency`.
  - Check gNodeB reachability to `destination_ip` and SCTP port `38412`.
  - If AMF is stuck or leaking sockets, approve `restart_service("niralos-amf-01")`.

## Runbook 4: PFCP N4 Association Drop (SMF ↔ UPF Desync)
- **Detection Pattern**:
  - `smf_pfcp_status` does NOT show `PFCP_Associated` for UPF, or `smf_pfcp_session_stats` shows `ue_fail_est_rsp` / `smf_to_upf_total_cp_assoc_req` rising without matching responses (`upf_to_smf_total_cp_assoc_resp == 0`).
- **Root Cause**:
  - N4 UDP port `8805` blocked, UPF restarted without re-associating, or SMF/UPF heartbeat timeout.
- **Recommended Safe Remediation**:
  - Check `nf_status_overview` for UPF/SMF container IPs and `n3_n4_n6_interface_health` for `N4` traffic.
  - Restart `niralos-upf-01` first, then `niralos-smf-01` if PFCP association does not recover within 15 seconds.

## Runbook 5: NF Deregistered from NRF (SMF / AMF Deregistration — 3GPP TS 29.510)
- **Detection Pattern**:
  - MySQL `backend_db.alarm_model` logs `alarm_id: 4` (`SMF get deregistered from NRF`) or `alarm_id: 3` (`AMF get deregistered from NRF`) on `niralos-nrf-1` with NF UUID (`destination_description`) and container IP (`172.22.0.7` / `172.22.0.10`).
  - Docker Engine (`192.168.2.7:2375`) shows elevated `RestartCount` (flapping) on `niralos-smf-1` or `niralos-amf-1`.
- **Root Cause**:
  - Target NF (`SMF` or `AMF`) restarted, crashed, or missed its `Nnrf_NFManagement` heartbeat timer (`heartBeatTimer`), causing `niralos-nrf-1` to purge its NF profile and trigger a critical deregistration alarm.
- **Recommended Safe Remediation**:
  - Inspect live `docker logs niralos-smf-1` / `niralos-amf-1` and `niralos-nrf-1` for heartbeat timeouts, segfaults, or OOM exits.
  - Verify NF re-registration in `backend_db.nf_status` (`nf_status == 1`) and check `smf_pfcp_status` / `amf_gnb_ue_list`.
  - If container is flapping (`>= 2` restarts), do NOT repeatedly restart—stabilize the underlying config/memory/DB connection first.
