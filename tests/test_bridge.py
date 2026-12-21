import sys,threading,http.client,json,time,secrets
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dsc_direct'))
import panel as m
class Device:
 def __init__(self):self.sent=[]
 def sendall(self,b):self.sent.append(b)
m.key=secrets.token_urlsafe(32);m.channel=Device();m.target='1';m.digits=4;m.received=time.monotonic();m.connection_started=m.received-7;m.reconnect_count=3;m.zone_types={'1':'door'};m.state.update(live=True,zone_types=m.zone_types);m.parse('650','1');m.settings['ha_arming']=False
server=m.ThreadingHTTPServer(('127.0.0.1',0),m.Bridge);threading.Thread(target=server.serve_forever,daemon=True).start()
def request(body=None,auth=True,path='/snapshot',cursor=None):
 c=http.client.HTTPConnection(*server.server_address,timeout=3);h={'Content-Type':'application/json'}
 if auth:h['Authorization']='Bearer '+m.key
 if cursor is not None:h['X-Cursor']=cursor
 if body is None:c.request('GET',path,headers=h)
 else:c.request('POST','/arm',json.dumps(body),h)
 r=c.getresponse();b=r.read();c.close();return r.status,json.loads(b) if r.status==200 else {}
assert not request()[1]['control']['token'];m.settings['ha_arming']=True
snapshot=request()[1]
assert {'api_version','addon_version','data_fresh','last_received','freshness_threshold_seconds','live','items','control','events','actions','boot','seq','zone_types','storage_problem','connection_uptime_seconds','reconnect_count'}<=snapshot.keys()
assert snapshot['api_version']==1 and snapshot['addon_version']=='2.5.0' and snapshot['zone_types']=={'1':'door'}
assert snapshot['live'] and snapshot['data_fresh'] and snapshot['control']['fresh'] and snapshot['freshness_threshold_seconds']==30
assert snapshot['storage_problem'] is False
assert type(snapshot['connection_uptime_seconds']) is int and snapshot['connection_uptime_seconds']>=6
assert type(snapshot['reconnect_count']) is int and snapshot['reconnect_count']==3
info=snapshot['control'];assert info['token'] and info['status']=='disarmed'
diagnostic=request(path='/diagnostics')[1]
assert diagnostic['data_fresh'] and diagnostic['freshness_threshold_seconds']==30
assert '0729' not in json.dumps(diagnostic) and m.key not in json.dumps(diagnostic)
x={'partition':'1','pin':'0729','token':info['token']}
assert request(x,False)[0]==403
assert request(dict(x,partition='2'))[0]==409
assert request(x)[0]==202;assert request(x)[0]==409;assert m.channel.sent==[m.frame('03310729')]
for c,d,status in [('656','1','arming'),('652','10','armed_away'),('652','11','armed_home'),('657','1','pending'),('654','1','triggered'),('655','1','disarmed')]:
 m.parse(c,d);m.observe(c,d);snapshot=request()[1];assert snapshot['control']['status']==status,(c,status,snapshot['control']['status']);assert '0729' not in json.dumps(snapshot)
diagnostic=request(path='/diagnostics')[1]
assert '0729' not in json.dumps(diagnostic) and m.key not in json.dumps(diagnostic)
m.state['storage']='Błąd zapisu historii';assert request()[1]['storage_problem'] is True;m.state['storage']=''
m.state['live']=False;assert not request()[1]['data_fresh'] and not request()[1]['control']['fresh']
assert request()[1]['connection_uptime_seconds']==0
m.state['live']=True;m.received=time.monotonic()-31
stale=request()[1];assert stale['live'] and not stale['data_fresh'] and not stale['control']['fresh']
m.received=time.monotonic()
m.queue.clear()
for i in range(1,502):m.queue.append({'seq':i,'time':'','category':'','message':'','code':''})
m.seq=501
assert request(cursor=m.boot+':0')[1]['events_gap']
assert request(cursor='bad')[1]['events_gap']
server.shutdown();server.server_close();print('bridge passed')
