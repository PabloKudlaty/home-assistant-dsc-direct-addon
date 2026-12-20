import ipaddress,json,socket,threading,time,re
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from datetime import datetime
SUPERVISOR='172.30.32.2'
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
aliases=mapping(settings.get('aliases'),9999);labels=mapping(settings.get('labels'),64)
state.update(bridge_host=socket.gethostname(),actions={},labels=labels,seen=[],faults={},partitions=[])
boot=secrets.token_hex(10);seq=0;queue=deque(maxlen=500)
def event(group,msg,code='—',**attrs):
 global seq
 seq+=1;t=stamp();state['events'].insert(0,[t,group,msg,code]);del state['events'][500:]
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
 group='System';msg=other.get(c,'Nierozpoznane zdarzenie DSC · kod '+c);n=int(c);a={}
 if c in zones:
  if not re.fullmatch('[1-8][0-9]{3}' if n<=604 else '[0-9]{3}',d) or not 1<=int(d[-3:])<=64:return event('System','Niepoprawny numer linii w raporcie DSC',c)
  i=str(int(d[-3:]));field,group,msg=zones[c];z=state['z'].setdefault(i,{});z[field]=bool(n%2);a={'zone':int(i),'field':field,'active':z[field]}
  if n!=610 or i in labels or i in state['seen']:
   if i not in state['seen']:state['seen'].append(i);save()
  msg+=' · L'+i.zfill(2)+(' · '+labels[i] if i in labels else '')
  if len(d)==4:a['partition']=int(d[0]);msg+=' · P'+d[0]
 elif c in parts or c=='702':
  if not re.fullmatch('[1-8][0-9]*',d):return event('System','Brak poprawnego numeru partycji',c)
  p=d[0];a['partition']=int(p);group='Alarm' if c=='654' else 'Partycja';v=parts.get(c,other.get(c))
  if n in (700,701,750,751):
   action='arm' if n<750 else 'disarm';uid=int(d[1:]) if n in (700,750) and len(d)==5 and int(d[1:]) else None
   if n in (750,751):state['p'][p]='Rozbrojona'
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
  names=['gotowość','czuwanie','pamięć alarmu','blokada linii','usterka','programowanie','pożar','podświetlenie'] if c!='849' else ['wymagany serwis','brak zasilania sieciowego','linia telefoniczna','błąd łączności','awaria linii','sabotaż','słaba bateria urządzenia','utrata czasu']
  msg+=': '+(', '.join(v for i,v in enumerate(names) if int(d,16)&(1<<i)) or 'brak aktywnych wskazań')
 elif c=='502' and re.fullmatch('[0-9]{3}',d):msg+=' · numer błędu '+d
 elif c=='616' and re.fullmatch('[0-9a-fA-F]{16}',d):
  bits=int.from_bytes(bytes.fromhex(d),'little');msg+=': '+(', '.join('L'+str(i+1) for i in range(64) if bits>>i&1) or 'brak')
 if 'partition' in a and str(a['partition']) not in state['partitions']:state['partitions'].append(str(a['partition']))
 event(group,msg,c,**a)
class Bridge(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
  if not key or len(key)<32 or not secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+key).encode()):return self.send_error(403)
  if self.path!='/snapshot':return self.send_error(404)
  cursor=self.headers.get('X-Cursor','');old,_,num=cursor.partition(':');after=int(num) if old==boot and re.fullmatch('[0-9]{1,16}',num) else 0
  with lock:
   b=json.dumps(dict(boot=boot,seq=seq,live=state['live'],items=entities(),events=[x for x in queue if x['seq']>after],actions=state['actions'])).encode()
  self.send_response(200);self.send_header('Cache-Control','no-store');self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
cache=Path('/data/dsc/detected.json')
def restore(host):
 try:
  old=json.loads(cache.read_text())
  if old['host']==host:state['seen']=[str(i) for i in range(1,65) if str(i) in old['lines']]
 except (OSError,ValueError,TypeError,KeyError):pass
 for i in labels:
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
 sent=online=False
 try:
  with socket.create_connection((host,port),timeout=7) as sock:
   sock.settimeout(1);buf=b'';sent=online=False;start=last=poll=time.monotonic()
   while g==generation:
    now=time.monotonic()
    if not online and now-start>10:raise TimeoutError
    if online and now-last>48:raise TimeoutError
    if online and now-poll>20:sock.sendall(frame('000'));poll=now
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
       if c=='505' and d=='3' and not sent:sent=True;sock.sendall(frame('005'+password));password=''
       elif c=='505' and d=='1' and sent:
        online=True;sock.sendall(frame('001'));state.update(status='Połączono',live=True);event('System','Połączono • pobieranie stanów')
       elif c=='505':raise PermissionError
       else:continue
      else:parse(c,d)
      state['last']=stamp()
 except Exception as e:
  with lock:
   if g!=generation:return
   if sent and not online or isinstance(e,PermissionError):
    msg='EVL4 odrzucił logowanie lub go nie potwierdził. Sprawdź lokalne hasło i zrestartuj aplikację.';result='stop'
   elif isinstance(e,ValueError):msg='Nieprawidłowa ramka. Sprawdź tryb DSC TPI i uruchom aplikację ponownie.';result='stop'
   else:msg='Brak połączenia z EVL4. Sprawdź sieć i dostępność portu TPI.';result='lost' if online else 'retry'
   state.update(live=False,status=msg);event('System',msg);print(msg,flush=True);return result
class Web(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def reply(self,obj,code=200):
  page=isinstance(obj,bytes);b=obj if page else json.dumps(obj).encode();self.send_response(code);self.send_header('Content-Type',('text/html' if page else 'application/json')+'; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'self'; form-action 'none'; base-uri 'none'");self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def valid(self):return self.client_address[0]==SUPERVISOR
 def do_GET(self):
  if not self.valid():return self.reply({},403)
  if self.path=='/':return self.reply(Path(__file__).with_name('DSC.html').read_bytes())
  if self.path=='/state' and self.headers.get('X-Panel')=='1':
   with lock:data=json.loads(json.dumps(state))
   return self.reply(data)
  self.reply({},404)
if __name__=='__main__':
 if not re.fullmatch('[A-Za-z0-9_-]{32,128}',key):raise SystemExit('Ustaw bridge_key: 32–128 losowych znaków A-Z a-z 0-9 _ -')
 print('DSC Direct | Host mostka:',socket.gethostname(),flush=True)
 if os.getuid()==0:
  Path('/data/dsc').mkdir(exist_ok=True);os.chown('/data/dsc',65534,65534);os.setgroups([]);os.setgid(65534);os.setuid(65534)
 bridge=ThreadingHTTPServer(('0.0.0.0',8100),Bridge)
 threading.Thread(target=bridge.serve_forever,daemon=True).start()
 with ThreadingHTTPServer(('0.0.0.0',8099),Web) as server:
  threading.Thread(target=worker,args=(settings,),daemon=True).start()
  server.serve_forever()
