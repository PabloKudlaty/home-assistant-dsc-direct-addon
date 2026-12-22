import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'dsc_direct'))
import panel as m


class Device:
    def __init__(self):
        self.sent = []

    def sendall(self, b):
        self.sent.append(b)


FLAGS = ('arming', 'disarming', 'keypad', 'bypass', 'chime', 'pgm')


class Tests(unittest.TestCase):
    def setUp(self):
        m.partition_names = {'1': 'Mieszkanie 1', '2': 'Mieszkanie 2'}
        m.zone_partition_config = {'5': '1', '6': '2'}
        m.pgm_outputs = {'1': 'Brama'}
        m.digits = 4
        m.channel = Device()
        m.received = time.monotonic()
        m.until = 0
        m.last_write = 0
        m.controls.clear()
        m.settings['diagnostics'] = True
        for f in FLAGS:
            m.settings['ha_' + f] = True
        m.settings['bypass_code'] = False
        m.state.update(
            p={},
            z={},
            seen=[],
            partitions=[],
            live=True,
            events=[],
            issues={},
            faults={},
            sync=[],
            host='test',
            zone_part={},
            bypassed=[],
            bypass_known=False,
            leds={},
            busy={},
        )
        m.parse('650', '1')
        m.parse('650', '2')
        m.DB = None

    def sent(self):
        return [b[:-4].decode() for b in m.channel.sent]

    def request(self, pin='0739', p='1', **extra):
        return dict(pin=pin, partition=p, token=m.ctl(p)['nonce'], **extra)

    def test_filters(self):
        m.parse('840', '8')
        self.assertNotIn('8', m.state['partitions'])
        m.parse('849', '20')
        self.assertIn('0x20', m.state['detail'])
        m.parse('610', '064')
        self.assertNotIn('64', m.state['seen'])
        m.parse('609', '002')
        self.assertIn('l2_open', m.entities())

    def test_described_partitions_only(self):
        m.parse('650', '3')
        items = m.entities()
        self.assertIn('p1', items)
        self.assertIn('p2', items)
        self.assertNotIn('p3', items)
        self.assertEqual(items['p1'][1], 'Stan')
        self.assertEqual(sorted(m.control_snapshot()['partitions']), ['1', '2'])
        self.assertEqual(m.arm(dict(pin='0739', partition='3', token=m.ctl('3')['nonce']))[0], 409)
        self.assertFalse(m.channel.sent)

    def test_legacy_arm_partition_option(self):
        self.assertEqual(m.partition_options([], 2), {'2': 'Partycja 2'})
        self.assertEqual(m.partition_options([{'partition': 1, 'name': 'Mieszkanie A'}], 2), {'1': 'Mieszkanie A'})
        self.assertEqual(m.partition_options('1=Mieszkanie A'), {'1': 'Mieszkanie A'})
        self.assertEqual(m.partition_options([], 0), {})

    def test_structured_zone_and_partition_options(self):
        zones = [
            {'zone': 1, 'name': 'Drzwi A', 'type': 'door'},
            {'zone': 2, 'name': 'Czujka A', 'type': 'motion'},
            {'zone': 13, 'name': 'Drzwi B', 'type': 'door', 'partition': 2},
            {'zone': 14, 'type': 'motion'},
            {'zone': 20},
        ]
        names, kinds, parts = m.zone_options(zones)
        self.assertEqual(names, {'1': 'Drzwi A', '2': 'Czujka A', '13': 'Drzwi B'})
        self.assertEqual(kinds, {'1': 'door', '2': 'motion', '13': 'door', '14': 'motion'})
        self.assertEqual(parts, {'13': '2'})
        self.assertEqual(
            m.partition_options(
                [
                    {'partition': 1, 'name': 'Mieszkanie A'},
                    {'partition': 2, 'name': 'Mieszkanie B'},
                    {'partition': 3, 'name': 'Mieszkanie C'},
                ]
            ),
            {'1': 'Mieszkanie A', '2': 'Mieszkanie B', '3': 'Mieszkanie C'},
        )
        self.assertEqual(m.numbered_names([{'output': 1, 'name': 'Brama'}], 'output', 4, 'pgm_outputs'), {'1': 'Brama'})
        for bad in (
            [{'zone': 1}, {'zone': 1}],
            [{'zone': 65}],
            [{'zone': '1'}],
            [{'zone': 1, 'type': 'window'}],
            [{'zone': 1, 'partition': 9}],
            [{'zone': 1, 'name': 'x' * 41}],
            {'1': {'name': 'A'}},
        ):
            with self.assertRaises(ValueError):
                m.zone_options(bad)
        for bad in (
            [{'partition': 1, 'name': 'A'}, {'partition': 1, 'name': 'B'}],
            [{'partition': 9, 'name': 'A'}],
            [{'partition': 1}],
        ):
            with self.assertRaises(ValueError):
                m.partition_options(bad)

    def test_once(self):
        x = self.request()
        self.assertEqual(m.arm(x.copy())[0], 202)
        self.assertEqual(self.sent(), ['03310739'])
        self.assertEqual(m.arm(x)[0], 409)
        self.assertEqual(m.arm(self.request())[0], 409)
        self.assertEqual(m.arm(self.request(p='2'))[0], 202)
        self.assertEqual(self.sent()[-1], '03320739')
        m.observe('500', '033')
        self.assertTrue(m.ctl('1')['deadline'])
        m.parse('652', '10')
        m.observe('652', '10')
        self.assertIn('Uzbrojona', m.ctl('1')['notice'])
        self.assertFalse(m.ctl('1')['deadline'])
        self.assertNotIn(
            '0739', json.dumps([m.state, list(m.trace), list(m.queue), m.entities(), m.control_snapshot()])
        )

    def test_refusals(self):
        for x in [
            self.request('123'),
            self.request('12#4'),
            self.request(p='3'),
            self.request('123456'),
            self.request(mode='panic'),
        ]:
            self.assertNotEqual(m.arm(x)[0], 202)
        for c in ('653', '651', '652', '654', '655', '656', '657'):
            m.parse(c, '1')
            self.assertEqual(m.arm(self.request())[0], 409)
        m.parse('650', '1')
        m.state['live'] = False
        self.assertEqual(m.arm(self.request())[0], 409)
        m.state['live'] = True
        m.received -= 50
        self.assertEqual(m.arm(self.request())[0], 409)
        m.received = time.monotonic()
        m.settings['ha_arming'] = False
        self.assertTrue(m.arm_reason('1'))
        self.assertFalse(m.channel.sent)

    def test_six(self):
        m.digits = 6
        self.assertEqual(m.arm(self.request('012345'))[0], 202)
        self.assertEqual(self.sent(), ['0331012345'])

    def test_arm_home_and_night_send_code_once_on_request(self):
        self.assertEqual(m.arm(self.request(mode='home'))[0], 202)
        self.assertEqual(self.sent(), ['0311'])
        m.observe('900', '14')
        self.assertEqual(self.sent(), ['0311', '200073900'])
        self.assertTrue(m.ctl('1')['deadline'])
        m.observe('900', '14')
        self.assertEqual(len(m.channel.sent), 2)
        self.assertEqual(m.arm(self.request(p='2', mode='night'))[0], 202)
        self.assertEqual(self.sent()[-1], '0322')
        m.ctl('2')['pending']['expires'] = time.monotonic() - 1
        m.observe('900', '24')
        self.assertEqual(len(m.channel.sent), 3)
        for c, d, status in [
            ('652', '11', 'armed_home'),
            ('652', '12', 'armed_night'),
            ('652', '13', 'armed_night'),
            ('652', '10', 'armed_away'),
        ]:
            m.parse(c, d)
            self.assertEqual(m.partition_status('1'), status)
        self.assertNotIn('0739', json.dumps([m.state, list(m.queue), m.control_snapshot()]))

    def test_alarm_is_scoped_to_apartment(self):
        m.parse('601', '1005')
        self.assertEqual(m.state['zone_part']['5'], '1')
        self.assertIn('alarm', m.arm_reason('1').lower())
        self.assertEqual(m.arm_reason('2'), '')

    def test_zone_partition_learning(self):
        m.zone_partition_config = {}
        m.parse('601', '2007')
        self.assertEqual(m.zone_partitions(), {'7': '2'})
        m.zone_partition_config = {'7': '1'}
        self.assertEqual(m.zone_partitions()['7'], '1')
        with self.assertRaises(ValueError):
            m.number_mapping('1=9', 64, 8)
        with self.assertRaises(ValueError):
            m.number_mapping('65=1', 64, 8)
        self.assertEqual(m.number_mapping('01=1; 2=02', 64, 8), {'1': '1', '2': '2'})

    def test_keypad_forwards_every_click(self):
        for k in ['1', '2', '3', '4', '*', '#', 'F', 'a', '<']:
            self.assertEqual(m.keypad(dict(partition='2', keys=k))[0], 202)
        self.assertEqual(self.sent(), ['0712' + k for k in '1234*#Fa<'])
        for bad in [
            dict(partition='2', keys='X'),
            dict(partition='2', keys='1234567'),
            dict(partition='2', keys=''),
            dict(partition='2', keys=5),
            dict(partition='2'),
        ]:
            self.assertEqual(m.keypad(bad)[0], 400)
        self.assertEqual(m.keypad(dict(partition='3', keys='1'))[0], 409)
        m.state['live'] = False
        self.assertEqual(m.keypad(dict(partition='1', keys='1'))[0], 409)
        m.state['live'] = True
        m.settings['ha_keypad'] = False
        self.assertEqual(m.keypad(dict(partition='1', keys='1'))[0], 403)
        self.assertNotIn('0712', json.dumps([m.state, list(m.queue)]))

    def test_bypass(self):
        self.assertEqual(m.bypass(dict(partition='1', zone='5', bypass=True))[0], 202)
        self.assertEqual(self.sent(), ['0711*105#'])
        self.assertEqual(m.bypass(dict(partition='1', zone='5', bypass=True))[0], 409)
        m.parse('616', '1000000000000000')
        m.observe('616', '1000000000000000')
        self.assertEqual(m.state['bypassed'], ['5'])
        self.assertIn('potwierdziła', m.ctl('1')['notice'])
        self.assertEqual(m.control_snapshot()['bypassed'], ['5'])
        self.assertEqual(m.bypass(dict(partition='1', zone='5', bypass=True)), (200, 'Bez zmian.'))
        self.assertEqual(m.bypass(dict(partition='1', zone='6', bypass=True))[0], 409)
        self.assertEqual(m.bypass(dict(partition='1', zone='9', bypass=True))[0], 409)
        m.parse('652', '10')
        self.assertEqual(m.bypass(dict(partition='1', zone='5', bypass=False))[0], 409)
        m.parse('650', '2')
        self.assertEqual(m.bypass(dict(partition='2', zone='6', bypass=True))[0], 202)
        self.assertEqual(self.sent()[-1], '0712*106#')
        m.ctl('2')['bypass_wait'] = time.monotonic() - 1
        m.observe('500', '071')
        self.assertIn('Brak potwierdzenia', m.ctl('2')['notice'])

    def test_disarm_during_exit_delay(self):
        def disarm():
            token = m.partition_info('1')['disarm_token']
            m.ctl('1')['disarm_block'] = 0
            return m.disarm(dict(partition='1', token=token or m.ctl('1')['nonce'], pin='0739'))[0]

        self.assertEqual(disarm(), 409)
        self.report('656', '1')
        self.assertEqual(disarm(), 202)
        self.assertEqual(self.sent(), ['04010739'])
        self.report('655', '1')
        self.assertIn('potwierdziła', m.ctl('1')['notice'])

        # EVL4 refuses 040 during the exit delay: the code is typed once, never twice.
        m.channel.sent.clear()
        m.ctl('1')['disarm_block'] = 0
        self.report('656', '1')
        self.assertEqual(disarm(), 202)
        self.report('502', '023')
        self.assertEqual(self.sent(), ['04010739', '07110739'])
        self.assertTrue(m.ctl('1')['disarm_wait'])
        self.report('502', '023')
        self.assertEqual(len(m.channel.sent), 2)
        self.assertIn('Nie potwierdzono', m.ctl('1')['notice'])
        self.assertNotIn('0739', json.dumps([m.state, list(m.trace), list(m.queue), m.control_snapshot()]))

    def test_disarm_code_is_not_typed_outside_exit_delay(self):
        for state, error in ((('652', '10'), '023'), (('656', '1'), '018')):
            with self.subTest(state=state):
                m.channel.sent.clear()
                self.report(*state)
                m.ctl('1')['disarm_block'] = 0
                token = m.partition_info('1')['disarm_token']
                self.assertEqual(m.disarm(dict(partition='1', token=token, pin='0739'))[0], 202)
                self.report('502', error)
                self.assertEqual(len(m.channel.sent), 1)
                self.assertIsNone(m.ctl('1')['disarm_code'])
        # The partition became disarmed before the refusal arrived: typing the code now would arm it.
        m.channel.sent.clear()
        self.report('656', '1')
        m.ctl('1')['disarm_block'] = 0
        token = m.partition_info('1')['disarm_token']
        self.assertEqual(m.disarm(dict(partition='1', token=token, pin='0739'))[0], 202)
        self.report('650', '1')
        self.report('502', '023')
        self.assertEqual(self.sent(), ['04010739'])

    def test_bypass_with_code(self):
        request = dict(partition='1', zone='5', bypass=True)
        # Without the option the panel would take the code digits for zone numbers.
        self.assertEqual(m.bypass(dict(request, pin='0739'))[0], 409)
        m.settings['bypass_code'] = True
        self.assertTrue(m.control_snapshot()['bypass_code'])
        self.assertEqual(m.bypass(dict(request))[0], 409)
        self.assertEqual(m.bypass(dict(request, pin='073'))[0], 400)
        self.assertEqual(self.sent(), [])

        self.assertEqual(m.bypass(dict(request, pin='0739'))[0], 202)
        self.assertEqual(self.sent(), ['0711*10739'])
        # Nothing may be typed into the middle of the sequence.
        self.assertEqual(m.keypad(dict(partition='1', keys='1'))[0], 409)
        self.assertEqual(m.chime(dict(partition='1', enabled=True))[0], 409)
        self.report('500', '000')
        self.assertEqual(len(self.sent()), 1)
        self.report('500', '071')
        self.report('500', '071')
        self.assertEqual(self.sent(), ['0711*10739', '071105#'])
        self.assertEqual(m.keypad(dict(partition='1', keys='1'))[0], 202)
        self.report('616', '1000000000000000')
        self.assertIn('potwierdziła', m.ctl('1')['notice'])
        self.assertNotIn('0739', json.dumps([m.state, list(m.trace), list(m.queue), m.control_snapshot()]))

    def test_bypass_with_six_digit_code(self):
        m.settings['bypass_code'] = True
        m.digits = 6
        self.assertEqual(m.bypass(dict(partition='1', zone='5', bypass=False, pin='012345'))[0], 202)
        self.report('500', '071')
        self.assertEqual(self.sent(), ['0711*10123', '07114505#'])

    def test_bypass_code_sequence_stops_on_error(self):
        m.settings['bypass_code'] = True
        for code, data in (('502', '010'), ('670', '1')):
            with self.subTest(code=code):
                m.channel.sent.clear()
                self.assertEqual(m.bypass(dict(partition='1', zone='5', bypass=True, pin='0739'))[0], 202)
                self.report('670', '2')
                self.assertTrue(m.typing_code())
                self.report(code, data)
                self.report('500', '071')
                self.assertEqual(len(m.channel.sent), 1)
                self.assertIn('odrzuciła', m.ctl('1')['notice'])

    def test_chime(self):
        self.assertEqual(m.chime(dict(partition='1', enabled=True))[0], 202)
        self.assertEqual(self.sent(), ['0711*4'])
        self.assertEqual(m.chime(dict(partition='1', enabled=True))[0], 409)
        m.parse('663', '1')
        self.assertIs(m.ctl('1')['chime'], True)
        self.assertEqual(m.chime(dict(partition='1', enabled=True))[0], 200)
        m.parse('664', '1')
        self.assertIs(m.control_snapshot()['partitions']['1']['chime'], False)

    def test_pgm(self):
        self.assertEqual(m.pgm(dict(partition='1', output='1'))[0], 202)
        self.assertEqual(self.sent(), ['02011'])
        self.assertEqual(m.pgm(dict(partition='1', output='1'))[0], 409)
        self.assertEqual(m.pgm(dict(partition='2', output='2'))[0], 409)
        self.assertEqual(m.pgm(dict(partition='2', output='1', pin='4321'))[0], 202)
        m.observe('900', '2')
        self.assertEqual(self.sent()[-2:], ['02021', '200432100'])
        self.assertNotIn('4321', json.dumps([m.state, list(m.queue), m.control_snapshot()]))

    def test_leds(self):
        self.assertEqual(m.led_info(), {})
        m.parse('510', '03')
        m.parse('511', '02')
        leds = m.led_info()
        self.assertEqual(leds['ready'], 'on')
        self.assertEqual(leds['armed'], 'flash')
        self.assertEqual(leds['fire'], 'off')

    def test_storage(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / 'db'
            m.history(f, 'test')
            m.until = time.monotonic() + 10
            m.parse('610', '003')
            self.assertTrue(m.state['sync'])
            m.parse('609', '003')
            m.parse('610', '003')
            m.parse('700', '10002')
            m.DB.close()
            m.history(f, 'test')
            self.assertEqual([r[3] for r in m.state['events']], ['700', '610', '609'])
            m.DB.close()
            m.DB = None

    def test_shared_freshness_boundary(self):
        self.assertTrue(m.session_live())
        self.assertTrue(m.data_is_fresh(m.received + 30))
        self.assertFalse(m.data_is_fresh(m.received + 30.001))
        m.received = time.monotonic() - 30.1
        self.assertTrue(m.session_live())
        self.assertFalse(m.data_is_fresh())
        self.assertFalse(m.partition_info('1')['fresh'])
        self.assertIn('Brak aktualnej sesji', m.arm_reason('1'))

    def test_manual_zone_types(self):
        self.assertEqual(m.zone_type_mapping('1=door;02=MOTION'), {'1': 'door', '2': 'motion'})
        for value in ('0=door', '65=motion', '1=unknown', '1=door;01=motion'):
            with self.assertRaises(ValueError):
                m.zone_type_mapping(value)
        self.assertEqual(m.parse_zone_types('1=motion'), ({'1': 'motion'}, False))
        self.assertEqual(m.parse_zone_types('1=unknown'), ({}, True))

    def report(self, code, data=''):
        m.parse(code, data)
        m.observe(code, data)

    def test_alarm_keys_start_on_odd_codes(self):
        for start, end, name in (('621', '622', 'pożarowy'), ('623', '624', 'pomocy'), ('625', '626', 'napadowy')):
            with self.subTest(code=start):
                self.report(start)
                self.assertEqual(m.queue[-1]['category'], 'Alarm')
                self.assertIn(name, m.queue[-1]['message'])
                self.assertIs(m.entities()['fault_' + start][0], True)
                self.assertIn('Aktywny alarm', m.arm_reason('1'))
                self.report(end)
                self.assertEqual(m.queue[-1]['category'], 'Powrót')
                self.assertIs(m.entities()['fault_' + start][0], False)
                self.assertEqual(m.arm_reason('1'), '')

    def test_smoke_trouble_and_duress_reports(self):
        for start, end, group in (('631', '632', 'Alarm'), ('802', '803', 'Usterka'), ('829', '830', 'Usterka')):
            self.report(start)
            self.assertEqual((m.queue[-1]['category'], m.entities()['fault_' + start][0]), (group, True))
            self.report(end)
            self.assertIs(m.entities()['fault_' + start][0], False)
        self.report('840', '2')
        self.assertIs(m.entities()['fault_840_2'][0], True)
        self.report('841', '2')
        self.assertIs(m.entities()['fault_840_2'][0], False)
        # 620 has no restore code, so it must not leave a permanently active fault.
        self.report('620', '0000')
        self.assertEqual(m.queue[-1]['category'], 'Alarm')
        self.assertFalse([k for k in m.state['faults'] if k.startswith('620')])

    def test_notices_keep_armed_state(self):
        self.report('652', '10')
        self.report('652', '20')
        for code, data in (('912', '11'), ('660', '1'), ('673', '1'), ('674', '1'), ('680', '')):
            self.report(code, data)
            self.assertEqual([m.partition_status(p) for p in '12'], ['armed_away', 'armed_away'], code)
            self.assertTrue(m.partition_info('1')['disarm_token'], code)
        self.report('912', '11')
        self.assertIn('Brama', m.queue[-1]['message'])
        self.assertEqual((m.queue[-1]['partition'], m.queue[-1]['output']), (1, 1))

    def test_busy_partition_waits_for_next_state(self):
        self.report('673', '1')
        self.assertEqual(m.partition_status('1'), 'disarmed')
        self.assertIn('zajęta', m.arm_reason('1'))
        self.assertFalse(m.partition_info('1')['ready'])
        self.assertEqual(m.bypass(dict(partition='1', zone='5', bypass=True))[0], 409)
        self.assertEqual(m.arm_reason('2'), '')
        self.report('650', '1')
        self.assertEqual(m.arm_reason('1'), '')

    def test_arming_result_ignores_pgm_and_other_partitions(self):
        self.assertEqual(m.arm(self.request())[0], 202)
        for code, data in (('660', '1'), ('659', '2'), ('670', '2')):
            self.report(code, data)
            self.assertTrue(m.ctl('1')['deadline'], code)
        self.report('659', '1')
        self.assertFalse(m.ctl('1')['deadline'])
        self.assertIn('Błąd', m.ctl('1')['notice'])

    def test_chime_corrects_wrong_direction_once(self):
        self.assertEqual(m.chime(dict(partition='1', enabled=True))[0], 202)
        self.report('664', '1')
        self.assertEqual(self.sent(), ['0711*4', '0711*4'])
        self.report('664', '1')
        self.assertEqual(len(m.channel.sent), 2)
        self.report('663', '1')
        self.assertIs(m.ctl('1')['chime'], True)
        # With a known state one toggle is always enough.
        self.assertEqual(m.chime(dict(partition='1', enabled=False))[0], 202)
        self.report('663', '1')
        self.assertEqual(len(m.channel.sent), 3)

    def session(self, *lines, login=b'5051'):
        """Run read_session against a local EVL4 simulator; returns (result, commands received)."""
        received = []
        server = socket.create_server(('127.0.0.1', 0))

        def serve():
            with server, server.accept()[0] as client:
                client.settimeout(3)
                client.sendall(m.frame('5053'))
                received.append(client.recv(99))
                if login is None:
                    return
                client.sendall(m.frame(login.decode()))
                if login != b'5051':
                    return
                received.append(client.recv(99))
                for line in lines:
                    client.sendall(line)
                    time.sleep(0.05)
                client.settimeout(1.5)
                try:
                    received.append(client.recv(99))
                except OSError:
                    pass

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        m.resync_until = 0
        try:
            result = m.read_session(m.generation, '127.0.0.1', server.getsockname()[1], 'user')
        finally:
            m.until = m.resync_until = 0
            m.state['live'] = False
        thread.join(5)
        return result, [line[:-4].decode() for line in received]

    def test_damaged_frame_keeps_session_and_requests_states(self):
        result, received = self.session(b'6501FF\r\n', m.frame('65210'))
        self.assertEqual(result, 'lost')
        self.assertEqual(received, ['005user', '001', '001'])
        self.assertEqual(m.partition_status('1'), 'armed_away')
        self.assertIn('zamknięte', m.state['status'])

    def test_connection_problems_are_retried(self):
        result, _ = self.session(*[b'6501FF\r\n'] * m.BAD_FRAME_LIMIT)
        self.assertEqual(result, 'lost')
        self.assertIn('Nieprawidłowe ramki', m.state['status'])
        for login, expected in ((None, 'retry'), (b'5052', 'retry'), (b'5050', 'stop')):
            with self.subTest(login=login):
                self.assertEqual(self.session(login=login)[0], expected)

    def test_dockerfile_sources_exist(self):
        folder = Path(m.__file__).parent
        copied = [
            line.split()[1:-1] for line in (folder / 'Dockerfile').read_text().splitlines() if line.startswith('COPY')
        ]
        self.assertTrue(copied)
        for name in sum(copied, []):
            self.assertTrue((folder / name).is_file(), name)

    def test_reconnect_count_tracks_authenticated_sessions(self):
        previous = (m.connected_once, m.reconnect_count, m.connection_started)
        try:
            m.connected_once = False
            m.reconnect_count = 0
            m.record_connected_session(now=10)
            self.assertEqual(m.reconnect_count, 0)
            m.record_connected_session(now=20)
            m.record_connected_session(now=30)
            self.assertEqual(m.reconnect_count, 2)
            self.assertEqual(m.connection_started, 30)
        finally:
            m.connected_once, m.reconnect_count, m.connection_started = previous


if __name__ == '__main__':
    unittest.main()
