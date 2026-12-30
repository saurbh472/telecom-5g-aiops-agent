import {nameOf} from './topology.js?v=studio25'
const $=id=>document.getElementById(id)
const all=s=>[...document.querySelectorAll(s)]
export function setupUI({topology,nodes,links,state}){
    const sys=matchMedia('(prefers-color-scheme: dark)')
    let pref='light'
    try{pref=localStorage.getItem('niral-appearance')||pref}catch{}
    const paint=()=>{
        document.documentElement.dataset.theme=pref==='system'?(sys.matches?'dark':'light'):pref
        all('[data-theme-choice]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.themeChoice===pref))
        topology.theme()
    }
    sys.onchange=paint
    all('[data-theme-choice]').forEach(b=>b.onclick=()=>{
        pref=b.dataset.themeChoice
        try{localStorage.setItem('niral-appearance',pref)}catch{}
        paint()
    })
    paint()
    $('orbit-btn-text').textContent='Resume Orbit'
    const sheet=document.querySelector('.panel-left'), space=document.querySelector('.workspace')
    const tabs=all('[data-tab]'), inspector=$('inspector'), ai=$('panel-right')
    let snapshot,services=[],last=0,mode='live',selected=null,results=[],timeline=[],simValue,waiting=false
    let refreshing=false
    
    const elem=(tag,text,cls='')=>{const el=document.createElement(tag);el.className=cls;el.textContent=text;return el}
    const btn=(text,action)=>{const b=elem('button',text);b.onclick=action;return b}
    const time=t=>new Date(t).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'})
    const numeric=v=>v==null||v===''||!Number.isFinite(+v)?null:+v
    const word=(value,suffix='')=>value==null?'—':value+suffix
    const overview=()=>window.switchLeftTab('live',tabs[0])
    const closePop=()=>{
        for(const [button,menu] of [['simulate','simulation-menu'],['find','node-menu']]){
            if($(menu))$(menu).hidden=true
            if($(button))$(button).setAttribute('aria-expanded','false')
        }
    }
    const toggle=(button,menu)=>{
        if(!$(menu)||!$(button))return
        const closed=$(menu).hidden
        closePop()
        $(menu).hidden=!closed;$(button).setAttribute('aria-expanded',String(closed))
    }
    if($('simulate'))$('simulate').onclick=()=>toggle('simulate','simulation-menu')
    document.addEventListener('click',e=>{
        if(!e.target.closest('.menu-wrap')||e.target.closest('#simulation-menu button'))closePop()
    })
    const field=$('node-menu').querySelector('input')
    function search(){
        const entries=Object.entries(nodes).filter(([id,n])=>(nameOf(id)+' '+n.meta.label+' '+id).toLowerCase().includes(field.value.toLowerCase()))
        $('node-results').replaceChildren(...entries.map(([id,n])=>btn(nameOf(id)+' · '+n.meta.label,()=>{
            closePop();window.focusNode(id)
        })))
        if(!entries.length)$('node-results').append(elem('small','No matching nodes'))
    }
    $('find').onclick=()=>{
        toggle('find','node-menu')
        if(!$('node-menu').hidden){field.value='';search();field.focus()}
    }
    field.oninput=search
    field.onkeydown=e=>{if(e.key==='Enter')$('node-results').querySelector('button')?.click()}
    let anSub='all', anData=null, anTimer=null
    function stopAnTimer(){if(anTimer){clearInterval(anTimer);anTimer=null}}
    function startAnTimer(){stopAnTimer();anTimer=setInterval(()=>{if(mode==='trends')loadAnalytics(false)},6000)}
    function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
    function pct(ok,tot){const a=+ok||0,b=+tot||0;return b>0?Math.min(100,Math.round((a/b)*1000)/10):null}
    function bytesFmt(b){const v=+b||0;if(v>=1e9)return (v/1e9).toFixed(2)+' GB';if(v>=1e6)return (v/1e6).toFixed(2)+' MB';if(v>=1e3)return (v/1e3).toFixed(1)+' KB';return v+' B'}
    function barRow(label,rightText,ratio,tone=''){
        const w=Math.max(0,Math.min(100,+ratio||0))
        return `<div class="an-bar-row"><div class="an-bar-meta"><span>${esc(label)}</span><b>${esc(rightText)}</b></div><div class="an-bar-track"><div class="an-bar-fill ${tone}" style="width:${w}%"></div></div></div>`
    }
    function mlSpark(preds){
        if(!preds||preds.length<2)return '<small>Collecting ML anomaly points in network_ai.predictions…</small>'
        const w=360,h=68,vals=preds.map(p=>Math.max(0,Math.min(1,+p.anomaly_score||0)))
        const pts=vals.map((v,i)=>{
            const x=(w*i)/Math.max(1,vals.length-1)
            const y=5+(h-10)*(1-v)
            return `${i?'L':'M'}${x.toFixed(1)} ${y.toFixed(1)}`
        }).join(' ')
        const latest=vals.at(-1), peak=Math.max(...vals)
        return `<div class="an-svg-wrap"><svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path d="${pts}" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg><small>Latest anomaly score: <b>${latest.toFixed(3)}</b> · Peak (${vals.length} rows): <b>${peak.toFixed(3)}</b></small></div>`
    }
    function renderAnalyticsSkeleton(){
        const card=`<div class="skel-card"><div class="skel-line h-lg w-65"></div><div class="skel-line w-85"></div><div class="skel-line w-75"></div><div class="skel-line w-45"></div></div>`
        return `<div class="loader-card" style="margin-bottom:.75rem;"><div class="ai-loader-top"><span class="ai-orb"><span></span></span><div class="ai-loader-text"><strong>Aggregating live 5G Core analytics…</strong><small>Fetching 10 AMF/SMF APIs, TimescaleDB, MongoDB, MySQL &amp; 19 Docker containers</small></div></div><div class="ai-progress-track"><div class="ai-progress-bar"></div></div></div><div class="skel-grid">${card}${card}${card}${card}</div>`
    }
    function renderAnalytics(){
        const root=$('analytics-rich'), plotSec=$('plots-section')
        if(!root)return
        if(plotSec)plotSec.style.display=(anSub==='all'||anSub==='plots')?'block':'none'
        if(anSub==='plots'){root.innerHTML='';return}
        if(!anData){root.innerHTML=renderAnalyticsSkeleton();return}

        const tot=anData.amf_total_count||{}, gnbT=(tot.gnb||[{}])[0]||{}, n3T=(tot.n3iwf||[{}])[0]||{}, comT=(tot.common||[{}])[0]||{}
        const sum=snapshot?.summary||{}
        const hasTotGnb = gnbT.gnbCount !== undefined && gnbT.gnbCount !== null
        const dispGnb=hasTotGnb?gnbT.gnbCount:(sum.gnb_count??0)
        const dispActUe=hasTotGnb?(gnbT.Activegnbuecount??0):(sum.active_ues??0)
        const dispIdleUe=hasTotGnb?(gnbT.gnbidleUeCount??0):(sum.idle_ues??0)
        const dispRegUe=hasTotGnb?(gnbT.gnbregUeCount??0):(sum.registered_ues??0)
        const dispGnbSess=hasTotGnb?(gnbT.activeGnbTotalUeSession??0):(sum.active_gnb_sessions??0)
        const dispComUe=(comT.activeAmfUeCount !== undefined && comT.activeAmfUeCount !== null)?comT.activeAmfUeCount:(sum.active_amf_ue_count??0)
        const dispTotSess=(comT.activeTotalUeSession !== undefined && comT.activeTotalUeSession !== null)?comT.activeTotalUeSession:(sum.active_total_ue_session??0)
        const gnbS=((anData.amf_gnb_stats||{}).gnbInfo||[{}])[0]||{}
        const ueS=((anData.amf_ue_stats||{}).ueInfo||[{}])[0]||{}, pduS=((anData.amf_ue_stats||{}).pduEstInfo||[{}])[0]||{}, relS=((anData.amf_ue_stats||{}).pduReleaseInfo||[{}])[0]||{}
        const pfcpS=anData.smf_pfcp_stats||{}, tpArr=(anData.smf_throughput||{}).throughput||[], tpLatest=tpArr.at(-1)||{}
        const smfSlices=((anData.smf_slices||{}).slice||[]).flatMap(s=>s.s_nssai||[])
        const amfTacs=((anData.amf_tacs||{}).tai||[]).flatMap(t=>t.tac||[])
        const ts=anData.timescaledb||{}, mg=anData.mongodb||{}, my=anData.mysql_backend||{}, aiE=anData.ai_engine||{}, fl=anData.docker_fleet||{}
        const hermes=aiE.hermes||{}

        const showRan=anSub==='all'||anSub==='ran'
        const showDp=anSub==='all'||anSub==='dataplane'
        const showAi=anSub==='all'||anSub==='ai'

        let html=''
        // Hermes full-infra coverage banner
        html+=`<div class="an-hermes-banner">
            <div><b><i class="fa-solid fa-brain"></i> Hermes Full-Infra Coverage:</b> ${esc(hermes.infra_scope||'All 5G Core NFs, DBs & Containers')}</div>
            <span class="chip">${hermes.api_key_configured?'Hermes Live (Nemotron 120B)':'LangGraph Rule-Based · Set LLM_API_KEY for live Nemotron'}</span>
        </div>`

        html+='<div class="an-grid">'

        if(showRan){
            // Card 1: /api/v2/amf/get_gnb_ue_total_count_json
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-solid fa-tower-broadcast"></i> AMF Total Access &amp; Sessions</h4><span class="an-src">get_gnb_ue_total_count_json</span></div>
                <div class="an-kpis">
                    <div class="an-kpi"><span>Connected gNBs</span><strong>${esc(dispGnb)}</strong></div>
                    <div class="an-kpi"><span>Active / Idle UEs</span><strong class="good">${esc(dispActUe)} / ${esc(dispIdleUe)}</strong></div>
                    <div class="an-kpi"><span>Registered gNB UEs</span><strong>${esc(dispRegUe)}</strong></div>
                    <div class="an-kpi"><span>gNB PDU Sessions</span><strong>${esc(dispGnbSess)}</strong></div>
                    <div class="an-kpi"><span>Common AMF UEs</span><strong class="violet">${esc(dispComUe)}</strong></div>
                    <div class="an-kpi"><span>Total UE Sessions</span><strong class="violet">${esc(dispTotSess)}</strong></div>
                    <div class="an-kpi"><span>N3IWF Gateways</span><strong>${esc(n3T.n3iwfCount??0)}</strong></div>
                    <div class="an-kpi"><span>N3IWF Active/Idle</span><strong>${esc(n3T.Activen3iwueCount??0)} / ${esc(n3T.n3iwfidleUeCount??0)}</strong></div>
                </div>
                <small>Site: ${esc(tot.site_id||'—')} · Service: ${esc(tot.service_id||'niralos.amf.001')} · TACs: ${amfTacs.map(t=>`${t.mcc}/${t.mnc} TAC ${t.tac}`).join(', ')||'—'}</small>
            </section>`

            // Card 2: AMF gNB & UE Signaling Stats (get_gnb_stat_info_json + get_ue_stat_info_json)
            const ueRegRate=pct(ueS.noOfRegistered,ueS.totalNumberOfRegAttempts)
            const pduRate=pct(pduS.noOfpduEstSuccess,pduS.noOfpduEstReq)
            const relRate=pct(relS.noOfpduReleaseSuccess,relS.noOfpduReleaseReq)
            const gnbRate=pct(gnbS.totalnoOfRegistered,gnbS.totalNumberOfAttempts)
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-solid fa-signal"></i> AMF Signaling &amp; Session Success</h4><span class="an-src">gnb_stat &amp; ue_stat APIs</span></div>
                ${barRow('gNodeB Registration Success',`${gnbS.totalnoOfRegistered??0}/${gnbS.totalNumberOfAttempts??0} (SCTP Dereg: ${gnbS.noOfSCTP_Deregistered??0}, Fail: ${gnbS.totalNoOfFailure??0})`,gnbRate??100,+(gnbS.totalNoOfFailure||0)>0?'warn':'good')}
                ${barRow('UE Registration Success',`${ueS.noOfRegistered??0}/${ueS.totalNumberOfRegAttempts??0} (Dereg: ${ueS.noOfDeregistered??0}, Fail: ${ueS.noOfFailure??0})`,ueRegRate??100,+(ueS.noOfFailure||0)>0?'bad':'good')}
                ${barRow('PDU Session Establishment',`${pduS.noOfpduEstSuccess??0}/${pduS.noOfpduEstReq??0} (Failures: ${pduS.noOfpduEstFailure??0})`,pduRate??100,+(pduS.noOfpduEstFailure||0)>0?'bad':'good')}
                ${barRow('PDU Session Release',`${relS.noOfpduReleaseSuccess??0}/${relS.noOfpduReleaseReq??0}`,relRate??100,'good')}
            </section>`

            // Card 3: SMF PFCP Signaling & Live Throughput
            const pfcpEstRate=pct(pfcpS.ue_sucessEstReq,pfcpS.ue_totalEstReq)
            const pfcpModRate=pct(pfcpS.ue_sucessModReq,pfcpS.ue_totalModReq)
            const pfcpDelRate=pct(pfcpS.ue_sucessDelReq,pfcpS.ue_totalDelReq)
            const pfcpStatus=((anData.smf_pfcp_status||{}).pfcpStatus||[{}])[0]?.nfStatus||'UNKNOWN'
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-solid fa-network-wired"></i> SMF PFCP N4 &amp; Live Throughput</h4><span class="an-src">SMF :9090 APIs</span></div>
                <div class="an-kpis">
                    <div class="an-kpi"><span>PFCP State</span><strong class="${pfcpStatus==='PFCP_Associated'?'good':'bad'}">${esc(pfcpStatus.replace(/^PFCP_/,''))}</strong></div>
                    <div class="an-kpi"><span>CP Assoc Req/Resp</span><strong>${esc(pfcpS.smf_to_upf_total_cp_assoc_req??0)} / ${esc(pfcpS.upf_to_smf_total_cp_assoc_resp??0)}</strong></div>
                    <div class="an-kpi"><span>SMF Uplink</span><strong>${esc(tpLatest.ulData??0)}</strong></div>
                    <div class="an-kpi"><span>SMF Downlink</span><strong>${esc(tpLatest.dlData??0)}</strong></div>
                </div>
                ${barRow('PFCP UE Est Success',`${pfcpS.ue_sucessEstReq??0}/${pfcpS.ue_totalEstReq??0}`,pfcpEstRate??100,'good')}
                ${barRow('PFCP UE Mod Success',`${pfcpS.ue_sucessModReq??0}/${pfcpS.ue_totalModReq??0}`,pfcpModRate??100,'good')}
                ${barRow('PFCP UE Del Success',`${pfcpS.ue_sucessDelReq??0}/${pfcpS.ue_totalDelReq??0}`,pfcpDelRate??100,'good')}
                <small>SMF Slices: ${smfSlices.map(s=>`SST ${s.sst}/SD ${s.sd} (${s.dnn||'dnn'})`).join(', ')||'—'}</small>
            </section>`
        }

        if(showDp){
            // Card 3b: Real-Time User-Plane Throughput & Live UE Sessions (TimescaleDB sess_stats + n3_n4_n6_stats)
            const lt = snapshot?.live_throughput || {}
            const topSess = lt.top_sessions || []
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-solid fa-bolt"></i> Live User-Plane Throughput &amp; UE Traffic</h4><span class="an-src">TimescaleDB sess_stats + SMF</span></div>
                <div class="an-kpis">
                    <div class="an-kpi"><span>Total Rate</span><strong class="good">${esc(lt.label||'0 bps')}</strong></div>
                    <div class="an-kpi"><span>UL / DL</span><strong>${esc(lt.ul_label||'0 bps')} / ${esc(lt.dl_label||'0 bps')}</strong></div>
                    <div class="an-kpi"><span>Packet Rate</span><strong class="violet">${esc(Math.round(lt.pps||0))} pps</strong></div>
                    <div class="an-kpi"><span>Flowing UEs</span><strong class="good">${esc(lt.active_traffic_ues??0)}</strong></div>
                </div>
                ${topSess.length?`<div style="display:flex;justify-content:space-between;align-items:center;margin:.35rem 0 .25rem;"><small style="color:var(--soft);font-weight:600;">${topSess.length} recent session(s) in TimescaleDB · sorted by highest traffic</small></div><div class="an-table-wrap an-table-scroll"><table class="an-table"><thead><tr><th>IMSI</th><th>UE IP</th><th>gNB</th><th>UL / DL Pkts</th><th>UL / DL Volume</th></tr></thead><tbody>${topSess.map(u=>`<tr><td><b>${esc(u.imsi)}</b></td><td>${esc(u.ip||'—')}</td><td>gNB ${esc(u.gnb_id)}</td><td>${esc(u.ul_packets)} / ${esc(u.dl_packets)}</td><td>${esc(bytesFmt(u.ul_bytes))} / ${esc(bytesFmt(u.dl_bytes))}</td></tr>`).join('')}</tbody></table></div>`:'<small>No active UE data-plane traffic rows in sess_stats yet. Start UE ping/iperf traffic to stream live per-UE counters.</small>'}
            </section>`

            // Card 4: TimescaleDB N3/N4/N6 Interface Breakdown
            const ifaces=ts.interfaces||[]
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-solid fa-gauge-high"></i> UPF N3 / N4 / N6 Interfaces (15m)</h4><span class="an-src">TimescaleDB</span></div>
                ${ifaces.length?`<div class="an-table-wrap"><table class="an-table"><thead><tr><th>Interface</th><th>RX / TX Pkts</th><th>Drops</th><th>Drop %</th><th>Volume</th></tr></thead><tbody>${ifaces.map(r=>`<tr><td><b>${esc(r.interface)}</b></td><td>${esc(r.rx_packets)} / ${esc(r.tx_packets)}</td><td>${esc(r.drops)}</td><td><b style="color:${r.drop_rate_pct>=5?'var(--bad)':r.drop_rate_pct>=1?'var(--warn)':'var(--good)'}">${Number(r.drop_rate_pct||0).toFixed(2)}%</b></td><td>${esc(bytesFmt((r.rx_bytes||0)+(r.tx_bytes||0)))}</td></tr>`).join('')}</tbody></table></div>`:'<small>No interface packet rows in the last 15 minutes.</small>'}
                ${(ts.gnb_throughput||[]).length?`<small><b>gNodeB Throughput (latest):</b> ${ts.gnb_throughput.slice(0,3).map(g=>`gNB ${g.gnb_id}: DL ${g.avg_dl_throughput} / UL ${g.avg_ul_throughput}`).join(' · ')}</small>`:''}
            </section>`

            // Card 5: MongoDB Subscribers & Network Slice Capacity + TimescaleDB Latencies
            const slices=mg.slices||[]
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-solid fa-layer-group"></i> Subscribers, Slices &amp; Latency</h4><span class="an-src">MongoDB + TimescaleDB</span></div>
                <div class="an-kpis">
                    <div class="an-kpi"><span>Provisioned Subs</span><strong class="good">${esc(mg.subscriber_count??0)}</strong></div>
                    <div class="an-kpi"><span>Configured Slices</span><strong>${esc(slices.length)}</strong></div>
                    <div class="an-kpi"><span>Active Sites</span><strong>${esc((mg.sites||[]).length)}</strong></div>
                    <div class="an-kpi"><span>Handovers (30m)</span><strong>${esc((ts.handovers||[]).reduce((a,b)=>a+(+b.handover_count||0),0))}</strong></div>
                </div>
                ${slices.map(s=>{
                    const maxU=+s.maxUeCount||100, actU=+s.totalActiveUeCount||0
                    return barRow(`Slice SST=${s.sst} SD=${s.sd} (${s.sliceType||'eMBB'})`,`${actU} / ${maxU} UEs`,(actU/Math.max(1,maxU))*100,'violet')
                }).join('')||'<small>No slices returned from MongoDB SliceConfigration.</small>'}
                ${(ts.amf_latency||[]).length?`<small><b>AMF Procedures (15m):</b> ${ts.amf_latency.slice(0,3).map(a=>`${a.message_procedure}: ${a.avg_latency_ms}ms (max ${a.max_latency_ms}ms)`).join(' · ')}</small>`:''}
            </section>`

            // Card 6: Alarms & Session/UE Failure Breakdown
            const sev=my.alarms_by_severity||{}, byNf=my.alarms_by_nf||{}
            const fails=[...(ts.session_failures||[]),...(ts.ue_failures||[])]
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-solid fa-triangle-exclamation"></i> Alarms &amp; Failure Distribution</h4><span class="an-src">MySQL backend_db</span></div>
                <div class="an-kpis">
                    <div class="an-kpi"><span>Recent Alarms</span><strong>${esc(my.alarms_total??0)}</strong></div>
                    <div class="an-kpi"><span>Critical</span><strong class="${(sev.critical||0)>0?'bad':'good'}">${esc(sev.critical??0)}</strong></div>
                    <div class="an-kpi"><span>Warning</span><strong class="${(sev.warning||0)>0?'warn':'good'}">${esc(sev.warning??0)}</strong></div>
                    <div class="an-kpi"><span>PDU/UE Fails (30m)</span><strong class="${fails.length?'warn':'good'}">${esc(fails.length)}</strong></div>
                </div>
                ${Object.entries(byNf).map(([nf,cnt])=>barRow(`Alarms on ${nf}`,`${cnt} events`,(cnt/Math.max(1,my.alarms_total||1))*100,'warn')).join('')||'<small>Zero active alarms in backend_db.alarm_model.</small>'}
            </section>`
        }

        if(showAi){
            // Card 7: AI / ML Anomaly Engine & 60s Log Stream
            const rd=aiE.risk_distribution||{}, ls=aiE.log_stream_60s||{}
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-solid fa-microchip"></i> ML Anomaly Engine &amp; 60s Log Stream</h4><span class="an-src">MySQL network_ai</span></div>
                <div class="an-kpis">
                    <div class="an-kpi"><span>DB Snapshots</span><strong class="violet">${esc(aiE.persisted_snapshots??0)}</strong></div>
                    <div class="an-kpi"><span>60s Log Lines</span><strong>${esc(ls.lines??0)}</strong></div>
                    <div class="an-kpi"><span>60s ERR / WARN</span><strong class="${(ls.errors||0)>0?'bad':'good'}">${esc(ls.errors??0)} / ${esc(ls.warns??0)}</strong></div>
                    <div class="an-kpi"><span>CRITICAL / WARN ML</span><strong class="${(rd.CRITICAL||0)>0?'bad':'good'}">${esc(rd.CRITICAL??0)} / ${esc(rd.WARNING??0)}</strong></div>
                </div>
                ${mlSpark(aiE.predictions_timeline||[])}
                ${(ls.top_signatures||[]).length?`<small><b>Top 60s Log Signatures:</b> ${ls.top_signatures.slice(0,2).map(s=>`${esc(s.msg)} (${s.count}x)`).join(' · ')}</small>`:''}
            </section>`

            // Card 8: Docker 5G Core Fleet & Restart Leaderboard
            const cList=fl.containers||[]
            html+=`<section class="an-card">
                <div class="an-card-head"><h4><i class="fa-brands fa-docker"></i> Docker 5G Core Fleet &amp; Restarts</h4><span class="an-src">192.168.2.7:2375</span></div>
                <div class="an-kpis">
                    <div class="an-kpi"><span>Running</span><strong class="good">${esc(fl.running??0)} / ${esc(fl.total??0)}</strong></div>
                    <div class="an-kpi"><span>Stopped</span><strong class="${(fl.stopped||0)>0?'bad':'good'}">${esc(fl.stopped??0)}</strong></div>
                    <div class="an-kpi"><span>Flapping (&ge;2x)</span><strong class="${(fl.flapping_count||0)>0?'bad':'good'}">${esc(fl.flapping_count??0)}</strong></div>
                </div>
                <div class="an-table-wrap"><table class="an-table"><thead><tr><th>Container</th><th>Status</th><th>Restarts</th><th>OOM</th></tr></thead><tbody>${cList.slice(0,8).map(c=>`<tr><td><b>${esc(c.name)}</b></td><td style="color:${String(c.status).toLowerCase()==='running'?'var(--good)':'var(--bad)'}">${esc(c.status)}</td><td><b style="color:${c.restart_count>=2?'var(--bad)':c.restart_count>0?'var(--warn)':'var(--mid)'}">${esc(c.restart_count)}x</b></td><td>${c.oom_killed?'YES':'No'}</td></tr>`).join('')}</tbody></table></div>
            </section>`
        }

        html+='</div>'
        root.innerHTML=html
    }
    async function loadAnalytics(showBusy=false){
        const btnEl=$('btn-refresh-analytics')
        if(showBusy&&btnEl){btnEl.disabled=true;btnEl.classList.add('is-spinning')}
        if(!anData&&$('analytics-rich'))$('analytics-rich').innerHTML=renderAnalyticsSkeleton()
        try{
            const res=await fetch('/api/analytics/overview')
            if(res.ok){anData=await res.json();renderAnalytics()}
        }catch(e){console.error('Analytics fetch failed',e)}
        finally{if(btnEl){btnEl.disabled=false;btnEl.classList.remove('is-spinning')}}
    }
    all('#an-subtabs .an-pill').forEach(b=>b.onclick=()=>{
        anSub=b.dataset.an||'all'
        all('#an-subtabs .an-pill').forEach(x=>x.classList.toggle('active',x===b))
        renderAnalytics()
    })
    if($('btn-refresh-analytics'))$('btn-refresh-analytics').onclick=()=>loadAnalytics(true)

    function view(tab){
        mode=tab
        sheet.hidden=tab==='live'
        sheet.classList.toggle('wide-sheet',tab==='trends'||tab==='predict')
        inspector.hidden=true;selected=null
        closePop()
        tabs.forEach(t=>t.setAttribute('aria-current',t.dataset.tab===tab?'page':'false'))
        if(tab!=='trends')stopAnTimer()
        if(tab==='live')return
        $('sheet-name').textContent=tabs.find(t=>t.dataset.tab===tab).firstChild.nextSibling.textContent.trim()
        if(tab==='trends'){drawPlots();loadAnalytics(false);startAnTimer()}
        sheet.scrollTop=0
    }
    $('dismiss-sheet').onclick=overview
    if($('activity'))$('activity').onclick=()=>{
        overview();sheet.hidden=false;$('sheet-name').textContent='Live activity'
    }
    if($('close-ai'))$('close-ai').onclick=()=>space.classList.add('collapsed')
    if($('open-ai'))$('open-ai').onclick=()=>space.classList.remove('collapsed')
    $('expand-map').onclick=()=>{
        const large=space.classList.toggle('immersive')
        $('expand-map').title=large?'Restore workspace':'Expand topology'
        $('expand-map').setAttribute('aria-label',$('expand-map').title)
        $('expand-map').querySelector('use').setAttribute('href','/static/vendor/glyphs.svg#'+(large?'Shrink':'Expand'))
    }
    // Keep runtime information visible on narrower displays via the Infrastructure panel.
    const runtimeInfo=elem('div','','infra-event')
    runtimeInfo.textContent='Runtime · Awaiting status'
    if($('tab-infra'))$('tab-infra').prepend(runtimeInfo)
    const impact=$('sim-strip')
    function simulation(alert){
        if(!impact)return
        impact.hidden=!state().demoFaultActive
        simValue=numeric(alert?.snapshot?.packet_drop_pct)
        if(impact.hidden){
            $('kpi-drop').textContent='—'
            $('risk-level-text').textContent='Syncing'
            $('risk-pill').className='pill pill-risk'
        }else{
            impact.textContent='Server scenario · Map and diagnosis may reflect a simulated fault.'
            $('kpi-drop').textContent=simValue==null?'—':simValue.toFixed(1)+'%'
        }
        document.body.classList.toggle('scenario',!impact.hidden)
        all('.metric')[2].querySelector('span').lastChild.nodeValue=impact.hidden?'UPF packet loss':'Simulated loss'
        sync()
    }
    function sync(){
        const t=$('sync-state'),s=state(),stale=last&&Date.now()-last>10000
        t.textContent=(!s.autoUpdateEnabled?'Paused':!last?'Awaiting telemetry':stale?'Stale':'Synced')+(last?' · '+time(last):'')
        t.classList.toggle('warning',!!stale||!s.autoUpdateEnabled)
        document.body.classList.toggle('old',!!stale)
        $('sync-state').title='Last successful infrastructure response. Marked stale after 10 seconds.'
        if(refreshing){
            $('risk-level-text').textContent='Verifying'
            $('risk-pill').className='pill pill-risk'
        }
        if(topology.show&&!topology.story)showSummary()
    }
    function runtime(r){
        services=r?.services||[]
        runtimeInfo.textContent='Runtime · '+(r?.mode||'Unavailable')+' · '+services.length+' listed services'
    }
    function inspect(id){
        if(!id){inspector.hidden=true;selected=null;return}
        if(!nodes[id])return
        overview()
        selected=id;inspector.hidden=false
        const header=elem('div','','sheet-title')
        const close=btn('×',()=>window.resetCameraView())
        close.className='iconbtn';close.setAttribute('aria-label','Close inspector')
        header.append(elem('h2',nameOf(id)),close)
        inspector.replaceChildren(header,elem('div','','readings'))
        const nav=elem('div','','connections')
        nav.id='inspector-links'
        inspector.append(elem('h4','Live verified connections'),nav)
        if(window.__DEV_MODE__){
            const ask=btn('Ask NIRAL AI',()=>promptAI('Investigate '+nodes[id]?.meta.label+' and its connected components.', id))
            inspector.append(ask)
        }
        showNode()
    }
    function showNode(){
        if(!selected||inspector.hidden)return
        const n=nodes[selected]
        if(!n){inspect(null);topology.reset();return}
        const key = selected.startsWith('niralos-') ? selected.split('-')[1] : nameOf(selected).toLowerCase()
        const nf=snapshot?.nf_status_map?.[key], service=services.find(s=>s.name===nf?.nf_name||s.name===n.meta.label)
        const list=inspector.querySelector('.readings')
        const metric=(v,unit)=>numeric(v)>0?v+unit:'—'
        const row=(k,v)=>{const r=elem('div','','bench-kv');r.append(elem('span',k),elem('b',v));list.append(r)}
        const liveMap = state().liveLinksMap || {}
        const nav = inspector.querySelector('#inspector-links')
        if (nav) {
            nav.replaceChildren()
            for (const link of links().filter(l => l.from === selected || l.to === selected)) {
                const other = link.from === selected ? link.to : link.from
                const lk = liveMap[`${link.from}__${link.to}`] || liveMap[`${link.to}__${link.from}`] || null
                const st = lk?.state || 'healthy'
                const card = document.createElement('button')
                card.type = 'button'
                card.className = 'live-link-card'
                card.onclick = () => window.focusNode(other)
                card.innerHTML =
                    `<div class="live-link-top">` +
                    `<span><i class="live-link-dot ${st}"></i>${nameOf(other)} · ${lk?.protocol || link.label}</span>` +
                    `<span class="mini-tag ${st === 'critical' ? 'critical' : (st === 'warning' ? 'warning' : 'normal')}">${st.toUpperCase()}</span>` +
                    `</div>` +
                    (lk?.metric ? `<div class="live-link-metric">${lk.metric}</div>` : '') +
                    (lk?.evidence ? `<div class="live-link-proof">${lk.evidence}</div>` : '')
                nav.append(card)
            }
        }
        list.replaceChildren(elem('h3',n.meta.label))
        const appendUeTable = (sessions) => {
            if (!sessions || !sessions.length) return
            const wrap = document.createElement('div')
            wrap.className = 'an-table-wrap an-table-scroll'
            wrap.style.marginTop = '.45rem'
            wrap.innerHTML = `<table class="an-table"><thead><tr><th>IMSI</th><th>UE IP</th><th>UL/DL Pkts</th><th>Vol</th></tr></thead><tbody>${sessions.map(u => `<tr><td><b>${esc(String(u.imsi).slice(-6))}</b></td><td>${esc(u.ip || '—')}</td><td>${esc(u.ul_packets)}/${esc(u.dl_packets)}</td><td>${esc(bytesFmt((u.ul_bytes || 0) + (u.dl_bytes || 0)))}</td></tr>`).join('')}</tbody></table>`
            list.append(wrap)
        }
        if(selected.startsWith('ue-')||selected.startsWith('gnb-')){
            const gId = selected.replace(/^ue-cluster-/, '').replace(/^gnb-/, '')
            const lt = snapshot?.live_throughput || {}
            const allSess = lt.top_sessions || []
            const gSessions = allSess.filter(u => !gId || String(u.gnb_id) === gId)
            const gFlowing = gSessions.filter(u => (u.ul_bytes + u.dl_bytes) > 0).length
            const totalB = allSess.reduce((a, u) => a + (u.ul_bytes || 0) + (u.dl_bytes || 0), 0)
            const gB = gSessions.reduce((a, u) => a + (u.ul_bytes || 0) + (u.dl_bytes || 0), 0)
            const share = gFlowing === 0 ? 0 : (totalB > 0 ? (gB / totalB) : 0)
            const gKbps = Number(lt.total_kbps || 0) * share
            const gPps = Math.round(Number(lt.pps || 0) * share)
            const fmtR = k => k >= 1e6 ? (k / 1e6).toFixed(2) + ' Gbps' : k >= 1e3 ? (k / 1e3).toFixed(2) + ' Mbps' : k >= 1 ? k.toFixed(1) + ' Kbps' : k > 0 ? Math.round(k * 1000) + ' bps' : '0 bps'
            list.append(elem('p',n.meta.sub),elem('small',n.meta.pill))
            row('Flowing UEs (sess_stats)', String(gFlowing))
            row('Live throughput', fmtR(gKbps))
            row('Packet rate', `${gPps} pps`)
            appendUeTable(gSessions)
        }else if(selected.startsWith('db-')){
            const group=(snapshot?.databases||[]).filter(d=>selected.includes(d.key.split('_')[0].replace('timescaledb','timescale').replace('mongodb','mongo')))
            group.forEach(d=>{row(d.name,d.healthy?'Online':'Offline');list.append(elem('small',d.host+':'+d.port))})
        }else if(selected==='ai-brain'){
            row('Hermes',snapshot?.hermes?.healthy==null?'—':snapshot.hermes.healthy?'Online':'Offline')
            if(snapshot?.hermes?.version)row('Version',snapshot.hermes.version)
        }else if(selected==='data-network'){
            list.append(elem('p','N6 · Internet / applications'))
            const lt=snapshot?.live_throughput||{}
            row('Live throughput',lt.label||'0 bps')
            row('UL / DL rate',`${lt.ul_label||'0 bps'} / ${lt.dl_label||'0 bps'}`)
            row('Packet rate',`${Math.round(lt.pps||0)} pps`)
            row('Flowing UEs (sess_stats)',String(lt.active_traffic_ues??0))
            appendUeTable(lt.top_sessions || [])
        }else{
            const cname = nf?.nf_name || n.meta.label
            row('Service',nf?.online==null?service?.status||'—':nf.online?'Online':'Offline')
            if(nf?.container_ip)row('Address',nf.container_ip)
            const rc = nf?.restart_count ?? 0
            const rRow = elem('div','','bench-kv')
            const rBtn = btn((rc>0?rc+'x · Inspect restarts →':'0 · View logs →'),()=>window.openContainerForensics(cname, selected))
            rBtn.className = 'restart-inspect-btn' + (nf?.has_crash_logs ? ' bad' : (rc>0 ? ' warn' : ''))
            rBtn.title = 'Click to inspect restart timeline, exit code, crash signatures & live Docker logs'
            rRow.append(elem('span','Restarts'), rBtn)
            list.append(rRow)
            if(nf?.last_restart_reason){
                const why = elem('small', nf.last_restart_reason, 'restart-why')
                list.append(why)
            }
            if(key==='amf')row('Registration latency',$('kpi-amf-lat').textContent)
            if(key==='upf'){
                const lt=snapshot?.live_throughput||{}
                row(state().demoFaultActive?'Scenario loss':'Packet loss',$('kpi-drop').textContent)
                row('Live throughput',lt.label||'0 bps')
                row('UL / DL · PPS',`${lt.ul_label||'0 bps'} / ${lt.dl_label||'0 bps'} · ${Math.round(lt.pps||0)} pps`)
                row('Flowing UEs',String(lt.active_traffic_ues??0))
                appendUeTable(lt.top_sessions || [])
            }
            if(key==='smf')row('N4 link',$('kpi-pfcp').textContent)
            const liveCpu = nf?.cpu_pct != null ? Number(nf.cpu_pct) : (service?.cpu_pct != null ? Number(service.cpu_pct) : null)
            const liveMem = nf?.memory_mb != null ? Number(nf.memory_mb) : (service?.memory_mb != null ? Number(service.memory_mb) : null)
            if(liveCpu !== null || liveMem !== null){
                const limGb = nf?.memory_limit_gb ? ` / ${Number(nf.memory_limit_gb).toFixed(2)} GiB` : ''
                const mPct = nf?.memory_pct != null ? ` (${Number(nf.memory_pct).toFixed(2)}%)` : ''
                row('CPU (live)', liveCpu !== null ? liveCpu.toFixed(2) + '%' : '—')
                row('Memory (live)', liveMem !== null ? `${liveMem.toFixed(2)} MiB${limGb}${mPct}` : '—')
            }
        }
        const count=state().cachedNotifications.filter(a=>a.component===n.meta.label||a.component===nf?.nf_name).length
        if(count)row('Recent incident records',count)
    }
    // Source availability guards apply only to display, never to detection or status calculations.
    function measurements(data){
        const s=data.summary||{}, db=k=>data.databases?.find(d=>d.key===k)?.healthy
        const amf=s.amf_api_status==='ok'||s.amf_data_source==='timescaledb_live_data'
        return [
            amf?numeric(s.active_ues):null,
            db('mysql_backend')===true?numeric(s.nf_count):null,
            db('timescaledb')===true?numeric(s.packet_drop_pct):null,
            s.amf_api_status==='ok'&&numeric(s.amf_latency_ms)>0?Math.round(s.amf_latency_ms):null,
            s.smf_api_status==='ok'&&s.pfcp_state&&s.pfcp_state!=='UNKNOWN'?String(s.pfcp_state).replace(/^PFCP_/,'').replaceAll('_',' '):null,
            amf?numeric(s.gnb_count):null,
            db('timescaledb')&&numeric(s.upf_latency_ms)>0?numeric(s.upf_latency_ms):null,
            null,
            numeric(s.throughput_kbps)
        ]
    }
    const names=['Active UEs','Network functions','UPF packet loss','AMF latency','PFCP link','Connected gNodeBs','UPF latency','Restarts','Live throughput']
    const units=['','','%',' ms','','',' ms','',' Kbps']
    const metricEls=all('.metric')
    const format=(v,i)=>word(v==null?null:i===2?v.toFixed(2):v,units[i])
    let highlight=0
    metricEls.forEach((b,i)=>b.onclick=()=>{highlight=i;tabs.find(t=>t.dataset.tab==='trends')?.click()})
    function telemetry(data){
        snapshot=data
        last=Date.now()
        const v=measurements(data)
        $('kpi-ues').textContent=word(v[0])+' / '+word(v[5])
        $('pods-state-tag').textContent=word(v[1])
        if(!state().demoFaultActive)$('kpi-drop').textContent=format(v[2],2)
        $('kpi-amf-lat').textContent=format(v[3],3)
        $('kpi-pfcp').textContent=word(v[4])
        $('kpi-pfcp').classList.toggle('up',v[4]==='Associated')
        $('kpi-pfcp').title=data.summary?.pfcp_state||'Not available'
        if($('kpi-throughput')){
            const lt=data.live_throughput||{}
            $('kpi-throughput').textContent=data.summary?.throughput_label||'0 bps'
            $('kpi-throughput').title=`UL ${lt.ul_label||'0 bps'} · DL ${lt.dl_label||'0 bps'} · ${Math.round(lt.pps||0)} pps · ${lt.active_traffic_ues??0} flowing UEs`
        }
        if($('last-event'))$('last-event').textContent=data.live_activity?.[0]||'No recent activity'
        if(v[2]==null||v[1]==null||v[0]==null||v[4]==null){
            if($('risk-level-text').textContent==='NORMAL')$('risk-level-text').textContent='Partial data'
        }
        refreshing=false
        for(const [id,n] of Object.entries(nodes)){
            const key=nameOf(id).toLowerCase()
            const info=data.nf_status_map?.[key]
            let label
            if(id.startsWith('gnb-'))label='gNB '+id.slice(4)
            else if(id.startsWith('ue-')){
                const m=String(n.meta.label||'').match(/\d+/)
                label=(m?m[0]:(data.summary?.active_ues??0))+' UEs'
            }else if(id==='niralos-upf-01' && Number(data.summary?.throughput_kbps||0)>0){
                label='UPF · '+(data.summary?.throughput_label||'')
            }else if(id==='data-network' && Number(data.summary?.throughput_kbps||0)>0){
                label='Data · '+(data.summary?.throughput_label||'')
            }else label=nameOf(id)
            n.publicName=label
            const shown=topology.show?nameOf(id):label
            if(n.anchor.textContent!==shown)n.anchor.textContent=shown
            n.anchor.classList.toggle('attention',n.meta.accent==='#f59e0b')
        }
        const counts=Object.values(data.nf_status_map||{}).map(n=>numeric(n.restart_count)).filter(n=>n!=null)
        if(counts.length)v[7]=counts.reduce((a,b)=>a+b,0)
        timeline.push({t:last,v})
        if(timeline.length>900)timeline.shift()
        for(let i=0;i<4;i++){
            const mini=metricEls[i].querySelector('.trend')
            mini.replaceChildren()
            if(v[i]!=null&&timeline.length>1)mini.append(spark(timeline.slice(-36),i,true))
        }
        if(metricEls[5]){
            const mini=metricEls[5].querySelector('.trend')
            if(mini){
                mini.replaceChildren()
                if(v[8]!=null&&timeline.length>1)mini.append(spark(timeline.slice(-36),8,true))
            }
        }
        if(mode==='trends')drawPlots()
        showNode();sync()
    }
    names.push('Reported NF restarts')
    units.push('')
    function spark(rows,i,small){
        const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
        const width=small?92:320,height=small?25:80
        svg.setAttribute('viewBox','0 0 '+width+' '+height)
        svg.setAttribute('preserveAspectRatio','none')
        const numbers=rows.map(r=>r.v[i]).filter(n=>n!=null)
        const lo=Math.min(...numbers),hi=Math.max(...numbers)
        let d='',restart=true
        for(const r of rows){
            if(r.v[i]==null){restart=true;continue}
            const x=width*(r.t-rows[0].t)/Math.max(1,rows.at(-1).t-rows[0].t)
            const y=hi===lo?height*.5:3+(height-6)*(hi-r.v[i])/(hi-lo)
            d+=(restart?'M':'L')+x.toFixed(2)+' '+y.toFixed(2)
            restart=false
        }
        svg.innerHTML='<path d="'+d+'" stroke="currentColor" fill="none" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>'
        if(small && numbers.length>1){
            const dot=document.createElementNS(svg.namespaceURI,'circle')
            dot.setAttribute('cx',width)
            dot.setAttribute('cy',hi===lo?height/2:3+(height-6)*(hi-numbers.at(-1))/(hi-lo))
            dot.setAttribute('r',2.6)
            dot.setAttribute('fill','currentColor')
            svg.append(dot)
        }
        return svg
    }
    function drawPlots(){
        const select=$('range')
        const span=(last-timeline[0]?.t)/60000
        for(const mins of [1,5,15])if(span>=mins&&!select.querySelector('[value="'+mins+'"]'))select.add(new Option(mins+' min',mins))
        const rows=timeline.filter(r=>!+select.value||r.t>=last-select.value*60000)
        const root=$('plots')
        const list=[highlight,...names.map((_,i)=>i).filter(i=>i!==highlight)]
        root.replaceChildren()
        for(const i of list){
            const box=elem('div','','plot'),vals=rows.filter(r=>r.v[i]!=null)
            box.append(elem('b',names[i]),elem('strong',format(rows.at(-1)?.v[i],i)))
            if(i===4)box.append(elem('small','Latest control link state'))
            else if(vals.length>1){
                const graph=spark(rows,i,false)
                const text=elem('small',time(rows[0].t)+' – '+time(last)+' · '+vals.length+' readings')
                graph.onpointermove=e=>{
                    const t=rows[0].t+(last-rows[0].t)*(e.clientX-graph.getBoundingClientRect().left)/graph.clientWidth
                    const r=rows.reduce((a,b)=>Math.abs(t-a.t)<Math.abs(t-b.t)?a:b)
                    text.textContent=time(r.t)+' · '+format(r.v[i],i)
                }
                box.append(graph,text)
            }else box.append(elem('small',vals.length?'Collecting samples…':'No measurements available'))
            root.append(box)
        }
    }
    $('range').onchange=drawPlots
    function incident(n){
        const id=Object.keys(nodes).find(k=>nodes[k].meta.label===n.component||k===n.component||snapshot?.nf_status_map?.[nameOf(k).toLowerCase()]?.nf_name===n.component)
        const name=$('modal-title')
        $('incident-path')?.remove()
        const path=elem('div','','connections')
        path.id='incident-path'
        path.append(elem('span',[n.status,n.last_seen?time(n.last_seen):''].filter(Boolean).join(' · '),'chip'))
        if(id)path.append(btn('Locate '+nameOf(id),()=>{window.closeNotifModal();window.focusNode(id)}))
        name.after(path)
    }
    function promptAI(text, targetNode = null){
        space.classList.remove('collapsed','immersive')
        const clean = String(text || '').trim()
        if(!clean)return
        if(window.sendAIChatMessage){window.sendAIChatMessage(clean, { targetNode });return}
        if(window.askQuickQuestion){window.askQuickQuestion(clean, targetNode);return}
        if($('operator-query-input')){$('operator-query-input').value=clean;$('operator-query-input').focus()}
    }
    all('.questions button').forEach(b=>b.onclick=()=>promptAI(b.textContent.trim()))
    function start(){
        waiting=true
        if(ai)ai.classList.add('processing')
        if($('llm-mode-tag'))$('llm-mode-tag').textContent='In progress'
        if($('log-details'))$('log-details').open=true
    }
    function event(head,text,kind){
        if(head==='ERROR'){
            if(ai)ai.classList.remove('processing')
            waiting=false
            if($('llm-mode-tag'))$('llm-mode-tag').textContent='Error'
            if($('log-details'))$('log-details').open=true
        }
        if(head==='FIX EXECUTED'||head==='REMEDIATION COMPLETE'){
            refreshing=true
            if($('risk-level-text'))$('risk-level-text').textContent='Verifying'
            if($('risk-pill'))$('risk-pill').className='pill pill-risk'
            if($('log-details'))$('log-details').open=true
        }
    }
    function diagnosis(diag,ticket){
        waiting=false
        if(ai)ai.classList.remove('processing')
        const fallback=/fallback|deterministic/i.test(diag.llm_mode||'')
        const engine=fallback?'Rule-based':diag.llm_mode?.replaceAll('_',' ')||'Result'
        if($('llm-mode-tag')){$('llm-mode-tag').textContent=engine;$('llm-mode-tag').title=diag.llm_mode||'Source unavailable'}
        if(ai)ai.classList.add('has-diagnosis')
        if($('log-details'))$('log-details').open=false
        const score=numeric(diag.confidence)
        if($('diag-conf-tag'))$('diag-conf-tag').textContent=score==null?'Unscored':Math.round(score*100)+'% confidence'
        const target=ticket?.target||diag.recommended_action?.target
        const source=state().demoFaultActive?'Scenario result · '+engine:engine
        $('context-line')?.remove()
        const diagBox=$('diagnosis-box')
        if(diagBox){
            const context=elem('small',[source,target,time(Date.now())].filter(Boolean).join(' · '))
            context.id='context-line'
            diagBox.querySelector('.section-title')?.after(context)
        }
        const summary=[source,target,diag.root_cause,diag.rag_reference,diag.suggested_fix].filter(Boolean).join('\n')
        if(results.at(-1)?.summary!==summary){
            results.push({time:time(Date.now()),summary})
            if(results.length>30)results.shift()
        }
        // Never retain another diagnosis's action under a new result.
        if((!ticket||!diag.recommended_action?.action||diag.recommended_action.action==='inspect_only')&&$('approve-bar'))$('approve-bar').style.display='none'
    }
    if($('ai-history'))$('ai-history').onclick=()=>{
        const list=$('history-entries')
        list.replaceChildren()
        if(!results.length)list.append(elem('p','No results in this session.'))
        for(const entry of results.slice().reverse()){
            const item=elem('section','','source-group')
            const copy=btn('Copy',async()=>{
                try{await navigator.clipboard.writeText(entry.summary);copy.textContent='Copied'}catch{copy.textContent='Select the text to copy'}
            })
            item.append(elem('b',entry.time),elem('p',entry.summary),copy);list.append(item)
        }
        $('history').showModal()
    }
    let reviewing=null
    if($('btn-approve-fix'))$('btn-approve-fix').addEventListener('click',e=>{
        // Let the original inline handler run only after an explicit review of this ticket.
        if(confirming)return
        e.stopImmediatePropagation()
        const t=state().pendingActionTicket
        if(!t)return
        reviewing=t
        $('review-text').textContent='This sends an operational request to the configured server, including after a server scenario. '+t.action+' on '+t.target+' may interrupt service. Continue?'
        $('review').showModal()
        $('cancel-approval').focus()
    },true)
    let confirming=false
    $('cancel-approval').onclick=()=>$('review').close()
    $('confirm-approval').onclick=()=>{
        $('review').close()
        if(reviewing!==state().pendingActionTicket||!$('approve-bar')||$('approve-bar').style.display==='none'||topology.show)return
        try{confirming=true;if($('btn-approve-fix'))$('btn-approve-fix').click()}finally{confirming=false}
    }
    document.addEventListener('keydown',e=>{
        if(e.target.matches('.notif-card,.db-item,.node-item')&&['Enter',' '].includes(e.key)){e.preventDefault();e.target.click()}
        if(e.key!=='Escape'||document.querySelector('dialog[open]'))return
        if(topology.show)exitShow()
        else if($('notif-modal').style.display==='grid')window.closeNotifModal()
        else if(!field.closest('.popover').hidden||($('simulation-menu')&&!$('simulation-menu').hidden))closePop()
        else if(!inspector.hidden)window.resetCameraView()
        else if(!sheet.hidden)overview()
        else if(space.classList.contains('immersive'))$('expand-map').click()
    })
    // A local storyboard only. Neither advancing nor leaving calls a server action.
    const story=[
        ['Steady operation','Traffic passes through the user plane. Each blue link represents a core connection.'],
        ['Silent packet loss','The simulated UPF remains up while packets are dropped. Service availability alone misses the fault.'],
        ['Locate the fault','The UPF sits between the radio network and the data network. Its connected paths show the potential impact.'],
        ['Detect the anomaly','In this example, packet loss rises despite a running container. The watcher flags the discrepancy.'],
        ['Investigate the evidence','The walkthrough illustrates how NIRAL AI correlates telemetry, logs and runbooks. No AI request is made.'],
        ['Identify the cause','Example diagnosis — a degraded forwarding path at the UPF disrupts user traffic.'],
        ['Review a recommendation','An operator would verify the interface counters and review a remediation plan before taking action.'],
        ['Simulated recovery','The example ends with normal forwarding restored. No services were changed or live recovery inferred.']
    ]
    let saved,step=0,enteredFullscreen=false
    const show=$('show'),copy=$('show-copy')
    function showSummary(){
        if(!topology.show||topology.story)return
        const context=state().demoFaultActive?'Server scenario':$('sync-state').textContent+' · '+($('ws-pill').classList.contains('ws-ok')?'Stream connected':'Stream offline')
        const values=measurements(snapshot||{})
        const status=elem('div','','stage-status')
        const health=elem('strong',$('risk-level-text').textContent,$('risk-pill').className)
        status.append(health,elem('span',context))
        const items=elem('div','','stage-values')
        if(!state().demoFaultActive){
            for(const i of [0,5,2,3]){
                const label=elem('div',i===5?'gNodeBs':names[i])
                label.append(elem('strong',format(values[i],i)));items.append(label)
            }
        }
        const progress=all('.step.done').length
        const result=elem('span',waiting?'Investigation · '+progress+' of 4 steps':results.length?'Investigation available':'Monitoring','stage-ai')
        status.append(result)
        copy.replaceChildren(status,items)
    }
    function paintStory(){
        topology.storyFault=step>0&&step<7
        topology.storyAI=step>=4&&step<7
        $('back-step').disabled=step===0
        $('next-step').textContent=step===7?'Finish':'Next step'
        const heading=elem('div','','stage-status')
        heading.append(elem('b','Step '+(step+1)+' of 8'),elem('h2',story[step][0]))
        const progress=elem('div','','progress')
        story.forEach((_,i)=>progress.append(elem('i','',i<=step?'filled':'')))
        copy.replaceChildren(heading,elem('p',story[step][1]),progress)
    }
    function enterShow(demo){
        if(topology.show)return
        closePop()
        saved={...topology.save(),focus:demo?$('simulate'):document.activeElement,fullscreen:!!document.fullscreenElement,scroll:window.scrollY}
        topology.show=true;topology.story=demo
        $('labels').inert=true
        for(const [id,n] of Object.entries(nodes))n.anchor.textContent=nameOf(id)
        document.body.classList.add('showing')
        document.body.classList.toggle('story',demo)
        show.hidden=false
        $('show-mode').textContent=demo?'Simulation · Guided demo':'5G core · Presentation'
        $('next-step').hidden=$('back-step').hidden=!demo
        $('orbit-show').hidden=topology.reduced.matches
        topology.controls.autoRotate=false
        $('orbit-show').textContent='Start orbit'
        topology.size();topology.reset(true)
        if(demo){step=0;paintStory()}else showSummary()
        $('exit-show').focus({preventScroll:true})
        if(!document.fullscreenElement&&document.fullscreenEnabled){
            document.documentElement.requestFullscreen().then(()=>{
                if(!topology.show&&document.fullscreenElement)document.exitFullscreen().catch(()=>{})
                else enteredFullscreen=true
            }).catch(()=>{}) // The viewport layout is also usable in embedded browsers.
        }
    }
    function exitShow(){
        if(!topology.show)return
        show.hidden=true
        document.body.classList.remove('showing','story')
        enteredFullscreen=false
        topology.size()
        topology.restore(saved)
        $('labels').inert=false
        for(const [id,n] of Object.entries(nodes))n.anchor.textContent=n.publicName||nameOf(id)
        if(!saved.fullscreen&&document.fullscreenElement)document.exitFullscreen().catch(()=>{})
        saved.focus?.focus({preventScroll:true})
        window.scrollTo(0,saved.scroll)
    }
    document.addEventListener('fullscreenchange',()=>{
        if(enteredFullscreen&&!document.fullscreenElement)exitShow()
        if(topology.show){topology.size();topology.reset(true)}
    })
    $('present').onclick=()=>enterShow(false)
    if($('guide'))$('guide').onclick=()=>enterShow(true)
    $('exit-show').onclick=exitShow
    $('next-step').onclick=()=>{if(step===7)exitShow();else{step++;paintStory()}}
    $('back-step').onclick=()=>{if(step>0){step--;paintStory()}}
    $('orbit-show').onclick=()=>{
        const c=topology.controls;c.autoRotate=!c.autoRotate
        $('orbit-show').textContent=c.autoRotate?'Pause orbit':'Start orbit'
    }
    // Update freshness without another timer or a network request.
    let lastSyncCheck=0
    function freshness(){const now=Date.now();if(now-lastSyncCheck>2000){sync();lastSyncCheck=now}}
    return {freshness, view, inspect, incident, telemetry, sync, runtime, simulation, diagnosis, start, event}
}


