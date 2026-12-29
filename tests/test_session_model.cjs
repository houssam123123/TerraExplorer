/* Node standard-library tests; no network or additional dependencies. */
const test=require("node:test"),assert=require("node:assert/strict");
const M=require("../cloud/public/session-model.js");
const NOW=1770000000000;
function row(id,session,at,kind="scan",simulated=false,scan){
    return {robot_id:"r",event_id:id,event:{session_id:session,simulated,captured_at_ms:at,kind,connected:true,...(kind==="scan"?{scan}: {state:"heartbeat"})},alerts:{}};
}
const sc=(env={},ranges={},x=0)=>({environment:env,ranges,x_m:x,y_m:0,heading_deg:0});
const reading=(angle=90,d=100,valid=true)=>({angle_deg:angle,distance_cm:d,valid});
const norm=rows=>M.normalize(rows,{robot:"r"});
test("chronology, stable IDs, invalid timestamp and foreign robot",()=>{
    const r1=row("1","a",NOW-1000),r2=row("2","a",NOW);
    const e=norm([r2,r1,r1,row("x","a",null),{...r1,robot_id:"other"}]);
    assert.deepEqual(e.map(e=>e.id),["1","2"]);
});
test("session identification and provenance remain separate",()=>{
    const e=norm([row("1","a",NOW,"status",true),row("2","a",NOW,"status",false),row("3",null,NOW,"status"),row("4","b",NOW,"status",null)]);
    const s=M.sessions(e);
    assert.equal(s.length,3);
    assert.deepEqual(new Set(s.map(x=>x.provenance)),new Set(["sim","real","unknown"]));
    assert.equal(M.normalize([row("1","r",NOW,"status",false)],{sourceSim:true,robot:"r"})[0].provenance,"sim");
});
test("missing DHT, invalid echo and zero versus honest missing",()=>{
    const r=row("1","a",NOW,"scan",true,sc({temperature_available:false,temperature_c:25,humidity_available:true,humidity_pct:0},{a:reading(90,0),b:reading(75,90,false),c:reading(105,NaN),d:reading(105,401)}));
    const m=M.measurement(norm([r])[0]);
    assert.equal(m.t,null);assert.equal(m.h,0);assert.equal(m.front,null);
    assert.equal(M.stats(norm([r])).echoes,0);
});
test("median uses only valid values with denominators",()=>{
    const r1=row("1","a",NOW-2,"scan",true,sc({temperature_available:true,temperature_c:20},{a:reading(90,100),b:reading(75,90),c:reading(15,10)}));
    const r2=row("2","a",NOW-1,"scan",true,sc({temperature_available:true,temperature_c:24},{a:reading(90,110)}));
    const r3=row("3","a",NOW,"scan",true,sc());
    const s=M.stats(norm([r1,r2,r3,row("4","a",NOW+1,"status",true)]));
    assert.equal(s.front,100);assert.equal(s.frontN,2);assert.equal(s.temp,22);assert.equal(s.tempN,2);assert.equal(s.scans,3);assert.equal(s.hum,null);assert.equal(s.humN,0);
});
test("replay includes only chronological prefix; heartbeat does not invent scan",()=>{
    const rows=norm([row("3","a",NOW,"scan",false,sc({},{} ,2)),row("2","a",NOW-1,"status"),row("1","a",NOW-2,"scan",false,sc({},{a:reading()},1))]);
    const session=M.sessions(rows)[0],r=M.replay(session,1);
    assert.equal(r.current.kind,"status");assert.equal(r.scan.id,"1");
    assert.equal(M.measurement(r.current).front,null);assert.equal(M.points(r.rows).poses.length,1);
    assert.equal(M.replay(session,999).current.id,"3");assert.equal(M.replay(undefined,0).current,null);
});
test("latest session with status only does not carry old measurements",()=>{
    const rows=norm([row("1","a",NOW-2,"scan",false,sc({temperature_available:true,temperature_c:23},{a:reading()})),row("2","b",NOW,"status")]);
    assert.equal(M.latest(rows).scan,undefined);assert.equal(M.latest(rows).t,null);
    const same=norm([row("1","a",NOW-2,"scan",false,sc({},{a:reading()})),row("2","a",NOW,"status")]);
    assert.equal(M.latest(same).scan.id,"1");assert.equal(M.latest(same).front,100);
});
test("compare refuses one, same or mixed-provenance session",()=>{
    const [a,b,c]=M.sessions(norm([row("1","a",NOW-2,"status",true),row("2","b",NOW-1,"status",true),row("3","c",NOW,"status",false)]));
    assert.equal(M.compare(a,b).ok,true);assert.equal(M.compare(a,b).a.front,null);
    assert.equal(M.compare(a,a).ok,false);assert.equal(M.compare(a,c).ok,false);assert.equal(M.compare(a,undefined).ok,false);
});
test("freshness: missing, old, recent and future timestamp",()=>{
    assert.equal(M.freshness(null,NOW).state,"missing");assert.equal(M.freshness(NOW+1,NOW).state,"future");
    assert.equal(M.freshness(NOW-181000,NOW).state,"old");assert.equal(M.freshness(NOW-2000,NOW).state,"recent");
});
test("map omits invalid pose/invalid ranges, no synthetic points",()=>{
    const e=norm([row("1","a",NOW,"scan",true,sc({},{a:reading(90,100),b:reading(20,0)},1)),row("2","a",NOW+1,"scan",true,{...sc({},{a:reading()}),x_m:null})]);
    const p=M.points(e);assert.equal(p.poses.length,1);assert.equal(p.hits.length,1);assert.equal(p.hits[0].x,2);
    assert.deepEqual(M.points([]),{poses:[],hits:[]});
});
