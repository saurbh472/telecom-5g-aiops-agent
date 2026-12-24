// Render-only additions to the existing Three.js scene and clock.
import * as T from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
const $ = id => document.getElementById(id)
const layout = {
    // 3GPP Control Plane (SBI, wide back row)
    'niralos-udr-01':[-10.5,-7.8], 'niralos-amf-01':[-4.2,-7.8], 'niralos-nrf-01':[1.6,-8.8], 'niralos-smf-01':[7.2,-7.8],
    // 3GPP Subscriber DB (far back-left, clear of RAN corridor)
    'db-mongo':[-15.0,-4.6],
    // 3GPP User Plane (wide front row: UEs -> gNodeBs -> UPF -> Data Network)
    'niralos-upf-01':[1.0,5.8], 'data-network':[9.4,5.8],
    // NiralOS Management, Telemetry DBs & AI Observability Plane (generous right-side spacing)
    'niralos-sdn-01':[13.8,-7.2], 'db-mysql':[15.4,-1.8], 'db-timescale':[14.8,3.8], 'ai-brain':[7.8,-0.6]
}
const names = {'db-mysql':'MySQL','db-timescale':'TimescaleDB','db-mongo':'MongoDB','ai-brain':'Hermes AI','data-network':'Data network','niralos-udr-01':'UDR / UDM','niralos-sdn-01':'SDN Controller'}
export function nameOf(id) {
    return names[id] || (id.startsWith('gnb-') ? 'gNodeB' : id.startsWith('ue-') ? 'UEs' : id.split('-')[1]?.toUpperCase()) || 'Node'
}
export function arrange(def){
    const [x,z] = layout[def.id] || [def.shape==='cone'?-8.4:-14.6, def.pos[2] ?? 4.4]
    return {...def,pos:[x,def.shape==='brain'?1.25:0,z]}
}
export function disposeObject(obj){
    obj.traverse(n=>{n.geometry?.dispose(); n.material?.map?.dispose(); n.material?.dispose()})
    obj.removeFromParent()
}
const cylinder=(r,h)=>new T.CylinderGeometry(r,r,h,32)
const rounded=(x,y,z,r=.09)=>new RoundedBoxGeometry(x,y,z,1,r)
const plane=(radius,width)=>new T.RingGeometry(radius-width,radius,64)
const ceramic=0xf4faff
const vec=new T.Vector3()
function add(parent,geo,color,y,lit=true,alpha=1){
    const opts={color,transparent:alpha<1,opacity:alpha,depthWrite:alpha===1}
    const mat=lit?new T.MeshStandardMaterial({...opts,metalness:.16,roughness:.32}):new T.MeshBasicMaterial({...opts,side:T.DoubleSide})
    const m=new T.Mesh(geo,mat)
    parent.add(m);m.position.y=y
    if(geo.type==='RingGeometry')m.rotation.x=-Math.PI/2
    return m
}
function globe(group,core,ai){
    const r=ai?1.23:.85
    core.geometry=new T.SphereGeometry(r,48,32)
    const mat=new T.ShaderMaterial({
        uniforms:{a:{value:new T.Color(ai?0x4324da:0x0568bf)},b:{value:new T.Color(ai?0x6cdcff:0x5af6dd)}},
        vertexShader:'varying vec3 v; void main(){v=normalMatrix*normal;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
        fragmentShader:`uniform vec3 a,b; varying vec3 v;
        void main(){
           vec3 n=normalize(v);
           float rim=pow(1.-abs(n.z),2.);
           vec3 col=mix(a,b,clamp(.41+.54*n.y-.27*n.x,0.,1.));
           gl_FragColor=vec4(col+vec3(.45,.58,.8)*rim,1.);
           #include <colorspace_fragment>
        }`
    })
    // The original material remains available for the live fault state.
    const shell=new T.Mesh(new T.SphereGeometry(r+.006,48,32),mat)
    core.add(shell)
    const net=ai?new T.IcosahedronGeometry(r+.022,4):new T.SphereGeometry(r+.022,16,10)
    const web=new T.LineSegments(new T.WireframeGeometry(net),new T.LineBasicMaterial({color:0xffffff,transparent:true,opacity:ai?.29:.38}))
    core.add(web)
    if(ai)core.add(new T.Points(net,new T.PointsMaterial({size:.053,color:0xffffff})))
    else net.dispose()
    for(let i=0;i<(ai?3:1);i++){
        const band=add(group,new T.TorusGeometry(r+.25+i*.19,.018,6,80),ai?[0x8756ef,0x396bfd,0x32c4f7][i]:0x01b5bd,0,false,.8)
        band.rotation.set(1.02+i*.56,i*.72-.7,.65)
        add(band,new T.SphereGeometry(.07,10,8),0xffffff,0,false).position.x=r+.25+i*.19
    }
}
function tower(g,m,color){
    m.geometry=new T.CylinderGeometry(.055,.14,2.25,8)
    m.position.y=.35
    add(g,cylinder(.68,.23),ceramic,-.54)
    add(g,cylinder(.52,.14),color,-.35)
    for(let sign of [-1,1]){
        const p=add(g,cylinder(.038,1.92),0x4974bd,.29)
        p.rotation.z=sign*.17;p.position.x=sign*.21
        for(let r of [.48,.77,1.06]){
            const wave=add(g,new T.TorusGeometry(r,.04,6,28,1.52),color,1.32,false)
            wave.rotation.z=(sign===1?0:Math.PI)-.76
            wave.rotation.x=-.56
        }
    }
    add(g,new T.SphereGeometry(.16,16,10),color,1.36,false)
}
function appliance(g,m,color,db,name){
    const width=name==='UPF'?1.28:1
    const shell=h=>db?cylinder(.79,h):rounded(1.78*width,h,1.45*width)
    g.rotation.y=db?0:-.48
    m.geometry=shell(.32)
    m.position.y=.12
    for(const y of [-.49,-.12,.32]){
        add(g,shell(.31),ceramic,y)
        if(!db)for(let k=0;k<3;k++)add(g,rounded(.11,.065,.03,.02),color,y,false).position.set(-.59*width+k*.18,y,.725*width)
    }
    add(g,shell(.085),color,-.32,false)
    if(db){
        add(g,cylinder(.68,.035),color,.48)
        add(g,plane(.54,.026),ceramic,.505,false,.88)
    }else{
        const badge=add(g,rounded(.89,.06,.84,.03),color,.505)
        badge.rotation.y=.08
        for(let k=-1;k<=1;k++)add(g,rounded(.078,.035,.26+(.15*(k+1)),.015),0xffffff,.547,false).position.x=k*.18
    }
}
function build(n){
    const {group:g,coreMesh:m,ringMesh:ring,meta:d}=n
    const ai=d.shape==='brain', db=d.id.startsWith('db-'),ue=d.id.startsWith('ue-')
    n.baseColor=ai?0x805af2:db||d.id==='data-network'?0x00a99e:0x2566f0
    const color=n.baseColor
    m.geometry.dispose()
    m.material.wireframe=false
    const radius=ai?1.86:d.id==='niralos-upf-01'?1.46:1.15
    ring.geometry.dispose(); ring.geometry=plane(radius,.048)
    ring.position.y=ai?-1.58:-.74
    n.labelSprite.visible=false
    const y=ring.position.y
    add(g,cylinder(radius*.89,.09),0xacc6ef,y-.02,true,.55)
    add(g,plane(radius+.16,.018),color,y,false,.34)
    add(g,plane(radius+.06,.12),color,y+.005,false,.10)
    // Local contact shadow under each plinth, no shadow render pass.
    const shadow=add(g,new T.PlaneGeometry(radius*3.1,radius*3.1),0x193574,y-.1,false,.26)
    shadow.rotation.x=-Math.PI/2
    const c=document.createElement('canvas');c.width=c.height=64
    const ctx=c.getContext('2d'),grad=ctx.createRadialGradient(32,32,3,32,32,32)
    grad.addColorStop(0,'white');grad.addColorStop(1,'transparent');ctx.fillStyle=grad;ctx.fillRect(0,0,64,64)
    shadow.material.map=new T.CanvasTexture(c)
    if(ai||d.id==='data-network')globe(g,m,ai)
    else if(d.shape==='cone')tower(g,m,color)
    else if(ue){
        m.geometry=rounded(.83,1.5,.14)
        g.rotation.set(-.32,-.3,0)
        add(g,rounded(.69,1.26,.05),0xb4e8ff,0).position.z=.08
        add(g,rounded(.24,.06,.03),0x213458,.54).position.z=.12
    }else appliance(g,m,color,db,nameOf(d.id))
    g.traverse(child=>{if(child.isMesh&&child!==shadow)child.userData.nodeId=d.id})
    n.shells=g.children.filter(o=>o.material?.color?.getHex()===ceramic)
    const label=document.createElement('button')
    label.className='anchor'+(ai?' intelligence':db||d.id==='data-network'?' data':'')
    label.onclick=()=>window.focusNode(d.id)
    label.textContent=nameOf(d.id)
    if(d.id.startsWith('gnb-')||d.id.startsWith('ue-'))label.dataset.radio=nameOf(d.id)
    $('labels').append(label)
    n.anchor=label
}
export function createTopology({camera,controls,renderer,nodes,scene,grid,keyLight,purpleLight}){
    const container=$('scene-container'), reduced=matchMedia('(prefers-reduced-motion: reduce)')
    const key=new T.DirectionalLight(0xffffff,2.15)
    key.position.set(5,12,7)
    scene.add(key)
    const hemi=new T.HemisphereLight(0xf8fdff,0x6986cb,1.25)
    scene.add(hemi)
    const ambient=scene.children.find(o=>o.isAmbientLight)
    const stars=scene.children.find(o=>o.isPoints)
    if(stars){stars.material.sizeAttenuation=false;stars.material.size=1.2}
    const visual={selected:null,show:false,story:false,storyFault:false,storyAI:false,reduced}
    let dark=false,home=true,w=1,h=1,travel,lastProjection=''
    function tint(n){
        n.shells.forEach(m=>m.material.color.setHex(dark?0xb2c9f6:ceramic))
    }
    function theme(){
        dark=document.documentElement.dataset.theme==='dark'
        key.intensity=dark?1.25:2.15;hemi.intensity=dark?.76:1.25;ambient.intensity=dark?.7:1.15
        keyLight.intensity=dark?95:45;purpleLight.intensity=dark?77:30
        scene.fog.color.setHex(dark?0x172941:0xeff7ff);scene.fog.density=.0045
        grid.material.vertexColors=false;grid.material.color.setHex(dark?0x76aaff:0x598cd1)
        grid.material.needsUpdate=true;grid.material.opacity=dark?.12:.105
        Object.values(nodes).forEach(tint)
    }
    function node(n){build(n);tint(n);lastProjection=''}
    function link(l){
        const a=nodes[l.from].pos,b=nodes[l.to].pos
        const mid=a.clone().lerp(b,.5)
        mid.y+=l.dashed?.4:1.3
        if(l.label==='N11')mid.z+=2.1
        l.tint=()=>{l.baseColor=l.from==='ai-brain'?(dark?0xb292ff:0x8752df):l.to.startsWith('db-')||l.to==='data-network'?(dark?0x20d5c1:0x009991):(dark?0x5892ff:0x3074f3)}
        l.tint()
        l.curve=new T.QuadraticBezierCurve3(a.clone(),mid,b.clone())
        l.line.geometry.dispose()
        l.line.geometry=new T.BufferGeometry().setFromPoints(l.curve.getPoints(32))
        if(l.dashed){
            l.line.material.dispose()
            l.line.material=new T.LineDashedMaterial({dashSize:.2,gapSize:.16,transparent:true})
            l.line.computeLineDistances()
        }else{
            l.pipe=new T.Mesh(new T.TubeGeometry(l.curve,32,.031,6,false),new T.MeshBasicMaterial({transparent:true}))
            l.line.add(l.pipe)
        }
        l.packets.forEach(p=>p.mesh.scale.setScalar(.68))
    }
    function frameLink(l){
        if(l.dark!==dark){l.dark=dark;l.tint()}
        const emphasis=visual.selected && [l.from,l.to].includes(visual.selected)
        const visible=!visual.story||(!l.from.startsWith('gnb-')&&!l.from.startsWith('ue-'))
        const liveState = l.liveState || 'healthy'
        const baseOp = liveState === 'idle' ? .34 : (l.dashed ? (dark?.64:.62) : .78)
        const opacity = emphasis ? 1 : visual.selected ? .19 : (liveState === 'critical' ? .95 : baseOp)
        l.line.visible=visible
        l.line.material.opacity=opacity
        if(l.pipe){
            l.pipe.material.color.copy(l.line.material.color);l.pipe.material.opacity=opacity
        }
        const liveRate = l.liveRate !== undefined ? l.liveRate : 1
        for(const p of l.packets)p.mesh.visible=visible&&!reduced.matches&&liveRate>0.01
    }
    function move(to,at,reset=false,instant=false){
        home=reset
        travel={start:performance.now(),from:camera.position.clone(),target:controls.target.clone(),to,at}
        if(instant||reduced.matches){camera.position.copy(to);controls.target.copy(at);travel=null;controls.update()}
    }
    function reset(instant=false){
        visual.selected=null
        const distance=Math.max(19.5,36.5/camera.aspect)/(2*Math.tan(T.MathUtils.degToRad(camera.fov*.5)))
        controls.maxDistance=Math.max(92,distance*1.5)
        move(new T.Vector3(0,.71*distance,.705*distance),new T.Vector3(0.4,0,-0.4),true,instant)
    }
    function size(){
        const width=Math.max(container.clientWidth,1),height=Math.max(container.clientHeight,1)
        if(width===w&&height===h)return
        w=width;h=height
        // Bound fill rate on high-DPI screens and 4K projectors.
        const ratio=Math.min(window.devicePixelRatio,2,Math.sqrt(3700000/(w*h)))
        if(renderer.getPixelRatio()!==ratio)renderer.setPixelRatio(ratio)
        camera.aspect=w/h;camera.fov=26;camera.updateProjectionMatrix()
        renderer.setSize(w,h,false)
        if(home&&!visual.show)reset(true)
        lastProjection=''
    }
    controls.addEventListener('start',()=>{travel=null;home=false})
    function focus(id){
        if(visual.show||!nodes[id])return
        visual.selected=id
        const at=nodes[id].pos.clone()
        if(w>670)at.x-=3.1
        move(at.clone().add(new T.Vector3(1.8,10,13)),at)
    }
    function zoom(k){
        home=false
        const v=camera.position.clone().sub(controls.target)
        v.setLength(T.MathUtils.clamp(v.length()*k,controls.minDistance,controls.maxDistance))
        move(v.add(controls.target),controls.target.clone())
    }
    function project(fault){
        const index=Object.keys(nodes)
        const signature=[w,h,visual.selected,fault,visual.show,visual.story,index.join(','),...camera.matrixWorld.elements.map(n=>n.toFixed(4))].join('|')
        if(signature===lastProjection)return
        lastProjection=signature
        const used=[]
        // Measure once per camera pass before applying transforms to reduce layout thrashing.
        const bounds = Object.fromEntries(index.map(id=>{
            const label=nodes[id].anchor
            return [id,[label.offsetWidth/2,label.offsetHeight]]
        }))
        const priority=id=>id===visual.selected?3:id===fault?2:id==='ai-brain'?1:0
        index.sort((a,b)=>priority(b)-priority(a))
        for(const id of index){
            const n=nodes[id],label=n.anchor
            vec.copy(n.pos);vec.y-=id==='ai-brain'?1.84:1.02;vec.z+=id==='ai-brain'?1.28:.96
            vec.project(camera)
            const x=(vec.x+1)*w*.5,y=(1-vec.y)*h*.5
            const [half,ht]=bounds[id]
            const shown=n.group.visible&&vec.z<1&&x>half&&x<w-half&&y>0&&y+ht<h&&
                !used.some(rect=>Math.abs(rect.x-x)<half+rect.half+4&&Math.abs(rect.y-y)<ht+3)
            label.style.visibility=shown?'visible':'hidden'
            if(!shown)continue
            used.push({x,y,half})
            label.style.transform='translate3d('+Math.round(x-half)+'px,'+Math.round(y)+'px,0)'
            label.classList.toggle('fault',fault===id)
            label.classList.toggle('selected',id===visual.selected)
        }
    }
    function tick(fault){
        if(travel){
            const t=Math.min(1,(performance.now()-travel.start)/600),k=t*t*(3-2*t)
            camera.position.lerpVectors(travel.from,travel.to,k)
            controls.target.lerpVectors(travel.target,travel.at,k)
            if(t>=1)travel=null
        }
        controls.update()
        camera.updateMatrixWorld()
        project(fault)
    }
    function save(){
        return {camera:camera.position.clone(),target:controls.target.clone(),orbit:controls.autoRotate,home,selected:visual.selected}
    }
    function restore(s){
        visual.show=visual.story=visual.storyFault=visual.storyAI=false
        controls.autoRotate=false;home=s.home;visual.selected=s.selected
        travel=null;camera.position.copy(s.camera);controls.target.copy(s.target);controls.update();controls.autoRotate=s.orbit
        lastProjection=''
    }
    document.fonts.ready.then(()=>{lastProjection=''})
    $('plus').onclick=()=>zoom(.78);$('minus').onclick=()=>zoom(1.26)
    new ResizeObserver(size).observe(container)
    theme();size()
    return Object.assign(visual,{save,restore,focus,reset,tick,node,link,frameLink,size,theme,controls})
}
