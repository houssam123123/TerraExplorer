/* UI behavior in a deterministic DOM/canvas double. Not a real-browser render. */
const test=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs"),path=require("node:path"),{execFileSync}=require("node:child_process");
const root=path.resolve(__dirname,".."),html=fs.readFileSync(path.join(root,"cloud/public/index.html"),"utf8"),js=fs.readFileSync(path.join(root,"cloud/public/app.js"),"utf8"),M=require("../cloud/public/session-model.js");
const records=JSON.parse(execFileSync(process.env.PYTHON||"python",["-c","import sys,json;sys.path.insert(0,'pc');from dashboard import demo_records; print(json.dumps(demo_records('r')))"],{cwd:root,encoding:"utf8"}));
function harness(initial){
    class Elem{
        constructor(tag){this.tag=tag;this.children=[];this.handlers={};this._text="";this.value="";this.disabled=false;this.hidden=false;this.width=600;this.height=360;}
        set textContent(v){this._text=String(v);this.children=[];}
        get textContent(){return this._text+this.children.map(c=>c.textContent).join("");}
        append(...els){this.children.push(...els);}
        replaceChildren(...els){this.children=els;this._text="";}
        addEventListener(k,fn){this.handlers[k]=fn;}
        click(){this.handlers.click?.();}
        getContext(){return new Proxy({}, {get:(o,k)=>o[k]||(()=>{})});}
    }
    const dom=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Elem("element")]));
    let calls=[],payload=initial,id=0,intervals=new Map(),timeouts=[];
    const context=vm.createContext({window:{TerraModel:M},document:{getElementById:id=>{assert.ok(dom[id],"Missing element "+id);return dom[id];},createElement:t=>new Elem(t)},Date,Math,Number,Object,Array,JSON,Set,Map,Blob,URL,
        fetch:async(url,options)=>{calls.push({url,options});if(payload instanceof Error)throw payload;return {ok:true,json:async()=>payload};},
        setInterval:(f,t)=>{intervals.set(++id,{f,t});return id;},clearInterval:i=>intervals.delete(i),setTimeout:(f,t)=>{timeouts.push({f,t});return ++id;},clearTimeout:()=>{}});
    vm.runInContext(js,context);
    const flush=()=>new Promise(resolve=>setImmediate(resolve));
    return {dom,calls,intervals,timeouts,flush,setPayload:p=>payload=p,change:(id,value)=>{dom[id].value=value;dom[id].handlers.change?.();}};
}
test("demo UI replay, comparison and network failure; actions do not fetch",async()=>{
    const payload={source:"demo",robot_id:"r",simulated:true,records,read_at_ms:Date.now(),error:null,limit:50};
    const h=harness(payload);await h.flush();
    const d=h.dom;
    assert.equal(d["replay-session"].children.length,2);
    assert.equal(d["demo-banner"].hidden,false);
    assert.equal(d["timeline-position"].textContent,"1 / 9");
    assert.match(d["comparison-table"].textContent,/25\.4 °C/);
    assert.match(d["comparison-table"].textContent,/— \(0\/4 scans\)/);
    d.next.click();assert.equal(d["timeline-position"].textContent,"2 / 9");assert.equal(d["event-temp"].textContent,"—");
    d.next.click();d.next.click();assert.match(d["event-scan-note"].textContent,/Aucun nouveau balayage/);
    assert.equal(d["event-front"].textContent,"—");
    d.next.click();assert.equal(d["event-echoes"].textContent,"0");
    assert.match(d["event-scan-note"].textContent,/Aucun écho valide/);
    d.play.click();const timer=[...h.intervals.values()].filter(x=>x.t===1000).at(-1);timer.f();
    assert.equal(d["timeline-position"].textContent,"6 / 9");d.play.click();
    h.change("session-b",d["session-a"].value);assert.match(d["compare-info"].textContent,/Deux sessions distinctes/);
    h.change("session-b",d["session-b"].children[1].value);assert.match(d["compare-info"].textContent,/Même provenance/);
    assert.equal(h.calls.length,1);
    h.setPayload({...payload,error:"Lecture impossible (OSError)"});
    const scheduled=h.timeouts.at(-1);assert.equal(scheduled.t,60000);await scheduled.f();await h.flush();
    assert.equal(d["network-warning"].hidden,false);assert.equal(d.link.textContent,"Inconnu");assert.equal(d["timeline-position"].textContent,"6 / 9");
    assert.equal(h.calls.length,2);assert.ok(h.calls.every(c=>c.url==="/api/history"&&!c.options.method));
});
test("empty AWS response never substitutes demo; controls disabled",async()=>{
    const h=harness({source:"aws",robot_id:"r",simulated:false,records:[],read_at_ms:Date.now(),error:null,limit:50});await h.flush();
    assert.equal(h.dom["demo-banner"].hidden,true);
    assert.equal(h.dom.play.disabled,true);assert.equal(h.dom.temp.textContent,"—");
    assert.match(h.dom["window-info"].textContent,/Aucune session à relire/);
    assert.match(h.dom["compare-info"].textContent,/Deux sessions distinctes/);
});
test("loading a new snapshot is in-memory and no request; single session no comparison",async()=>{
    const one=records.filter(r=>r.event.session_id==="demo-session-A"),payload={source:"demo",robot_id:"r",simulated:true,records:one,read_at_ms:Date.now(),error:null,limit:50};
    const h=harness(payload);await h.flush();
    assert.equal(h.dom["replay-session"].children.length,1);assert.match(h.dom["compare-info"].textContent,/Deux sessions distinctes/);
    h.setPayload({...payload,records});await h.timeouts.at(-1).f();await h.flush();
    assert.equal(h.dom["replay-session"].children.length,1);h.dom["refresh-snapshot"].click();
    assert.equal(h.dom["replay-session"].children.length,2);assert.equal(h.calls.length,2);
});
