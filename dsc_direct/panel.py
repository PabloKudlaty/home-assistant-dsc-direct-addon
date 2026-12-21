import ipaddress,json,socket,threading,time,re
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from datetime import datetime
SUPERVISOR='172.30.32.2'
API_VERSION=1
ADDON_VERSION='2.5.0'
DATA_FRESH_SECONDS=30
ZONE_TYPES={'door','motion','smoke','glass_break','water','other'}
lock=threading.RLock(); generation=0
state=dict(status='Rozłączono',live=False,z={},p={},issues={},events=[],host='',last='')
def stamp():return datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %z')
def frame(s):
 b=s.encode('ascii');return b+('%02X\r\n'%(sum(b)%256)).encode()
zones={'601':('alarm','Alarm','Alarm linii'),'602':('alarm','Powrót','Koniec alarmu linii'),'603':('tamper','Alarm','Sabotaż'),'604':('tamper','Powrót','Koniec sabotażu'),'605':('fault','Usterka','Awaria linii'),'606':('fault','Powrót','Linia sprawna'),'609':('open','Linia','Naruszenie'),'610':('open','Linia','Powrót do normy')}
parts={'650':'Gotowa','651':'Niegotowa','652':'Uzbrojona','653':'Gotowa wymuszenie','654':'ALARM','655':'Rozbrojona','656':'Czas na wyjście','657':'Czas na wejście','701':'Uzbrojenie specjalne','700':'Uzbrojenie przez użytkownika','750':'Rozbrojenie przez użytkownika','751':'Rozbrojenie specjalne'}
other={'501':'Błąd sumy kontrolnej','502':'Błąd TPI','510':'Kontrolki klawiatury','511':'Migające kontrolki','550':'Czas centrali','616':'Blokady linii','663':'Komunikat gongu','670':'Błędny kod','672':'Nieudane uzbrojenie','840':'Usterka systemu','841':'Ustąpienie usterki','849':'Szczegóły usterek','900':'Żądanie kodu'}
pairs={620:'Alarm pożarowy z klawiatury',622:'Wezwanie pomocy',624:'Alarm napadowy',800:'Słaby akumulator',802:'Brak zasilania AC',806:'Usterka sygnalizatora',810:'Usterka linii telefonicznej',840:'Usterka systemu'}
import secrets,os
from collections import deque
options=Path('/data/options.json')
settings=json.loads(options.read_text()) if options.exists() else {}
key=settings.get('bridge_key','')
def mapping(text,limit):
 out={}
 for item in (text or '').split(';'):
  a,sep,b=item.strip().partition('=');a=a.strip();b=b.strip()
  if not item.strip():continue
  if not sep or not re.fullmatch('[0-9]{1,4}',a) or not 1<=int(a)<=limit or not b.isprintable() or not 1<=len(b)<=40 or b.isnumeric() or str(int(a)) in out:raise ValueError('Sprawdź format nazw lub powtórzony numer w opcjach DSC Direct')
  out[str(int(a))]=b
 return out
def zone_type_mapping(text):
 out=mapping(text,64)
 for zone,kind in out.items():
  kind=kind.lower()
  if kind not in ZONE_TYPES:raise ValueError('Typ linii musi być jednym z: door, motion, smoke, glass_break, water, other')
  out[zone]=kind
 return out
def parse_zone_types(text):
 try:return zone_type_mapping(text),False
 except (AttributeError,TypeError,ValueError):return {},True
aliases=mapping(settings.get('aliases'),9999);labels=mapping(settings.get('labels'),64);zone_types,zone_types_invalid=parse_zone_types(settings.get('zone_types'))
state.update(bridge_host=socket.gethostname(),actions={},labels=labels,zone_types=zone_types,zone_types_invalid=zone_types_invalid,seen=[],faults={},partitions=[])
boot=secrets.token_hex(10);seq=0;queue=deque(maxlen=500)
import sqlite3
DB=None
channel=None
until=received=blocked=deadline=0
connection_started=0.0
reconnect_count=0
connected_once=False
nonce=secrets.token_urlsafe(24)
target=str(settings.get('arm_partition',0))
try:
 raw_digits=settings.get('pin_length',4)
 digits=int(raw_digits) if str(raw_digits) in ('4','6') else 0
except (TypeError,ValueError):
 digits=0
trace=deque(maxlen=100)
state.update(sync=[],notice='',storage='')
def history(path,host):
 global DB
 try:
  DB=sqlite3.connect(path,check_same_thread=False,timeout=1)
  DB.execute('CREATE TABLE IF NOT EXISTS journal(host TEXT,t TEXT,g TEXT,m TEXT,c TEXT)')
  state['events']=[list(r) for r in DB.execute('SELECT t,g,m,c FROM journal WHERE host=? ORDER BY rowid DESC LIMIT 1000',(host,))]
 except sqlite3.Error:
  DB=None;state['storage']='Historia tylko w pamięci — błąd otwarcia bazy.'
def persist(row):
 if DB is None:return
 try:
  with DB:
   DB.execute('INSERT INTO journal VALUES(?,?,?,?,?)',(state['host'],*row))
   DB.execute('DELETE FROM journal WHERE rowid <= (SELECT max(rowid) FROM journal)-1000')
 except sqlite3.Error:state['storage']='Błąd zapisu historii. Sprawdź wolne miejsce.'
def session_live():
 return bool(state['live'] and channel is not None)
def data_is_fresh(now=None):
 return session_live() and received>0 and (time.monotonic() if now is None else now)-received<=DATA_FRESH_SECONDS
def record_connected_session(now=None):
 global connection_started,reconnect_count,connected_once
 if connected_once:reconnect_count+=1
 connected_once=True
 connection_started=time.monotonic() if now is None else now
def snapshot_metrics():
 uptime=int(max(0,time.monotonic()-connection_started)) if session_live() and connection_started else 0
 return dict(storage_problem=bool(state.get('storage')),connection_uptime_seconds=uptime,reconnect_count=max(0,int(reconnect_count)))
def reason():
 now=time.monotonic()
 if not re.fullmatch('[1-8]',target) or digits not in (4,6):return 'Klawiatura wyłączona. W konfiguracji wybierz partycję i długość PIN-u (4 lub 6).'
 if not data_is_fresh(now):return 'Brak aktualnej sesji TPI.'
 if now<until:return 'Trwa synchronizacja.'
 if now<blocked or now<deadline:return 'Odczekaj przed kolejną próbą. Sprawdź stan na klawiaturze.'
 if state['p'].get(target)!=parts['650']:return 'Wymagana gotowość partycji P'+target+' bez wymuszenia.'
 if any(z.get('alarm') or z.get('tamper') for z in state['z'].values()) or 'ALARM' in state['p'].values() or any(v[0] for k,v in state['faults'].items() if k in ('620','622','624')):return 'Aktywny alarm lub sabotaż linii.'
 return ''
def arm(req):
 global nonce,blocked,deadline
 with lock:
  if not isinstance(req,dict) or set(req)!= {'token','pin','partition'} or req['partition']!=target or req['token']!=nonce:return 409,'Odśwież panel i sprawdź partycję.'
  why=reason()
  if why:return 409,why
  pin=req.pop('pin')
  if not isinstance(pin,str) or len(pin)!=digits or not re.fullmatch('[0-9]+',pin):return 400,'Sprawdź długość kodu.'
  nonce=secrets.token_urlsafe(24);blocked=time.monotonic()+60;deadline=time.monotonic()+180
  try:channel.sendall(frame('033'+target+pin))
  except OSError:
   state['notice']='Nieznany wynik wysyłki. Sprawdź centralę, nie ponawiaj.';return 503,state['notice']
  finally:pin=None
  state['notice']='P'+target+' · Wysłano żądanie. Czekam na stan centrali.'
  event('System',state['notice']);return 202,state['notice']
disarm_block=disarm_wait=0.0

def disarm_reason(status,fresh):
 now=time.monotonic()
 if settings.get('ha_disarming') is not True:return 'Rozbrajanie przez HA jest wyłączone.'
 if not fresh or now<until or digits not in (4,6):return 'Brak gotowej sesji DSC.'
 if status not in ('armed_away','armed_home','pending'):return 'Wymagane czuwanie lub czas na wejście. Użyj klawiatury fizycznej.'
 if 'ALARM' in state['p'].values() or any(z.get('alarm') for z in state['z'].values()) or any(v[0] for k,v in state['faults'].items() if k in ('620','622','624')):return 'Alarm aktywny. Użyj klawiatury fizycznej.'
 if now<disarm_block:return 'Próba już wysłana. Sprawdź klawiaturę fizyczną.'
 return ''

def disarm(req):
 global nonce,disarm_block,disarm_wait,deadline
 with lock:
  info=control_info()
  if not info.get('disarm_token') or not isinstance(req,dict) or set(req)!={'partition','token','pin'} or req['partition']!=target or req['token']!=info['disarm_token']:return 409,'Sprawdź stan centrali.'
  pin=req.pop('pin')
  if not isinstance(pin,str) or len(pin)!=digits or not re.fullmatch('[0-9]+',pin):return 400,'Sprawdź długość kodu.'
  nonce=secrets.token_urlsafe(24);disarm_block=time.monotonic()+60;disarm_wait=time.monotonic()+12;deadline=0
  try:channel.sendall(frame('040'+target+pin))
  except OSError:
   disarm_wait=0;state['notice']='Nieznany wynik rozbrajania. Sprawdź klawiaturę fizyczną.';return 503,state['notice']
  finally:pin=None
  state['notice']='P'+target+' · Żądanie rozbrojenia wysłane. Czekam na centralę.'
  event('System',state['notice']);return 202,state['notice']

def check_disarm(c='',d=''):
 global disarm_wait
 if not disarm_wait:return
 if time.monotonic()>=disarm_wait or not state['live']:msg='Brak potwierdzenia rozbrojenia. Sprawdź klawiaturę.'
 elif (c=='655' and d==target) or (c=='750' and re.fullmatch(target+'[0-9]{4}',d)) or (c=='751' and d==target):msg='Centrala potwierdziła rozbrojenie.'
 elif c in ('501','502','670','671','900') or (c=='654' and d==target):msg='Nie potwierdzono rozbrojenia. Sprawdź klawiaturę.'
 else:return
 disarm_wait=0;state['notice']='P'+target+' · '+msg;event('System',state['notice'])

def observe(c,d):
 global deadline,nonce
 if settings.get('diagnostics') is True:
  safe=d.upper() if c in ('849','510','511') and re.fullmatch('[0-9a-fA-F]{2}',d) else '…'
  trace.appendleft([stamp(),'TPI','RX '+c+' '+safe,c])
 if c in ('673','674','680','912'):
  if c=='673' and re.fullmatch('[1-8]',d):state['p'][d]=other[c]
  elif target in state['p']:state['p'][target]=other[c]
  nonce=secrets.token_urlsafe(24)
 if c in parts and d[:1]==target:nonce=secrets.token_urlsafe(24)
 check_disarm(c,d)
 if not deadline:return
 if time.monotonic()>deadline:
  deadline=0;state['notice']='Brak potwierdzenia w terminie. Sprawdź stan centrali.'
 elif c in ('501','502','660','670','671','672','900'):
  state['notice']='Błąd lub żądanie kodu. Sprawdź centralę. Bez automatycznego ponowienia.';deadline=0
 elif d[:1]==target and c in ('652','655','656','654'):
  state['notice']='P'+target+' · '+state['p'].get(target,'Sprawdź stan')
  if c!='656':deadline=0

def event(group,msg,code='—',**attrs):
 global seq
 t=stamp();row=[t,group,msg,code]
 if time.monotonic()<until and code in ('610','650','651','653','655','673','510','511') and not attrs.pop('transition',False):
  state['sync'].insert(0,row);del state['sync'][200:];return
 seq+=1;state['events'].insert(0,row);del state['events'][1000:];persist(row)
 queue.append(dict(seq=seq,time=t,category=group,message=msg,code=code,**attrs))
def entities():
 result={'connection':[state['live'],'Połączenie EVL4']}
 def put(k,v,title):result[k]=[v,title]
 for i in state['seen']:
  z=state['z'].get(i,{});title='L'+i.zfill(2)+' · '+labels.get(i,'Linia '+i)
  for field,name in [('open','Naruszenie'),('alarm','Alarm'),('tamper','Sabotaż'),('fault','Usterka')]:put('l'+i+'_'+field,z.get(field),title+' · '+name)
 for i in state['partitions']:
  put('p'+i,state['p'].get(i),'P'+i+' · Stan')
  for action,title in [('arm','Ostatnie uzbrojenie'),('disarm','Ostatnie rozbrojenie')]:
   a=state['actions'].get(i+action,{});put('p'+i+'_'+action,a.get('actor'),'P'+i+' · '+title)
 for k,v in state['faults'].items():put('fault_'+k,v[0],v[1])
 put('latest',queue[-1]['message'][:250] if queue else None,'Ostatnie zdarzenie')
 return result
other.update({'505':'Stan sesji logowania','560':'Połączenie przychodzące na linii telefonicznej','561':'Raport temperatury wewnętrznej','562':'Raport temperatury zewnętrznej','615':'Odebrano czasy ostatniej aktywności linii','631':'Wykryto dym w obwodzie dwuprzewodowym','632':'Obwód dymowy wrócił do normy','645':'Przekazano raport o zdarzeniu','648':'Koniec odbioru danych','660':'Błąd uzbrojenia','663':'Gong włączony','664':'Gong wyłączony','671':'Funkcja niedostępna','673':'Partycja zajęta','674':'Trwa programowanie instalatora','680':'System jest zajęty','700':'Uzbrojenie','701':'Uzbrojenie specjalne','702':'Uzbrojenie z pominięciem części linii','750':'Rozbrojenie','751':'Rozbrojenie specjalne','800':'Niski poziom akumulatora','814':'Nie udało się przekazać raportu do stacji monitorowania','896':'Moduł przesłał informacje o sieci','900':'Centrala oczekuje kodu użytkownika','901':'Centrala oczekuje kodu głównego','902':'Centrala oczekuje kodu instalatora','912':'Trwa programowanie użytkownika'})
pairs.update({806:'Usterka sygnalizatora',810:'Usterka linii telefonicznej'})
parts.update({'653':'Możliwe wymuszone uzbrojenie','650':'Gotowa do uzbrojenia','651':'Brak gotowości do uzbrojenia'})
def parse(c,d):
 if c=='500':return
 if c=='673' and re.fullmatch('[1-8]',d):return event('System','Partycja zajęta · P'+d,c,partition=int(d))
 group='System';msg=other.get(c,'Nierozpoznane zdarzenie DSC · kod '+c);n=int(c);a={}
 if c in zones:
  if not re.fullmatch('[1-8][0-9]{3}' if n<=604 else '[0-9]{3}',d) or not 1<=int(d[-3:])<=64:return event('System','Niepoprawny numer linii w raporcie DSC',c)
  i=str(int(d[-3:]));field,group,msg=zones[c];z=state['z'].setdefault(i,{});previous=z.get(field);z[field]=bool(n%2);a={'zone':int(i),'field':field,'active':z[field]}
  if n==610 and previous is True and time.monotonic()<until:a['transition']=True
  if n!=610 or i in labels or i in state['seen']:
   if i not in state['seen']:state['seen'].append(i);save()
  msg+=' · L'+i.zfill(2)+(' · '+labels[i] if i in labels else '')
  if len(d)==4:a['partition']=int(d[0]);msg+=' · P'+d[0]
 elif c in parts or c=='702':
  if (c=='650' and not re.fullmatch('[1-8]',d)) or not re.fullmatch('[1-8][0-9]*',d):return event('System','Brak poprawnego numeru partycji',c)
  p=d[0];a['partition']=int(p);group='Alarm' if c=='654' else 'Partycja';v=parts.get(c,other.get(c))
  if c in ('650','651','653','655') and p in state['p'] and time.monotonic()<until:a['transition']=True
  if n in (700,701,750,751):
   action='arm' if n<750 else 'disarm';uid=int(d[1:]) if n in (700,750) and len(d)==5 and int(d[1:]) else None
   if n in (750,751):state['p'][p]='Rozbrojona'
   elif state['p'].get(p)==parts['650']:state['p'][p]='Oczekiwanie na stan centrali'
   actor=(aliases.get(str(uid),'Użytkownik')+' (nr '+str(uid)+')') if uid else 'Brak identyfikatora użytkownika'
   a.update(action=action,user_number=uid,actor=actor);v=other[c]+' · '+actor
   state['actions'][p+action]=dict(actor=actor,time=stamp(),partition=p,action=action)
  elif n!=702:
   if c=='652':v+= {'0':' • poza domem','1':' • w domu','2':' • poza domem bez zwłoki','3':' • w domu bez zwłoki'}.get(d[1:2],'')
   state['p'][p]=v
  msg='P'+p+' · '+v
 elif n-n%2 in pairs:
  name=pairs[n-n%2];suffix=''
  if n in (840,841) and re.fullmatch('[1-8]',d):a['partition']=int(d);suffix=' · P'+d
  name+=suffix;state['faults'][str(n-n%2)+('_'+d if suffix else '')]=[not bool(n%2),name]
  if n%2:state['issues'].pop(name,None);group='Powrót';msg='Koniec: '+name
  else:state['issues'][name]=True;group='Alarm' if n<700 else 'Usterka';msg=name
 elif c in ('510','511','849') and re.fullmatch('[A-Fa-f0-9]{2}',d):
  names=['gotowość','czuwanie','pamięć alarmu','blokada linii','usterka','programowanie','pożar','podświetlenie'] if c!='849' else ['wymagany serwis','brak zasilania sieciowego','linia telefoniczna','błąd łączności','awaria linii','sygnał sabotażu linii (zweryfikuj na klawiaturze)','słaba bateria urządzenia','utrata czasu']
  msg+=': '+(', '.join(v for i,v in enumerate(names) if int(d,16)&(1<<i)) or 'brak aktywnych wskazań')
  if c=='849':
   group='Usterka' if int(d,16) else 'Powrót';msg+=' · maska 0x'+d.upper();state['detail']=msg
 elif c=='502' and re.fullmatch('[0-9]{3}',d):msg+=' · numer błędu '+d
 elif c=='616' and re.fullmatch('[0-9a-fA-F]{16}',d):
  bits=int.from_bytes(bytes.fromhex(d),'little');msg+=': '+(', '.join('L'+str(i+1) for i in range(64) if bits>>i&1) or 'brak')
 if 'partition' in a and c not in ('840','841') and str(a['partition']) not in state['partitions']:state['partitions'].append(str(a['partition']))
 event(group,msg,c,**a)
def control_info():
 if not re.fullmatch('[1-8]',target):return {}
 value=state['p'].get(target)
 status={parts['650']:'disarmed',parts['651']:'disarmed',parts['653']:'disarmed',parts['655']:'disarmed',parts['656']:'arming',parts['657']:'pending',parts['654']:'triggered',
 'Uzbrojona • poza domem':'armed_away','Uzbrojona • w domu':'armed_home','Uzbrojona • poza domem bez zwłoki':'armed_away','Uzbrojona • w domu bez zwłoki':'armed_home'}.get(value)
 enabled=settings.get('ha_arming') is True
 fresh=data_is_fresh()
 why=reason() if enabled else 'Sterowanie z HA wyłączone w opcjach DSC Direct.'
 check_disarm()
 refusal=disarm_reason(status,fresh)
 return dict(disarming=settings.get('ha_disarming') is True,disarm_reason=refusal,disarm_token=None if refusal else nonce,partition=target,enabled=enabled,digits=digits,fresh=fresh,status=status if fresh else None,
             reason=why,token=None if why else nonce,notice=state['notice'],trouble=bool(state['issues']))

def diagnostic_info():
 age=round(max(0,time.monotonic()-received),1) if received else None
 return dict(api_version=API_VERSION,addon_version=ADDON_VERSION,generated_at=stamp(),
             live=session_live(),data_fresh=data_is_fresh(),data_age_seconds=age,
             freshness_threshold_seconds=DATA_FRESH_SECONDS,last_received=state['last'],
             status=state['status'],detail=state.get('detail',''),storage=state.get('storage',''),
             diagnostics_enabled=settings.get('diagnostics') is True,
             trace=list(trace) if settings.get('diagnostics') is True else [],
             zone_types_invalid=zone_types_invalid,
             zones_seen=len(state['seen']),partitions=list(state['partitions']),
             boot=boot,seq=seq)

class Bridge(BaseHTTPRequestHandler):
 def respond(self,status,msg):
  b=json.dumps({'message':msg}).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_POST(self):
  self.close_connection=True
  flag={'/arm':'ha_arming','/disarm':'ha_disarming'}.get(self.path)
  if not flag or not key or len(key)<32 or not secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+key).encode()) or settings.get(flag) is not True:return self.respond(403,'Niedostępne')
  if self.headers.get_content_type()!='application/json' or self.headers.get('Transfer-Encoding'):return self.respond(400,'Format')
  try:
   self.connection.settimeout(4);n=int(self.headers.get('Content-Length','0'))
   if not 1<=n<=256:raise ValueError
   req=json.loads(self.rfile.read(n))
  except (ValueError,OSError):return self.respond(400,'Format')
  with lock:
   if flag=='ha_disarming':status,msg=disarm(req)
   elif control_info().get('token'):status,msg=arm(req)
   else:status,msg=409,'Sprawdź gotowość'
  self.respond(status,msg)
 def log_message(self,*a):pass
 def do_GET(self):
  if not key or len(key)<32 or not secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+key).encode()):return self.send_error(403)
  if self.path not in ('/snapshot','/diagnostics'):return self.send_error(404)
  with lock:
   if self.path=='/diagnostics':
    data=diagnostic_info()
   else:
    cursor=self.headers.get('X-Cursor','')
    match=re.fullmatch(r'([0-9a-f]{20}):([0-9]{1,16})',cursor) if cursor else None
    after=int(match.group(2)) if match else 0
    oldest=queue[0]['seq'] if queue else seq+1
    events_gap=bool(cursor and not match)
    if match:
     if match.group(1)!=boot or after>seq or after<oldest-1:events_gap=True
     if match.group(1)!=boot or after>seq:after=0
    elif not cursor and seq>len(queue):
     events_gap=True
    data=dict(api_version=API_VERSION,addon_version=ADDON_VERSION,
              control=control_info(),boot=boot,seq=seq,
              live=session_live(),data_fresh=data_is_fresh(),
              last_received=state['last'],freshness_threshold_seconds=DATA_FRESH_SECONDS,
              items=entities(),zone_types=zone_types,
              events=[x for x in queue if x['seq']>after],
              events_gap=events_gap,actions=state['actions'])
    data.update(snapshot_metrics())
   b=json.dumps(data).encode()
  self.send_response(200);self.send_header('Cache-Control','no-store');self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)))
  if self.path=='/diagnostics':self.send_header('Content-Disposition','attachment; filename="dsc-direct-diagnostics.json"')
  self.end_headers();self.wfile.write(b)
cache=Path('/data/dsc/detected.json')
def restore(host):
 try:
  old=json.loads(cache.read_text())
  if old['host']==host:state['seen']=[str(i) for i in range(1,65) if str(i) in old['lines']]
 except (OSError,ValueError,TypeError,KeyError):pass
 for i in labels:
  if i not in state['seen']:state['seen'].append(i)
 for i in zone_types:
  if i not in state['seen']:state['seen'].append(i)
def save():
 try:
  if not cache.parent.exists():return
  temp=cache.with_suffix('.tmp');temp.write_text(json.dumps(dict(host=state['host'],lines=state['seen'])));temp.replace(cache)
 except OSError:print('Brak zapisu listy linii',flush=True)
def connection_options(opts):
 host=str(ipaddress.IPv4Address(str(opts.get('evl_host','')).strip()))
 addr=ipaddress.IPv4Address(host)
 if not any(addr in ipaddress.ip_network(net) for net in ('10.0.0.0/8','192.168.0.0/16','172.16.0.0/12')) or addr in ipaddress.ip_network('172.30.32.0/23'):raise ValueError
 port=int(opts.get('evl_port',4025));pwd=opts.get('evl_password','')
 if not 1<=port<=65535 or not isinstance(pwd,str) or not re.fullmatch('[ -~]{1,32}',pwd):raise ValueError
 return host,port,pwd

def worker(opts,sleep=time.sleep):
 try:host,port,pwd=connection_options(opts)
 except (ValueError,TypeError):
  msg='Sprawdź adres IPv4, port i hasło EVL4 w konfiguracji aplikacji. Zapisz i uruchom ją ponownie.'
  with lock:state.update(status=msg,live=False);event('System',msg)
  print(msg,flush=True);return
 history('/data/dsc/events.db',host)
 delay=10
 while True:
  with lock:
   state.update(live=False,status='Łączenie z EVL4…',host=host,z={},p={},issues={},partitions=[],faults={},last='');restore(host)
  result=read_session(generation,host,port,pwd)
  if result=='stop':return
  if result=='lost':delay=10
  with lock:state['status']+=f' Kolejna próba za {delay} s.'
  sleep(delay);delay=min(300,delay*2)

def read_session(g,host,port,password):
 global channel,received,until,deadline,nonce
 sent=online=False;phase='TCP'
 try:
  print('TCP: łączenie z EVL4, port',port,flush=True)
  with socket.create_connection((host,port),timeout=7) as sock:
   phase='Powitanie TPI';print('TCP: połączono. Czekam na powitanie DSC.',flush=True)
   sock.settimeout(1);buf=b'';sent=online=False;start=last=poll=time.monotonic()
   while g==generation:
    now=time.monotonic()
    if not online and now-start>10:raise TimeoutError
    if online and now-last>48:raise TimeoutError
    if online and now-poll>20:
     with lock:sock.sendall(frame('000'));poll=now
    try:chunk=sock.recv(4096)
    except socket.timeout:continue
    if not chunk:raise ConnectionError
    buf+=chunk
    if len(buf)>16384:raise ValueError
    while b'\n' in buf:
     raw,buf=buf.split(b'\n',1);raw=re.sub(rb'^\d\d:\d\d:\d\d ',b'',raw.rstrip(b'\r'))
     if len(raw)<5 or not raw[:3].isdigit() or frame(raw[:-2].decode('ascii'))[:-2]!=raw:raise ValueError
     c=raw[:3].decode();d=raw[3:-2].decode('ascii');last=time.monotonic()
     with lock:
      if g!=generation:return
      if not online:
       if c=='505' and d=='3' and not sent:phase='Logowanie';start=now;sent=True;sock.sendall(frame('005'+password));password=''
       elif c=='505' and d=='1' and sent:
        channel=sock;received=time.monotonic();record_connected_session(received);until=received+10;nonce=secrets.token_urlsafe(24);state.update(sync=[],detail='');trace.clear()
        online=True;phase='Sesja TPI';print('TPI: zalogowano. Pobieram stany.',flush=True);sock.sendall(frame('001'));state.update(status='Połączono',live=True,last=stamp());event('System','Połączono • pobieranie stanów')
       elif c=='505':raise PermissionError
       else:continue
      else:
       received=last;parse(c,d);observe(c,d)
      state['last']=stamp()
 except Exception as e:
  with lock:
   if g!=generation:return
   channel=None;state['live']=False;check_disarm()
   if deadline:state['notice']='Utrata sesji. Sprawdź wynik na klawiaturze.';deadline=0
   result='lost' if online else 'retry'
   if isinstance(e,PermissionError) and phase=='Logowanie':
    detail='EVL4 nie zaakceptował logowania. Sprawdź lokalne hasło i zrestartuj aplikację.';result='stop'
   elif sent and not online:
    detail='Brak potwierdzenia po wysłaniu hasła. Próby wstrzymane do restartu.';result='stop'
   elif isinstance(e,ValueError):detail='Nieprawidłowa ramka DSC. Sprawdź protokół i port. Po korekcie zrestartuj aplikację.';result='stop'
   elif isinstance(e,TimeoutError):
    detail={'TCP':'Brak odpowiedzi na próbę połączenia (7 s). Sprawdź adres, trasę i reguły sieci.', 'Powitanie TPI':'TCP działa, ale brak powitania DSC 5053 (10 s). Sprawdź port i inne sesje TPI.', 'Sesja TPI':'Brak odpowiedzi modułu przez 48 s po zalogowaniu.'}.get(phase,'Brak odpowiedzi.')
   elif isinstance(e,ConnectionRefusedError):detail='Odmowa połączenia. Sprawdź port, dostępność TPI i innych klientów.'
   elif isinstance(e,ConnectionResetError):detail='Druga strona zresetowała połączenie.'
   elif isinstance(e,ConnectionError):detail='Połączenie zostało zamknięte. Sprawdź, czy inny klient nie zajmuje TPI.'
   elif isinstance(e,PermissionError) and phase=='Powitanie TPI':detail='Nieoczekiwany status logowania DSC.';result='stop'
   elif isinstance(e,OSError):
    import errno
    detail={errno.ENETUNREACH:'Sieć nieosiągalna.',errno.EHOSTUNREACH:'Host nieosiągalny.',errno.EACCES:'System odmówił połączenia.'}.get(e.errno,'Błąd systemowy: '+str(e.errno))
   else:detail='Błąd aplikacji: '+type(e).__name__
   msg=phase+': '+detail
   state.update(live=False,status=msg);event('System',msg);print(msg,flush=True);return result
class Web(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def reply(self,obj,code=200,download=False):
  page=isinstance(obj,bytes);b=obj if page else json.dumps(obj).encode();self.send_response(code);self.send_header('Content-Type',('text/html' if page else 'application/json')+'; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'self'; form-action 'none'; base-uri 'none'");self.send_header('Content-Length',str(len(b)))
  if download:self.send_header('Content-Disposition','attachment; filename="dsc-direct-diagnostics.json"')
  self.end_headers();self.wfile.write(b)
 def do_POST(self):
  self.close_connection=True
  if not self.valid() or self.path!='/arm' or self.headers.get('X-Panel')!='1' or self.headers.get('Content-Type')!='application/json' or self.headers.get('Transfer-Encoding') or self.headers.get('Sec-Fetch-Site','same-origin')!='same-origin':return self.reply({},403)
  try:
   self.connection.settimeout(4);n=int(self.headers.get('Content-Length','0'))
   if not 1<=n<=256:raise ValueError
   req=json.loads(self.rfile.read(n))
  except (ValueError,OSError):return self.reply({},400)
  status,msg=arm(req);return self.reply({'message':msg},status)
 def valid(self):return self.client_address[0]==SUPERVISOR
 def do_GET(self):
  if not self.valid():return self.reply({},403)
  if self.path=='/':return self.reply(Path(__file__).with_name('DSC.html').read_bytes())
  if self.path=='/state' and self.headers.get('X-Panel')=='1':
   with lock:
    data=json.loads(json.dumps(state));why=reason()
    data.update(reason=why,target=target,digits=digits,token=None if why else nonce,trace=list(trace),diag=settings.get('diagnostics') is True,live=session_live(),data_fresh=data_is_fresh())
    data['z']={k:data['z'].get(k,{}) for k in state['seen']}
   return self.reply(data)
  if self.path=='/diagnostics' and self.headers.get('X-Panel')=='1':
   with lock:data=diagnostic_info()
   return self.reply(data,download=True)
  self.reply({},404)
if __name__=='__main__':
 if not re.fullmatch('[A-Za-z0-9_-]{32,128}',key):raise SystemExit('Ustaw bridge_key: 32–128 losowych znaków A-Z a-z 0-9 _ -')
 print('DSC Direct | Host mostka:',socket.gethostname(),flush=True)
 os.umask(0o077)
 if os.getuid()==0:
  Path('/data/dsc').mkdir(exist_ok=True);os.chown('/data/dsc',65534,65534);os.setgroups([]);os.setgid(65534);os.setuid(65534)
 bridge=ThreadingHTTPServer(('0.0.0.0',8100),Bridge)
 threading.Thread(target=bridge.serve_forever,daemon=True).start()
 with ThreadingHTTPServer(('0.0.0.0',8099),Web) as server:
  threading.Thread(target=worker,args=(settings,),daemon=True).start()
  server.serve_forever()
