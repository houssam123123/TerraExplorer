#!/usr/bin/env python3
"""TerraExplorer pour AWS CloudShell. Aucune installation et aucune clé à saisir.
python3 ~/TerraCloud.py           : une lecture et un rapport HTML privé
python3 ~/TerraCloud.py --suivi   : nouvelle lecture chaque minute, Ctrl+C pour finir
Télécharger le rapport via Actions > Download file, avec le chemin affiché.
Seule action AWS : dynamodb:Query. Les fichiers exportés contiennent les mesures.
"""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROBOT = "rover-01"
TABLE = "TerraExplorerEvents"
REGION = "eu-north-1"


def decode(a):
    kind, v = next(iter(a.items()))
    if kind == "N":
        return float(v) if any(c in v for c in ".eE") else int(v)
    if kind in ("S", "BOOL"):
        return v
    if kind == "NULL":
        return None
    if kind == "M":
        return {k: decode(x) for k, x in v.items()}
    if kind == "L":
        return [decode(x) for x in v]
    raise ValueError("Type DynamoDB inattendu")


def read_events():
    args = ["aws", "dynamodb", "query", "--region", REGION, "--table-name", TABLE,
            "--key-condition-expression", "robot_id = :r",
            "--expression-attribute-values", json.dumps({":r": {"S": ROBOT}}),
            "--no-scan-index-forward", "--limit", "50", "--no-paginate",
            "--output", "json", "--no-cli-pager"]
    result = subprocess.run(args, capture_output=True, timeout=40,
                            env=dict(os.environ, AWS_MAX_ATTEMPTS="2", AWS_CLI_AUTO_PROMPT="off"))
    if result.returncode:
        if b"AccessDenied" in result.stderr:
            raise SystemExit("Accès refusé. Ton identité doit pouvoir exécuter dynamodb:Query sur TerraExplorerEvents pour rover-01.")
        if b"ResourceNotFound" in result.stderr:
            raise SystemExit("Table introuvable dans eu-north-1. Vérifie le compte et la région.")
        raise SystemExit("Lecture AWS impossible. Vérifie la session CloudShell et les droits sur la table.")
    rows = []
    for row in reversed(json.loads(result.stdout)["Items"]):
        item = {k: decode(row[k]) for k in ("robot_id", "event_id", "event", "alerts") if k in row}
        if item.get("robot_id") != ROBOT or not isinstance(item.get("event"), dict):
            raise ValueError("Format de ligne inattendu")
        rows.append(item)
    return rows


def stamp(ms):
    try:
        return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%d/%m/%Y %H:%M:%S UTC")
    except (ValueError, TypeError, OSError, OverflowError):
        return "heure inconnue"


def number(v, low, high):
    return type(v) in (int, float) and math.isfinite(v) and low <= v <= high


def metric(v, unit):
    return f"{v:.1f} {unit}" if v is not None else "—"


def summary(rows, now):
    print("\nTerraExplorer  |  DynamoDB  |  rover-01  |  " + stamp(now))
    events = [r["event"] for r in rows]
    alerts = sum(len(r.get("alerts") or {}) for r in rows)
    print(f"{len(rows)} événement(s) lus, dont {sum(e.get('kind')=='scan' for e in events)} balayage(s). {alerts} transition(s) d'alerte.")
    if not events:
        print("Aucun événement pour ce robot dans la table.")
        return
    last = events[-1]
    sid = last.get("session_id")
    sim = last.get("simulated")
    provenance = "Simulation" if sim is True else "Réel déclaré" if sim is False else "Origine inconnue"
    print("Dernier événement", stamp(last.get("captured_at_ms")), "|", provenance)
    same = [e for e in events if e.get("session_id")==sid and e.get("simulated") is sim] if sid else [last]
    scan = next((e for e in reversed(same) if e.get("kind")=="scan"), None)
    if not scan:
        print("Aucun balayage de la dernière session dans cette fenêtre.")
        return
    data = scan.get("scan") or {}
    env = data.get("environment") or {}
    t, h = env.get("temperature_c"), env.get("humidity_pct")
    if env.get("temperature_available") is not True or not number(t, 0, 50):
        t = None
    if env.get("humidity_available") is not True or not number(h, 0, 100):
        h = None
    front = min((r["distance_cm"] for r in (data.get("ranges") or {}).values()
                 if r.get("valid") is True and number(r.get("angle_deg"),75,105)
                 and number(r.get("distance_cm"),2,400)), default=None)
    print("Dernier balayage", stamp(scan.get("captured_at_ms")))
    print("Température", metric(t,"°C"), "| Humidité", metric(h,"%"), "| Distance frontale", metric(front,"cm"))


def main():
    p = argparse.ArgumentParser(description="Lecture seule de DynamoDB pour TerraExplorer.")
    p.add_argument("--suivi", action="store_true", help="Une lecture par minute jusqu'à Ctrl+C.")
    args = p.parse_args()
    folder = None
    while True:
        rows = read_events()
        now = int(time.time()*1000)
        summary(rows, now)
        data = {"source":"aws", "robot_id":ROBOT, "records":rows, "error":None,
                "read_at_ms":now, "limit":50, "simulated":False}
        # Le JSON reste du texte inerte, même si un champ contient du HTML.
        raw = json.dumps(data, ensure_ascii=True, allow_nan=False).replace("<", r"\u003c")
        if folder is None:
            folder = Path(tempfile.mkdtemp(prefix="Terra-", dir=str(Path.home())))
        dest = folder / "TerraExplorer.html"
        tmp = folder / "export.tmp"
        tmp.write_text(PAGE.replace("__TERRA_DATA__",raw), encoding="utf-8")
        os.replace(tmp, dest)
        print("Rapport privé à télécharger via Actions > Download file")
        print(dest, flush=True)
        if not args.suivi:
            break
        print("Prochaine lecture dans 60 s. Ctrl+C pour arrêter. Le fichier déjà téléchargé reste figé.", flush=True)
        time.sleep(60)


# Interface autonome du projet. Aucun accès réseau dans le navigateur.
PAGE = r'''<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>TerraExplorer · Supervision et relecture</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'"><style>:root{color-scheme:light;--ink:#173346;--muted:#5f7485;--bg:#edf3f5;--teal:#087d72;--border:#d9e3e8;--warn:#86500d;--a:#1d7294;--b:#bd7125}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px system-ui,sans-serif}header{display:flex;justify-content:space-between;align-items:center;padding:15px clamp(16px,5vw,60px);background:#153749;color:#fff}header>div{display:flex;align-items:center;gap:12px}.brand-mark{display:inline-grid;place-items:center;border-radius:8px;color:white;background:#087d72;width:36px;height:36px;font-size:22px;font-weight:700}.header-label{color:#bfd3dc;font-size:13px;margin-left:12px}.pill{display:inline-block;border:1px solid var(--border);background:#f3f7f7;color:var(--ink);border-radius:99px;padding:6px 12px;font-size:12px;white-space:normal}.pill.online{background:#def5ed;color:#075e48}.pill.warn,.pill.sim{background:#fff0d8;color:#84520d}.pill.unknown{background:#e5eaf0;color:#3b5165}main{max-width:1320px;margin:0 auto;padding:26px clamp(14px,4vw,40px)}h1{font-size:28px;margin:0 0 6px;letter-spacing:-.5px}h2{font-size:21px;margin:0;letter-spacing:-.2px}h3{font-size:15px;margin:0}p{margin:6px 0 12px;color:var(--muted);line-height:1.5}.panel{background:white;border:1px solid var(--border);box-shadow:0 3px 12px #173b460b;border-radius:13px;padding:20px;min-width:0}.overview{margin-bottom:18px}label{display:grid;gap:6px;font-size:13px;font-weight:600}select{font:inherit;max-width:100%;min-width:0;padding:10px 12px;border:1px solid #b6c8d0;background:white;color:var(--ink);border-radius:7px;width:100%}input[type=range]{width:100%;accent-color:var(--teal);cursor:pointer}button{font:inherit;font-weight:600;cursor:pointer;border:1px solid transparent;border-radius:7px;padding:10px 14px;background:var(--teal);color:white;white-space:nowrap}button:disabled{opacity:.45;cursor:not-allowed}button.secondary{border:1px solid #aebfc8;background:#fff;color:var(--ink)}button.small{font-size:12px;padding:6px 9px}button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #50bfb2;outline-offset:2px}.topline,.panel-title{display:flex;justify-content:space-between;align-items:center;gap:12px}.topline{margin-bottom:14px}.topline p{margin-bottom:0}.panel-title{margin-bottom:12px}.panel-title>span{font-size:12px;color:var(--muted)}.section-title p{margin-bottom:0}.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:14px 0}.metrics article{display:grid;gap:7px}.metrics strong{font-size:25px;color:var(--teal);font-variant-numeric:tabular-nums}.metrics span,.metrics small{color:var(--muted)}.metrics small{font-size:12px}.layout{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:14px}canvas{display:block;width:100%;height:auto;border:1px solid var(--border);border-radius:8px}.caption,.small-text{font-size:12px}.caption{margin:10px 0 0}.warning{padding:12px 15px;background:#fff1d9;color:var(--warn);border:1px solid #efd8b0;border-radius:8px}.subtle{background:#f2f6f7;border-radius:8px;padding:10px 12px;margin:8px 0;font-size:13px}.replay-section,.comparison-section{margin-bottom:18px}.control-row{display:flex;align-items:flex-end;gap:10px;margin:15px 0}.growing{flex:1;min-width:0}.timeline{background:#f6f9fa;border:1px solid var(--border);border-radius:9px;padding:12px 14px;margin-bottom:16px}.timeline-label{display:flex;justify-content:space-between;gap:8px;color:var(--muted);font-size:12px}.timeline-label strong{color:var(--ink);font-variant-numeric:tabular-nums}.replay-grid{display:grid;grid-template-columns:1.65fr 1fr;gap:18px}.map-panel,.event-panel,.chart-panel{min-width:0}.event-panel{border-left:1px solid var(--border);padding-left:18px}.event-time{font-size:18px;font-weight:650;line-height:1.4}.event-values{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:12px 0}.event-values div{padding:11px;background:#f5f8fa;border:1px solid var(--border);border-radius:7px}dt{font-size:12px;color:var(--muted)}dd{font-size:18px;font-weight:650;margin:4px 0 0;font-variant-numeric:tabular-nums}.chart-panel{margin-top:20px}.legend{display:flex;flex-wrap:wrap;gap:12px;margin:10px 0 0;font-size:12px;color:var(--muted)}.legend span{display:flex;align-items:center;gap:5px}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:#1d7294}.dot.echo{background:#637f90;border-radius:2px}.dot.current{background:#0d9d86;box-shadow:0 0 0 2px #a9e0d5}.comparison-card{border:1px solid var(--border);border-top:3px solid var(--a);padding:14px;border-radius:10px;min-width:0}.comparison-card.b{border-top-color:var(--b)}.comparison-card p{font-size:12px}.comparison-table th:nth-child(2){color:var(--a)}.comparison-table th:nth-child(3){color:var(--b)}.table-wrap{max-height:350px;overflow:auto}table{border-collapse:collapse;width:100%;font-size:13px;text-align:left}th,td{padding:10px 7px;border-bottom:1px solid var(--border);vertical-align:top;overflow-wrap:anywhere}th{position:sticky;top:0;background:white;color:var(--muted)}.comparison-table td:first-child{color:var(--muted)}.limit-note{margin-top:16px;margin-bottom:0;font-size:13px}.alerts{display:grid;gap:9px;max-height:330px;overflow:auto}.alert{padding:10px 11px;border:1px solid #eadacf;border-left:4px solid #d08832;border-radius:6px}.alert.resolved{border-left-color:#229581;background:#f7fbf9}.alert strong{display:block}.alert small{color:var(--muted)}footer{text-align:center;color:var(--muted);padding:12px;font-size:13px}[hidden]{display:none!important}.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}@media(max-width:900px){.replay-grid{grid-template-columns:1fr}.event-panel{border-left:0;padding-left:0}.header-label{display:none}.timeline-label{flex-wrap:wrap}}@media(max-width:650px){.layout{grid-template-columns:1fr}.metrics{grid-template-columns:1fr 1fr}.metrics strong{font-size:20px}.topline,.section-title{align-items:flex-start;flex-direction:column}.control-row{flex-wrap:wrap}.control-row .growing{flex:1 0 100%}.compare-controls .growing{flex:1 0 100%}h1{font-size:24px}main{padding:16px 10px}.panel{padding:14px}.metrics article{padding:12px}.timeline-label{font-size:11px}}
</style>

</head>
<body>
<header><div><span class="brand-mark" aria-hidden="true">T</span><strong>TerraExplorer</strong><span class="header-label">Rapport de mission</span></div><span id="connection" class="pill">En attente</span></header>
<main><p class="warning"><strong>Export DynamoDB de rover-01</strong> · Ce fichier contient jusqu’à 50 événements et reste figé après téléchargement. Les heures de capture sont affichées dans le fuseau du navigateur.</p>
<section class="overview" aria-labelledby="overview-title">
  <div class="topline"><div><h1 id="overview-title">Supervision <span id="robot-id"></span></h1><p id="freshness">En attente de données</p><p id="read-freshness" class="small-text"></p></div><span id="source-label" class="pill">Lecture seule</span></div>
  <p id="demo-banner" hidden class="warning" role="status"><strong>SIMULATION — données fictives.</strong> Les données marquées simulation ne sont pas des mesures du robot ; le mode démo ne contacte pas AWS.</p>
  <p id="network-warning" hidden class="warning" role="status"></p>
  <div class="metrics">
    <article class="panel"><span>Température</span><strong id="temp">—</strong><small id="temp-note">Aucune mesure</small></article>
    <article class="panel"><span>Humidité</span><strong id="hum">—</strong><small id="hum-note">Aucune mesure</small></article>
    <article class="panel"><span>Distance frontale</span><strong id="front">—</strong><small id="front-note">Zone ±15°</small></article>
    <article class="panel"><span>Bluetooth déclaré</span><strong id="link">—</strong><small id="link-note">État enregistré par le PC</small></article>
  </div>
  <p class="subtle" id="scan-freshness">Pas de balayage reçu. Le scanner mesure à l'arrêt ; l'absence de scan pendant le déplacement n'est pas une panne.</p>
</section>
<section class="panel replay-section" aria-labelledby="replay-title">
  <div class="panel-title section-title"><div><h2 id="replay-title">Relecture chronologique</h2><p id="window-info">En attente de l'historique disponible.</p></div><button id="refresh-snapshot" class="secondary">Réinitialiser la relecture</button></div>
  <div class="control-row">
    <label class="growing">Session à relire<select id="replay-session" aria-label="Session à relire" disabled><option>Aucune session</option></select></label>
    <span id="replay-provenance" class="pill">—</span>
    <button id="previous" class="secondary" disabled aria-label="Événement précédent">←</button><button id="play" disabled>Lire</button><button id="next" class="secondary" disabled aria-label="Événement suivant">→</button>
  </div>
  <div class="timeline">
    <div class="timeline-label"><span id="timeline-start">—</span><strong id="timeline-position">0 / 0</strong><span id="timeline-end">—</span></div>
    <label for="scrub" class="sr-only">Événement de la session</label><input id="scrub" type="range" min="0" max="0" value="0" step="1" disabled>
    <div class="timeline-label"><span id="elapsed">Temps écoulé : —</span><span>Lecture : 1 événement/s (pas en temps réel)</span></div>
  </div>
  <div class="replay-grid">
    <article class="map-panel">
      <div class="panel-title"><h3>Carte des mesures reçues</h3><span id="replay-map-count">—</span></div>
      <canvas id="replay-map" width="660" height="400" aria-label="Positions estimées et points d'écho jusqu'à l'événement sélectionné"></canvas>
      <div class="legend"><span><i class="dot pose"></i> Pose échantillonnée</span><span><i class="dot echo"></i> Écho valide</span><span><i class="dot current"></i> Dernière pose disponible</span></div>
      <p class="caption">Pas de trajet interpolé, ni de zone déclarée libre entre les mesures.</p>
    </article>
    <article class="event-panel">
      <div class="panel-title"><h3>Événement sélectionné</h3><span id="event-badge" class="pill">—</span></div>
      <div id="event-time" class="event-time">—</div><p id="event-description">Sélectionne une session.</p>
      <dl class="event-values"><div><dt>Température</dt><dd id="event-temp">—</dd></div><div><dt>Humidité</dt><dd id="event-hum">—</dd></div><div><dt>Distance frontale</dt><dd id="event-front">—</dd></div><div><dt>Échos valides</dt><dd id="event-echoes">—</dd></div></dl>
      <p id="event-scan-note" class="subtle"></p>
      <div id="event-alerts" class="alerts"></div>
    </article>
  </div>
  <div class="chart-panel"><div class="panel-title"><h3>Températures enregistrées dans la session</h3><span>°C · heure de capture</span></div><canvas id="chart" width="1000" height="220" aria-label="Mesures ponctuelles de température au fil des horodatages"></canvas><p class="caption">Points mesurés uniquement, aucune interpolation. Le trait vertical représente l'événement sélectionné.</p></div>
</section>
<section class="panel comparison-section" aria-labelledby="compare-title">
  <div class="panel-title section-title"><div><h2 id="compare-title">Comparer deux sessions</h2><p>Comparaison descriptive des échantillons présents, non une détection de changement.</p></div><span class="pill">Indicatif</span></div>
  <div class="control-row compare-controls"><label class="growing">Session A<select id="session-a" disabled><option>Aucune session</option></select></label><label class="growing">Session B<select id="session-b" disabled><option>Aucune session</option></select></label></div>
  <p id="compare-info" class="subtle">Deux sessions distinctes requises.</p>
  <div class="layout compare-panels">
    <article class="comparison-card a"><div class="panel-title"><h3>Session A</h3><span id="a-origin" class="pill">—</span></div><p id="a-period">—</p><canvas id="map-a" width="560" height="350" aria-label="Carte session A"></canvas></article>
    <article class="comparison-card b"><div class="panel-title"><h3>Session B</h3><span id="b-origin" class="pill">—</span></div><p id="b-period">—</p><canvas id="map-b" width="560" height="350" aria-label="Carte session B"></canvas></article>
  </div>
  <div class="table-wrap"><table class="comparison-table"><thead><tr><th>Échantillons disponibles</th><th>Session A</th><th>Session B</th></tr></thead><tbody id="comparison-table"></tbody></table></div>
  <p class="warning limit-note"><strong>Interprétation :</strong> sans encodeurs, les estimations de pose peuvent dériver. Les cartes utilisent des repères propres, sans alignement spatial. Un écart d'écho peut provenir du déplacement, de l'orientation, de la dérive ou des conditions de mesure ; ce n'est pas une preuve qu'un obstacle a changé. Un balayage absent n'est pas une mesure nulle.</p>
</section>
<div class="layout">
  <article class="panel"><div class="panel-title"><h2>Alertes enregistrées</h2><span id="alert-count">—</span></div><div id="alerts" class="alerts"></div></article>
  <article class="panel"><div class="panel-title"><h2>Historique reçu</h2><button id="export" class="secondary small">Exporter JSON</button></div><div class="table-wrap"><table><thead><tr><th>Capture PC</th><th>Session</th><th>Type</th><th>Temp.</th></tr></thead><tbody id="history"></tbody></table></div></article>
</div>
</main>
<footer>TerraExplorer · Données privées · Consultation uniquement · Aucun pilotage Internet</footer>
<script type="application/json" id="terra-data">__TERRA_DATA__</script><script>/* Pure presentation model. No network, no inferred or fabricated telemetry. */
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
</script><script>"use strict";
(() => {
const M=window.TerraModel,$=id=>document.getElementById(id);
const text=(id,v)=>{$(id).textContent=v;};
const stamp=t=>M.timestamp(t)?new Date(t).toLocaleString("fr-FR"):"—";
const origin=(id,p)=>{text(id,M.sourceLabel(p));$(id).className="pill "+(p==="sim"?"sim":p==="unknown"?"unknown":"online");};
const connection=(label,cls="")=>{text("connection",label);$("connection").className="pill "+cls;};
const cell=(tr,v,tag="td")=>{const el=document.createElement(tag);el.textContent=v;tr.append(el);};
const duration=ms=>{const s=Math.max(0,Math.floor(ms/1000));return Math.floor(s/60)+" min "+String(s%60).padStart(2,"0")+" s";};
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
    text("source-label",source==="aws"?"AWS DynamoDB · export":source==="demo"?"Démonstration locale":source==="local"?"SQLite local":"Source inconnue");
    $("demo-banner").hidden=!(sourceSim||live.some(e=>e.provenance==="sim")||snapshot.some(e=>e.provenance==="sim"));
    const s=M.latest(live);
    text("temp",M.format(s.t," °C"));text("hum",M.format(s.h," %"));text("front",M.format(s.front," cm"));
    const tbody=$("history");tbody.textContent="";
    for(const e of [...live].reverse()){
        const tr=document.createElement("tr");
        [stamp(e.captured_at_ms), (e.session_id?e.session_id.slice(0,12):"Sans ID")+" · "+M.sourceLabel(e.provenance),e.kind==="scan"?"Balayage":stateName(e.state),M.format(M.measurement(e).t," °C")].forEach(v=>cell(tr,v));
        tbody.append(tr);
    }
    if(!live.length){const tr=document.createElement("tr");const td=document.createElement("td");td.colSpan=4;td.textContent="Aucun événement disponible";tr.append(td);tbody.append(tr);}
    const alerts=live.flatMap(e=>e.alerts.map(a=>({alert:a,p:e.provenance}))).sort((a,b)=>(b.alert.captured_at_ms||0)-(a.alert.captured_at_ms||0));
    text("alert-count",alerts.length+" événement(s)");alertNodes("alerts",alerts);
    renderFreshness();
}
function renderFreshness(){
    const s=M.latest(live),last=s.last,scan=s.scan;
    const ef=M.freshness(last?.captured_at_ms),sf=M.freshness(scan?.captured_at_ms),rf=M.freshness(readAt);
    text("freshness",last?"Dernier événement : "+stamp(last.captured_at_ms)+" · "+ef.label+" · "+M.sourceLabel(last.provenance):"Aucun événement reçu");
    text("read-freshness","Lecture dans CloudShell : "+stamp(readAt)+" · "+rf.label);
    const measureNote=(v,unit)=>!scan?"Aucun scan de cette session":v===null?"Mesure "+unit+" absente · "+stamp(scan.captured_at_ms):sf.label+" · "+stamp(scan.captured_at_ms);
    text("temp-note",measureNote(s.t,"DHT11"));text("hum-note",measureNote(s.h,"DHT11"));text("front-note",measureNote(s.front,"frontale"));
    text("scan-freshness",(scan?"Dernier balayage de la session : "+stamp(scan.captured_at_ms)+" · "+sf.label:"Aucun balayage disponible dans la dernière session")+". Le scanner mesure à l'arrêt ; aucun balayage pendant le mouvement n'est attendu. Sans état de mouvement enregistré, la cause d'un intervalle sans scan reste inconnue.");
    const linkKnown=!sourceError&&typeof last?.connected==="boolean";
    text("link",linkKnown?(last.connected?"Connecté":"Déconnecté"):"Inconnu");
    text("link-note",last?"État enregistré par le PC · "+ef.label:"Aucun état enregistré");
    if(sourceError)connection("Source indisponible","warn");
    else if(sourceSim||last?.provenance==="sim")connection("Simulation","warn");
    else if(!last||rf.state!=="recent"||ef.state!=="recent")connection("Données non récentes","warn");
    else connection("Export chargé","online");
    $("network-warning").hidden=!sourceError;
    if(sourceError)text("network-warning",sourceError+" · Données conservées en mémoire ; ce n'est pas un flux en direct.");
}
function plotBase(canvas){
    const ctx=canvas.getContext("2d");ctx.clearRect(0,0,canvas.width,canvas.height);ctx.fillStyle="#f7fafb";ctx.fillRect(0,0,canvas.width,canvas.height);return ctx;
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
    ctx.fillStyle="#526f80";for(const v of p.hits){const [x,y]=to(v);ctx.fillRect(x-2,y-2,4,4);}
    ctx.fillStyle=color;for(const v of p.poses){const [x,y]=to(v);ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();}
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
    ctx.fillStyle="#0e8978";for(const v of vals){ctx.beginPath();ctx.arc(xp(v.x),yp(v.y),4,0,Math.PI*2);ctx.fill();}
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
        ["Export chargé",s=>s.events],["Balayages reçus",s=>s.scans],["Statuts reçus",s=>s.status],["Poses exploitables",s=>s.poses],["Échos valides",s=>s.echoes],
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
    const s=lookup("replay-session");if(!s||s.events.length<2)return;
    if(index>=s.events.length-1){index=0;renderReplay();}
    text("play","Pause");playTimer=setInterval(()=>{index++;renderReplay();if(index>=s.events.length-1)pause();},1000);
});
$("export").addEventListener("click",()=>{
    const data=JSON.stringify({source,robot_id:robot,source_simulated:sourceSim,read_at_ms:readAt,source_error:sourceError,events:live,alerts:live.flatMap(e=>e.alerts.map(a=>({...a,provenance:e.provenance}))),replay_snapshot:{read_at_ms:snapshotAt,events:snapshot}},null,2);
    const u=URL.createObjectURL(new Blob([data],{type:"application/json"})),a=document.createElement("a");a.href=u;a.download="terra-"+source+"-historique.json";a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);
});
async function poll(){
    try{
        const data=JSON.parse(document.getElementById("terra-data").textContent);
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
    }catch(e){sourceError="Export illisible";renderFreshness();}

}
setInterval(renderFreshness,1000);poll();
})();
</script></body></html>
'''

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nSuivi arrêté.")
    except FileNotFoundError:
        sys.exit("Exécute ce fichier dans AWS CloudShell, où AWS CLI est installé.")
    except subprocess.TimeoutExpired:
        sys.exit("Délai AWS dépassé. Vérifie la connexion puis relance la commande.")
    except (KeyError, ValueError, TypeError, StopIteration, AttributeError):
        sys.exit("Données DynamoDB inattendues. Vérifie la table et le format des événements.")
