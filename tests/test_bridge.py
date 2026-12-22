import sys, threading, http.client, json, re, time, secrets
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'dsc_direct'))
import panel as m

version = re.search(
    r"^version: '(.+)'$", Path(m.__file__).with_name('config.yaml').read_text(encoding='utf-8'), re.MULTILINE
).group(1)


class Device:
    def __init__(self):
        self.sent = []

    def sendall(self, b):
        self.sent.append(b)


m.key = secrets.token_urlsafe(32)
m.channel = Device()
m.partition_names = {'1': 'Mieszkanie 1', '2': 'Mieszkanie 2'}
m.zone_partition_config = {'5': '2'}
m.pgm_outputs = {'1': 'Brama'}
m.digits = 4
m.received = time.monotonic()
m.connection_started = m.received - 7
m.reconnect_count = 3
m.zone_types = {'1': 'door'}
m.state.update(live=True, zone_types=m.zone_types)
m.parse('650', '1')
m.parse('650', '2')
for f in m.FEATURES:
    m.settings['ha_' + f] = False
server = m.ThreadingHTTPServer(('127.0.0.1', 0), m.Bridge)
threading.Thread(target=server.serve_forever, daemon=True).start()


def request(body=None, auth=True, path='/snapshot', cursor=None):
    c = http.client.HTTPConnection(*server.server_address, timeout=3)
    h = {'Content-Type': 'application/json'}
    if auth:
        h['Authorization'] = 'Bearer ' + m.key
    if cursor is not None:
        h['X-Cursor'] = cursor
    if body is None:
        c.request('GET', path, headers=h)
    else:
        c.request('POST', path, json.dumps(body), h)
    r = c.getresponse()
    b = r.read()
    c.close()
    return r.status, json.loads(b) if b else {}


def sent():
    return [b[:-4].decode() for b in m.channel.sent]


snapshot = request()[1]
assert not snapshot['partitions']['1']['arm_token'] and not any(snapshot['features'].values())
for path in ('/arm', '/disarm', '/keypad', '/bypass', '/chime', '/pgm'):
    assert request({'partition': '1'}, path=path)[0] == 403, path
for f in m.FEATURES:
    m.settings['ha_' + f] = True
snapshot = request()[1]
assert {
    'api_version',
    'addon_version',
    'data_fresh',
    'last_received',
    'freshness_threshold_seconds',
    'live',
    'items',
    'partitions',
    'features',
    'digits',
    'zone_partitions',
    'bypassed',
    'pgm_outputs',
    'keypad_leds',
    'events',
    'actions',
    'boot',
    'seq',
    'zone_types',
    'storage_problem',
    'connection_uptime_seconds',
    'reconnect_count',
} <= snapshot.keys()
assert 'control' not in snapshot
assert snapshot['api_version'] == 2 and snapshot['addon_version'] == version and snapshot['zone_types'] == {'1': 'door'}
assert (
    snapshot['live']
    and snapshot['data_fresh']
    and snapshot['freshness_threshold_seconds'] == 30
    and snapshot['digits'] == 4
)
assert sorted(snapshot['partitions']) == ['1', '2'] and snapshot['partitions']['2']['name'] == 'Mieszkanie 2'
assert (
    snapshot['zone_partitions'] == {'5': '2'}
    and snapshot['bypassed'] is None
    and snapshot['pgm_outputs'] == {'1': 'Brama'}
)
assert all(snapshot['features'].values())
assert snapshot['storage_problem'] is False
assert type(snapshot['connection_uptime_seconds']) is int and snapshot['connection_uptime_seconds'] >= 6
assert type(snapshot['reconnect_count']) is int and snapshot['reconnect_count'] == 3
info = snapshot['partitions']['1']
assert info['arm_token'] and info['status'] == 'disarmed' and info['ready']
diagnostic = request(path='/diagnostics')[1]
assert (
    diagnostic['data_fresh']
    and diagnostic['freshness_threshold_seconds'] == 30
    and diagnostic['described_partitions'] == ['1', '2']
)
x = {'partition': '1', 'pin': '0729', 'token': info['arm_token']}
assert request(x, False, path='/arm')[0] == 403
assert request(dict(x, partition='2'), path='/arm')[0] == 409
assert request(dict(x, partition='3'), path='/arm')[0] == 409
assert request(x, path='/arm')[0] == 202
assert request(x, path='/arm')[0] == 409
assert sent() == ['03310729']
for c, d, status in [
    ('656', '1', 'arming'),
    ('652', '10', 'armed_away'),
    ('652', '11', 'armed_home'),
    ('652', '12', 'armed_night'),
    ('657', '1', 'pending'),
    ('654', '1', 'triggered'),
    ('655', '1', 'disarmed'),
]:
    m.parse(c, d)
    m.observe(c, d)
    snapshot = request()[1]
    assert snapshot['partitions']['1']['status'] == status, (c, status, snapshot['partitions']['1']['status'])
    assert '0729' not in json.dumps(snapshot)
assert snapshot['partitions']['2']['status'] == 'disarmed'
y = {'partition': '2', 'pin': '0729', 'token': snapshot['partitions']['2']['arm_token'], 'mode': 'home'}
assert request(y, path='/arm')[0] == 202 and sent()[-1] == '0312'
m.observe('900', '2')
assert sent()[-1] == '200072900'
assert request({'partition': '2', 'keys': '7'}, path='/keypad')[0] == 202 and sent()[-1] == '07127'
assert request({'partition': '2', 'keys': 'Z'}, path='/keypad')[0] == 400
assert request({'partition': '1', 'zone': '5', 'bypass': True}, path='/bypass')[0] == 409
assert request({'partition': '1', 'enabled': True}, path='/chime')[0] == 202 and sent()[-1] == '0711*4'
assert request({'partition': '1', 'output': '1'}, path='/pgm')[0] == 202 and sent()[-1] == '02011'
m.parse('510', '81')
assert request()[1]['keypad_leds']['ready'] == 'on'
diagnostic = request(path='/diagnostics')[1]
assert '0729' not in json.dumps(diagnostic) and m.key not in json.dumps(diagnostic)
m.state['storage'] = 'Błąd zapisu historii'
assert request()[1]['storage_problem'] is True
m.state['storage'] = ''
m.state['live'] = False
assert not request()[1]['data_fresh'] and not request()[1]['partitions']['1']['fresh']
assert request()[1]['connection_uptime_seconds'] == 0
m.state['live'] = True
m.received = time.monotonic() - 31
stale = request()[1]
assert stale['live'] and not stale['data_fresh'] and not stale['partitions']['1']['fresh']
m.received = time.monotonic()
m.queue.clear()
for i in range(1, 502):
    m.queue.append({'seq': i, 'time': '', 'category': '', 'message': '', 'code': ''})
m.seq = 501
assert request(cursor=m.boot + ':0')[1]['events_gap']
assert request(cursor='bad')[1]['events_gap']
server.shutdown()
server.server_close()
print('bridge passed')
