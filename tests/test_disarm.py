import sys, threading, http.client, json, time, secrets
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'dsc_direct'))
import panel as m


class Device:
    def __init__(self):
        self.sent = []

    def sendall(self, b):
        self.sent.append(b)


m.key = secrets.token_urlsafe(32)
m.channel = Device()
m.partition_names = {'1': 'Mieszkanie 1', '2': 'Mieszkanie 2'}
m.digits = 4
m.received = time.monotonic()
m.state['live'] = True
m.parse('650', '1')
m.parse('650', '2')
m.settings['ha_disarming'] = False
server = m.ThreadingHTTPServer(('127.0.0.1', 0), m.Bridge)
threading.Thread(target=server.serve_forever, daemon=True).start()


def request(body=None, auth=True):
    c = http.client.HTTPConnection(*server.server_address, timeout=3)
    h = {'Content-Type': 'application/json'}
    if auth:
        h['Authorization'] = 'Bearer ' + m.key
    if body is None:
        c.request('GET', '/snapshot', headers=h)
    else:
        c.request('POST', '/disarm', json.dumps(body), h)
    r = c.getresponse()
    b = r.read()
    c.close()
    return r.status, json.loads(b) if r.status == 200 else {}


def status(c, d):
    m.parse(c, d)
    m.observe(c, d)


def info(p='1'):
    return request()[1]['partitions'][p]


status('652', '11')
assert not info()['disarm_token']
m.settings['ha_disarming'] = True
x = {'partition': '1', 'pin': '0679', 'token': info()['disarm_token']}
assert x['token'] and request(x, False)[0] == 403
assert request(dict(x, partition='2'))[0] == 409
assert request(dict(x, partition='3'))[0] == 409
assert request(dict(x, pin='123'))[0] == 400
status('654', '1')
assert request(x)[0] == 409
status('652', '10')
assert request(x)[0] == 409
status('657', '1')
x['token'] = info()['disarm_token']
assert request(x)[0] == 202
assert request(x)[0] == 409 and m.channel.sent == [m.frame('04010679')]
status('500', '040')
assert info()['status'] == 'pending' and m.ctl('1')['disarm_wait']
status('655', '2')
assert m.ctl('1')['disarm_wait']
status('655', '1')
assert info()['status'] == 'disarmed' and not m.ctl('1')['disarm_wait']
assert '0679' not in json.dumps([request()[1], m.state])
assert not info()['disarm_token']
status('652', '23')
assert info('2')['status'] == 'armed_night'
y = {'partition': '2', 'pin': '0679', 'token': info('2')['disarm_token']}
assert request(y)[0] == 202 and m.channel.sent[-1] == m.frame('04020679')
m.ctl('1')['disarm_block'] = 0
m.digits = 6
status('652', '10')
x.update(pin='014798', token=info()['disarm_token'])
assert request(x)[0] == 202
status('670', '1')
assert info()['status'] == 'armed_away' and not info()['disarm_token']
assert len(m.channel.sent) == 3
m.state['live'] = False
assert not info()['disarm_token']
server.shutdown()
server.server_close()
print('disarm OK')
