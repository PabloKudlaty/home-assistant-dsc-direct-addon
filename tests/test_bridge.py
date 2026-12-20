import sys,threading,http.client,json,time,secrets
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dsc_direct'))
import panel as m
class Device:
 def __init__(self):self.sent=[]
 def sendall(self,b):self.sent.append(b)
m.key=secrets.token_urlsafe(32);m.channel=Device();m.target='1';m.digits=4;m.received=time.monotonic();m.state['live']=True;m.parse('650','1');m.settings['ha_arming']=False
server=m.ThreadingHTTPServer(('127.0.0.1',0),m.Bridge);threading.Thread(target=server.serve_forever,daemon=True).start()
def request(body=None,auth=True):
 c=http.client.HTTPConnection(*server.server_address,timeout=3);h={'Content-Type':'application/json'}
 if auth:h['Authorization']='Bearer '+m.key
 if body is None:c.request('GET','/snapshot',headers=h)
 else:c.request('POST','/arm',json.dumps(body),h)
 r=c.getresponse();b=r.read();c.close();return r.status,json.loads(b) if r.status==200 else {}
assert not request()[1]['control']['token'];m.settings['ha_arming']=True
info=request()[1]['control'];assert info['token'] and info['status']=='disarmed'
x={'partition':'1','pin':'0729','token':info['token']}
assert request(x,False)[0]==403
assert request(dict(x,partition='2'))[0]==409
assert request(x)[0]==202;assert request(x)[0]==409;assert m.channel.sent==[m.frame('03310729')]
for c,d,status in [('656','1','arming'),('652','10','armed_away'),('652','11','armed_home'),('657','1','pending'),('654','1','triggered'),('655','1','disarmed')]:
 m.parse(c,d);m.observe(c,d);snapshot=request()[1];assert snapshot['control']['status']==status,(c,status,snapshot['control']['status']);assert '0729' not in json.dumps(snapshot)
m.state['live']=False;assert not request()[1]['control']['fresh'];server.shutdown();server.server_close();print('bridge passed')
