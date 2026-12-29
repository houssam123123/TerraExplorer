/* Pure presentation model. No network, no inferred or fabricated telemetry. */
(function(root,factory){
    const model=factory();
    if(typeof module!=="undefined"&&module.exports)module.exports=model;
    else root.TerraModel=model;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
    "use strict";
    const valid=n=>typeof n==="number"&&Number.isFinite(n);
    const timestamp=n=>valid(n)&&n>=0&&n<=8640000000000000;
    const bounded=(v,lo,hi)=>valid(v)&&v>=lo&&v<=hi;
    const format=(n,u="")=>valid(n)?n.toFixed(1)+u:"—";
    function provenance(e,sourceSim=false){
        if(sourceSim||e?.simulated===true)return "sim";
        if(e?.simulated===false)return "real";
        return "unknown";
    }
    function sourceLabel(p){return p==="sim"?"SIMULATION":p==="real"?"Réel déclaré":"Origine inconnue";}
    function normalize(records,{sourceSim=false,robot="—"}={}){
        const seen=new Set(),out=[];
        for(const r of Array.isArray(records)?records:[]){
            const e=r?.event;
            if(!e||!timestamp(e.captured_at_ms))continue;
            // The cloud query is partition-scoped; reject a conflicting declared robot.
            if(r.robot_id!=null&&r.robot_id!==robot)continue;
            const id=typeof r.event_id==="string"&&r.event_id?r.event_id:null;
            if(id&&seen.has(id))continue;
            if(id)seen.add(id);
            const p=provenance(e,sourceSim);
            const a=Object.entries(r.alerts||{}).filter(([,v])=>v&&typeof v==="object").map(([id,v])=>({...v,id}));
            out.push({...e,id,provenance:p,alerts:a});
        }
        return out.sort((a,b)=>a.captured_at_ms-b.captured_at_ms||(a.id||"").localeCompare(b.id||""));
    }
    function sessionKey(e){
        return typeof e?.session_id==="string"&&e.session_id.trim()?JSON.stringify([e.session_id,e.provenance]):null;
    }
    function sessions(events){
        const groups=new Map();
        for(const e of events){
            const key=sessionKey(e);
            if(key===null)continue; // don't invent a session if the source didn't identify one
            if(!groups.has(key))groups.set(key,{key,id:e.session_id,provenance:e.provenance,events:[]});
            groups.get(key).events.push(e);
        }
        return [...groups.values()].map(s=>({...s,first:s.events[0].captured_at_ms,last:s.events[s.events.length - 1].captured_at_ms})).sort((a,b)=>a.first-b.first||a.key.localeCompare(b.key));
    }
    function ranges(scan){
        return Object.values(scan?.ranges||{}).filter(r=>r?.valid===true&&bounded(r.angle_deg,0,180)&&bounded(r.distance_cm,2,400));
    }
    function front(scan){
        const values=ranges(scan).filter(r=>Math.abs(r.angle_deg-90)<=15).map(r=>r.distance_cm);
        return values.length?Math.min(...values):null;
    }
    function measurement(event){
        if(event?.kind!=="scan")return {t:null,h:null,front:null};
        const env=event.scan?.environment;
        return {t:env?.temperature_available===true&&bounded(env.temperature_c,0,50)?env.temperature_c:null,
            h:env?.humidity_available===true&&bounded(env.humidity_pct,0,100)?env.humidity_pct:null,front:front(event.scan)};
    }
    function latest(events){
        const last=events[events.length - 1];
        const key=sessionKey(last);
        // Do not carry readings forward from a different or unidentified session.
        const scan=key===null?(last?.kind==="scan"?last:undefined):[...events].reverse().find(e=>sessionKey(e)===key&&e.kind==="scan");
        return {last,scan,...measurement(scan)};
    }
    function freshness(ms,now=Date.now(),limit=180000){
        if(!timestamp(ms))return {state:"missing",label:"Non disponible",age:null};
        if(ms>now)return {state:"future",label:"Horodatage futur / horloge à vérifier",age:null};
        const age=now-ms;
        const text=age<60000?Math.floor(age/1000)+" s":age<3600000?Math.floor(age/60000)+" min":Math.floor(age/3600000)+" h";
        return {state:age>limit?"old":"recent",label:(age>limit?"Ancien · ":"Récent · ")+text,age};
    }
    function points(events){
        const poses=[],hits=[];
        for(const e of events){
            if(e.kind!=="scan")continue;
            const s=e.scan;
            if(!s||![s.x_m,s.y_m,s.heading_deg].every(valid))continue;
            // Guard against unsupported values or broken imported records.
            if(Math.abs(s.x_m)>1000||Math.abs(s.y_m)>1000)continue;
            poses.push({x:s.x_m,y:s.y_m,heading:s.heading_deg,at:e.captured_at_ms,id:e.id});
            for(const r of ranges(s)){
                const a=(s.heading_deg+r.angle_deg-90)*Math.PI/180;
                hits.push({x:s.x_m+r.distance_cm/100*Math.cos(a),y:s.y_m+r.distance_cm/100*Math.sin(a)});
            }
        }
        return {poses,hits};
    }
    const median=values=>{
        const v=values.filter(valid).sort((a,b)=>a-b),i=Math.floor(v.length/2);
        return v.length?(v.length%2?v[i]:(v[i-1]+v[i])/2):null;
    };
    function stats(events){
        const scans=events.filter(e=>e.kind==="scan"),m=scans.map(measurement);
        const values=k=>m.map(v=>v[k]).filter(valid);
        const f=values("front"),t=values("t"),h=values("h");
        return {events:events.length,scans:scans.length,status:events.filter(e=>e.kind==="status").length,
            echoes:scans.reduce((n,e)=>n+ranges(e.scan).length,0),poses:points(scans).poses.length,
            front:median(f),frontN:f.length,temp:median(t),tempN:t.length,hum:median(h),humN:h.length,
            alerts:events.reduce((n,e)=>n+e.alerts.length,0)};
    }
    function compare(a,b){
        if(!a||!b||a.key===b.key)return {ok:false,reason:"Deux sessions distinctes sont nécessaires."};
        if(a.provenance!==b.provenance)return {ok:false,reason:"Origines différentes : simulation, réel ou origine inconnue ne sont pas comparés."};
        return {ok:true,a:stats(a.events),b:stats(b.events)};
    }
    function replay(s,index){
        if(!s?.events?.length)return {rows:[],current:null,scan:undefined};
        const i=Math.max(0,Math.min(s.events.length-1,Number.isFinite(index)?Math.trunc(index):0));
        const rows=s.events.slice(0,i+1);
        const scan=[...rows].reverse().find(e=>e.kind==="scan");
        return {rows,current:rows[rows.length - 1],scan,index:i,elapsed:rows[rows.length - 1].captured_at_ms-rows[0].captured_at_ms};
    }
    return {valid,timestamp,format,provenance,sourceLabel,normalize,sessionKey,sessions,ranges,front,measurement,latest,freshness,points,stats,compare,replay};
});
