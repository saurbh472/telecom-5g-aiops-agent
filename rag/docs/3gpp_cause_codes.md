# 3GPP 5G Core Error & Cause Codes Reference

## 1. PFCP N4 Interface Cause Codes (3GPP TS 29.244 — SMF ↔ UPF)

### Cause 54 / Request Rejected (Unspecified)
- **Symptom**: `N4 Session Establishment Failed - Cause: 54 Request Rejected` in SMF/UPF logs or `pfcp_fail_reason1` / `smf_pfcp_session_stats`.
- **Root Cause**: UPF rejected an N4 PFCP Session Establishment or Modification Request due to exhausted PDR/FAR/URR pools, malformed TEID/QFI rules, or an invalid IP pool.
- **Remediation**: Check UPF session/URR memory utilization (`niralos-upf`), inspect `smf_pfcp_status`, and restart `niralos-upf-01` if PDR/URR table is leaked.

### Cause 65 / Session Context Not Found
- **Symptom**: PFCP Session Modification or Deletion fails with Cause 65 (`Session Context Not Found`).
- **Root Cause**: State desynchronization between SMF and UPF (typically after an ungraceful UPF restart or crash where SMF still holds stale SEIDs).
- **Remediation**: Trigger PFCP N4 Heartbeat / Association Re-setup between `niralos-smf` and `niralos-upf`, or clear stale sessions on SMF.

### Cause 73 / Rule Creation / Modification Failure
- **Symptom**: UPF fails to install PDR, FAR, QER, or URR rules (`upf_time_threshold_cb` / `context.c`).
- **Root Cause**: Duplicate TEID allocation, URR timer callback exhaustion, or GTP-U buffer allocation failure in `gtp-path.c`.
- **Remediation**: Inspect `upf.log` for `../src/upf/context.c` or `gtp-path.c` assertions, verify `n3_n4_n6_stats`, and restart UPF or reroute via SDN.

---

## 2. 5GMM / 5GSM NAS Cause Codes (3GPP TS 24.501 — UE ↔ AMF/SMF)

### 5GMM Cause #3 (Illegal UE) & Cause #7 (5GS Services Not Allowed)
- **Symptom**: `ue_stats.failure_reasons` or AMF logs show registration rejection for SUPI/IMSI.
- **Root Cause**: Subscriber missing in MongoDB `niralos.subscribers`, wrong `K`/`OPc` key, or PEI blacklisted in `niralos.device_identity`.
- **Remediation**: Verify subscriber provisioning in `niralos.subscribers` and EIR status in `niralos.device_identity`.

### 5GMM Cause #11 (PLMN Not Allowed) & Cause #12 (Tracking Area Not Allowed)
- **Symptom**: gNodeB UEs fail to attach; `amf_tacs` or `amf_slices` mismatch.
- **Root Cause**: TAC or PLMN (`MCC`/`MNC`) broadcast by gNodeB does not match AMF `amf_tacs` configuration.
- **Remediation**: Compare gNodeB TAC/PLMN against `GET /api/v2/amf/get_amf_tac_list_buffer_json`.

### 5GSM Cause #27 (Missing or Unknown DNN) & Cause #29 (User Authentication / Slice Failure)
- **Symptom**: PDU session establishment fails in `sess_stats` with `session_fail_reason`.
- **Root Cause**: Requested DNN (`internet`, etc.) or S-NSSAI (`SST`/`SD`) not configured in `SliceConfigration` or SMF slice list.
- **Remediation**: Verify `SliceConfigration` in MongoDB and `smf_slices` / `amf_slices` REST APIs.

---

## 3. NGAP N2 Interface Cause Codes (3GPP TS 38.413 — gNodeB ↔ AMF)

### NGAP Radio Network Layer: Handover Failure / Target Not Allowed
- **Symptom**: `handover_stats` shows spike in failed Xn/N2 handovers between `sourcegnb_id` and `targetgnb_id`.
- **Root Cause**: Target gNodeB SCTP link flap, mismatched TAC, or overloaded PRB/UE capacity on target cell.
- **Remediation**: Inspect `amf_gnb_stat_info`, `gnb_life_cycle`, and `alarm_model` for target gNodeB IP connectivity issues.

### NGAP Transport Layer: SCTP Association Lost
- **Symptom**: Critical alarm in `backend_db.alarm_model` (e.g., `alarm_id: 37`) on `niralos-amf-1` pointing to gNodeB IP (`destination_ip`).
- **Root Cause**: N2 SCTP heartbeat timeout or transport path drop between gNodeB and AMF.
- **Remediation**: Verify reachability to `destination_ip`, check `amf_gnb_ue_total_count`, and inspect network switches / SDN path.
