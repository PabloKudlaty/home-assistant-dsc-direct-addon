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
if __name__=='__main__':unittest.main()
