// api/static/app.js — NIRAL 5G AIOPS 3D Mission Control (100% Live 192.168.2.7 + 192.168.2.3)
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// ============================================================================
// GLOBAL STATE
// ============================================================================
let scene, camera, renderer, controls, raycaster, pointer;
import { arrange, createTopology, disposeObject } from './topology.js?v=studio25';
import { setupUI } from './studio.js?v=studio25';
let topology, ui;
let autoOrbit = false;
let demoFaultActive = false;
let degradedNodeId = null;
let selectedNodeId = null;
let brainScanningTarget = null;
let pendingActionTicket = null;
let ws = null;
let lastGnbSignature = '';
let prevLiveState = null;
let lastAutoInvestigateAt = 0;
let trafficSpeedMultiplier = 1.0;
let bannerTimeout = null;
let isFetchingInfra = false;
let autoUpdateEnabled = true;
let cachedNotifications = [];
let lastRenderedIncidentId = null;
let chatHistory = [];
let isChatBusy = false;
const chatQueue = [];
let liveLinksMap = {};

const nodeMeshes = {};          // id -> { group, coreMesh, ringMesh, labelSprite, baseColor, pos, meta }
const linksData = [];           // static links
const dynamicGnbNodes = [];     // dynamically spawned gNodeB 3D nodes matching real AMF gnbList
const dynamicGnbLinks = [];     // dynamically spawned N3/N2 links for real gNodeBs
let shockwaveMesh = null;
let brainBeamLine = null;
const clock = new THREE.Clock();

const CORE_NODES = [
    // 3GPP User Plane
    { id: 'niralos-upf-01', label: 'niralos-upf-1',  sub: 'UPF · Syncing...',        pos: [ 0.4, 0.4,  4.5], color: 0x10b981, shape: 'cylinder', scale: 1.35 },
    { id: 'data-network',   label: 'Data Network',   sub: 'N6 Internet / App',       pos: [ 6.6, 0.2,  4.5], color: 0x06b6d4, shape: 'icosahedron' },
    // 3GPP Control Plane (SBI)
    { id: 'niralos-amf-01', label: 'niralos-amf-1',  sub: 'AMF (:9091) · Syncing',   pos: [-4.8, 0.3, -5.4], color: 0x60a5fa, shape: 'box' },
    { id: 'niralos-nrf-01', label: 'niralos-nrf-1',  sub: 'NRF Discovery · Syncing', pos: [-0.4, 0.3, -6.5], color: 0xf472b6, shape: 'octahedron', scale: 0.95 },
    { id: 'niralos-smf-01', label: 'niralos-smf-1',  sub: 'SMF (:9090) · Syncing',   pos: [ 3.6, 0.3, -5.4], color: 0x818cf8, shape: 'box' },
    { id: 'niralos-udr-01', label: 'UDR / UDM',      sub: 'UDR·UDM·AUSF·PCF',        pos: [-10.0, 0.3, -5.6], color: 0x38bdf8, shape: 'box' },
    // 3GPP Subscriber DB (owned by UDR/Core)
    { id: 'db-mongo',       label: 'MongoDB',        sub: '192.168.2.7:27017',       pos: [-10.4, -0.1, -0.3], color: 0x34d399, shape: 'cylinder', scale: 0.88 },
    // NiralOS Management, Telemetry DBs & AI Observability Plane
    { id: 'niralos-sdn-01', label: 'SDN Controller', sub: 'NiralOS Controller :8082',pos: [ 8.6, 0.3, -4.6], color: 0x2dd4bf, shape: 'octahedron' },
    { id: 'db-timescale',   label: 'TimescaleDB',    sub: '192.168.2.7:5432',        pos: [11.6, -0.1,  0.2], color: 0x22d3ee, shape: 'cylinder', scale: 0.88 },
    { id: 'db-mysql',       label: 'MySQL (2 DBs)',  sub: '192.168.2.7:3306',        pos: [12.2, -0.1, -4.6], color: 0xfbbf24, shape: 'cylinder', scale: 0.88 },
    { id: 'ai-brain',       label: 'HERMES AI BRAIN',sub: '192.168.2.3:8642',        pos: [ 6.6, 1.15, -0.2], color: 0xa855f7, shape: 'brain', scale: 1.4 },
];

const CORE_LINKS = [
    // 3GPP User & Control Plane (TS 23.501)
    { from: 'niralos-upf-01', to: 'data-network',   label: 'N6 Data Plane', color: 0x10b981 },
    { from: 'niralos-smf-01', to: 'niralos-upf-01', label: 'N4 PFCP',       color: 0xc084fc },
    { from: 'niralos-amf-01', to: 'niralos-smf-01', label: 'N11 SBI',       color: 0x818cf8 },
    { from: 'niralos-amf-01', to: 'niralos-nrf-01', label: 'Nnrf SBI',      color: 0xf472b6 },
    { from: 'niralos-smf-01', to: 'niralos-nrf-01', label: 'Nnrf SBI',      color: 0xf472b6 },
    { from: 'niralos-nrf-01', to: 'niralos-udr-01', label: 'Nudr / SBI',    color: 0x38bdf8 },
    { from: 'niralos-udr-01', to: 'db-mongo',       label: 'MongoDB :27017',color: 0x34d399, dashed: true },
    // NiralOS Controller -> Core APIs & Telemetry Databases (exact real data flow)
    { from: 'niralos-sdn-01', to: 'niralos-amf-01', label: 'Core REST :9091', color: 0x2dd4bf, dashed: true },
    { from: 'niralos-sdn-01', to: 'niralos-smf-01', label: 'Core REST :9090', color: 0x2dd4bf, dashed: true },
    { from: 'niralos-sdn-01', to: 'niralos-upf-01', label: 'SDN / UPF',       color: 0x2dd4bf },
    { from: 'niralos-sdn-01', to: 'db-timescale',   label: 'TimescaleDB :5432', color: 0x22d3ee, dashed: true },
    { from: 'niralos-sdn-01', to: 'db-mysql',       label: 'MySQL :3306',     color: 0xfbbf24, dashed: true },
    // AI Observability Plane (read-only telemetry + Docker engine)
    { from: 'ai-brain', to: 'niralos-sdn-01', label: 'Docker & Core APIs', color: 0xa855f7, dashed: true },
    { from: 'ai-brain', to: 'db-timescale',   label: 'AI Metrics Read',    color: 0xa855f7, dashed: true },
    { from: 'ai-brain', to: 'db-mysql',       label: 'AI ML Sync',         color: 0xa855f7, dashed: true },
    { from: 'ai-brain', to: 'db-mongo',       label: 'AI Subs Context',    color: 0xa855f7, dashed: true },
];

// ============================================================================
// DYNAMIC 3D LABEL TEXTURE GENERATOR
// ============================================================================
function drawLabelCanvas(title, subtitle, accentHex = '#00f2fe', statusPill = '') {
    const canvas = document.createElement('canvas');
    canvas.width = 480;
    canvas.height = 124;
    const ctx = canvas.getContext('2d');

    ctx.fillStyle = 'rgba(5, 11, 24, 0.86)';
    ctx.strokeStyle = accentHex;
    ctx.lineWidth = 3.5;
    ctx.beginPath();
    ctx.roundRect(8, 8, 464, 108, 16);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = '#f8fafc';
    ctx.font = 'bold 27px Outfit, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(title, 240, 48);

    ctx.fillStyle = '#cbd5e1';
    ctx.font = '600 20px JetBrains Mono, monospace';
    ctx.fillText(subtitle, 240, 82);

    if (statusPill) {
        ctx.fillStyle = accentHex;
        ctx.font = 'bold 17px JetBrains Mono, monospace';
        ctx.fillText(statusPill, 240, 106);
    }
    return canvas;
}

function createTextSprite(title, subtitle, accentHex = '#00f2fe', statusPill = '') {
    const canvas = drawLabelCanvas(title, subtitle, accentHex, statusPill);
    const tex = new THREE.CanvasTexture(canvas);
    tex.needsUpdate = true;
    const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
    const sprite = new THREE.Sprite(mat);
    sprite.scale.set(4.8, 1.24, 1);
    return sprite;
}

function updateNodeLabel(nodeId, title, subtitle, accentHex, statusPill = '') {
    const entry = nodeMeshes[nodeId];
    if (!entry || !entry.labelSprite) return;
    entry.meta.pill = statusPill;
    entry.meta.accent = accentHex;
    if (entry.anchor) {
        entry.meta.label = title;
        entry.meta.sub = subtitle;
        return; // Screen-space labels keep their size and need no new GPU texture.
    }
    const canvas = drawLabelCanvas(title, subtitle, accentHex, statusPill);
    const newTex = new THREE.CanvasTexture(canvas);
    if (entry.labelSprite.material.map) {
        entry.labelSprite.material.map.dispose();
    }
    entry.labelSprite.material.map = newTex;
    entry.labelSprite.material.needsUpdate = true;
    entry.meta.label = title;
    entry.meta.sub = subtitle;
}

function createNodeObject(def) {
    def = arrange(def);
    const group = new THREE.Group();
    group.position.set(...def.pos);
    const s = def.scale || 1.0;

    let geo;
    if (def.shape === 'cone') geo = new THREE.ConeGeometry(0.68 * s, 1.7 * s, 6);
    else if (def.shape === 'cylinder') geo = new THREE.CylinderGeometry(0.95 * s, 0.95 * s, 1.3 * s, 6);
    else if (def.shape === 'icosahedron') geo = new THREE.IcosahedronGeometry(0.95 * s, 1);
    else if (def.shape === 'octahedron') geo = new THREE.OctahedronGeometry(0.85 * s, 0);
    else if (def.shape === 'brain') geo = new THREE.IcosahedronGeometry(0.9 * s, 2);
    else geo = new THREE.BoxGeometry(1.3 * s, 1.15 * s, 1.3 * s);

    const mat = new THREE.MeshStandardMaterial({
        color: def.color,
        emissive: def.color,
        emissiveIntensity: def.shape === 'brain' ? 0.65 : 0.34,
        metalness: 0.55,
        roughness: 0.25,
        wireframe: def.shape === 'brain',
    });

    const coreMesh = new THREE.Mesh(geo, mat);
    coreMesh.userData.nodeId = def.id;
    group.add(coreMesh);

    const ringGeo = new THREE.RingGeometry(1.18 * s, 1.32 * s, 32);
    const ringMat = new THREE.MeshBasicMaterial({
        color: def.color,
        side: THREE.DoubleSide,
        transparent: true,
        opacity: 0.65,
    });
    const ringMesh = new THREE.Mesh(ringGeo, ringMat);
    ringMesh.rotation.x = Math.PI / 2;
    ringMesh.position.y = -0.65;
    group.add(ringMesh);

    if (def.shape === 'brain') {
        const inner = new THREE.Mesh(
            new THREE.SphereGeometry(0.62 * s, 24, 24),
            new THREE.MeshBasicMaterial({ color: 0xc084fc, transparent: true, opacity: 0.85 })
        );
        inner.userData.nodeId = def.id;
        group.add(inner);
    }

    const hexStr = '#' + def.color.toString(16).padStart(6, '0');
    const labelSprite = createTextSprite(def.label, def.sub, hexStr, def.pill || '');
    labelSprite.position.set(0, 2.05 * s, 0);
    group.add(labelSprite);

    scene.add(group);
    const entry = {
        group,
        coreMesh,
        ringMesh,
        labelSprite,
        baseColor: def.color,
        pos: new THREE.Vector3(...def.pos),
        meta: { ...def },
    };
    nodeMeshes[def.id] = entry;
    topology.node(entry);
    return entry;
}

function createLinkObject(lnk) {
    const a = nodeMeshes[lnk.from].pos;
    const b = nodeMeshes[lnk.to].pos;

    const geo = new THREE.BufferGeometry().setFromPoints([a, b]);
    const mat = new THREE.LineBasicMaterial({
        color: lnk.color,
        transparent: true,
        opacity: lnk.dashed ? 0.28 : 0.68,
    });
    const line = new THREE.Line(geo, mat);
    scene.add(line);

    const packets = [];
    const pktCount = lnk.dashed ? 1 : 3;
    for (let i = 0; i < pktCount; i++) {
        const pMesh = new THREE.Mesh(
            new THREE.SphereGeometry(lnk.dashed ? 0.11 : 0.16, 12, 12),
            new THREE.MeshBasicMaterial({ color: lnk.color })
        );
        scene.add(pMesh);
        packets.push({
            mesh: pMesh,
            t: i / pktCount,
            speed: lnk.dashed ? 0.25 : (0.36 + Math.random() * 0.14),
        });
    }
    const link = { ...lnk, line, packets, baseColor: lnk.color };
    topology.link(link);
    return link;
}

// ============================================================================
// DYNAMIC gNodeB RECONCILIATION (EXACT LIVE COUNT FROM 192.168.2.7)
// ============================================================================
function syncDynamicGNodeBs(gnbs) {
    const sig = JSON.stringify((gnbs || []).map((g) => `${g.gnb_id}:${g.ip}`));

    // Update labels in place if same set of gNodeBs is connected
    if (sig === lastGnbSignature && dynamicGnbNodes.length > 0) {
        (gnbs || []).forEach((g) => {
            const nodeId = `gnb-${g.gnb_id}`;
            const ueNodeId = `ue-cluster-${g.gnb_id}`;
            updateNodeLabel(
                nodeId,
                `gNodeB-${g.gnb_id}`,
                `${g.ip} · TAC ${g.tac}`,
                '#38bdf8',
                `${g.ue_count} ACTIVE UEs`
            );
            updateNodeLabel(
                ueNodeId,
                `${g.ue_count} ACTIVE UEs`,
                `Attached to gNodeB-${g.gnb_id}`,
                g.ue_count > 0 ? '#34d399' : '#f59e0b',
                `${g.total_sessions || g.ue_count} PDU SESSIONS`
            );
        });
        return;
    }

    lastGnbSignature = sig;

    // Remove previous dynamic gNodeB + UE cluster meshes & links
    dynamicGnbNodes.forEach((id) => {
        if (nodeMeshes[id]) {
            nodeMeshes[id].anchor.remove();
            disposeObject(nodeMeshes[id].group);
            delete nodeMeshes[id];
        }
    });
    dynamicGnbNodes.length = 0;

    dynamicGnbLinks.forEach((lnk) => {
        disposeObject(lnk.line);
        lnk.packets.forEach((p) => disposeObject(p.mesh));
    });
    dynamicGnbLinks.length = 0;

    // Spawn exact real connected gNodeBs + attached 3D UE Cluster nodes
    const list = Array.isArray(gnbs) ? gnbs : [];
    const n = list.length;

    const spacing = n <= 2 ? 4.4 : (n <= 4 ? 3.5 : Math.max(2.6, 12.0 / n));
    list.forEach((g, idx) => {
        const nodeId = `gnb-${g.gnb_id}`;
        const ueNodeId = `ue-cluster-${g.gnb_id}`;
        const zOffset = n === 1 ? 4.6 : (4.4 + (idx - (n - 1) / 2) * spacing);

        createNodeObject({
            id: nodeId,
            label: `gNodeB-${g.gnb_id}`,
            sub: `${g.ip} · TAC ${g.tac}`,
            pill: `${g.ue_count} ACTIVE UEs`,
            pos: [-8.4, 0.25, zOffset],
            color: 0x38bdf8,
            shape: 'cone',
            scale: 1.1,
        });
        dynamicGnbNodes.push(nodeId);

        // Dedicated 3D UE Cluster node showing live attached UE count!
        createNodeObject({
            id: ueNodeId,
            label: `${g.ue_count} ACTIVE UEs`,
            sub: `Attached to gNodeB-${g.gnb_id}`,
            pill: `${g.total_sessions || g.ue_count} PDU SESSIONS`,
            pos: [-14.6, 0.15, zOffset],
            color: 0x34d399,
            shape: 'icosahedron',
            scale: 0.85,
        });
        dynamicGnbNodes.push(ueNodeId);

        // Wireless NR link (UEs -> gNodeB), N3 GTP-U link (gNodeB -> UPF), N2 NGAP link (gNodeB -> AMF)
        dynamicGnbLinks.push(createLinkObject({ from: ueNodeId, to: nodeId, label: '5G NR Radio', color: 0x34d399 }));
        dynamicGnbLinks.push(createLinkObject({ from: nodeId, to: 'niralos-upf-01', label: 'N3 GTP-U', color: 0x00f2fe }));
        dynamicGnbLinks.push(createLinkObject({ from: nodeId, to: 'niralos-amf-01', label: 'N2 NGAP', color: 0x60a5fa }));
    });
}

// ============================================================================
// THREE.JS SCENE INIT & ANIMATION LOOP
// ============================================================================
function init3DScene() {
    const container = document.getElementById('scene-container');
    scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2(0x030712, 0.02);

    camera = new THREE.PerspectiveCamera(48, window.innerWidth / window.innerHeight, 0.1, 200);
    camera.position.set(0, 12.5, 21.0);

    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setSize(container.clientWidth, container.clientHeight, false);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    container.appendChild(renderer.domElement);

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.06;
    controls.autoRotate = autoOrbit;
    controls.autoRotateSpeed = 0.32;
    controls.maxPolarAngle = Math.PI / 2.05;
    controls.minDistance = 7;
    controls.maxDistance = 40;

    raycaster = new THREE.Raycaster();
    pointer = new THREE.Vector2();

    scene.add(new THREE.AmbientLight(0x94a3b8, 1.15));
    const keyLight = new THREE.PointLight(0x00f2fe, 2.2, 65);
    keyLight.position.set(8, 16, 12);
    scene.add(keyLight);

    const purpleLight = new THREE.PointLight(0xa855f7, 2.0, 65);
    purpleLight.position.set(-10, 12, -10);
    scene.add(purpleLight);

    const grid = new THREE.GridHelper(46, 46, 0x0ea5e9, 0x0f172a);
    grid.position.y = -1.2;
    grid.material.opacity = 0.36;
    grid.material.transparent = true;
    scene.add(grid);

    const starGeo = new THREE.BufferGeometry();
    const starPos = [];
    for (let i = 0; i < 420; i++) {
        starPos.push((Math.random() - 0.5) * 72, Math.random() * 28 - 2, (Math.random() - 0.5) * 72);
    }
    starGeo.setAttribute('position', new THREE.Float32BufferAttribute(starPos, 3));
    scene.add(new THREE.Points(
        starGeo,
        new THREE.PointsMaterial({ color: 0x38bdf8, size: 0.11, transparent: true, opacity: 0.5 })
    ));

    topology = createTopology({scene, camera, controls, renderer, grid, keyLight, purpleLight, nodes: nodeMeshes});
    CORE_NODES.forEach((def) => createNodeObject(def));
    CORE_LINKS.forEach((lnk) => linksData.push(createLinkObject(lnk)));

    shockwaveMesh = new THREE.Mesh(
        new THREE.RingGeometry(1.2, 1.55, 48),
        new THREE.MeshBasicMaterial({ color: 0xef4444, side: THREE.DoubleSide, transparent: true, opacity: 0.0 })
    );
    shockwaveMesh.rotation.x = Math.PI / 2;
    scene.add(shockwaveMesh);

    const beamGeo = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3()]);
    brainBeamLine = new THREE.Line(
        beamGeo,
        new THREE.LineBasicMaterial({ color: 0xf43f5e, transparent: true, opacity: 0.0 })
    );
    scene.add(brainBeamLine);

    window.addEventListener('resize', onResize);
    renderer.domElement.addEventListener('click', onCanvasClick);
    ui = setupUI({topology, nodes: nodeMeshes, links: () => linksData.concat(dynamicGnbLinks),
        state: () => ({autoUpdateEnabled, demoFaultActive, pendingActionTicket, degradedNodeId, cachedNotifications, liveLinksMap})});
    animate();
}

function onResize() {
    topology.size();
}

function onCanvasClick(event) {
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);

    const targets = Object.values(nodeMeshes).filter(n => n.group.visible).map((n) => n.group);
    const hits = raycaster.intersectObjects(targets, true).filter(hit => hit.object.userData.nodeId);
    if (hits.length > 0) {
        const nodeId = hits[0].object.userData.nodeId;
        if (nodeId) window.focusNode(nodeId);
    }
}

function animate() {
    requestAnimationFrame(animate);
    const dt = Math.min(clock.getDelta(), 0.08);
    if (document.hidden) return;
    const elapsed = topology.reduced.matches ? 0 : clock.elapsedTime;
    const fault = topology.story ? (topology.storyFault ? 'niralos-upf-01' : null) : degradedNodeId;

    Object.entries(nodeMeshes).forEach(([id, n]) => {
        n.group.visible = !topology.story || !dynamicGnbNodes.includes(id);
        if (elapsed && (id === 'ai-brain' || id === 'data-network')) n.coreMesh.rotation.y += dt * 0.18;
        n.ringMesh.rotation.z -= 0.4 * dt;

        if (id === 'ai-brain') {
            n.group.position.y = n.pos.y + Math.sin(elapsed * 1.1) * 0.08;
        }

        const isFault = fault && id === fault;
        if (isFault) {
            const pulse = 0.5 + 0.5 * Math.sin(elapsed * 7.0);
            n.coreMesh.material.color.setHex(0xef4444);
            n.coreMesh.material.emissive.setHex(0xef4444);
            n.coreMesh.material.emissiveIntensity = 0.45 + pulse * 0.75;
            n.ringMesh.material.color.setHex(0xef4444);
        } else {
            n.coreMesh.material.color.setHex(n.baseColor);
            n.coreMesh.material.emissive.setHex(n.baseColor);
            n.coreMesh.material.emissiveIntensity = id === 'ai-brain' ? 0.65 : 0.34;
            n.ringMesh.material.color.setHex(n.baseColor);
        }
    });

    const allLinks = linksData.concat(dynamicGnbLinks);
    allLinks.forEach((lnk) => {
        const fromNode = nodeMeshes[lnk.from];
        const toNode = nodeMeshes[lnk.to];
        if (!fromNode || !toNode) return;

        const live = liveLinksMap[`${lnk.from}__${lnk.to}`] || liveLinksMap[`${lnk.to}__${lnk.from}`] || null;
        const liveState = live?.state || 'healthy';
        const liveRate = live?.rate !== undefined ? Number(live.rate) : 1.0;
        lnk.liveState = liveState;
        lnk.liveRate = liveRate;

        const isDegradedLink = (fault && (lnk.from === fault || lnk.to === fault) && !lnk.dashed) || liveState === 'critical';
        const isWarnLink = !isDegradedLink && liveState === 'warning';
        const isIdleLink = !isDegradedLink && !isWarnLink && liveState === 'idle';
        const linkHex = isDegradedLink ? 0xef4444 : (isWarnLink ? 0xf59e0b : (isIdleLink ? 0x64748b : lnk.baseColor));
        lnk.line.material.color.setHex(linkHex);

        topology.frameLink(lnk);
        const speedMult = topology.story ? 1 : (trafficSpeedMultiplier * Math.max(0.0, liveRate));
        lnk.packets.forEach((p) => {
            if (speedMult > 0.01) {
                p.t = (p.t + dt * p.speed * speedMult * 0.58 * (isDegradedLink ? 1.7 : 1.0)) % 1.0;
            }
            lnk.curve.getPoint(p.t, p.mesh.position);
            p.mesh.material.color.setHex(linkHex);
            if (isDegradedLink) {
                p.mesh.position.y += Math.sin(elapsed * 18 + p.t * 10) * 0.22;
            }
        });
    });

    if (fault && nodeMeshes[fault]) {
        const targetPos = nodeMeshes[fault].pos;
        const cycle = (elapsed * 1.1) % 1.0;
        shockwaveMesh.position.set(targetPos.x, -0.5, targetPos.z);
        const sc = 0.92 + cycle * 0.98;
        shockwaveMesh.scale.set(sc, sc, 1);
        shockwaveMesh.material.opacity = (1.0 - cycle) * 0.43;
    } else {
        shockwaveMesh.material.opacity = 0.0;
    }

    const scanId = topology.story ? (topology.storyAI ? fault : null) : brainScanningTarget || fault;
    if (scanId && nodeMeshes[scanId]) {
        const brainPos = nodeMeshes['ai-brain'].group.position;
        const targetPos = nodeMeshes[scanId].pos;
        const beam = brainBeamLine.geometry.attributes.position;
        beam.setXYZ(0, brainPos.x, brainPos.y, brainPos.z);
        beam.setXYZ(1, targetPos.x, targetPos.y, targetPos.z);
        beam.needsUpdate = true;
        brainBeamLine.frustumCulled = false;
        brainBeamLine.material.opacity = 0.55 + 0.4 * Math.sin(elapsed * 10);
    } else {
        brainBeamLine.material.opacity = 0.0;
    }

    ui.freshness();
    topology.tick(fault);
    renderer.render(scene, camera);
}

// ============================================================================
// CAMERA HELPERS
// ============================================================================
window.focusNode = function (nodeId) {
    const n = nodeMeshes[nodeId];
    if (!n) return;
    if (topology.show) return;
    selectedNodeId = nodeId;
    topology.focus(nodeId);
    ui.inspect(nodeId);
    document.getElementById('selected-node-hint').innerHTML =
        `<i class="fa-solid fa-crosshairs" style="color:#00f2fe"></i> Focused on <strong>${escapeHtml(n.meta.label)}</strong> (${escapeHtml(n.meta.sub)})`;
};

window.resetCameraView = function () {
    selectedNodeId = null;
    if (!topology.show) { topology.reset(); ui.inspect(null); }
};

window.toggleAutoOrbit = function () {
    autoOrbit = !autoOrbit;
    controls.autoRotate = autoOrbit;
    document.getElementById('orbit-btn-text').textContent = autoOrbit ? 'Pause Orbit' : 'Resume Orbit';
};

window.toggleWideAIPanel = function () {
    const panel = document.getElementById('panel-right');
    const btn = document.getElementById('btn-expand-ai');
    if (!panel || !btn) return;
    const isWide = panel.classList.toggle('wide');
    btn.title = isWide ? 'Compact AI panel' : 'Expand AI panel';
    btn.setAttribute('aria-label', btn.title);
    btn.innerHTML = isWide ? '<i class="fa-solid fa-compress"></i>' : '<i class="fa-solid fa-expand"></i>';
};

window.switchLeftTab = function (tabName, btnEl) {
    document.querySelectorAll('.tab-btn').forEach((b) => b.classList.remove('active'));
    document.querySelectorAll('.tab-pane').forEach((p) => p.classList.remove('active'));
    if (btnEl) btnEl.classList.add('active');
    const pane = document.getElementById(`tab-${tabName}`);
    if (pane) pane.classList.add('active');
    ui.view(tabName);
    if (tabName === 'alerts') window.refreshNotifications();
    if (tabName === 'bench') loadBenchmarkData(false);
    if (tabName === 'predict') window.loadPredictions(false);
};

// ============================================================================
// PREDICTIONS & INSIGHTS TAB (SHORT-HORIZON FORECAST + WALK-FORWARD BACKTEST)
// ============================================================================
let cachedPredictions = null;

function renderForecastSvg(fc) {
    const hist = fc.history_values || [];
    const fut = fc.forecast_values || [];
    const lo = fc.ci_lower || [];
    const hi = fc.ci_upper || [];
    if (!hist.length && !fut.length) return '<small>Collecting TimescaleDB buckets…</small>';

    const allVals = [...hist, ...fut, ...hi, ...(fc.crit_threshold != null ? [fc.crit_threshold] : [])];
    const minV = 0;
    const maxV = Math.max(1, ...allVals) * 1.12;
    const totalPts = Math.max(2, hist.length + fut.length);
    const W = 340, H = 96, pad = 6;
    const xAt = (i) => pad + (i / (totalPts - 1)) * (W - pad * 2);
    const yAt = (v) => H - pad - ((Math.max(minV, v) - minV) / (maxV - minV)) * (H - pad * 2);

    const histPts = hist.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(' ');
    const startIdx = Math.max(0, hist.length - 1);
    const futPts = [
        ...(hist.length ? [`${xAt(startIdx).toFixed(1)},${yAt(hist[hist.length - 1]).toFixed(1)}`] : []),
        ...fut.map((v, j) => `${xAt(hist.length + j).toFixed(1)},${yAt(v).toFixed(1)}`),
    ].join(' ');

    // 95% confidence band polygon
    const upperPts = fut.map((v, j) => `${xAt(hist.length + j).toFixed(1)},${yAt(hi[j] ?? v).toFixed(1)}`);
    const lowerPts = fut.map((v, j) => `${xAt(hist.length + j).toFixed(1)},${yAt(lo[j] ?? v).toFixed(1)}`).reverse();
    const bandPoly = upperPts.length ? `<polygon points="${upperPts.concat(lowerPts).join(' ')}" fill="var(--violet)" fill-opacity="0.16" />` : '';

    const critLine = (fc.crit_threshold != null && fc.crit_threshold <= maxV)
        ? `<line x1="${pad}" y1="${yAt(fc.crit_threshold).toFixed(1)}" x2="${W - pad}" y2="${yAt(fc.crit_threshold).toFixed(1)}" stroke="var(--bad)" stroke-width="1" stroke-dasharray="3 3" opacity="0.7" />`
        : '';
    const splitX = hist.length ? xAt(hist.length - 1).toFixed(1) : pad;

    return `<div class="pred-svg-wrap"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
        ${critLine}
        <line x1="${splitX}" y1="${pad}" x2="${splitX}" y2="${H - pad}" stroke="var(--edge)" stroke-width="1" stroke-dasharray="2 2" />
        ${bandPoly}
        ${histPts ? `<polyline fill="none" stroke="var(--brand)" stroke-width="2" points="${histPts}" />` : ''}
        ${futPts ? `<polyline fill="none" stroke="var(--violet)" stroke-width="2" stroke-dasharray="4 3" points="${futPts}" />` : ''}
    </svg></div>`;
}

window.loadPredictions = async function (forceRun = false) {
    const root = document.getElementById('predictions-panel');
    const btn = document.getElementById('btn-refresh-pred');
    const horizon = Number(document.getElementById('pred-horizon')?.value || 15);
    if (!root) return;
    if (btn) { btn.disabled = true; btn.classList.add('is-spinning'); }
    if (forceRun || !cachedPredictions) {
        root.innerHTML = `<div class="loader-card"><div class="ai-loader-top"><span class="ai-orb"><span></span></span><div class="ai-loader-text"><strong>Running live short-horizon forecasts &amp; walk-forward backtests…</strong><small>Fitting Damped Holt models on real TimescaleDB 1-min buckets &amp; validating 80/20 holdout accuracy</small></div></div><div class="ai-progress-track"><div class="ai-progress-bar"></div></div></div>`;
    }
    try {
        const res = await fetch(`/api/predictions/insights?horizon_minutes=${horizon}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const d = await res.json();
        cachedPredictions = d;

        const mi = d.model_info || {};
        const accBadge = document.getElementById('pred-acc-badge');
        if (accBadge) {
            const acc = mi.avg_backtest_accuracy_pct;
            accBadge.textContent = acc != null ? `Backtest Accuracy: ${acc}%` : 'Collecting Baseline';
            accBadge.className = `mini-tag ${acc != null && acc >= 80 ? 'normal' : 'warning'}`;
        }
        const metaLine = document.getElementById('pred-meta-line');
        if (metaLine) {
            metaLine.textContent = `${mi.algorithm || 'Damped Holt'} · Validated ${mi.validated_series_count || 0}/${mi.total_series_count || 3} series in ${d.compute_ms || 0} ms`;
        }

        const insights = d.insights || [];
        const forecasts = d.forecasts || [];
        const stab = d.container_stability || [];

        const insightsHtml = `<section class="an-card" style="grid-column:1/-1;">
            <div class="an-card-head"><h4><i class="fa-solid fa-wand-magic-sparkles"></i> Proactive Operational Insights</h4><span class="an-src">Next ${d.horizon_minutes} min · Live Telemetry</span></div>
            <div class="pred-insights-grid">
                ${insights.map((ins, i) => {
                    const cls = ins.priority === 'HIGH' ? 'critical' : (ins.priority === 'MEDIUM' ? 'warning' : 'normal');
                    return `<div class="pred-insight-card ${cls}">
                        <div class="pred-ins-top">
                            <span class="mini-tag ${cls}">${escapeHtml(ins.priority)} · ${escapeHtml(ins.category)}</span>
                            <button type="button" class="btn-mini pred-ask-btn" data-pidx="${i}"><i class="fa-solid fa-sparkles"></i> Ask NIRAL AI</button>
                        </div>
                        <strong>${escapeHtml(ins.title)}</strong>
                        <p>${escapeHtml(ins.summary)}</p>
                        <small><b>Action:</b> ${escapeHtml(ins.recommendation)}</small>
                    </div>`;
                }).join('')}
            </div>
        </section>`;

        const fcHtml = forecasts.map((fc) => {
            const bt = fc.backtest || {};
            const riskCls = fc.risk === 'HIGH' ? 'critical' : (fc.risk === 'MEDIUM' ? 'warning' : 'normal');
            const btLine = bt.status === 'validated'
                ? `Walk-Forward Accuracy: <b>${bt.accuracy_pct}%</b> · MAE ${bt.mae} · RMSE ${bt.rmse} · 95% CI ${bt.ci95_coverage_pct}% (${bt.train_samples}→${bt.test_samples} buckets)`
                : (bt.note || 'Collecting samples for backtest…');
            return `<section class="an-card">
                <div class="an-card-head">
                    <h4><i class="fa-solid fa-chart-line"></i> ${escapeHtml(fc.title)}</h4>
                    <span class="mini-tag ${riskCls}">${escapeHtml(fc.risk)} RISK</span>
                </div>
                <div class="an-kpis">
                    <div class="an-kpi"><span>Current</span><strong>${escapeHtml(fc.current)}${escapeHtml(fc.unit)}</strong></div>
                    <div class="an-kpi"><span>In ${d.horizon_minutes}m</span><strong class="violet">${escapeHtml(fc.predicted_15m)}${escapeHtml(fc.unit)}</strong></div>
                    <div class="an-kpi"><span>Peak</span><strong>${escapeHtml(fc.predicted_peak)}${escapeHtml(fc.unit)}</strong></div>
                    <div class="an-kpi"><span>Trend</span><strong>${escapeHtml(fc.direction)}</strong></div>
                </div>
                ${renderForecastSvg(fc)}
                <div class="pred-legend"><span><i style="background:var(--brand)"></i>Observed (${fc.sample_count}m)</span><span><i style="background:var(--violet)"></i>Forecast (+${d.horizon_minutes}m)</span><span><i style="background:var(--bad)"></i>Critical SLA</span></div>
                <small style="color:var(--mid);">${btLine}</small>
            </section>`;
        }).join('');

        const stabHtml = `<section class="an-card" style="grid-column:1/-1;">
            <div class="an-card-head"><h4><i class="fa-solid fa-shield-heart"></i> 5G Core Container Stability &amp; Crash-Loop Risk</h4><span class="an-src">Docker 192.168.2.7:2375 + Forensics</span></div>
            <div class="an-table-wrap"><table class="an-table">
                <thead><tr><th>Container</th><th>Status</th><th>Restarts</th><th>Est. MTBF</th><th>Live CPU / Mem</th><th>Crash Risk</th><th>Assessment</th></tr></thead>
                <tbody>${stab.map((s) => {
                    const cls = s.risk_level === 'HIGH' ? 'var(--bad)' : (s.risk_level === 'MEDIUM' ? 'var(--warn)' : 'var(--good)');
                    return `<tr>
                        <td><b>${escapeHtml(s.container)}</b></td>
                        <td style="color:${s.status === 'running' ? 'var(--good)' : 'var(--bad)'}">${escapeHtml(s.status)}</td>
                        <td><b>${escapeHtml(s.restart_count)}x</b></td>
                        <td>${escapeHtml(s.mtbf_estimate)}</td>
                        <td>${Number(s.cpu_pct || 0).toFixed(2)}% / ${Number(s.memory_mb || 0).toFixed(1)} MiB</td>
                        <td><b style="color:${cls}">${escapeHtml(s.risk_score)}/100 (${escapeHtml(s.risk_level)})</b></td>
                        <td style="font-size:.75rem;color:var(--mid);">${escapeHtml(String(s.reason || '').slice(0, 110))}</td>
                    </tr>`;
                }).join('')}</tbody>
            </table></div>
        </section>`;

        root.innerHTML = `<div class="an-grid">${insightsHtml}${fcHtml}${stabHtml}</div>`;
        root.querySelectorAll('.pred-ask-btn').forEach((b) => {
            const ins = insights[Number(b.dataset.pidx)];
            if (ins && ins.ai_prompt) {
                b.addEventListener('click', () => window.sendAIChatMessage(ins.ai_prompt));
            }
        });
    } catch (e) {
        root.innerHTML = `<div class="feed-empty">Could not load predictions: ${escapeHtml(e.message || e)}</div>`;
    } finally {
        if (btn) { btn.disabled = false; btn.classList.remove('is-spinning'); }
    }
};

window.refreshNotifications = async function () {
    try {
        const res = await fetch('/api/notifications?limit=40');
        if (!res.ok) return;
        const data = await res.json();
        cachedNotifications = data.notifications || [];

        const badge = document.getElementById('notif-badge');
        if (badge) badge.textContent = String(data.active_count ?? cachedNotifications.length);

        const list = document.getElementById('notif-list');
        if (!list) return;
        if (!cachedNotifications.length) {
            list.innerHTML = '<div class="feed-empty">No stored notifications yet.</div>';
            return;
        }
        list.innerHTML = cachedNotifications.map((n, idx) => {
            const sevLow = String(n.status === 'RESOLVED' ? 'resolved' : n.severity || 'WARNING').toLowerCase();
            const srcCount =
                (n.sources?.databases?.length || 0) +
                (n.sources?.apis?.length || 0) +
                (n.sources?.logs?.length || 0) +
                (n.sources?.rag?.length || 0);
            const lastTime = n.last_seen ? new Date(n.last_seen).toLocaleTimeString() : '';
            return `
                <div class="notif-card ${escapeHtml(sevLow)}" role="button" tabindex="0" onclick="openNotifModal(${idx})">
                    <div class="notif-top">
                        <span class="notif-title">${escapeHtml(n.title)}</span>
                        <span class="mini-tag">${escapeHtml(n.occurrences)}x</span>
                    </div>
                    <small>${escapeHtml(n.component)} · ${escapeHtml(n.severity)} · ${escapeHtml(n.status || 'Status unavailable')}</small>
                    <div class="notif-sub">${escapeHtml(n.summary)}</div>
                    <div class="notif-meta">
                        <span><i class="fa-solid fa-layer-group"></i> ${srcCount} Data Refs (DB/API/Log/RAG)</span>
                        <span>${escapeHtml(lastTime)}</span>
                    </div>
                </div>
            `;
        }).join('');
    } catch (e) {
        console.error('Notification fetch failed', e);
    }
};

window.openNotifModal = async function (idx) {
    const n = cachedNotifications[idx];
    if (!n) return;
    document.getElementById('modal-sev-tag').textContent = `${n.severity} · ${n.category} · ${n.occurrences}x`;
    document.getElementById('modal-title').textContent = n.title;

    ui.incident(n);
    const modalBody = document.getElementById('modal-body');
    modalBody.innerHTML = `
        <div class="loader-card">
            <div class="ai-loader-top">
                <span class="ai-orb"><span></span></span>
                <div class="ai-loader-text">
                    <strong>Collecting live multi-source evidence for ${escapeHtml(n.component)}…</strong>
                    <small>${window.__DEV_MODE__ ? 'Streaming real Docker logs, searching 3GPP RAG runbooks &amp; querying live APIs/DBs' : 'Analyzing live container status, service logs &amp; 5G runbooks'}</small>
                </div>
            </div>
            <div class="ai-progress-track"><div class="ai-progress-bar"></div></div>
            <div class="loader-chips">${window.__DEV_MODE__
                ? '<span>Docker 192.168.2.7:2375</span><span>ChromaDB / BM25 RAG</span><span>MySQL network_ai</span><span>Core REST APIs</span>'
                : '<span>Docker runtime</span><span>Service logs</span><span>5G runbooks</span>'}
            </div>
            <div class="skel-stack"><div class="skel-line w-85"></div><div class="skel-line w-65"></div><div class="skel-line w-75"></div></div>
        </div>`;
    document.getElementById('notif-modal').style.display = 'grid';

    const invBtn = document.getElementById('modal-investigate-btn');
    if (invBtn) {
        invBtn.onclick = () => {
            window.closeNotifModal();
            const comp = String(n.component || '').toLowerCase();
            const target = comp.includes('amf')
                ? 'niralos-amf-01'
                : (comp.includes('smf') ? 'niralos-smf-01' : (comp.includes('nrf') ? 'niralos-nrf-01' : 'niralos-upf-01'));
            window.sendAIChatMessage(`Investigate incident: ${n.title}`, {
                apiQuery: `Investigate incident on ${n.component}: ${n.title}. Details: ${n.summary}`,
                targetNode: target,
            });
        };
    }

    try {
        const recommendationQuery = window.__DEV_MODE__ ? '' : '?recommendation=true';
        const res = await fetch(`/api/notifications/${encodeURIComponent(n.id)}/evidence${recommendationQuery}`);
        const ev = await res.json();
        if (ev.status !== 'ok') {
            const requestLabel = window.__DEV_MODE__ ? 'Could not load live evidence' : 'Could not generate recommendation';
            modalBody.innerHTML = `<div class="feed-empty">${requestLabel}: ${escapeHtml(ev.error || 'Unknown error')}</div>`;
            return;
        }

        if (!window.__DEV_MODE__) {
            const snap = n.metrics_snapshot || {};
            const dropTxt = snap.packet_drop_pct != null ? `${Number(snap.packet_drop_pct).toFixed(2)}%` : 'Normal';
            const latTxt = snap.amf_latency_ms != null ? `${Number(snap.amf_latency_ms).toFixed(1)} ms` : 'Normal';
            const riskTxt = snap.risk_score != null ? `${Math.round(Number(snap.risk_score))}/100` : '--';
            const recommendation = String(ev.recommendation || '').trim().replace(/\s+/g, ' ');
            const recommendationSource = String(ev.recommendation_source || '').includes('fallback')
                ? 'Rule-based fallback'
                : 'NIRAL AI';
            modalBody.innerHTML = `
                <div class="source-group" style="margin-top:0;">
                    <h5><i class="fa-solid fa-circle-info"></i> Issue Summary</h5>
                    <p style="line-height:1.55;font-weight:500;">${escapeHtml(n.summary)}</p>
                </div>
                <div class="an-kpis" style="margin:.75rem 0;">
                    <div class="an-kpi"><span>Affected Service</span><strong>${escapeHtml(n.component || '5G Core')}</strong></div>
                    <div class="an-kpi"><span>Occurrences</span><strong>${escapeHtml(n.occurrences || 1)}x</strong></div>
                    <div class="an-kpi"><span>Packet Loss</span><strong>${escapeHtml(dropTxt)}</strong></div>
                    <div class="an-kpi"><span>AMF Latency</span><strong>${escapeHtml(latTxt)}</strong></div>
                    <div class="an-kpi"><span>Impact Score</span><strong>${escapeHtml(riskTxt)}</strong></div>
                </div>
                <div class="source-group">
                    <h5><i class="fa-solid fa-shield-halved"></i> Recommended Next Step <span style="font-size:.68rem;color:var(--muted);font-weight:500;">· ${escapeHtml(recommendationSource)}</span></h5>
                    <p style="line-height:1.5;color:var(--mid);" title="${escapeHtml(recommendation)}">${escapeHtml(recommendation)}</p>
                </div>
            `;
            return;
        }

        const logs = ev.live_logs || {};
        const filteredLines = logs.filtered_error_warn_lines || [];
        const rawLines = logs.raw_tail_lines || [];
        const logText = filteredLines.length
            ? filteredLines.map((l) => `[${l.timestamp}] [${l.level}] ${l.message}`).join('\n')
            : (rawLines.length ? rawLines.join('\n') : 'No recent log lines returned from container.');

        const ragMatches = ev.rag_matches || [];
        const ragHtml = ragMatches.length
            ? ragMatches.map((m) => `
                <div style="margin-bottom:8px; padding:7px; background:rgba(2,6,23,0.6); border-radius:6px;">
                    <div style="color:#c4b5fd; font-family:'JetBrains Mono',monospace; font-size:0.7rem; font-weight:700;">
                        [Score: ${m.score}] ${escapeHtml(m.source)} → ${escapeHtml(m.section)}
                    </div>
                    <div style="margin-top:4px; font-size:0.74rem; color:#e2e8f0; white-space:pre-wrap;">${escapeHtml((m.content || '').slice(0, 420))}</div>
                </div>
            `).join('')
            : '<p style="color:#94a3b8;font-size:0.72rem;">No matching RAG passages.</p>';

        const llm = ev.llm_status || {};
        const llmBadgeColor = llm.api_key_configured ? '#34d399' : '#fbbf24';

        modalBody.innerHTML = `
            <p style="line-height:1.5; color:#f1f5f9;">${escapeHtml(n.summary)}</p>

            <div class="source-group">
                <h5><i class="fa-solid fa-brain"></i> Agentic AI / Nemotron Engine Status</h5>
                <div style="font-family:'JetBrains Mono',monospace; font-size:0.72rem; color:${llmBadgeColor};">
                    Mode: ${escapeHtml(llm.active_mode || '--')} | Endpoint: ${escapeHtml(llm.endpoint || '--')} | Model: ${escapeHtml(llm.model || '--')}
                </div>
            </div>

            <div class="source-group">
                <h5><i class="fa-solid fa-terminal"></i> ACTUAL Live Container Logs (${escapeHtml(logs.source || n.component)})</h5>
                <pre style="font-family:'JetBrains Mono',monospace; font-size:0.68rem; color:#fca5a5; background:rgba(2,6,23,0.75); padding:8px; border-radius:6px; max-height:170px; overflow:auto; white-space:pre-wrap;">${escapeHtml(logText)}</pre>
            </div>

            <div class="source-group">
                <h5><i class="fa-solid fa-book"></i> Dynamic RAG Knowledge Retrieval (${escapeHtml(ev.rag_backend || 'rag')})</h5>
                ${ragHtml}
            </div>

            <div class="source-group">
                <h5><i class="fa-solid fa-cloud"></i> Live REST API Telemetry (${escapeHtml(ev.live_api_check?.url || '')})</h5>
                <pre style="font-family:'JetBrains Mono',monospace; font-size:0.68rem; color:#7dd3fc; background:rgba(2,6,23,0.75); padding:8px; border-radius:6px; max-height:120px; overflow:auto; white-space:pre-wrap;">${escapeHtml(JSON.stringify(ev.live_api_check?.payload || {}, null, 2))}</pre>
            </div>

            <div class="source-group">
                <h5><i class="fa-solid fa-database"></i> Live MySQL network_ai ML Predictions + Captured Record</h5>
                <pre style="font-family:'JetBrains Mono',monospace; font-size:0.68rem; color:#93c5fd; background:rgba(2,6,23,0.75); padding:8px; border-radius:6px; max-height:130px; overflow:auto; white-space:pre-wrap;">${escapeHtml(JSON.stringify({ captured_event: n.metrics_snapshot, recent_ml_predictions: ev.db_analytics_predictions }, null, 2))}</pre>
            </div>
        `;
    } catch (e) {
        const requestLabel = window.__DEV_MODE__ ? 'Failed to fetch live evidence' : 'Recommendation request failed';
        modalBody.innerHTML = `<div class="feed-empty">${requestLabel}: ${escapeHtml(e)}</div>`;
    }
};

window.closeNotifModal = function () {
    document.getElementById('notif-modal').style.display = 'none';
};

window.openContainerForensics = async function (containerName, nodeId = '') {
    const modal = document.getElementById('notif-modal');
    const modalBody = document.getElementById('modal-body');
    const sevTag = document.getElementById('modal-sev-tag');
    const titleEl = document.getElementById('modal-title');
    const pathEl = document.getElementById('incident-path');
    if (pathEl) pathEl.remove();

    sevTag.textContent = window.__DEV_MODE__ ? 'FORENSICS · LIVE DOCKER' : 'SERVICE HEALTH SUMMARY';
    titleEl.textContent = window.__DEV_MODE__
        ? `Restart, Crash & Error Forensics — ${containerName}`
        : `Service Health Summary — ${containerName}`;
    modalBody.innerHTML = `
        <div class="loader-card">
            <div class="ai-loader-top">
                <span class="ai-orb"><span></span></span>
                <div class="ai-loader-text">
                    <strong>${window.__DEV_MODE__ ? `Inspecting ${escapeHtml(containerName)} on 192.168.2.7:2375…` : `Checking live health for ${escapeHtml(containerName)}…`}</strong>
                    <small>${window.__DEV_MODE__ ? 'Checking Docker ExitCode, OOMKilled, restart timeline, crash signatures &amp; error logs' : 'Summarizing service availability, restart history &amp; network impact'}</small>
                </div>
            </div>
            <div class="ai-progress-track"><div class="ai-progress-bar"></div></div>
            <div class="skel-stack"><div class="skel-line w-85"></div><div class="skel-line w-65"></div><div class="skel-line w-75"></div></div>
        </div>`;
    modal.style.display = 'grid';

    try {
        const res = await fetch(`/api/containers/${encodeURIComponent(containerName)}/forensics?refresh=true`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const payload = await res.json();
        const f = payload.forensics || {};

        const rcCount = Number(f.restart_count || 0);
        sevTag.textContent = rcCount > 0
            ? `${f.severity || 'WARNING'} · ${f.category || 'RESTART'} · ${rcCount} RESTART${rcCount === 1 ? '' : 'S'}`
            : `HEALTHY · 0 RESTARTS`;
        const invBtn = document.getElementById('modal-investigate-btn');
        if (invBtn) {
            invBtn.onclick = () => {
                window.closeNotifModal();
                const lowC = String(containerName || '').toLowerCase();
                const target = nodeId || (lowC.includes('amf') ? 'niralos-amf-01' : lowC.includes('smf') ? 'niralos-smf-01' : lowC.includes('nrf') ? 'niralos-nrf-01' : 'niralos-upf-01');
                const displayMsg = rcCount > 0
                    ? `Investigate why ${containerName} restarted (${rcCount}x)`
                    : `Inspect ${containerName} health & recent logs`;
                window.sendAIChatMessage(displayMsg, {
                    apiQuery: `Diagnose ${containerName} (${rcCount} restarts, ExitCode=${f.exit_code ?? 0}, OOM=${f.oom_killed}): ${f.probable_cause || ''}`,
                    targetNode: target,
                });
            };
        }

        if (!window.__DEV_MODE__) {
            const isHealthy = String(f.status || '').toLowerCase() === 'running' && rcCount === 0 && !f.oom_killed;
            modalBody.innerHTML = `
                <div class="source-group" style="margin-top:0;">
                    <h5><i class="fa-solid fa-circle-info"></i> ${rcCount > 0 ? 'Issue Summary' : 'Service Status'}</h5>
                    <p style="line-height:1.55;font-weight:550;">${escapeHtml(f.probable_cause || 'Service is operating normally.')}</p>
                </div>
                <div class="an-kpis" style="margin:.75rem 0;">
                    <div class="an-kpi"><span>Service State</span><strong class="${String(f.status).toLowerCase()==='running'?'good':'bad'}">${escapeHtml(String(f.status || 'unknown').toUpperCase())}</strong></div>
                    <div class="an-kpi"><span>Restarts</span><strong class="${rcCount>0?'warn':'good'}">${escapeHtml(rcCount)}x</strong></div>
                    <div class="an-kpi"><span>Memory Health</span><strong class="${f.oom_killed?'bad':'good'}">${f.oom_killed ? 'OOM Pressure' : 'Normal'}</strong></div>
                    <div class="an-kpi"><span>Overall Health</span><strong class="${isHealthy?'good':'warn'}">${isHealthy ? 'Stable' : 'Needs Review'}</strong></div>
                </div>
                <div class="source-group">
                    <h5><i class="fa-solid fa-shield-halved"></i> Customer Impact &amp; Next Step</h5>
                    <p style="line-height:1.5;color:var(--mid);">
                        ${rcCount > 0
                            ? `${escapeHtml(containerName)} experienced ${rcCount} restart(s) (${escapeHtml(f.exit_meaning || 'service interruption')}). If subscriber connectivity is affected, please contact your NiralOS support engineer.`
                            : `${escapeHtml(containerName)} has been running stably since ${escapeHtml((f.started_at || '—').slice(0, 19).replace('T', ' '))} UTC with no restarts.`}
                    </p>
                </div>
            `;
            return;
        }

        const rEvents = Array.isArray(f.restart_events) ? f.restart_events : [];
        const perRestartHtml = rcCount > 0 && rEvents.length
            ? `<div class="source-group">
                <h5><i class="fa-solid fa-clock-rotate-left"></i> Per-Restart Breakdown (${rcCount} total — click any restart to inspect)</h5>
                <div class="restart-list">
                    ${rEvents.map((ev, idx) => {
                        const sevCls = ev.severity === 'CRITICAL' ? 'bad' : (ev.severity === 'WARNING' ? 'warn' : 'good');
                        const localTs = ev.timestamp ? new Date(ev.timestamp).toLocaleString() : 'Time unavailable';
                        const logsTxt = (ev.logs_before_restart || []).join('\n') || 'No log lines captured prior to this restart.';
                        return `
                            <details class="restart-event-card ${sevCls}" ${idx === 0 ? 'open' : ''}>
                                <summary>
                                    <span class="restart-ev-num">Restart #${escapeHtml(ev.restart_number)}</span>
                                    <span class="mini-tag ${sevCls}">${escapeHtml(ev.type || 'RESTART')}</span>
                                    <span class="restart-ev-ts">${escapeHtml(localTs)}</span>
                                </summary>
                                <div class="restart-ev-body">
                                    <div class="restart-ev-cause"><b>Issue before Restart #${escapeHtml(ev.restart_number)}:</b> ${escapeHtml(ev.cause || 'Unknown')}</div>
                                    <pre style="white-space:pre-wrap;max-height:135px;overflow:auto;margin:.45rem 0 0;">${escapeHtml(logsTxt)}</pre>
                                </div>
                            </details>
                        `;
                    }).join('')}
                </div>
            </div>`
            : `<div class="source-group">
                <h5><i class="fa-solid fa-circle-check"></i> Per-Restart History (0 restarts)</h5>
                <small>This container has <strong>0 restarts</strong> since it started at ${escapeHtml((f.started_at || '—').slice(0, 19).replace('T', ' '))} UTC. Any non-fatal peer or protocol warnings in its logs are shown below.</small>
            </div>`;

        const errHtml = (f.error_lines || []).length
            ? `<div class="source-group"><h5><i class="fa-solid fa-triangle-exclamation"></i> Non-Fatal Error &amp; Warning Logs (${f.error_lines.length})</h5><pre style="white-space:pre-wrap;max-height:150px;overflow:auto;">${escapeHtml(f.error_lines.join('\n'))}</pre></div>`
            : '';
        const tailHtml = (f.recent_tail || []).length
            ? `<div class="source-group"><h5><i class="fa-solid fa-terminal"></i> Latest Live Container Output</h5><pre style="white-space:pre-wrap;max-height:140px;overflow:auto;">${escapeHtml(f.recent_tail.join('\n'))}</pre></div>`
            : '';

        modalBody.innerHTML = `
            <div class="source-group" style="margin-top:0;">
                <h5><i class="fa-solid fa-magnifying-glass-chart"></i> ${rcCount > 0 ? 'Summary Cause' : 'Container Health Summary'}</h5>
                <p style="line-height:1.5;font-weight:560;">${escapeHtml(f.probable_cause || 'Running normally.')}</p>
            </div>
            <div class="an-kpis" style="margin:.75rem 0;">
                <div class="an-kpi"><span>Container Status</span><strong class="${String(f.status).toLowerCase()==='running'?'good':'bad'}">${escapeHtml(String(f.status || 'unknown').toUpperCase())}</strong></div>
                <div class="an-kpi"><span>Restart Count</span><strong class="${rcCount>0?'warn':'good'}">${escapeHtml(rcCount)}x</strong></div>
                <div class="an-kpi"><span>Exit Code</span><strong class="${(f.exit_code||0)!==0?'bad':'good'}">${escapeHtml(f.exit_code ?? 0)}</strong></div>
                <div class="an-kpi"><span>OOM Killed</span><strong class="${f.oom_killed?'bad':'good'}">${f.oom_killed ? 'YES' : 'No'}</strong></div>
            </div>
            <small><b>Last Started:</b> ${escapeHtml((f.started_at || '—').slice(0, 19).replace('T', ' '))} UTC · <b>Exit Meaning:</b> ${escapeHtml(f.exit_meaning || '—')}</small>
            ${perRestartHtml}
            ${errHtml}
            ${tailHtml}
        `;
    } catch (e) {
        modalBody.innerHTML = `<div class="feed-empty">Failed to fetch live container forensics: ${escapeHtml(e.message || e)}</div>`;
    }
};

async function loadBenchmarkData(forceRun = false) {
    const container = document.getElementById('benchmark-panel');
    const btn = document.getElementById('btn-run-bench');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Running...';
    }
    if (container && (forceRun || !container.querySelector('.bench-score-banner'))) {
        container.innerHTML = `
            <div class="loader-card">
                <div class="ai-loader-top">
                    <span class="ai-orb"><span></span></span>
                    <div class="ai-loader-text">
                        <strong>${forceRun ? 'Running live AI/ML benchmark suite…' : 'Loading AI/ML benchmark metrics…'}</strong>
                        <small>Evaluating scikit-learn IsolationForest, RAG Hit@1/MRR, Log Parser &amp; LangGraph triage latency</small>
                    </div>
                </div>
                <div class="ai-progress-track"><div class="ai-progress-bar"></div></div>
                <div class="skel-stack"><div class="skel-line h-lg w-65"></div><div class="skel-line w-85"></div><div class="skel-line w-75"></div></div>
            </div>`;
    }
    try {
        const res = await fetch(forceRun ? '/api/benchmarks/run' : '/api/benchmarks', {
            method: forceRun ? 'POST' : 'GET',
        });
        if (!res.ok) throw Error('Benchmark data unavailable');
        const b = await res.json();
        const w = b.anomaly_watcher || {};
        const p = b.parser_classifier || {};
        const r = b.rag_retrieval || {};
        const br = b.ai_brain || {};
        const cm = w.confusion_matrix || {};

        container.innerHTML = `
            <div class="bench-score-banner">
                <div>
                    <small>OVERALL AI ACCURACY SCORE</small>
                    <strong>${b.overall_ai_score_pct}%</strong>
                </div>
                <div style="text-align:right;">
                    <small>Eval Runtime</small>
                    <span class="mini-tag">${b.total_duration_ms} ms</span>
                </div>
            </div>

            <div class="bench-card">
                <h4><i class="fa-solid fa-shield-virus"></i> Anomaly Watcher (${escapeHtml(w.engine || 'scikit-learn.metrics')})</h4>
                <div class="bench-metrics">
                    <div class="bench-kv"><span>F1-Score</span><b>${w.f1_score_pct}%</b></div>
                    <div class="bench-kv"><span>Accuracy</span><b>${w.accuracy_pct}%</b></div>
                    <div class="bench-kv"><span>Precision / Recall</span><b>${w.precision_pct}% / ${w.recall_pct}%</b></div>
                    <div class="bench-kv"><span>False Positive Rate</span><b>${w.false_positive_rate_pct}%</b></div>
                    <div class="bench-kv"><span>Confusion (TP/TN/FP/FN)</span><b>${cm.tp}/${cm.tn}/${cm.fp}/${cm.fn}</b></div>
                    <div class="bench-kv"><span>Avg Inference</span><b>${w.avg_inference_ms} ms</b></div>
                </div>
            </div>

            <div class="bench-card">
                <h4><i class="fa-solid fa-book-open"></i> RAG Knowledge Retrieval (IR / RAGAS-style)</h4>
                <div class="bench-metrics">
                    <div class="bench-kv"><span>Hit Rate @ 1</span><b>${r.hit_at_1_pct}%</b></div>
                    <div class="bench-kv"><span>Recall @ 3</span><b>${r.recall_at_3_pct}%</b></div>
                    <div class="bench-kv"><span>MRR Score</span><b>${r.mrr}</b></div>
                    <div class="bench-kv"><span>Avg Latency</span><b>${r.avg_retrieval_ms} ms</b></div>
                </div>
            </div>

            <div class="bench-card">
                <h4><i class="fa-solid fa-brain"></i> LangGraph AI Brain & Log Parser</h4>
                <div class="bench-metrics">
                    <div class="bench-kv"><span>Triage Accuracy</span><b>${br.triage_accuracy_pct}%</b></div>
                    <div class="bench-kv"><span>RAG Groundedness</span><b>${br.rag_groundedness_pct}%</b></div>
                    <div class="bench-kv"><span>p50 / p95 Latency</span><b>${br.p50_latency_ms} / ${br.p95_latency_ms} ms</b></div>
                    <div class="bench-kv"><span>Parser Speed</span><b>${p.throughput_lines_per_sec} l/s (${p.accuracy_pct}%)</b></div>
                </div>
            </div>

            <div class="bench-card">
                <h4><i class="fa-solid fa-code-branch"></i> Open-Source Benchmark Stack</h4>
                <div class="plugin-chips">
                    <span class="plugin-chip">scikit-learn.metrics</span>
                    <span class="plugin-chip">RAGAS-style IR</span>
                    <span class="plugin-chip stub">DeepEval Ready</span>
                    <span class="plugin-chip stub">Promptfoo CI</span>
                </div>
            </div>
        `;
    } catch (e) {
        container.innerHTML = `<div class="feed-empty">Benchmark error: ${escapeHtml(e)}</div>`;
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-play"></i> Run Live';
        }
    }
}

window.runLiveBenchmark = function () {
    loadBenchmarkData(true);
};

window.toggleAutoUpdate = function () {
    autoUpdateEnabled = !autoUpdateEnabled;
    const btn = document.getElementById('btn-auto-update');
    const txt = document.getElementById('auto-update-text');
    if (btn) btn.className = `btn ${autoUpdateEnabled ? 'btn-auto-on' : 'btn-auto-off'}`;
    if (txt) txt.textContent = autoUpdateEnabled ? 'Auto: ON' : 'Auto: PAUSED';
    ui.sync();
    if (autoUpdateEnabled) fetchLiveInfra();
};

// ============================================================================
// WEBSOCKET & LIVE 192.168.2.7 TELEMETRY SYNC
// ============================================================================
function connectWebSocket() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${proto}//${location.host}/ws/agent-stream`);

    ws.onopen = () => {
        document.getElementById('ws-pill').classList.add('ws-ok');
        document.getElementById('ws-status-text').textContent = 'WS Live';
    };

    ws.onclose = () => {
        document.getElementById('ws-pill').classList.remove('ws-ok');
        document.getElementById('ws-status-text').textContent = 'WS RECONNECTING';
        setTimeout(connectWebSocket, 3000);
    };

    ws.onmessage = (event) => {
        try {
            handleWSMessage(JSON.parse(event.data));
        } catch (e) {
            console.error('WS parse error', e);
        }
    };
}

function handleWSMessage(msg) {
    if (msg.type === 'watcher_alert') {
        const ev = msg.data || {};
        const comp = ev.suspected_component || 'niralos-upf-01';
        const isCritical = String(ev.risk_level || '').toUpperCase() === 'CRITICAL';
        // RED (degradedNodeId) ONLY on CRITICAL crash/fault or active demo simulation — never on WARNING
        if (demoFaultActive || (isCritical && !degradedNodeId)) {
            degradedNodeId = comp;
        }
        // Do NOT call resetStepper() here — watcher_alert is a passive notification; calling resetStepper()
        // without an active /api/investigate call leaves the AI panel spinning on Step 1/4 forever!
        appendFeedItem('WATCHER ALERT', `${ev.alert_type} on ${comp} (${(ev.reasons || []).join('; ')})`, 'alert');
        if (isCritical || demoFaultActive) updateRiskBadge(ev.risk_level || 'CRITICAL');
    } else if (msg.type === 'agent_step') {
        const step = msg.data || {};
        if (isChatBusy || document.querySelector('#chat-thread .chat-msg.typing')) {
            markStepDone(step.step);
        }
        appendFeedItem(`STEP: ${String(step.step || '').toUpperCase()}`, step.summary || '');
    } else if (msg.type === 'investigation_complete') {
        const d = (msg.data || {}).diagnosis;
        const ticket = (msg.data || {}).action_ticket;
        if (d) renderDiagnosis(d, ticket);
    } else if (msg.type === 'action_executed') {
        const audit = msg.data || {};
        demoFaultActive = false;
        ui.simulation();
        degradedNodeId = null;
        brainScanningTarget = null;
        appendFeedItem('FIX EXECUTED', `${audit.action} on ${audit.target} approved by ${audit.approved_by}`, 'action');
        updateRiskBadge('NORMAL');
        const ab = document.getElementById('approve-bar');
        const db = document.getElementById('diagnosis-box');
        if (ab) ab.style.display = 'none';
        if (db) db.classList.remove('critical');
    } else if (msg.type === 'action_verified') {
        const v = msg.data || {};
        const thread = document.getElementById('chat-thread');
        if (thread && v.message) {
            const el = document.createElement('div');
            el.className = `chat-msg assistant ${v.healthy ? 'normal' : 'warning'}`;
            el.innerHTML = `
                <div class="chat-ai-head">
                    <span class="chat-ai-avatar"><i class="fa-solid fa-circle-check"></i></span>
                    <b>NIRAL AI · Verification</b>
                    <span class="mini-tag ${v.healthy ? 'normal' : 'warning'}">${v.healthy ? 'VERIFIED HEALTHY' : 'CHECK NEEDED'}</span>
                </div>
                <div class="chat-bubble"><div class="chat-answer">${formatChatMarkdown(v.message)}</div></div>`;
            thread.appendChild(el);
            scrollChatToBottom();
        }
    }
}

async function fetchPlugins() {
    const pluginChips = document.getElementById('plugin-chips');
    if (!pluginChips) return;
    try {
        const res = await fetch('/api/plugins');
        const data = await res.json();
        pluginChips.innerHTML = (data.plugins || []).map((p) => {
            const isStub = p.name.includes('netsec');
            return `<span class="plugin-chip ${isStub ? 'stub' : ''}" title="${escapeHtml(p.description)}">${escapeHtml(p.name)}${isStub ? ' [IDS Slot]' : ''}</span>`;
        }).join('');
    } catch (e) {
        console.error('Plugin fetch failed', e);
    }
}

window.refreshStatus = async function (resetDemo = false) {
    if (resetDemo) {
        demoFaultActive = false;
        ui.simulation();
        degradedNodeId = null;
        brainScanningTarget = null;
        const ab = document.getElementById('approve-bar');
        const db = document.getElementById('diagnosis-box');
        if (ab) ab.style.display = 'none';
        if (db) db.classList.remove('critical');
    }
    try {
        const res = await fetch('/api/status?live_network=false');
        const data = await res.json();
        ui.runtime(data.runtime);
        if (resetDemo) fetchLiveInfra();
        document.getElementById('runtime-mode-text').textContent = `MODE: ${(data.runtime?.mode || 'live').toUpperCase()}`;
        await fetchLiveInfra();
    } catch (e) {
        console.error('Status fetch failed', e);
    }
};

async function fetchLiveInfra() {
    if (isFetchingInfra) return;
    isFetchingInfra = true;
    try {
        const res = await fetch('/api/infra/live');
        if (!res.ok) return;
        const data = await res.json();
        const s = data.summary || {};

        const infraSyncTag = document.getElementById('infra-sync-tag');
        if (infraSyncTag) infraSyncTag.textContent = `LIVE ${new Date().toLocaleTimeString()}`;

        // 1. Live activity stream
        const actList = document.getElementById('infra-activity-list');
        if (actList && Array.isArray(data.live_activity)) {
            actList.innerHTML = data.live_activity
                .map((line) => `<div class="infra-event">${escapeHtml(line)}</div>`)
                .join('');
        }

        // 2. Database locations & health
        const dbList = document.getElementById('db-list');
        const dbNodeMap = {
            timescaledb: 'db-timescale',
            mongodb: 'db-mongo',
            mysql_backend: 'db-mysql',
            mysql_analytics: 'db-mysql',
        };
        const dbByKey = {};
        (data.databases || []).forEach((d) => { dbByKey[d.key] = d; });

        if (dbList && Array.isArray(data.databases)) {
            dbList.innerHTML = data.databases.map((db) => {
                const target3d = dbNodeMap[db.key] || 'db-mysql';
                return `
                    <div role="button" tabindex="0" class="db-item ${db.healthy ? '' : 'offline'}" onclick="focusNode('${target3d}')" title="${escapeHtml(db.role)}">
                        <div class="db-meta">
                            <strong>${escapeHtml(db.name)} (${escapeHtml(db.database)})</strong>
                            <small>${escapeHtml(db.host)}:${escapeHtml(db.port)}</small>
                        </div>
                        <span class="db-badge ${db.healthy ? 'up' : 'down'}">${db.healthy ? 'ONLINE' : 'OFFLINE'}</span>
                    </div>
                `;
            }).join('');
        }

        // 3. Reconcile exact live gNodeB towers in 3D (e.g., 1 gNodeB -> 1 tower!)
        syncDynamicGNodeBs(data.gnbs || []);

        // 4. Update EVERY 3D Node Label with real live numbers (100% synced with Docker container state)
        const nfMap = data.nf_status_map || {};
        const amfInfo = nfMap.amf || { online: true };
        const smfInfo = nfMap.smf || { online: true };
        const upfInfo = nfMap.upf || { online: true };
        const nrfInfo = nfMap.nrf || { online: true, container_ip: '172.22.0.12' };

        const amfContainerUp = Boolean(amfInfo.online);
        const smfContainerUp = Boolean(smfInfo.online);
        const upfContainerUp = Boolean(upfInfo.online);
        const nrfContainerUp = Boolean(nrfInfo.online);

        const amfFlap = Boolean(amfInfo.flapping);
        const smfFlap = Boolean(smfInfo.flapping);
        const upfFlap = Boolean(upfInfo.flapping);
        const nrfFlap = Boolean(nrfInfo.flapping);

        const dropPct = Number(s.packet_drop_pct || 0);
        const upfHex = (!upfContainerUp || (demoFaultActive && degradedNodeId === 'niralos-upf-01') || dropPct >= 5.0)
            ? '#ef4444'
            : ((dropPct >= 1.0 || upfFlap) ? '#f59e0b' : '#10b981');
        updateNodeLabel(
            'niralos-upf-01',
            'niralos-upf-1',
            upfContainerUp ? `172.22.0.8 · Drop ${dropPct.toFixed(2)}%` : 'UPF CONTAINER CRASHED / DOWN',
            upfHex,
            !upfContainerUp ? 'CRASHED / DOWN' : (dropPct >= 5.0 ? 'DATA PLANE DEGRADED' : (dropPct >= 1.0 ? 'MINOR DROP WARNING' : 'N3/N4/N6 HEALTHY'))
        );

        const amfLat = Math.round(Number(s.amf_latency_ms || 0));
        const amfApiOk = s.amf_api_status === 'ok';

        // RED (#ef4444) ONLY when crashed/stopped; YELLOW (#f59e0b) ONLY for active flapping/high latency; BLUE when running normally
        updateNodeLabel(
            'niralos-amf-01',
            data.amf_name || 'niralos-amf-1',
            amfContainerUp
                ? `${s.gnb_count || 0} gNB · ${s.active_ues || 0} UEs${amfLat > 0 ? ' · ' + amfLat + 'ms' : ''}`
                : 'AMF CONTAINER CRASHED / DOWN',
            !amfContainerUp ? '#ef4444' : ((amfFlap || amfLat > 500) ? '#f59e0b' : '#60a5fa'),
            !amfContainerUp
                ? 'CRASHED / DOWN'
                : (amfFlap ? 'WARNING · FLAPPING' : (amfApiOk ? `PLMN ${data.plmn || '00101'} · :9091 OK` : `PLMN ${data.plmn || '00101'} · RUNNING`))
        );

        const pfcpState = s.pfcp_state || 'UNKNOWN';
        const smfApiOk = s.smf_api_status === 'ok';
        const pfcpBroken = smfApiOk && pfcpState !== 'PFCP_Associated';
        updateNodeLabel(
            'niralos-smf-01',
            'niralos-smf-1',
            smfContainerUp ? `172.22.0.7 · ${s.slice_count || 0} Slice` : 'SMF CONTAINER CRASHED / DOWN',
            (!smfContainerUp || pfcpBroken) ? '#ef4444' : ((!smfApiOk || smfFlap) ? '#f59e0b' : '#818cf8'),
            !smfContainerUp ? 'CRASHED / DOWN' : (pfcpBroken ? `PFCP BROKEN (${pfcpState})` : (!smfApiOk ? 'WARNING · :9090 UNREACHABLE' : (smfFlap ? `WARNING · ${pfcpState}` : pfcpState)))
        );

        updateNodeLabel(
            'niralos-nrf-01',
            nrfInfo.nf_name || 'niralos-nrf-1',
            `Discovery · ${nrfInfo.container_ip || '172.22.0.12'}`,
            !nrfContainerUp ? '#ef4444' : (nrfFlap ? '#f59e0b' : '#f472b6'),
            !nrfContainerUp ? 'CRASHED / DOWN' : (nrfFlap ? 'WARNING · FLAPPING' : 'ONLINE · REGISTERED')
        );

        const tsUp = dbByKey.timescaledb?.healthy;
        updateNodeLabel(
            'db-timescale',
            'TimescaleDB',
            '192.168.2.7:5432 · timescale_db',
            tsUp ? '#22d3ee' : '#f59e0b',
            tsUp ? 'ONLINE · HYPERTABLES' : 'OFFLINE'
        );

        const mgUp = dbByKey.mongodb?.healthy;
        updateNodeLabel(
            'db-mongo',
            'MongoDB',
            '192.168.2.7:27017 · niralos',
            mgUp ? '#34d399' : '#f59e0b',
            mgUp ? `ONLINE · ${s.subscriber_count || 0} SUBS` : 'OFFLINE'
        );

        const myUp = dbByKey.mysql_backend?.healthy && dbByKey.mysql_analytics?.healthy;
        updateNodeLabel(
            'db-mysql',
            'MySQL (backend + ai)',
            '192.168.2.7:3306',
            myUp ? '#fbbf24' : '#f59e0b',
            `${s.nf_count || 0} NFs · ${s.alarm_count || 0} ALARMS`
        );

        const h = data.hermes || {};
        updateNodeLabel(
            'ai-brain',
            'HERMES AI BRAIN',
            '192.168.2.3:8642 · LangGraph',
            h.healthy ? '#c084fc' : '#f59e0b',
            h.healthy ? `ONLINE v${h.version || '0.18'}` : 'OFFLINE'
        );

        const udrUp = ['udr', 'udm', 'ausf', 'pcf'].every((k) => nfMap[k]?.online !== false);
        updateNodeLabel(
            'niralos-udr-01',
            'UDR / UDM',
            'UDR · UDM · AUSF · PCF',
            udrUp ? '#38bdf8' : '#ef4444',
            udrUp ? '4/4 ONLINE · SBI' : 'DEGRADED'
        );

        const sdnInfo = nfMap.sdn || {};
        const sdnUp = sdnInfo.online !== false;
        updateNodeLabel(
            'niralos-sdn-01',
            sdnInfo.nf_name || 'SDN Controller',
            'NiralOS Controller :8082',
            sdnUp ? '#2dd4bf' : '#ef4444',
            sdnUp ? 'ONLINE · POLLING CORE' : 'OFFLINE'
        );

        // 4b. Sync live-verified link telemetry map (every 2s from backend + live gNB/UE links)
        const nextLinksMap = {};
        (data.live_links || []).forEach((lk) => {
            if (lk && lk.id) nextLinksMap[lk.id] = lk;
        });
        const lt = data.live_throughput || {};
        const allSessions = Array.isArray(lt.top_sessions) ? lt.top_sessions : [];
        const totalSessBytes = allSessions.reduce((a, u) => a + Number(u.ul_bytes || 0) + Number(u.dl_bytes || 0), 0);
        const fmtRate = (kbps) => {
            if (kbps >= 1e6) return `${(kbps / 1e6).toFixed(2)} Gbps`;
            if (kbps >= 1e3) return `${(kbps / 1e3).toFixed(2)} Mbps`;
            if (kbps >= 1) return `${kbps.toFixed(1)} Kbps`;
            if (kbps > 0) return `${Math.round(kbps * 1000)} bps`;
            return '0 bps';
        };
        (data.gnbs || []).forEach((g) => {
            const gId = `gnb-${g.gnb_id}`;
            const uId = `ue-cluster-${g.gnb_id}`;
            const ues = Number(g.ue_count || 0);
            const gSess = allSessions.filter((u) => String(u.gnb_id) === String(g.gnb_id));
            const gFlowing = gSess.filter((u) => (Number(u.ul_bytes || 0) + Number(u.dl_bytes || 0)) > 0).length;
            const gBytes = gSess.reduce((a, u) => a + Number(u.ul_bytes || 0) + Number(u.dl_bytes || 0), 0);
            const share = (ues === 0 && gFlowing === 0) ? 0 : (totalSessBytes > 0 ? (gBytes / totalSessBytes) : (ues > 0 ? 1 / Math.max(1, (data.gnbs || []).filter((x) => Number(x.ue_count || 0) > 0).length) : 0));
            const gKbps = Number(lt.total_kbps || 0) * share;
            const gPps = Math.round(Number(lt.pps || 0) * share);
            const gTpLbl = fmtRate(gKbps);
            const gHasTraffic = gKbps > 0 || gPps > 0;
            nextLinksMap[`${uId}__${gId}`] = {
                id: `${uId}__${gId}`,
                from: uId,
                to: gId,
                protocol: 'Uu / N1 Radio',
                plane: 'user',
                state: ues > 0 ? 'healthy' : 'idle',
                metric: `${ues} active UEs · ${g.total_sessions || ues} sessions${gHasTraffic ? ' · ' + gTpLbl : ''}`,
                evidence: `AMF :9091 gnbList (${g.ip || g.gnb_id}, TAC ${g.tac || '1'})`,
                rate: ues > 0 ? (gHasTraffic ? 1.9 : 1.3) : 0.0,
            };
            nextLinksMap[`${gId}__niralos-amf-01`] = {
                id: `${gId}__niralos-amf-01`,
                from: gId,
                to: 'niralos-amf-01',
                protocol: 'N2 NGAP',
                plane: 'control',
                state: !amfContainerUp ? 'critical' : (amfLat > 500 ? 'warning' : 'healthy'),
                metric: `gNB-${g.gnb_id} Connected · AMF Lat ${amfLat} ms`,
                evidence: `AMF :9091/api/v2/amf/get_gnb_ue_list_json & MySQL gnb_model`,
                rate: !amfContainerUp ? 0.0 : (ues > 0 ? 1.2 : 0.7),
            };
            nextLinksMap[`${gId}__niralos-upf-01`] = {
                id: `${gId}__niralos-upf-01`,
                from: gId,
                to: 'niralos-upf-01',
                protocol: 'N3 GTP-U',
                plane: 'user',
                state: (!upfContainerUp || (ues > 0 && dropPct >= 5.0)) ? 'critical' : ((ues > 0 && dropPct >= 1.0) ? 'warning' : (ues > 0 ? 'healthy' : 'idle')),
                metric: `${gTpLbl} · ${gPps} pps · N3 Drop ${(ues > 0 ? dropPct : 0).toFixed(2)}%`,
                evidence: `TimescaleDB n3_n4_n6_stats & sess_stats (${gFlowing} flowing UEs on gNB-${g.gnb_id})`,
                rate: (!upfContainerUp || ues === 0) ? 0.0 : (gHasTraffic ? 2.1 : 1.4),
            };
        });
        liveLinksMap = nextLinksMap;

        // 5. Dynamic traffic speed based on live UE load (100 UEs -> high-velocity packets!)
        const activeUes = Number(s.active_ues || 0);
        trafficSpeedMultiplier = activeUes >= 80 ? 2.4 : (activeUes >= 30 ? 1.35 : 0.85);

        // 5b. Real-time State-Diff Detector for Live Demo Events (gNB crash, AMF/SMF/NRF restart, 100-UE surge/drop)
        detectLiveInfraEvents(data, s, nfMap);

        // 5c. Always keep real live UE/gNodeB/AMF/PFCP KPIs synced!
        document.getElementById('kpi-ues').textContent = `${s.active_ues || 0} / ${s.gnb_count || 0}`;
        document.getElementById('kpi-amf-lat').textContent = `${amfLat} ms`;
        document.getElementById('kpi-pfcp').textContent = pfcpState;
        document.getElementById('pods-state-tag').textContent = `${s.nf_count || 0} NFs ACTIVE`;

        if (!demoFaultActive) {
            document.getElementById('kpi-drop').textContent = `${dropPct.toFixed(2)}%`;

            // RED (degradedNodeId + CRITICAL) ONLY on actual container crash/down, broken PFCP, or >=5% UPF drop
            if (!upfContainerUp || dropPct >= 5.0) {
                degradedNodeId = 'niralos-upf-01';
                updateRiskBadge('CRITICAL');
            } else if (!amfContainerUp) {
                degradedNodeId = 'niralos-amf-01';
                updateRiskBadge('CRITICAL');
            } else if (!smfContainerUp || pfcpBroken) {
                degradedNodeId = 'niralos-smf-01';
                updateRiskBadge('CRITICAL');
            } else if (!nrfContainerUp) {
                degradedNodeId = 'niralos-nrf-01';
                updateRiskBadge('CRITICAL');
            } else if (dropPct >= 1.0 || amfLat > 500 || amfFlap || smfFlap || nrfFlap) {
                // Non-crash warnings: NO red shockwave (degradedNodeId = null), show YELLOW/WARNING badge
                degradedNodeId = null;
                updateRiskBadge('WARNING');
            } else {
                degradedNodeId = null;
                updateRiskBadge('NORMAL');
            }
        }

        // 6. Populate real NFs list from backend_db.nf_status (+ instant Docker live online & restart state!)
        if (Array.isArray(data.nfs) && data.nfs.length > 0) {
            const mappedNfs = data.nfs.slice(0, 12).map((nf) => {
                const key = String(nf.nf_type || '').toLowerCase();
                const liveInfo = nfMap[key] || {};
                const isUp = liveInfo.online !== undefined ? Boolean(liveInfo.online) : String(nf.nf_status) === '1';
                const rc = Number(liveInfo.restart_count || 0);
                const statusTxt = !isUp ? 'DOWN' : (rc > 0 ? `ACTIVE (${rc}x RST)` : 'ACTIVE');
                return {
                    name: nf.nf_name || nf.nf_type || 'nf',
                    status: statusTxt,
                    online: isUp,
                    subtitle: `${key.toUpperCase()} · ${nf.container_ip || nf.nf_ip || ''}`,
                };
            });
            renderNodeList(mappedNfs);
        } else {
            renderNodeList([]);
        }
        ui.telemetry(data);
    } catch (e) {
        console.error('Live infra fetch failed', e);
    } finally {
        isFetchingInfra = false;
    }
}

function renderNodeList(services) {
    const list = document.getElementById('node-list');
    if (!list) return;
    if (!services.length) {
        list.innerHTML = '<div class="feed-empty">No 5G Core services detected.</div>';
        return;
    }
    list.innerHTML = services.map((s) => {
        const low = String(s.name || '').toLowerCase();
        const focusTarget = nodeMeshes[s.name]
            ? s.name
            : (low.includes('amf') ? 'niralos-amf-01' : (low.includes('smf') ? 'niralos-smf-01' : (low.includes('nrf') ? 'niralos-nrf-01' : (low.includes('sdn') ? 'niralos-sdn-01' : 'niralos-upf-01'))));
        const isDegraded = s.online === false || (degradedNodeId === focusTarget && (low.includes('upf') || low.includes('amf') || low.includes('smf') || low.includes('nrf')));
        return `
            <div role="button" tabindex="0" class="node-item ${isDegraded ? 'degraded' : ''}" onclick="focusNode('${escapeHtml(focusTarget)}')">
                <div class="node-meta">
                    <strong>${escapeHtml(s.name)}</strong>
                    <small>${escapeHtml(s.subtitle || '')}</small>
                </div>
                <span class="node-badge">${escapeHtml(s.status || 'ACTIVE')}</span>
            </div>
        `;
    }).join('');
}

window.injectDemoFault = async function (scenario) {
    demoFaultActive = true;
    ui.simulation();
    document.querySelector('.workspace')?.classList.remove('collapsed', 'immersive');
    if (ui?.view) ui.view('live');
    isChatBusy = true;
    const scenarioLabels = {
        upf_packet_drop: 'Simulate Silent UPF Packet Drop (20% GTP-U loss)',
        pfcp_drop: 'Simulate SMF ↔ UPF PFCP N4 Association Drop',
        upf_crash: 'Simulate UPF C-Module Crash & Binary Log Corruption',
    };
    const displayLabel = scenarioLabels[scenario] || `Simulate fault scenario: ${scenario}`;
    appendUserChatBubble(displayLabel);
    const typingEl = appendTypingBubble(`Running scenario '${scenario}' & diagnosing with NIRAL AI…`);
    resetStepper();
    clearFeed();
    appendFeedItem('DEMO TRIGGER', `Injecting silent fault '${scenario}' (pods remain Green)...`, 'alert');

    try {
        const res = await fetch('/api/fault/inject', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                scenario,
                packet_drop_pct: 20.0,
                upf_latency_ms: 64.5,
                trigger_brain: true,
                include_live_network: true,
            }),
        });
        if (!res.ok) throw new Error(`Server returned HTTP ${res.status}`);
        const data = await res.json();
        const alert = data.watcher_alert || {};
        degradedNodeId = alert.suspected_component || 'niralos-upf-01';
        updateRiskBadge(alert.risk_level || 'CRITICAL');
        document.getElementById('kpi-drop').textContent = `${Number(alert.snapshot?.packet_drop_pct || 20.0).toFixed(1)}%`;

        if (data.investigation) {
            const steps = data.investigation.steps || [];
            steps.forEach((s) => markStepDone(s.step));
            renderDiagnosis(data.investigation.diagnosis, data.investigation.action_ticket, steps, typingEl);
            const ans = data.investigation.diagnosis?.chat_answer || data.investigation.diagnosis?.root_cause || '';
            if (ans) {
                chatHistory.push({ role: 'user', content: displayLabel });
                chatHistory.push({ role: 'assistant', content: ans.slice(0, 800) });
                if (chatHistory.length > 12) chatHistory = chatHistory.slice(-12);
            }
        } else if (typingEl) {
            typingEl.remove();
        }
        ui.simulation(alert);
        window.focusNode(degradedNodeId);
    } catch (e) {
        if (typingEl) typingEl.remove();
        appendAssistantErrorBubble(`Simulation failed: ${e.message || e}`);
        appendFeedItem('ERROR', `Fault injection failed: ${e}`, 'alert');
    } finally {
        isChatBusy = false;
        drainAIChatQueue();
    }
};

function drainAIChatQueue() {
    if (isChatBusy || !chatQueue.length) return;
    const next = chatQueue.shift();
    if (next) {
        setTimeout(() => window.sendAIChatMessage(next.displayText, next.opts), 120);
    }
}

window.sendAIChatMessage = async function (displayText, opts = {}) {
    const cleanDisplay = String(displayText || '').trim();
    if (!cleanDisplay) return;
    const {
        apiQuery = null,
        targetNode = null,
        alertObj = null,
        isAuto = false,
    } = opts || {};

    // Background auto-investigations should never interrupt an active user Q&A
    if (isAuto && isChatBusy) return;

    // Ensure the NIRAL AI drawer is visible for interactive requests
    if (!isAuto) {
        document.querySelector('.workspace')?.classList.remove('collapsed', 'immersive');
        if (ui?.view) ui.view('live');
    }

    // Strict sequential FIFO queue like ChatGPT — never interleave two answers
    if (isChatBusy) {
        chatQueue.push({ displayText: cleanDisplay, opts });
        const modeTag = document.getElementById('llm-mode-tag');
        if (modeTag) modeTag.textContent = `Queued (${chatQueue.length})`;
        return;
    }

    isChatBusy = true;
    const sendBtn = document.getElementById('btn-send-query');
    if (sendBtn) { sendBtn.disabled = true; sendBtn.classList.add('is-spinning'); }

    appendUserChatBubble(cleanDisplay);
    const typingEl = appendTypingBubble(
        isAuto ? 'Investigating live anomaly…' : 'Checking live 5G Core telemetry…'
    );
    resetStepper();
    clearFeed();
    appendFeedItem(isAuto ? 'AI BRAIN ACTIVATED' : 'OPERATOR QUERY', cleanDisplay, isAuto ? 'alert' : '');

    const contextNode = targetNode || selectedNodeId || degradedNodeId || '';
    brainScanningTarget = contextNode || 'niralos-upf-01';

    try {
        const res = await fetch('/api/investigate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                query: apiQuery || cleanDisplay,
                selected_node: contextNode || null,
                alert: alertObj || null,
                chat_history: chatHistory.slice(-6),
                include_live_network: true,
            }),
        });
        if (!res.ok) {
            const errTxt = (await res.text()).slice(0, 180);
            throw new Error(`HTTP ${res.status}: ${errTxt || 'Investigation request failed'}`);
        }
        const data = await res.json();
        brainScanningTarget = data.triage?.suspected_component || null;
        const steps = data.steps || [];
        steps.forEach((s) => {
            markStepDone(s.step);
            appendFeedItem(`STEP: ${String(s.step).toUpperCase()}`, s.summary);
        });
        renderDiagnosis(data.diagnosis, data.action_ticket, steps, typingEl);

        // Save conversational turn for seamless ChatGPT-style follow-ups
        const assistantReply = data.diagnosis?.chat_answer || data.diagnosis?.root_cause || '';
        if (assistantReply) {
            chatHistory.push({ role: 'user', content: cleanDisplay });
            chatHistory.push({ role: 'assistant', content: assistantReply.slice(0, 800) });
            if (chatHistory.length > 12) chatHistory = chatHistory.slice(-12);
        }

        if (brainScanningTarget && nodeMeshes[brainScanningTarget]) {
            window.focusNode(brainScanningTarget);
        }
    } catch (e) {
        if (typingEl) typingEl.remove();
        appendAssistantErrorBubble(`I couldn't complete that check: ${e.message || e}`);
        appendFeedItem('ERROR', `Investigation failed: ${e.message || e}`, 'alert');
    } finally {
        isChatBusy = false;
        if (sendBtn) { sendBtn.disabled = false; sendBtn.classList.remove('is-spinning'); }
        drainAIChatQueue();
    }
};

window.submitOperatorQuery = function (event) {
    if (event && event.preventDefault) event.preventDefault();
    const input = document.getElementById('operator-query-input');
    if (!input) return;
    const query = input.value.trim();
    if (!query) return;
    input.value = '';
    window.sendAIChatMessage(query);
};

window.askQuickQuestion = function (text, targetNode = null) {
    const clean = String(text || '').trim();
    if (!clean) return;
    window.sendAIChatMessage(clean, { targetNode });
};

window.clearAIChat = function () {
    const thread = document.getElementById('chat-thread');
    const panel = document.getElementById('panel-right');
    if (thread) thread.innerHTML = '';
    if (panel) panel.classList.remove('has-chat', 'has-diagnosis', 'processing');
    chatHistory = [];
    chatQueue.length = 0;
    lastRenderedIncidentId = null;
    isChatBusy = false;
    const llmTag = document.getElementById('llm-mode-tag');
    if (llmTag) llmTag.textContent = 'Standby';
};

function populateLLMModal(cfg) {
    const providers = cfg.providers || {};
    const sel = document.getElementById('llm-active-select');
    const editSel = document.getElementById('llm-edit-provider');
    if (sel) {
        sel.innerHTML =
            '<option value="auto">Auto Failover (All configured models in order → Rule)</option>' +
            Object.entries(providers).map(([id, p]) =>
                `<option value="${escapeHtml(id)}">${escapeHtml(p.label || id)} (${escapeHtml(p.model || id)})</option>`
            ).join('') +
            '<option value="rule">Rule-Based Engine (Offline Instant)</option>';
        sel.value = cfg.active_provider || 'auto';
    }
    if (editSel) {
        editSel.innerHTML = Object.entries(providers).map(([id, p]) =>
            `<option value="${escapeHtml(id)}">${escapeHtml(id)} (${escapeHtml(p.label || id)})</option>`
        ).join('');
    }
    const sum = document.getElementById('llm-provider-summary');
    if (sum) {
        sum.innerHTML = Object.entries(providers).map(([id, p]) =>
            `<div class="bench-kv"><span><b>${escapeHtml(id.toUpperCase())}</b> · ${escapeHtml(p.model)}</span><b>${p.has_key ? escapeHtml(p.key_masked) : 'No key'}</b></div>`
        ).join('');
    }
}

window.openLLMSwitcher = async function () {
    const dlg = document.getElementById('llm-switcher');
    if (!dlg) return;
    try {
        const res = await fetch('/api/llm/config');
        if (res.ok) populateLLMModal(await res.json());
    } catch (e) {
        console.error('Failed to load LLM config', e);
    }
    dlg.showModal();
};

window.addNewLLMProvider = async function () {
    const pid = (document.getElementById('llm-new-id')?.value || '').trim().toLowerCase().replace(/\s+/g, '_');
    const ptype = document.getElementById('llm-new-type')?.value || 'openai_compatible';
    const purl = (document.getElementById('llm-new-url')?.value || '').trim();
    const pmodel = (document.getElementById('llm-new-model')?.value || '').trim();
    const pkey = (document.getElementById('llm-new-key')?.value || '').trim();
    if (!pid || !purl || !pmodel) {
        showLiveBanner('Please fill Provider ID, Base URL, and Model ID.', 'alert', 4000);
        return;
    }
    try {
        const res = await fetch('/api/llm/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                provider_id: pid,
                label: pid.toUpperCase(),
                provider_type: ptype,
                base_url: purl,
                model: pmodel,
                api_key: pkey,
                active_provider: pid,
            }),
        });
        if (res.ok) {
            const updated = await res.json();
            populateLLMModal(updated);
            ['llm-new-id', 'llm-new-url', 'llm-new-model', 'llm-new-key'].forEach((id) => {
                const el = document.getElementById(id);
                if (el) el.value = '';
            });
            document.getElementById('llm-mode-tag').textContent = `Mode: ${pid.toUpperCase()}`;
            showLiveBanner(`Added & activated new AI model: ${pid.toUpperCase()} (${pmodel})`, 'recovery', 5000);
        }
    } catch (e) {
        console.error('Failed to add LLM provider', e);
    }
};

window.saveLLMConfig = async function () {
    const active = document.getElementById('llm-active-select')?.value || 'auto';
    const editPid = document.getElementById('llm-edit-provider')?.value || '';
    const editModel = document.getElementById('llm-edit-model')?.value.trim() || '';
    const editKey = document.getElementById('llm-edit-key')?.value.trim() || '';
    const body = { active_provider: active };
    if (editModel || editKey) {
        body.provider_id = editPid;
        if (editModel) body.model = editModel;
        if (editKey) body.api_key = editKey;
    }
    try {
        const res = await fetch('/api/llm/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (res.ok) {
            document.getElementById('llm-edit-model').value = '';
            document.getElementById('llm-edit-key').value = '';
            document.getElementById('llm-mode-tag').textContent = `Mode: ${active.toUpperCase()}`;
            showLiveBanner(`AI Model routing switched to: ${active.toUpperCase()}`, 'recovery', 5000);
        }
    } catch (e) {
        console.error('Failed to update LLM config', e);
    }
    document.getElementById('llm-switcher')?.close();
};

document.addEventListener('keydown', (e) => {
    if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'm') {
        if (!window.__DEV_MODE__) return;
        e.preventDefault();
        window.openLLMSwitcher();
    } else if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'd') {
        e.preventDefault();
        if (window.__DEV_MODE__) window.openDevAPITools();
        else window.location.href = '/dev';
    }
});

// ============================================================================
// DEVELOPER CORE NF API CONTROL PANEL (Ctrl+Shift+D or </> Dev button)
// ============================================================================
let devAPIState = null;
let devAPITimer = null;

function updateDevHeaderBadge(st) {
    const btn = document.getElementById('btn-dev-tools');
    if (!btn || !st) return;
    const disabled = Number(st.disabled_count || 0);
    btn.classList.toggle('dev-warn', !st.global_enabled || disabled > 0);
    btn.querySelector('span').textContent = !st.global_enabled
        ? 'Dev (PAUSED)'
        : (disabled > 0 ? `Dev (${disabled} OFF)` : 'Dev');
}

window.renderDevAPIState = function () {
    const st = devAPIState;
    if (!st) return;
    updateDevHeaderBadge(st);

    const tag = document.getElementById('dev-api-summary-tag');
    if (tag) {
        tag.textContent = st.global_enabled
            ? `${st.enabled_count}/${st.total_endpoints} ENABLED`
            : `ALL PAUSED (${st.total_endpoints})`;
    }
    const master = document.getElementById('dev-global-toggle');
    if (master) master.checked = Boolean(st.global_enabled);
    const hint = document.getElementById('dev-global-hint');
    if (hint) {
        hint.textContent = st.global_enabled
            ? 'Enabled — backend calls live 5G Core NFs'
            : 'PAUSED — all outgoing 5G Core NF API calls are blocked';
    }

    const grpBar = document.getElementById('dev-group-bar');
    if (grpBar && st.groups) {
        grpBar.innerHTML = Object.entries(st.groups).map(([grp, info]) => {
            const allOn = info.enabled === info.total && st.global_enabled;
            return `<button type="button" class="dev-group-btn ${allOn ? '' : 'off'}" onclick="toggleDevGroup('${escapeHtml(grp)}', ${allOn ? 'false' : 'true'})">${escapeHtml(grp.toUpperCase())}: ${info.enabled}/${info.total}</button>`;
        }).join('');
    }

    const filterVal = (document.getElementById('dev-group-filter')?.value || 'all').toLowerCase();
    const epWrap = document.getElementById('dev-tab-endpoints');
    if (epWrap) {
        const list = (st.endpoints || []).filter((e) => filterVal === 'all' || e.group === filterVal);
        epWrap.innerHTML = list.map((e) => {
            const s = e.stats || {};
            const stLow = String(s.last_status || 'idle').toLowerCase();
            const stCls = stLow === 'ok' ? 'normal' : (stLow === 'disabled' ? 'warning' : (stLow === 'idle' ? '' : 'critical'));
            const latTxt = s.last_latency_ms != null ? `${s.last_latency_ms} ms` : '—';
            return `
                <div class="dev-ep-row ${e.effective_enabled ? '' : 'is-off'}">
                    <input type="checkbox" ${e.enabled ? 'checked' : ''} onchange="toggleDevEndpoint('${escapeHtml(e.name)}', this.checked)" aria-label="Toggle ${escapeHtml(e.name)}" style="width:1rem;height:1rem;accent-color:var(--brand);cursor:pointer;" />
                    <div>
                        <div style="display:flex;align-items:center;gap:.4rem;flex-wrap:wrap;">
                            <strong>${escapeHtml(e.name)}</strong>
                            <span class="mini-tag">${escapeHtml(e.group.toUpperCase())}</span>
                            <span class="mini-tag ${stCls}">${escapeHtml(stLow.toUpperCase())}${s.last_http_status ? ' ' + s.last_http_status : ''}</span>
                        </div>
                        <div class="dev-ep-url">${escapeHtml(e.method)} ${escapeHtml(e.url)}</div>
                    </div>
                    <div class="dev-ep-stats">
                        <span>Calls: <b>${s.calls || 0}</b> (OK ${s.ok_calls || 0} · Err ${s.error_calls || 0})</span>
                        <span>Skipped: <b>${s.skipped_calls || 0}</b> · Lat: <b>${escapeHtml(latTxt)}</b></span>
                    </div>
                    <button type="button" class="btn-mini" onclick="testDevEndpoint('${escapeHtml(e.name)}')" ${e.requires_params?.length ? 'disabled title="Requires path params"' : ''}><i class="fa-solid fa-play"></i> Test</button>
                </div>`;
        }).join('') || '<div class="feed-empty">No endpoints match this filter.</div>';
    }

    const logWrap = document.getElementById('dev-tab-logs');
    if (logWrap) {
        const logs = (st.call_log || []).filter((l) => filterVal === 'all' || l.group === filterVal);
        logWrap.innerHTML = logs.length
            ? `<table class="an-table"><thead><tr><th>Time</th><th>NF</th><th>Endpoint</th><th>Status</th><th>Lat</th><th>URL / Info</th></tr></thead><tbody>${logs.map((l) => {
                const tStr = l.ts ? new Date(l.ts).toLocaleTimeString() : '—';
                const stLow = String(l.status || '').toLowerCase();
                const col = stLow === 'ok' ? 'var(--good)' : (stLow === 'disabled' ? 'var(--warn)' : 'var(--bad)');
                return `<tr><td>${escapeHtml(tStr)}</td><td><b>${escapeHtml((l.group || '').toUpperCase())}</b></td><td><b>${escapeHtml(l.endpoint)}</b></td><td style="color:${col};font-weight:650;">${escapeHtml(stLow.toUpperCase())}${l.http_status ? ' ' + l.http_status : ''}</td><td>${l.latency_ms != null ? escapeHtml(l.latency_ms + 'ms') : '—'}</td><td style="font:500 .72rem Consolas,monospace;word-break:break-all;">${escapeHtml(l.error || l.url)}</td></tr>`;
            }).join('')}</tbody></table>`
            : '<div class="feed-empty">No Core NF API calls recorded yet.</div>';
    }
};

window.refreshDevAPITools = async function () {
    try {
        const res = await fetch('/api/dev/core-apis?log_limit=80');
        if (res.ok) {
            devAPIState = await res.json();
            window.renderDevAPIState();
        }
    } catch (e) {
        console.error('Dev API fetch failed', e);
    }
};

window.openDevAPITools = async function () {
    const dlg = document.getElementById('dev-api-modal');
    if (!dlg) return;
    if (!dlg.open) dlg.showModal();
    await window.refreshDevAPITools();
    if (devAPITimer) clearInterval(devAPITimer);
    devAPITimer = setInterval(() => {
        if (dlg.open) window.refreshDevAPITools();
        else { clearInterval(devAPITimer); devAPITimer = null; }
    }, 2000);
};

window.closeDevAPITools = function () {
    const dlg = document.getElementById('dev-api-modal');
    if (dlg && dlg.open) dlg.close();
    if (devAPITimer) { clearInterval(devAPITimer); devAPITimer = null; }
};

window.switchDevTab = function (tab, btn) {
    document.querySelectorAll('#dev-api-modal .dev-tabs .an-pill').forEach((b) => b.classList.toggle('active', b === btn));
    const ep = document.getElementById('dev-tab-endpoints');
    const lg = document.getElementById('dev-tab-logs');
    if (ep) ep.hidden = tab !== 'endpoints';
    if (lg) lg.hidden = tab !== 'logs';
};

window.toggleDevGlobal = async function (enabled) {
    const res = await fetch('/api/dev/core-apis/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ global_enabled: Boolean(enabled) }),
    });
    if (res.ok) {
        devAPIState = await res.json();
        window.renderDevAPIState();
        showLiveBanner(enabled ? 'Developer Mode: 5G Core API polling ENABLED' : 'Developer Mode: ALL 5G Core API calls PAUSED', enabled ? 'recovery' : 'alert', 4500);
    }
};

window.toggleDevGroup = async function (group, enabled) {
    const res = await fetch('/api/dev/core-apis/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ group, enabled: Boolean(enabled) }),
    });
    if (res.ok) {
        devAPIState = await res.json();
        window.renderDevAPIState();
    }
};

window.toggleDevEndpoint = async function (endpoint, enabled) {
    const res = await fetch('/api/dev/core-apis/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ endpoint, enabled: Boolean(enabled) }),
    });
    if (res.ok) {
        devAPIState = await res.json();
        window.renderDevAPIState();
    }
};

window.testDevEndpoint = async function (endpoint) {
    const out = document.getElementById('dev-test-output');
    if (out) {
        out.hidden = false;
        out.innerHTML = `<strong>Testing <code>${escapeHtml(endpoint)}</code>…</strong>`;
    }
    try {
        const res = await fetch(`/api/dev/core-apis/test/${encodeURIComponent(endpoint)}`, { method: 'POST' });
        const data = await res.json();
        if (data.state) { devAPIState = data.state; window.renderDevAPIState(); }
        if (out) {
            const r = data.result || {};
            out.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;"><strong>Probe Result: <code>${escapeHtml(endpoint)}</code> (${escapeHtml(String(r.status || '').toUpperCase())})</strong><button type="button" class="btn-mini" onclick="document.getElementById('dev-test-output').hidden=true">Hide</button></div><pre>${escapeHtml(JSON.stringify(r.data || r.error || r, null, 2).slice(0, 1800))}</pre>`;
        }
    } catch (e) {
        if (out) out.innerHTML = `<strong>Test failed:</strong> ${escapeHtml(e.message || e)}`;
    }
};

window.clearDevAPILogs = async function () {
    const res = await fetch('/api/dev/core-apis/logs', { method: 'DELETE' });
    if (res.ok) {
        devAPIState = await res.json();
        window.renderDevAPIState();
    }
};

window.approveCurrentAction = async function () {
    if (!pendingActionTicket) return;
    const btn = document.getElementById('btn-approve-fix');
    btn.disabled = true;
    btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Executing Remediation...';

    try {
        const res = await fetch('/api/action/approve', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                action: pendingActionTicket.action,
                target: pendingActionTicket.target,
                action_id: pendingActionTicket.action_id,
                approved_by: 'live_demo_operator',
            }),
        });
        const data = await res.json();
        if (data.status === 'ok') {
            demoFaultActive = false;
            ui.simulation();
            degradedNodeId = null;
            brainScanningTarget = null;
            pendingActionTicket = null;
            updateRiskBadge('NORMAL');
            document.getElementById('approve-bar').style.display = 'none';
            document.getElementById('diagnosis-box').classList.remove('critical');
            appendFeedItem('REMEDIATION COMPLETE', `Executed ${data.audit.action} on ${data.audit.target}. Syncing live telemetry...`, 'action');
            const thread = document.getElementById('chat-thread');
            if (thread) {
                const msg = document.createElement('div');
                msg.className = 'chat-msg assistant normal';
                msg.innerHTML = `
                    <div class="chat-ai-head">
                        <span class="chat-ai-avatar"><i class="fa-solid fa-bolt"></i></span>
                        <b>NIRAL AI · Action Executed</b>
                        <span class="mini-tag normal">IN PROGRESS</span>
                    </div>
                    <div class="chat-bubble"><div class="chat-answer"><p>Executed <strong>${escapeHtml(data.audit.action)}</strong> on <code>${escapeHtml(data.audit.target)}</code>. Running automated post-action health check…</p></div></div>`;
                thread.appendChild(msg);
                scrollChatToBottom();
            }
            window.resetCameraView();
            await fetchLiveInfra();
        } else {
            appendFeedItem('ERROR', data.error || 'Action could not be confirmed.');
        }
    } catch (e) {
        appendFeedItem('ERROR', `Approval failed: ${e}`, 'alert');
    } finally {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-check-double"></i> Approve & Execute Fix';
    }
};

// ============================================================================
// UI HELPERS
// ============================================================================
function updateRiskBadge(level) {
    const pill = document.getElementById('risk-pill');
    const txt = document.getElementById('risk-level-text');
    const lvl = String(level || 'NORMAL').toUpperCase();
    txt.textContent = lvl;
    pill.className = `pill pill-risk ${lvl.toLowerCase()}`;
}

const STEP_ORDER = ['triage', 'investigate', 'rag_lookup', 'diagnose'];
const STEP_LOADER_COPY = {
    triage: ['Step 1/4 · Triaging 5G topology & blast radius…', 'Mapping selected node, interfaces & connected NFs'],
    investigate: ['Step 2/4 · Gathering live infrastructure telemetry…', 'Querying 19 Docker containers, 4 DBs, live logs & 7 Core REST APIs'],
    rag_lookup: ['Step 3/4 · Searching 3GPP & NiralOS knowledge base…', 'Matching symptoms against ChromaDB / BM25 troubleshooting runbooks'],
    diagnose: ['Step 4/4 · Synthesizing root cause & remediation…', 'Correlating packet drops, restarts, alarms & runbook evidence'],
};

function scrollChatToBottom() {
    const sc = document.getElementById('ai-scroll');
    if (sc) sc.scrollTop = sc.scrollHeight;
}

function formatChatMarkdown(text) {
    const safe = escapeHtml(text || '');
    const lines = safe.split(/\r?\n/);
    let html = '';
    let inList = false;
    const inline = (s) => s
        .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*(.+?)\*/g, '<em>$1</em>');
    for (const raw of lines) {
        const line = raw.trim();
        if (!line) {
            if (inList) { html += '</ul>'; inList = false; }
            continue;
        }
        if (line.startsWith('- ') || line.startsWith('• ')) {
            if (!inList) { html += '<ul>'; inList = true; }
            html += `<li>${inline(line.slice(2))}</li>`;
        } else {
            if (inList) { html += '</ul>'; inList = false; }
            html += `<p>${inline(line)}</p>`;
        }
    }
    if (inList) html += '</ul>';
    return html || '<p>Analysis complete.</p>';
}

function appendUserChatBubble(text) {
    const thread = document.getElementById('chat-thread');
    const panel = document.getElementById('panel-right');
    if (!thread) return;
    if (panel) panel.classList.add('has-chat');
    // Remove previous follow-up chips so only latest reply has them
    thread.querySelectorAll('.chat-followups').forEach((el) => el.remove());
    const nowStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const msg = document.createElement('div');
    msg.className = 'chat-msg user';
    msg.innerHTML = `<div class="chat-bubble">${escapeHtml(text)}</div><span class="chat-ts">${escapeHtml(nowStr)}</span>`;
    thread.appendChild(msg);
    scrollChatToBottom();
}

function appendTypingBubble(stageText = 'Thinking…') {
    const thread = document.getElementById('chat-thread');
    const panel = document.getElementById('panel-right');
    if (!thread) return null;
    if (panel) panel.classList.add('has-chat');
    const el = document.createElement('div');
    el.className = 'chat-msg assistant typing';
    el.innerHTML = `
        <div class="chat-ai-head">
            <span class="chat-ai-avatar"><i class="fa-solid fa-sparkles"></i></span>
            <b>NIRAL AI</b>
        </div>
        <div class="chat-bubble">
            <div class="chat-typing">
                <span class="typing-dots"><i></i><i></i><i></i></span>
                <span class="typing-stage">${escapeHtml(stageText)}</span>
            </div>
        </div>`;
    thread.appendChild(el);
    scrollChatToBottom();
    return el;
}

function appendAssistantErrorBubble(text) {
    const thread = document.getElementById('chat-thread');
    if (!thread) return;
    const msg = document.createElement('div');
    msg.className = 'chat-msg assistant warning';
    msg.innerHTML = `
        <div class="chat-ai-head"><span class="chat-ai-avatar"><i class="fa-solid fa-triangle-exclamation"></i></span><b>NIRAL AI</b></div>
        <div class="chat-bubble">${escapeHtml(text)}</div>`;
    thread.appendChild(msg);
    scrollChatToBottom();
}

function setActiveStepVisual(stepName) {
    STEP_ORDER.forEach((s) => {
        const el = document.getElementById(`step-${s}`);
        if (el) el.classList.toggle('active', s === stepName);
    });
    const copy = STEP_LOADER_COPY[stepName];
    if (copy) {
        const t = document.getElementById('ai-loader-title');
        const sub = document.getElementById('ai-loader-sub');
        if (t) t.textContent = copy[0];
        if (sub) sub.textContent = copy[1];
        const typingStage = document.querySelector('#chat-thread .chat-msg.typing .typing-stage');
        if (typingStage) typingStage.textContent = copy[0];
    }
}

function resetStepper() {
    ui.start();
    STEP_ORDER.forEach((s) => {
        const el = document.getElementById(`step-${s}`);
        if (el) el.classList.remove('done', 'active');
    });
    setActiveStepVisual('triage');
}

function markStepDone(stepName) {
    const el = document.getElementById(`step-${stepName}`);
    if (el) {
        el.classList.remove('active');
        el.classList.add('done');
    }
    const idx = STEP_ORDER.indexOf(stepName);
    if (idx >= 0 && idx + 1 < STEP_ORDER.length) {
        const nextStep = STEP_ORDER[idx + 1];
        const nextEl = document.getElementById(`step-${nextStep}`);
        if (nextEl && !nextEl.classList.contains('done')) {
            setActiveStepVisual(nextStep);
        }
    }
}

function clearFeed() {
    const sf = document.getElementById('step-feed');
    if (sf) sf.innerHTML = '';
}

function appendFeedItem(head, text, kind = '') {
    ui.event(head, text, kind);
    const feed = document.getElementById('step-feed');
    if (!feed) return;
    const empty = feed.querySelector('.feed-empty');
    if (empty) empty.remove();

    const item = document.createElement('div');
    item.className = `feed-item ${kind}`;
    item.innerHTML = `<div class="feed-head">${escapeHtml(head)}</div><div>${escapeHtml(text)}</div>`;
    feed.appendChild(item);
    feed.scrollTop = feed.scrollHeight;
}

function renderDiagnosis(diag, ticket, stepsList = [], replaceEl = null) {
    if (!diag) return;
    STEP_ORDER.forEach((s) => {
        const el = document.getElementById(`step-${s}`);
        if (el) { el.classList.remove('active'); el.classList.add('done'); }
    });
    const box = document.getElementById('diagnosis-box');
    if (box) box.classList.toggle('critical', diag.severity === 'CRITICAL');

    const llmTag = document.getElementById('llm-mode-tag');
    if (llmTag) llmTag.textContent = (diag.llm_mode || 'READY').toUpperCase();
    const confTag = document.getElementById('diag-conf-tag');
    if (confTag) confTag.textContent = `CONF: ${Math.round((diag.confidence || 0) * 100)}%`;
    const rcEl = document.getElementById('diag-root-cause');
    if (rcEl) rcEl.textContent = diag.root_cause || '--';
    const ragEl = document.getElementById('diag-rag-ref');
    if (ragEl) ragEl.textContent = diag.rag_reference || '--';
    const fixEl = document.getElementById('diag-fix');
    if (fixEl) fixEl.textContent = diag.suggested_fix || '--';

    const rec = diag.recommended_action || {};
    const hasAction = Boolean(ticket && rec.action && rec.action !== 'inspect_only' && rec.action !== 'no_action');
    if (hasAction) {
        pendingActionTicket = ticket;
        const bar = document.getElementById('approve-bar');
        const btn = document.getElementById('btn-approve-fix');
        if (bar) bar.style.display = 'block';
        if (btn) btn.innerHTML = `<i class="fa-solid fa-check-double"></i> Approve ${escapeHtml(rec.action)} (${escapeHtml(rec.target)})`;
    }

    // Render clean ChatGPT-style assistant reply bubble (deduplicated by incident_id so WS + HTTP never double-post!)
    const thread = document.getElementById('chat-thread');
    const panel = document.getElementById('panel-right');
    const incId = diag.incident_id || null;
    if (thread) {
        if (incId && incId === lastRenderedIncidentId) {
            const targetTyping = replaceEl || thread.querySelector('.chat-msg.typing');
            if (targetTyping) targetTyping.remove();
            // If HTTP response arrives with stepsList after WS already rendered the bubble, enrich the trace steps
            if (stepsList.length) {
                const existingSteps = thread.querySelector(`[data-incident-id="${incId}"] .chat-trace-steps`);
                if (existingSteps && !existingSteps.innerHTML.trim()) {
                    existingSteps.innerHTML = stepsList.map((s) => `<div><b>${escapeHtml(String(s.step).toUpperCase())}:</b> ${escapeHtml(s.summary)}</div>`).join('');
                }
            }
            ui.diagnosis(diag, ticket);
            return;
        }
        if (incId) lastRenderedIncidentId = incId;
        if (panel) panel.classList.add('has-chat');
        thread.querySelectorAll('.chat-followups').forEach((el) => el.remove());
        const targetTyping = replaceEl || thread.querySelector('.chat-msg.typing');
        if (targetTyping) targetTyping.remove();

        const sevLow = String(diag.severity || 'NORMAL').toLowerCase();
        const confPct = Math.round((diag.confidence || 0) * 100);
        const nowStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        const answerText = diag.chat_answer || `${diag.root_cause || ''}\n\n**Recommended action:** ${diag.suggested_fix || ''}`;
        const evItems = Array.isArray(diag.evidence_summary) ? diag.evidence_summary.filter(Boolean) : [];
        const followUps = Array.isArray(diag.follow_ups) && diag.follow_ups.length
            ? diag.follow_ups
            : ['Check 5G core health', 'Why did SMF restart?', 'Review recent incidents'];

        const stepsHtml = `<div class="chat-trace-steps">${stepsList.map((s) => `<div><b>${escapeHtml(String(s.step).toUpperCase())}:</b> ${escapeHtml(s.summary)}</div>`).join('')}</div>`;
        const evHtml = evItems.length
            ? `<ul class="evidence-list">${evItems.map((line) => `<li>${escapeHtml(line)}</li>`).join('')}</ul>`
            : '';
        const ragLine = diag.rag_reference && diag.rag_reference !== '--' && diag.rag_reference !== 'N/A'
            ? `<div><b>3GPP / RAG Runbook:</b> <code>${escapeHtml(diag.rag_reference)}</code></div>`
            : '';
        const actionHtml = hasAction
            ? `<div class="chat-action-row"><button type="button" class="chat-action-btn" onclick="document.getElementById('btn-approve-fix').click()"><i class="fa-solid fa-check-double"></i> Approve ${escapeHtml(rec.action)} (${escapeHtml(rec.target)})</button></div>`
            : '';
        const modeLow = String(diag.llm_mode || '').toLowerCase();
        const engineLabel = modeLow.includes('guardrail')
            ? 'Infra Guardrail'
            : (modeLow.includes('nemotron') || modeLow.includes('nvidia')
            ? 'Nemotron 3.5'
            : (modeLow.includes('gemini') ? 'Gemini 3 Flash'
                : (modeLow.includes('hermes') ? 'Hermes AI'
                    : (modeLow.includes('fallback') || modeLow.includes('rule') ? 'Rule-Based' : (diag.llm_mode || 'AI')))));
        const followHtml = `<div class="chat-followups">${followUps.slice(0, 3).map((q, idx) => `<button type="button" class="chat-followup-btn" data-fidx="${idx}">${escapeHtml(q)}</button>`).join('')}</div>`;

        const bubble = document.createElement('div');
        bubble.className = `chat-msg assistant ${sevLow}`;
        if (incId) bubble.dataset.incidentId = incId;
        bubble.innerHTML = `
            <div class="chat-ai-head">
                <span class="chat-ai-avatar"><i class="fa-solid fa-wand-magic-sparkles"></i></span>
                <b>NIRAL AI</b>
                <span class="mini-tag ${sevLow === 'critical' ? 'critical' : (sevLow === 'warning' ? 'warning' : 'normal')}">${escapeHtml(diag.severity || 'NORMAL')} · ${confPct}%</span>
                <span class="mini-tag" title="${escapeHtml(diag.llm_mode || '')}">${escapeHtml(engineLabel)}</span>
                <span class="chat-ts">${escapeHtml(nowStr)}</span>
            </div>
            <div class="chat-bubble">
                <div class="chat-answer">${formatChatMarkdown(answerText)}</div>
                ${actionHtml}
                <details class="chat-trace">
                    <summary><i class="fa-solid fa-diagram-project"></i> View Evidence &amp; 4-Step Agent Trace</summary>
                    <div class="chat-trace-body">
                        ${ragLine}
                        ${evHtml}
                        ${stepsHtml}
                    </div>
                </details>
            </div>
            ${followHtml}`;
        bubble.querySelectorAll('.chat-followup-btn').forEach((btnEl) => {
            const qText = followUps[Number(btnEl.dataset.fidx)] || btnEl.textContent;
            btnEl.addEventListener('click', () => window.sendAIChatMessage(qText));
        });
        thread.appendChild(bubble);
        scrollChatToBottom();
    }
    ui.diagnosis(diag, ticket);
}

function escapeHtml(str) {
    return String(str ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

function showLiveBanner(text, kind = 'alert', durationMs = 9000) {
    const el = document.getElementById('live-banner');
    const txt = document.getElementById('live-banner-text');
    if (!el || !txt) return;
    el.className = `live-banner glass ${kind}`;
    txt.textContent = text;
    el.style.display = 'flex';
    if (bannerTimeout) clearTimeout(bannerTimeout);
    bannerTimeout = setTimeout(() => { el.style.display = 'none'; }, durationMs);
}

async function triggerAutoInvestigation(reasonQuery, targetNode, alertObj = null) {
    const now = Date.now();
    if (now - lastAutoInvestigateAt < 10000) return; // debounce rapid background polls
    if (isChatBusy) return; // never interrupt an active user Q&A
    lastAutoInvestigateAt = now;
    await window.sendAIChatMessage(reasonQuery, {
        apiQuery: reasonQuery,
        targetNode,
        alertObj,
        isAuto: true,
    });
}

function detectLiveInfraEvents(data, s, nfMap) {
    const curr = {
        gnb_count: Number(s.gnb_count || 0),
        active_ues: Number(s.active_ues || 0),
        lifetime_amf_session: Number(data.lifetime_amf_session || 0),
        upf_up: nfMap.upf ? Boolean(nfMap.upf.online) : true,
        amf_up: nfMap.amf ? Boolean(nfMap.amf.online) : true,
        smf_up: nfMap.smf ? Boolean(nfMap.smf.online) : true,
        nrf_up: nfMap.nrf ? Boolean(nfMap.nrf.online) : true,
        amf_ok: s.amf_api_status === 'ok',
        smf_ok: s.smf_api_status === 'ok',
        pfcp_ok: s.pfcp_state === 'PFCP_Associated',
        drop_pct: Number(s.packet_drop_pct || 0),
        amf_lat: Number(s.amf_latency_ms || 0),
        latest_alarm_id: Number(data.latest_alarm_id || 0),
        restarts: {
            amf: Number((nfMap.amf || {}).restart_count || 0),
            smf: Number((nfMap.smf || {}).restart_count || 0),
            upf: Number((nfMap.upf || {}).restart_count || 0),
            nrf: Number((nfMap.nrf || {}).restart_count || 0),
        },
    };

    if (!prevLiveState) {
        prevLiveState = curr;
        // On initial load: if live 192.168.2.7 ALREADY has a real anomaly (e.g. UPF drop >= 1%), diagnose it immediately!
        if (!demoFaultActive && curr.drop_pct >= 1.0) {
            const msg = `LIVE ANOMALY ON 192.168.2.7: UPF N3/N4/N6 Packet Drop is ${curr.drop_pct.toFixed(2)}% (AMF Latency ${Math.round(curr.amf_lat)} ms)`;
            showLiveBanner(msg, 'alert', 14000);
            triggerAutoInvestigation(
                `LIVE: UPF GTP-U packet drop rate is ${curr.drop_pct.toFixed(2)}% on 192.168.2.7 while UPF pod is running`,
                'niralos-upf-01',
                {
                    alert_type: 'SILENT_DEGRADATION_DETECTED',
                    risk_level: curr.drop_pct >= 5.0 ? 'CRITICAL' : 'WARNING',
                    suspected_component: 'niralos-upf-01',
                    reasons: [`Live TimescaleDB UPF N3/N4/N6 packet drop rate at ${curr.drop_pct.toFixed(2)}%`],
                    snapshot: {
                        all_pods_running: true,
                        packet_drop_pct: curr.drop_pct,
                        upf_latency_ms: Number(s.upf_latency_ms || 0),
                        amf_latency_ms: curr.amf_lat,
                        pfcp_associated: curr.pfcp_ok,
                    },
                }
            );
        }
        return;
    }

    // 1. gNodeB Disconnect / Crash
    if (curr.gnb_count < prevLiveState.gnb_count) {
        const msg = `LIVE FAULT: gNodeB DISCONNECTED (${prevLiveState.gnb_count} -> ${curr.gnb_count} gNBs, UEs ${prevLiveState.active_ues} -> ${curr.active_ues})`;
        showLiveBanner(msg, 'alert', 14000);
        appendFeedItem('LIVE: gNodeB DOWN', msg, 'alert');
        triggerAutoInvestigation('LIVE: gNodeB disconnected from AMF (alarm_id 37: GNB goes down from AMF)', 'niralos-amf-01');
    } else if (curr.gnb_count > prevLiveState.gnb_count) {
        const msg = `LIVE RECOVERY: gNodeB CONNECTED (${prevLiveState.gnb_count} -> ${curr.gnb_count} gNBs)`;
        showLiveBanner(msg, 'recovery', 7000);
        appendFeedItem('LIVE: gNodeB UP', msg, 'action');
    }

    // 2. UPF Container Down / Recovery (100% synced with 3D UPF node)
    if (prevLiveState.upf_up && !curr.upf_up) {
        const msg = 'LIVE FAULT: UPF (niralos-upf-1) CRASHED / DOWN!';
        degradedNodeId = 'niralos-upf-01';
        showLiveBanner(msg, 'alert', 14000);
        appendFeedItem('LIVE: UPF DOWN', msg, 'alert');
        triggerAutoInvestigation('LIVE: UPF container niralos-upf-1 crashed or stopped on 192.168.2.7', 'niralos-upf-01');
    } else if (!prevLiveState.upf_up && curr.upf_up) {
        const msg = 'LIVE RECOVERY: UPF (niralos-upf-1) BACK ONLINE!';
        if (brainScanningTarget === 'niralos-upf-01') brainScanningTarget = null;
        showLiveBanner(msg, 'recovery', 7000);
        appendFeedItem('LIVE: UPF RECOVERED', msg, 'action');
    }

    // 3. AMF Container Down / Restart / Recovery (100% synced with 3D AMF node)
    const amfCounterReset = curr.amf_ok && prevLiveState.lifetime_amf_session > 0 && curr.lifetime_amf_session < prevLiveState.lifetime_amf_session;
    if ((prevLiveState.amf_up && !curr.amf_up) || amfCounterReset) {
        const msg = amfCounterReset
            ? `LIVE EVENT: AMF RESTART DETECTED! (Session counter reset ${prevLiveState.lifetime_amf_session} -> ${curr.lifetime_amf_session})`
            : 'LIVE FAULT: AMF (niralos-amf-1) CRASHED / DOWN!';
        if (!curr.amf_up) degradedNodeId = 'niralos-amf-01';
        showLiveBanner(msg, 'alert', 14000);
        appendFeedItem('LIVE: AMF FAULT', msg, 'alert');
        triggerAutoInvestigation('LIVE: AMF container niralos-amf-1 crashed or restarted on 192.168.2.7', 'niralos-amf-01');
    } else if (!prevLiveState.amf_up && curr.amf_up) {
        const msg = 'LIVE RECOVERY: AMF (niralos-amf-1) BACK ONLINE!';
        if (brainScanningTarget === 'niralos-amf-01') brainScanningTarget = null;
        showLiveBanner(msg, 'recovery', 7000);
        appendFeedItem('LIVE: AMF RECOVERED', msg, 'action');
    }

    // 4. SMF Container Down / PFCP Drop / Recovery (100% synced with 3D SMF node)
    const smfLost = (prevLiveState.smf_up && !curr.smf_up) || (prevLiveState.smf_ok && !curr.smf_ok);
    const pfcpLost = curr.smf_ok && prevLiveState.pfcp_ok && !curr.pfcp_ok;
    if (smfLost || pfcpLost) {
        const msg = !curr.smf_up
            ? 'LIVE FAULT: SMF (niralos-smf-1) CRASHED / DOWN!'
            : (!curr.smf_ok ? 'LIVE FAULT: SMF (192.168.2.7:9090) RESTARTING / UNREACHABLE!' : 'LIVE FAULT: SMF-to-UPF PFCP N4 ASSOCIATION LOST!');
        degradedNodeId = 'niralos-smf-01';
        showLiveBanner(msg, 'alert', 14000);
        appendFeedItem('LIVE: SMF / PFCP FAULT', msg, 'alert');
        triggerAutoInvestigation('LIVE: SMF service niralos-smf-1 is down/restarting or PFCP N4 association dropped', 'niralos-smf-01');
    } else if ((!prevLiveState.smf_up && curr.smf_up) || (!prevLiveState.pfcp_ok && curr.pfcp_ok)) {
        const msg = 'LIVE RECOVERY: SMF & PFCP N4 Association Restored!';
        if (brainScanningTarget === 'niralos-smf-01') brainScanningTarget = null;
        showLiveBanner(msg, 'recovery', 7000);
        appendFeedItem('LIVE: SMF RECOVERED', msg, 'action');
    }

    // 5. NRF Container Down / Recovery (100% synced with 3D NRF node)
    if (prevLiveState.nrf_up && !curr.nrf_up) {
        const msg = 'LIVE FAULT: NRF (niralos-nrf-1) CRASHED / DOWN!';
        degradedNodeId = 'niralos-nrf-01';
        showLiveBanner(msg, 'alert', 14000);
        appendFeedItem('LIVE: NRF DOWN', msg, 'alert');
        triggerAutoInvestigation('LIVE: NRF service discovery niralos-nrf-1 crashed or stopped on 192.168.2.7', 'niralos-nrf-01');
    } else if (!prevLiveState.nrf_up && curr.nrf_up) {
        const msg = 'LIVE RECOVERY: NRF (niralos-nrf-1) BACK ONLINE!';
        if (brainScanningTarget === 'niralos-nrf-01') brainScanningTarget = null;
        showLiveBanner(msg, 'recovery', 7000);
        appendFeedItem('LIVE: NRF RECOVERED', msg, 'action');
    }

    // 6. UE Surge (+5/+100 UEs) or Mass UE Disconnect (-5/-100 UEs)
    const ueDelta = curr.active_ues - prevLiveState.active_ues;
    if (ueDelta >= 5) {
        const msg = `LIVE UE SURGE: +${ueDelta} UEs REGISTERED (${prevLiveState.active_ues} -> ${curr.active_ues} Active UEs)!`;
        showLiveBanner(msg, 'surge', 8000);
        appendFeedItem('LIVE: UE ATTACH SURGE', msg, 'action');
    } else if (ueDelta <= -5) {
        const msg = `LIVE UE DISCONNECT: ${Math.abs(ueDelta)} UEs DROPPED (${prevLiveState.active_ues} -> ${curr.active_ues} Active UEs)!`;
        showLiveBanner(msg, 'alert', 14000);
        appendFeedItem('LIVE: UE DROP', msg, 'alert');
        triggerAutoInvestigation(`LIVE: UE disconnect detected (${prevLiveState.active_ues} to ${curr.active_ues} active UEs)`, 'niralos-amf-01');
    }

    // 7. New Real Alarm in MySQL backend_db.alarm_model -> route to the EXACT affected NF node!
    const targetNodeMap = { amf: 'niralos-amf-01', smf: 'niralos-smf-01', upf: 'niralos-upf-01', nrf: 'niralos-nrf-01' };
    if (curr.latest_alarm_id > prevLiveState.latest_alarm_id && data.latest_alarm) {
        const a = data.latest_alarm;
        const alarmNfKey = String(a.nf_type || '').toLowerCase();
        const alarmTarget = targetNodeMap[alarmNfKey]
            || (String(a.nf_name || '').toLowerCase().includes('smf') ? 'niralos-smf-01'
                : String(a.nf_name || '').toLowerCase().includes('upf') ? 'niralos-upf-01'
                : String(a.nf_name || '').toLowerCase().includes('nrf') ? 'niralos-nrf-01' : 'niralos-amf-01');
        const alarmMsg = `LIVE ALARM #${a.id} [${String(a.alarm_level || 'critical').toUpperCase()}]: ${a.nf_name} — ${a.reason} (${a.destination_ip || ''})`;
        showLiveBanner(alarmMsg, 'alert', 14000);
        appendFeedItem(`LIVE ALARM #${a.id}`, `${a.nf_name}: ${a.reason} (${a.destination_ip || ''})`, 'alert');
        triggerAutoInvestigation(`LIVE ALARM on ${a.nf_name}: ${a.reason} (alarm_id ${a.alarm_id}, target ${a.destination_ip})`, alarmTarget);
    }

    // 8. Exact Docker Container Restart Counter (catches EVERY restart of AMF/SMF/UPF/NRF targeting exact node!)
    Object.entries(curr.restarts).forEach(([nf, count]) => {
        const prevCount = Number((prevLiveState.restarts || {})[nf] || 0);
        if (count > prevCount) {
            const flapTxt = count >= 3 ? 'REPEATED FLAPPING DETECTED' : 'CONTAINER RESTART DETECTED';
            const msg = `${flapTxt}: niralos-${nf}-1 restarted (${count}x)!`;
            showLiveBanner(msg, 'alert', 15000);
            appendFeedItem(`RESTART COUNT: ${nf.toUpperCase()} (${count}x)`, msg, 'alert');
            triggerAutoInvestigation(
                `REPEATED ISSUE: niralos-${nf}-1 restarted (${count}x) on 192.168.2.7. Diagnose restart root cause.`,
                targetNodeMap[nf] || 'niralos-upf-01'
            );
        }
    });

    prevLiveState = curr;
}

// ============================================================================
// BOOT
// ============================================================================
document.addEventListener('DOMContentLoaded', () => {
    init3DScene();
    connectWebSocket();
    fetchPlugins();
    window.refreshStatus(false);
    fetchLiveInfra();
    window.refreshNotifications();
    // Refresh overview telemetry frequently; NF API calls are sequential and cached server-side.
    setInterval(() => {
        if (autoUpdateEnabled) {
            fetchLiveInfra();
            window.refreshNotifications();
        }
    }, 3000);
});
