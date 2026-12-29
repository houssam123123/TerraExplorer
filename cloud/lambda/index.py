"""TerraExplorer — widget CloudWatch, sans serveur, en lecture seule."""
import os, math, json, time, re
from html import escape
from decimal import Decimal
from datetime import datetime, timezone
from statistics import median
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ROBOT = 'rover-01'
TABLE = 'TerraExplorerEvents'
db = boto3.resource('dynamodb', config=Config(connect_timeout=3,read_timeout=5,
    retries={'total_max_attempts': 2})).Table(TABLE)

def esc(v):
    return escape(str(v)[:180],quote=True)

def num(x, low=-100000, high=100000):
    if type(x) in (float,int,Decimal) and math.isfinite(float(x)) and low<=x<=high:
        return float(x)

def fmt(v, unit=''):
    return '—' if v is None else f'{v:.1f}'.replace('.',',') + unit

def stamp(t, date=False):
    return datetime.fromtimestamp(t/1000,timezone.utc).strftime('%d/%m/%Y · %H:%M:%S' if date else '%H:%M:%S')

def obj(v):
    return v if isinstance(v,dict) else {}

def decode(row):
    event=obj(row.get('event'))
    t=num(event.get('captured_at_ms'),1,9999999999999)
    if not t or row.get('robot_id')!=ROBOT or event.get('simulated') is not False:
        return None
    kind=event.get('kind')
    sid=event.get('session_id')
    sid=sid if isinstance(sid,str) and sid else str(row['event_id'])
    scan=obj(event.get('scan')) if kind=='scan' else {}
    env=obj(scan.get('environment'))
    temp=num(env.get('temperature_c'),0,50) if env.get('temperature_available') is True else None
    hum=num(env.get('humidity_pct'),0,100) if env.get('humidity_available') is True else None
    rays=[]
    for r in list(obj(scan.get('ranges')).values())[:36]:
        if obj(r).get('valid') is not True: continue
        deg,cm=num(r.get('angle_deg'),0,180),num(r.get('distance_cm'),2,400)
        if None not in (deg,cm): rays.append((deg,cm))
    front=min((cm for deg,cm in rays if abs(deg-90)<=15),default=None)
    pose=tuple(num(scan.get(k)) for k in ('x_m','y_m','heading_deg'))
    alerts=[(a.get('state'),esc(a.get('message') or a.get('code') or 'Alerte'))
        for a in list(obj(row.get('alerts')).values())[:6] if isinstance(a,dict)]
    connected=event.get('connected')
    link=('Connecté' if connected else 'Déconnecté') if type(connected)==bool else 'Inconnu'
    state={'connecting':'Connexion','connected':'Connexion établie','heartbeat':'Signal du PC',
           'disconnected':'Déconnexion','stopped':'Arrêt'}.get(str(event.get('state')),'État du PC')
    return dict(t=int(t),sid=sid,scan=kind=='scan',state='Balayage' if kind=='scan' else state,
        temp=temp,hum=hum,front=front,rays=rays,pose=pose,alerts=alerts,link=link,key=row['event_id'])

def read(before=None):
    args={'KeyConditionExpression':'robot_id = :r','ExpressionAttributeValues':{':r':ROBOT},
          'ScanIndexForward':False,'Limit':50,'ConsistentRead':False}
    if before:
        args['KeyConditionExpression']+=' AND event_id < :k'
        args['ExpressionAttributeValues'][':k']=before
    response=db.query(**args)
    items=response.get('Items',[])
    events=[e for e in map(decode,items) if e]
    return sorted(events,key=lambda e:e['t']),items[-1]['event_id'] if items and response.get('LastEvaluatedKey') else None,len(items)

CSS="""<style>
.te{background:#eff4f6;color:#143347;font:14px/1.45 system-ui,sans-serif;padding:15px;border-radius:10px}
.te *{box-sizing:border-box}.te h1,.te h2,.te p{margin:0;color:inherit}.te h1{font-size:23px;letter-spacing:-.5px}.te h2{font-size:16px;margin-bottom:8px}
.te .head,.te .bar{display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between;align-items:center}
.te .head{background:#103245;color:#fff;padding:14px 20px;border-radius:9px}.te .head small{color:#c4e5ea}
.te .brand{color:#75e7cc;font-size:12px;letter-spacing:1.2px;font-weight:700}
.te .bar{padding:10px 3px}.te .muted,.te small{color:#516a7c;font-size:12px}.te .metrics,.te .pair{display:grid;gap:12px;grid-template-columns:repeat(4,minmax(0,1fr))}
.te .pair{grid-template-columns:1fr 1fr;margin:12px 0}.te .card{background:#fff;padding:14px 16px;border:1px solid #d9e3e8;border-radius:10px;min-width:0}
.te .metric{font-size:clamp(19px,2.2vw,30px);font-weight:bold;color:#00766d;letter-spacing:-.5px}
.te .flag{padding:5px 10px;border-radius:6px;background:#dcf6ed;color:#005e4e;font-size:13px;font-weight:600}
.te .old{background:#fff0d7;color:#834207}.te .notice{margin:10px 0;padding:9px 12px;border-radius:5px}
.te table{border-collapse:collapse;font-size:13px;color:#173648;width:100%;text-align:left;white-space:nowrap}
.te th,.te td{border-bottom:1px solid #e5edf0;padding:7px 8px}.te th{background:#f0f6f7;color:#425f70;text-align:left}
.te .scroll{overflow:auto;max-height:264px}.te .action{display:inline-block;cursor:pointer;font-size:13px;font-weight:600;background:#006f66;color:white;border-radius:6px;padding:6px 12px;margin-right:4px;text-decoration:none}
.te .action:hover{background:#11495a}.te .log{border-left:3px solid #ca7026;padding-left:10px;margin:9px 0;overflow-wrap:anywhere}.te .ok{border-color:#008677}
.te svg{display:block;width:100%;max-height:228px;background:#f7fafb;border-radius:7px}.te .blank{padding:45px 8px;text-align:center;color:#516a7c}
@media(max-width:850px){.te .metrics{grid-template-columns:1fr 1fr}.te .pair{grid-template-columns:1fr}.te{padding:6px}.te .card{padding:10px}}
</style>"""
def box(title,body):
    return '<div class="card"><h2>'+title+'</h2>'+body+'</div>'
def empty(label):
    return '<div class="blank">'+label+'</div>'
def chart(rows):
    samples=[r for r in rows if r['front'] is not None]
    if not samples:return empty('Aucune distance frontale valide dans cette session.')
    lo,hi=samples[0]['t'],samples[-1]['t']
    ceiling=max(30,math.ceil(max(e['front'] for e in samples)/10)*10)
    y=lambda v:176-142*v/ceiling
    g=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 216">']
    for v in [0,ceiling]:
        g.append(f'<path d="M53 {y(v)} H474" stroke="#cbdae0"/><text x="9" y="{y(v)+4}" font-size="12" fill="#426174">{v}</text>')
    g.append(f'<path d="M53 {y(20)} H474" stroke="#b95c12" stroke-dasharray="4 4"/><text x="9" y="{y(20)+4}" font-size="12" fill="#9f4d07">20</text>')
    for e in samples:
        x=260 if hi==lo else 55+414*(e['t']-lo)/(hi-lo)
        color='#087f74' if e['front']>20 else '#bf540c'
        g.append(f'<circle cx="{x:.2f}" cy="{y(e["front"]):.2f}" r="4.5" fill="{color}"><title>{stamp(e["t"])} · {fmt(e["front"]," cm")}</title></circle>')
    g.append(f'<text x="44" y="201" font-size="12" fill="#375870">{stamp(lo)}</text><text x="410" y="201" font-size="12" fill="#375870">{stamp(hi)}</text></svg>')
    return ''.join(g)+'<small>Heure UTC · Repère orange à 20 cm, seuil par défaut du projet.</small>'

def plot(rows):
    poses=[];hits=[]
    for r in rows:
        x,y,h=r['pose']
        if None in (x,y,h):continue
        poses.append((x,y))
        for a,d in r['rays']:
            theta=math.radians(h+a-90)
            hits.append((x+d/100*math.cos(theta),y+d/100*math.sin(theta)))
    if not poses:return empty('Aucune position exploitable dans cette session.')
    xx,yy=zip(*(poses+hits))
    cx=(min(xx)+max(xx))/2;cy=(min(yy)+max(yy))/2
    scale=min(426/max(.01,max(xx)-min(xx)),150/max(.01,max(yy)-min(yy)),320)
    step=next(i for i in [.1,.2,.5,1,2,5,10,20,50,100,200,500,1000,2000,5000,10000,20000,50000,100000] if i*scale>=30)
    g=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 216">']
    for i in range(-8,9):
        x=250+i*step*scale;y=101+i*step*scale
        g.append(f'<path d="M{x:.2f} 4 V188 M8 {y:.2f} H492" stroke="#dbe6eb" stroke-width="0.8"/>')
    for points,color,size in [(hits,'#275771',3),(poses,'#048579',4),(poses[-1:],'#e5741b',6)]:
        for x,y in points:
            g.append(f'<circle cx="{250+(x-cx)*scale:.2f}" cy="{101-(y-cy)*scale:.2f}" r="{size}" fill="{color}"/>')
    g.append(f'<text x="10" y="207" font-size="12" fill="#3b5d71">Grille de {fmt(step," m")} · {len(hits)} échos · {len(poses)} positions estimées</text></svg>')
    return ''.join(g)+'<small>Bleu · échos ultrasoniques &nbsp; Vert · positions estimées &nbsp; Orange · dernière position</small>'

def action(arn,label,params):
    data=json.dumps(params,separators=(',',':'))
    return f'<a class="action">{label}</a><cwdb-action action="call" endpoint="{esc(arn)}" display="widget" event="click">{data}</cwdb-action>'

def rows_table(headers,values):
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+v+'</th>' for v in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+str(v)+'</td>' for v in row)+'</tr>' for row in values)+'</tbody></table></div>'

def render(events,cursor,n,arn,params,now):
    head=f'<div class="head"><div><div class="brand">TERRAEXPLORER &nbsp; / &nbsp; ENSA TANGER</div><h1>Supervision de {ROBOT}</h1></div><div>Amazon DynamoDB · {TABLE}<br><small>Lecture le {stamp(now,True)} UTC · {n} événements lus</small></div></div>'
    older=action(arn,'Événements plus anciens',{'before':cursor}) if cursor and re.fullmatch('[0-9]{13}_[a-zA-Z0-9-]{1,80}',cursor) else ''
    current=action(arn,'Derniers événements',{})
    if not events:
        return head+'<div class="bar">'+current+older+'</div>'+empty('Aucune donnée réelle exploitable pour rover-01 dans cette fenêtre. Vérifiez la passerelle et la région AWS.')
    groups={}
    for r in reversed(events):groups.setdefault(r['sid'],[]).insert(0,r)
    focus=next((e for e in events if e['key']==params.get('focus')),None)
    last=focus or events[-1]
    session=groups[last['sid']]
    seen=session[:session.index(last)+1]
    scans=[r for r in seen if r['scan']]
    scan=scans[-1] if scans else {}
    age=now-last['t']
    historic=bool(params.get('before') or focus)
    status='Relecture' if historic else 'Horloge à vérifier' if age<0 else 'Données anciennes' if age>180000 else 'Événement récent'
    badge='flag old' if historic or age<0 or age>180000 else 'flag'
    out=[head,f'<div class="bar"><div><span class="{badge}">{status}</span> &nbsp; {stamp(last["t"],True)} UTC · Session {esc(last["sid"][:10])}</div><div>{current}{older}</div></div>']
    note='Balayage à '+stamp(scan['t'])+' UTC' if scan else 'Aucun balayage dans cette session'
    if scan and (now-scan['t']>180000 or now<scan['t']):note='Capture du '+stamp(scan['t'],True)+' UTC'
    out.append('<div class="metrics">')
    for k,title,u in [('temp','Température',' °C'),('hum','Humidité',' %'),('front','Distance frontale',' cm'),('link','Bluetooth déclaré','')]:
        value=last['link'] if k=='link' else fmt(scan.get(k),u)
        caption='État enregistré à '+stamp(last['t'])+' UTC' if k=='link' else note
        out.append(f'<div class="card"><div>{title}</div><div class="metric">{value}</div><small>{caption}</small></div>')
    out.append('</div>')
    if focus:out.append('<div class="notice old">Relecture manuelle. Les graphiques s’arrêtent à l’événement choisi. Les tableaux ci-dessous couvrent toute la fenêtre.</div>')
    if not historic and age>180000:out.append('<div class="notice old">Le dernier événement date de plus de 3 minutes. Les valeurs affichées décrivent la dernière observation enregistrée.</div>')
    if scan and not historic and 0<=age<=180000 and now-scan['t']>180000:out.append('<div class="notice old">Le PC envoie encore des états, mais le dernier balayage date de plus de 3 minutes.</div>')
    out.append('<div class="pair">'+box('Distance frontale (cm)',chart(seen))+box('Carte locale de la session',plot(seen))+'</div>')
    alerts=[]
    for e in reversed(events):
        for state,msg in e['alerts']:
            label='Résolue' if state=='resolved' else 'Déclenchée' if state=='active' else 'État inconnu'
            cls='log ok' if state=='resolved' else 'log'
            alerts.append(f'<div class="{cls}"><b>{label}</b> · {msg}<br><small>{stamp(e["t"],True)} UTC</small></div>')
    stats=[]
    for sid,group in groups.items():
        def med(k,u):
            a=[r[k] for r in group if r[k] is not None]
            return fmt(median(a),u) if a else '—'
        stats.append([esc(sid[:10]),sum(r['scan'] for r in group),med('front',' cm'),med('temp',' °C'),med('hum',' %')])
    compare=rows_table(['Session','Scans','Distance','Temp.','Humidité'],stats)
    out.append('<div class="pair">'+box('Comparaison des sessions',compare+'<small>Médianes des valeurs disponibles dans la fenêtre.</small>')+box('Alertes enregistrées · '+str(len(alerts)),'<div class="scroll">'+(''.join(alerts) or 'Aucun changement d’alerte dans cette fenêtre.')+'</div>')+'</div>')
    data=[]
    for e in reversed(events):
        link='Sélection' if e==focus else 'Revoir'
        cmd=action(arn,link,{'before':params.get('before',''),'focus':e['key']}) if re.fullmatch('[0-9]{13}_[a-zA-Z0-9-]{1,80}',e['key']) else ''
        data.append([stamp(e['t'],True),esc(e['sid'][:10]),e['state'],fmt(e['temp'],' °C'),fmt(e['hum'],' %'),fmt(e['front'],' cm'),e['link'],cmd])
    out.append(box('Historique et relecture',rows_table(['Capture UTC','Session','Événement','Temp.','Humidité','Avant','Bluetooth','Détail'],data)))
    out.append('<p class="muted">Lecture seule · 50 événements maximum par page, indépendamment de la période CloudWatch. Pour examiner un événement, suspendez l’actualisation automatique puis choisissez Revoir.</p>')
    return ''.join(out)

def handler(event,context):
    if 'describe' in event:return 'TerraExplorer — lecture seule de rover-01. Les 50 derniers événements sont présentés sans filtre temporel CloudWatch.'
    params={k:v for k,v in event.items() if k in ('before','focus') and isinstance(v,str) and re.fullmatch('[0-9]{13}_[a-zA-Z0-9-]{1,80}',v)}
    try:
        events,cursor,n=read(params.get('before'))
        content=render(events,cursor,n,context.invoked_function_arn,params,int(time.time()*1000))
    except ClientError as exc:
        code=exc.response['Error']['Code']
        print('DynamoDB',code)
        content=box('Lecture DynamoDB impossible',{'ResourceNotFoundException':'Table TerraExplorerEvents introuvable. Vérifiez la région eu-north-1 et le compte.',
            'AccessDeniedException':'Vérifiez le droit dynamodb:Query du rôle Lambda pour rover-01.',
            'ValidationException':'La table doit avoir les clés texte robot_id et event_id.'}.get(code,'Erreur de lecture. Réessayez après quelques instants.'))
    return CSS+'<div class="cwdb-no-default-styles te">'+content+'</div>'
