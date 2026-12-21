import sys, tempfile,unittest,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dsc_direct'))
import panel as m
class Device:
 def __init__(self):self.sent=[]
 def sendall(self,b):self.sent.append(b)
class Tests(unittest.TestCase):
 def setUp(self):
  m.target='1';m.digits=4;m.channel=Device();m.received=time.monotonic();m.until=m.blocked=m.deadline=0;m.settings['diagnostics']=True
  m.state.update(p={},z={},seen=[],partitions=[],live=True,events=[],issues={},faults={},sync=[],host='test');m.parse('650','1');m.DB=None
 def request(self,pin='0739',p='1'):return dict(pin=pin,partition=p,token=m.nonce)
 def test_filters(self):
  m.parse('840','8');self.assertNotIn('8',m.state['partitions']);m.parse('849','20');self.assertIn('0x20',m.state['detail']);m.parse('610','064');self.assertNotIn('64',m.state['seen']);m.parse('609','002');self.assertIn('l2_open',m.entities())
 def test_once(self):
  x=self.request();self.assertEqual(m.arm(x.copy())[0],202);self.assertEqual(m.channel.sent,[m.frame('03310739')]);self.assertEqual(m.arm(x)[0],409);self.assertEqual(m.arm(self.request())[0],409);m.observe('500','033');self.assertTrue(m.deadline);m.parse('652','10');m.observe('652','10');self.assertIn('Uzbrojona',m.state['notice']);self.assertNotIn('0739',json.dumps([m.state,list(m.trace),list(m.queue),m.entities()]))
 def test_refusals(self):
  for x in [self.request('123'),self.request('12#4'),self.request(p='2'),self.request('123456')]:self.assertNotEqual(m.arm(x)[0],202)
  for c in ('653','651','652','654','655','656','657'):
   m.parse(c,'1');self.assertEqual(m.arm(self.request())[0],409)
  m.parse('650','1');m.state['live']=False;self.assertEqual(m.arm(self.request())[0],409);m.state['live']=True;m.received-=50;self.assertEqual(m.arm(self.request())[0],409);m.target='0';self.assertTrue(m.reason());self.assertFalse(m.channel.sent)
 def test_six(self):
  m.digits=6;self.assertEqual(m.arm(self.request('012345'))[0],202);self.assertEqual(m.channel.sent,[m.frame('0331012345')])
 def test_storage(self):
  with tempfile.TemporaryDirectory() as t:
   f=Path(t)/'db';m.history(f,'test');m.until=time.monotonic()+10;m.parse('610','003');self.assertTrue(m.state['sync']);m.parse('609','003');m.parse('610','003');m.parse('700','10002');m.DB.close();m.history(f,'test');self.assertEqual([r[3] for r in m.state['events']],['700','610','609']);m.DB.close();m.DB=None
 def test_shared_freshness_boundary(self):
  self.assertTrue(m.session_live());self.assertTrue(m.data_is_fresh(m.received+30))
  self.assertFalse(m.data_is_fresh(m.received+30.001))
  m.received=time.monotonic()-30.1
  self.assertTrue(m.session_live());self.assertFalse(m.data_is_fresh())
  self.assertFalse(m.control_info()['fresh']);self.assertIn('Brak aktualnej sesji',m.reason())
 def test_manual_zone_types(self):
  self.assertEqual(m.zone_type_mapping('1=door;02=MOTION'),{'1':'door','2':'motion'})
  for value in ('0=door','65=motion','1=unknown','1=door;01=motion'):
   with self.assertRaises(ValueError):m.zone_type_mapping(value)
  self.assertEqual(m.parse_zone_types('1=motion'),({'1':'motion'},False))
  self.assertEqual(m.parse_zone_types('1=unknown'),({},True))
 def test_reconnect_count_tracks_authenticated_sessions(self):
  previous=(m.connected_once,m.reconnect_count,m.connection_started)
  try:
   m.connected_once=False;m.reconnect_count=0
   m.record_connected_session(now=10)
   self.assertEqual(m.reconnect_count,0)
   m.record_connected_session(now=20)
   m.record_connected_session(now=30)
   self.assertEqual(m.reconnect_count,2);self.assertEqual(m.connection_started,30)
  finally:
   m.connected_once,m.reconnect_count,m.connection_started=previous
if __name__=='__main__':unittest.main()
