"use strict";
(() => {
const M=window.TerraModel,$=id=>document.getElementById(id);
const text=(id,v)=>{$(id).textContent=v;};
const stamp=t=>M.timestamp(t)?new Date(t).toLocaleString("fr-FR"):"—";
const origin=(id,p)=>{text(id,M.sourceLabel(p));$(id).className="pill "+(p==="sim"?"sim":p==="unknown"?"unknown":"online");};
const connection=(label,cls="")=>{text("connection",label);$("connection").className="pill "+cls;};
const cell=(tr,v,tag="td")=>{const el=document.createElement(tag);el.textContent=v;tr.append(el);};
const duration=ms=>{const s=Math.max(0,Math.floor(ms/1000)); return Math.floor(s/60)+" min "+String(s%60).padStart(2,"0")+" s";};
const stateName=s=>({heartbeat:"Battement PC",connected:"Liaison établie",disconnected:"Liaison interrompue",connecting:"Connexion en cours",stopped:"Arrêt", "status":"Statut"}[s]||s||"Statut");
let live=[],snapshot=[],groups=[],source="—",robot="—",sourceSim=false,readAt=null,sourceError=null,initialized=false,snapshotAt=null;
let index=0,playTimer=null;
const lookup=id=>groups.find(g=>g.key===$(id).value);
function optionLabel(s){return M.sourceLabel(s.provenance)+" · "+s.id.slice(0,14)+" · "+stamp(s.first)+" · "+s.events.length+" év.";}
function setOptions(id,wanted,fallback){
    const el=$(id);el.textContent="";
    if(!groups.length){const op=document.createElement("option");op.textContent="Aucune session identifiée";op.value="";el.append(op);el.disabled=true;return;}
    for(const s of groups){const op=document.createElement("option");op.value=s.key;op.textContent=optionLabel(s);el.append(op);}
    el.disabled=false;el.value=groups.some(g=>g.key===wanted)?wanted:fallback?.key||groups[groups.length - 1].key;
}
function freezeSnapshot(){
    pause();
    const wanted=$("replay-session").value,a=$("session-a").value,b=$("session-b").value;
    snapshot=live.slice();snapshotAt=readAt;groups=M.sessions(snapshot);
    const recent=groups[groups.length - 1],prior=[...groups].reverse().find(g=>g.key!==recent?.key&&g.provenance===recent?.provenance)||groups[groups.length - 2];
    setOptions("replay-session",wanted,recent);
    setOptions("session-a",a,prior||recent);setOptions("session-b",b,recent);
    index=0;initialized=true;renderReplay();renderComparison();renderWindow();
}
function renderWindow(){
    const newest=snapshot[snapshot.length - 1],oldest=snapshot[0],unassigned=snapshot.filter(e=>M.sessionKey(e)===null).length;
    text("window-info",snapshot.length?groups.length+" session(s) · "+snapshot.length+" événement(s) de la fenêtre reçue (50 max), "+stamp(oldest?.captured_at_ms)+" → "+stamp(newest?.captured_at_ms)+(unassigned?" · "+unassigned+" sans ID de session, non relus":"")+" · Fenêtre figée à la lecture du "+stamp(snapshotAt)+".": "Aucune session à relire dans les données disponibles (50 événements max).");
}
function alertNodes(id,items){
    const box=$(id);box.textContent="";
    for(const {alert:a,p} of items){
        const el=document.createElement("div");el.className="alert"+(a.state==="resolved"?" resolved":"");
        const title=document.createElement("strong"),desc=document.createElement("small");
        title.textContent=a.message||a.code||"Alerte";
        desc.textContent=(a.state==="resolved"?"Résolue":a.state==="active"?"Déclenchée":"État inconnu")+" · "+stamp(a.captured_at_ms)+" · "+M.sourceLabel(p);
        el.append(title,desc);box.append(el);
    }
    if(!items.length)box.textContent="Aucune alerte dans ces événements.";
}
function renderLive(){
    text("robot-id",robot);
    text("source-label",source==="aws"?"AWS · lecture IAM":source==="demo"?"Démonstration locale":source==="local"?"SQLite local":"Source inconnue");
    $("demo-banner").hidden=!(sourceSim||live.some(e=>e.provenance==="sim")||snapshot.some(e=>e.provenance==="sim"));
    const s=M.latest(live);
    text("temp",M.format(s.t," °C"));text("hum",M.format(s.h," %"));text("front",M.format(s.front," cm"));
    const tbody=$("history");tbody.textContent="";
    for(const e of [...live].reverse()){
        const tr=document.createElement("tr");
        [stamp(e.captured_at_ms), (e.session_id?e.session_id.slice(0,12):"Sans ID")+" · "+M.sourceLabel(e.provenance),e.kind==="scan"?"Balayage":stateName(e.state),M.format(M.measurement(e).t," °C")].forEach(v=>cell(tr,v));
        tbody.append(tr);
    }
    if(!live.length){const tr=document.createElement("tr"); const td=document.createElement("td");td.colSpan=4;td.textContent="Aucun événement disponible";tr.append(td);tbody.append(tr);}
    const alerts=live.flatMap(e=>e.alerts.map(a=>({alert:a,p:e.provenance}))).sort((a,b)=>(b.alert.captured_at_ms||0)-(a.alert.captured_at_ms||0));
    text("alert-count",alerts.length+" événement(s)");alertNodes("alerts",alerts);
    renderFreshness();
}
function renderFreshness(){
    const s=M.latest(live),last=s.last,scan=s.scan;
    const ef=M.freshness(last?.captured_at_ms),sf=M.freshness(scan?.captured_at_ms),rf=M.freshness(readAt);
    text("freshness",last?"Dernier événement : "+stamp(last.captured_at_ms)+" · "+ef.label+" · "+M.sourceLabel(last.provenance):"Aucun événement reçu");
    text("read-freshness","Dernière lecture réussie de la source : "+stamp(readAt)+" · "+rf.label);
    const measureNote=(v,unit)=>!scan?"Aucun scan de cette session":v===null?"Mesure "+unit+" absente · "+stamp(scan.captured_at_ms):sf.label+" · "+stamp(scan.captured_at_ms);
    text("temp-note",measureNote(s.t,"DHT11"));text("hum-note",measureNote(s.h,"DHT11"));text("front-note",measureNote(s.front,"frontale"));
    text("scan-freshness",(scan?"Dernier balayage de la session : "+stamp(scan.captured_at_ms)+" · "+sf.label:"Aucun balayage disponible dans la dernière session")+". Le scanner mesure à l'arrêt ; aucun balayage pendant le mouvement n'est attendu. Sans état de mouvement enregistré, la cause d'un intervalle sans scan reste inconnue.");
    const linkKnown=!sourceError&&rf.state==="recent"&&ef.state==="recent"&&typeof last?.connected==="boolean";
    text("link",linkKnown?(last.connected?"Connecté":"Déconnecté"):"Inconnu");
    text("link-note",last?"État enregistré par le PC · "+ef.label:"Aucun état enregistré");
    if(sourceError)connection("Source indisponible","warn");
    else if(sourceSim||last?.provenance==="sim")connection("Simulation","warn");
    else if(!last||rf.state!=="recent"||ef.state!=="recent")connection("Données non récentes","warn");
    else connection("Événements reçus","online");
    $("network-warning").hidden=!sourceError;
    if(sourceError)text("network-warning",sourceError+" · Données conservées en mémoire ; ce n'est pas un flux en direct.");
}
function plotBase(canvas){
    const ctx=canvas.getContext("2d");ctx.clearRect(0,0,canvas.width,canvas.height);ctx.fillStyle="#f7fafb";ctx.fillRect(0,0,canvas.width,canvas.height); return ctx;
}
function blank(ctx,c,label){
    ctx.fillStyle="#657d8b";ctx.font="14px system-ui";ctx.textAlign="center";ctx.fillText(label,c.width/2,c.height/2);ctx.textAlign="left";
}
function bounds(p){
    const all=[{x:0,y:0},...p.poses,...p.hits],xx=all.map(v=>v.x),yy=all.map(v=>v.y);
    const loX=Math.min(...xx),hiX=Math.max(...xx),loY=Math.min(...yy),hiY=Math.max(...yy);
    return {cx:(loX+hiX)/2,cy:(loY+hiY)/2,span:Math.max(2.4,hiX-loX+.7,hiY-loY+.7)};
}
function drawMap(canvas,p,spanOverride,color="#1d7294",viewOverride=null){
    const ctx=plotBase(canvas);
    if(!p.poses.length){blank(ctx,canvas,"Aucune pose exploitable");return;}
    const {cx,cy,span}=viewOverride||bounds(p),extent=Math.max(span,spanOverride||0),scale=(Math.min(canvas.width,canvas.height)-50)/extent;
    const to=v=>[canvas.width/2+(v.x-cx)*scale,canvas.height/2-(v.y-cy)*scale];
    const step=Math.max(.25,Math.pow(10,Math.floor(Math.log10(extent/4)))*Math.ceil(extent/4/Math.pow(10,Math.floor(Math.log10(extent/4)))));
    const left=cx-canvas.width/(2*scale),right=cx+canvas.width/(2*scale),bottom=cy-canvas.height/(2*scale),top=cy+canvas.height/(2*scale);
    ctx.strokeStyle="#e1e9ed";ctx.lineWidth=1;
    for(let x=Math.ceil(left/step)*step;x<=right;x+=step){const [xx]=to({x,y:0});ctx.beginPath();ctx.moveTo(xx,0);ctx.lineTo(xx,canvas.height);ctx.stroke();}
    for(let y=Math.ceil(bottom/step)*step;y<=top;y+=step){const [,yy]=to({x:0,y});ctx.beginPath();ctx.moveTo(0,yy);ctx.lineTo(canvas.width,yy);ctx.stroke();}
    const [ox,oy]=to({x:0,y:0});ctx.strokeStyle="#8699a3";ctx.setLineDash([4,5]);ctx.beginPath();ctx.moveTo(ox,0);ctx.lineTo(ox,canvas.height);ctx.moveTo(0,oy);ctx.lineTo(canvas.width,oy);ctx.stroke();ctx.setLineDash([]);
    ctx.fillStyle="#526f80"; for(const v of p.hits){const [x,y]=to(v);ctx.fillRect(x-2,y-2,4,4);}
    ctx.fillStyle=color; for(const v of p.poses){const [x,y]=to(v);ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();}
    const last=p.poses[p.poses.length - 1],[x,y]=to(last);ctx.strokeStyle="#0d9d86";ctx.lineWidth=2;ctx.beginPath();ctx.arc(x,y,8,0,Math.PI*2);ctx.stroke();
    const a=last.heading*Math.PI/180;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+15*Math.cos(a),y-15*Math.sin(a));ctx.stroke();
    ctx.fillStyle="#45606f";ctx.font="12px system-ui";ctx.fillText("Grille "+Number(step.toPrecision(3))+" m · repère estimé",10,18);
    ctx.fillText("0,0",ox+5,oy-5);
    const len=step*scale,sy=canvas.height-15;ctx.strokeStyle="#325469";ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(10,sy);ctx.lineTo(10+len,sy);ctx.stroke();ctx.fillText(Number(step.toPrecision(3))+" m",14,sy-5);
}
function chart(session,selected){
    const c=$("chart"),ctx=plotBase(c);
    const vals=(session?.events||[]).filter(e=>e.kind==="scan").map(e=>({x:e.captured_at_ms,y:M.measurement(e).t})).filter(v=>M.valid(v.y));
    if(!vals.length){blank(ctx,c,"Température non disponible dans cette session");return;}
    const times=session.events.map(e=>e.captured_at_ms),first=times[0],last=times[times.length - 1],nums=vals.map(v=>v.y),lo=Math.floor(Math.min(...nums)-1),hi=Math.ceil(Math.max(...nums)+1);
    const xp=t=>50+(t-first)/Math.max(1,last-first)*(c.width-78),yp=v=>c.height-34-(v-lo)/(hi-lo)*(c.height-58);
    ctx.strokeStyle="#dbe6e9";ctx.fillStyle="#526e7d";ctx.font="12px system-ui";
    for(let i=0;i<4;i++){const v=lo+(hi-lo)*i/3,y=yp(v);ctx.beginPath();ctx.moveTo(46,y);ctx.lineTo(c.width-12,y);ctx.stroke();ctx.fillText(v.toFixed(1),7,y+4);}
    ctx.fillStyle="#0e8978"; for(const v of vals){ctx.beginPath();ctx.arc(xp(v.x),yp(v.y),4,0,Math.PI*2);ctx.fill();}
    if(selected){const x=xp(selected.captured_at_ms);ctx.strokeStyle="#1d7294";ctx.setLineDash([4,4]);ctx.beginPath();ctx.moveTo(x,12);ctx.lineTo(x,c.height-29);ctx.stroke();ctx.setLineDash([]);}
    ctx.fillStyle="#526e7d";ctx.fillText(new Date(first).toLocaleTimeString("fr-FR"),47,c.height-9);ctx.textAlign="right";ctx.fillText(new Date(last).toLocaleTimeString("fr-FR"),c.width-16,c.height-9);ctx.textAlign="left";
}
function renderReplay(){
    const session=lookup("replay-session"),r=M.replay(session,index),e=r.current;
    const n=session?.events.length||0;
    $("scrub").max=String(Math.max(0,n-1));$("scrub").value=String(r.index||0);$("scrub").disabled=n<2;
    $("previous").disabled=!e||r.index===0;$("next").disabled=!e||r.index>=n-1;$("play").disabled=n<2;
    if(e){origin("replay-provenance",session.provenance);index=r.index;}
    else{text("replay-provenance","—");$("replay-provenance").className="pill";}
    text("timeline-position",e?(index+1)+" / "+n:"0 / 0");text("timeline-start",stamp(session?.first));text("timeline-end",stamp(session?.last));text("elapsed",e?"Temps écoulé depuis le premier événement visible : "+duration(r.elapsed):"Temps écoulé : —");
    const p=M.points(r.rows),fullView=bounds(M.points(session?.events||[]));
    drawMap($("replay-map"),p,undefined,"#1d7294",fullView);text("replay-map-count",p.poses.length+" pose(s) · "+p.hits.length+" écho(s)");
    text("event-badge",e?(e.kind==="scan"?"Balayage":stateName(e.state)):"—");text("event-time",stamp(e?.captured_at_ms));
    const m=M.measurement(e);text("event-temp",M.format(m.t," °C"));text("event-hum",M.format(m.h," %"));text("event-front",M.format(m.front," cm"));
    text("event-echoes",e?.kind==="scan"?String(M.ranges(e.scan).length):"—");
    text("event-description",!e?"Sélectionne une session.":e.kind==="scan"?"Mesures réellement présentes dans cet événement · "+M.sourceLabel(e.provenance):"Statut enregistré · "+M.sourceLabel(e.provenance)+(typeof e.connected==="boolean"?(e.connected?" · Bluetooth déclaré connecté":" · Bluetooth déclaré déconnecté"):" · État Bluetooth inconnu"));
    text("event-scan-note",!e?"":e.kind==="scan"?(M.ranges(e.scan).length?"Échos valides uniquement. Les mesures manquantes ne sont pas remplacées.":"Aucun écho valide dans ce scan ; ce n'est pas une distance nulle."):"Aucun nouveau balayage dans cet événement. "+(r.scan?"La carte conserve les mesures reçues jusqu'au "+stamp(r.scan.captured_at_ms)+". ":"Aucun scan antérieur disponible. ")+"Le scanner mesure à l'arrêt. La cause d'un intervalle sans scan n'est pas établie.");
    alertNodes("event-alerts",e?e.alerts.map(a=>({alert:a,p:e.provenance})):[]);chart(session,e);
}
function renderComparison(){
    const a=lookup("session-a"),b=lookup("session-b"),c=M.compare(a,b);
    text("compare-info",c.ok?"Même provenance · cartes à échelle commune, centrées sur leurs propres données. Médianes descriptives sur les seules mesures valides ; pas de différence spatiale calculée.":c.reason);
    for(const [id,s] of [["a",a],["b",b]]){
        if(s){origin(id+"-origin",s.provenance);text(id+"-period",s.id+" · "+stamp(s.first)+" → "+stamp(s.last));}
        else{text(id+"-origin","—");$(id+"-origin").className="pill";text(id+"-period","Aucune session");}
    }
    if(c.ok){
        const pa=M.points(a.events),pb=M.points(b.events),span=Math.max(bounds(pa).span,bounds(pb).span);
        drawMap($("map-a"),pa,span,"#1d7294");drawMap($("map-b"),pb,span,"#bd7125");
    }else for(const id of ["map-a","map-b"]){const canvas=$(id);blank(plotBase(canvas),canvas,"Comparaison indisponible");}
    const tbody=$("comparison-table");tbody.textContent="";
    const rows=[
        ["Événements reçus",s=>s.events],["Balayages reçus",s=>s.scans],["Statuts reçus",s=>s.status],["Poses exploitables",s=>s.poses],["Échos valides",s=>s.echoes],
        ["Distance frontale médiane",s=>M.format(s.front," cm")+" ("+s.frontN+"/"+s.scans+" scans)"],
        ["Température médiane",s=>M.format(s.temp," °C")+" ("+s.tempN+"/"+s.scans+" scans)"],
        ["Humidité médiane",s=>M.format(s.hum," %")+" ("+s.humN+"/"+s.scans+" scans)"],
        ["Événements d'alerte",s=>s.alerts]
    ];
    for(const [label,get] of rows){const tr=document.createElement("tr");cell(tr,label);cell(tr,c.ok?String(get(c.a)):"—");cell(tr,c.ok?String(get(c.b)):"—");tbody.append(tr);}
}
function pause(){if(playTimer!==null){clearInterval(playTimer);playTimer=null;}text("play","Lire");}
function step(delta){pause();index+=delta;renderReplay();}
$("previous").addEventListener("click",()=>step(-1));$("next").addEventListener("click",()=>step(1));
$("scrub").addEventListener("input",()=>{pause();index=Number($("scrub").value);renderReplay();});
$("replay-session").addEventListener("change",()=>{pause();index=0;renderReplay();});
$("refresh-snapshot").addEventListener("click",()=>{freezeSnapshot();renderFreshness();});
for(const id of ["session-a","session-b"])$(id).addEventListener("change",renderComparison);
$("play").addEventListener("click",()=>{
    if(playTimer!==null){pause();return;}
    const s=lookup("replay-session"); if(!s||s.events.length<2)return;
    if(index>=s.events.length-1){index=0;renderReplay();}
    text("play","Pause");playTimer=setInterval(()=>{index++;renderReplay(); if(index>=s.events.length-1)pause();},1000);
});
$("export").addEventListener("click",()=>{
    const data=JSON.stringify({source,robot_id:robot,source_simulated:sourceSim,read_at_ms:readAt,source_error:sourceError,events:live,alerts:live.flatMap(e=>e.alerts.map(a=>({...a,provenance:e.provenance}))),replay_snapshot:{read_at_ms:snapshotAt,events:snapshot}},null,2);
    const u=URL.createObjectURL(new Blob([data],{type:"application/json"})),a=document.createElement("a");a.href=u;a.download="terra-"+source+"-historique.json";a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);
});
async function poll(){
    try{
        const response=await fetch("/api/history",{cache:"no-store"});
        if(!response.ok)throw new Error("Lecture impossible");
        const data=await response.json();
        const nextSim=data.source==="demo"||data.simulated===true;
        const changed=source!==data.source||robot!==data.robot_id||sourceSim!==nextSim;
        source=data.source;robot=data.robot_id;sourceSim=nextSim;
        const incoming=M.normalize(data.records,{sourceSim,robot});
        sourceError=data.error||null;
        // A failed first read after a server restart must not erase this tab's last
        // known data, unless the source/robot/provenance changed.
        if(changed||!sourceError||incoming.length||!live.length){live=incoming;readAt=data.read_at_ms;}
        if(changed)initialized=false;
        if(!initialized||(!snapshot.length&&live.length))freezeSnapshot();
        renderLive();
    }catch(e){sourceError="Source inaccessible";renderFreshness();}
    finally{setTimeout(poll,60000);}
}
setInterval(renderFreshness,1000);poll();
})();
