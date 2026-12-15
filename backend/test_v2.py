import tempfile, unittest, math, datetime, time
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
import v2
class V2Test(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=v2.DB;v2.DB=Path(self.tmp.name)/'test.db'
        self.rows=[]
        for i in range(100):
            p=10+i*.04+math.sin(i/8)*.15
            self.rows.append({'time':str(datetime.date(2025,1,1)+datetime.timedelta(days=i)), 'open':p,'close':p,'high':p*1.01,'low':p*.99,'volume':100+i})
        app=FastAPI();v2.install(app,lambda c:self.rows,lambda:{'rows':[{'code':'000001.SZ','name':'示例'}]});self.c=TestClient(app)
    def tearDown(self):
        self.c.close();v2.DB=self.old;self.tmp.cleanup()
    def test_db_screen(self):
        self.assertEqual(self.c.post('/api/v2/directory').json()['count'],1)
        self.assertEqual(self.c.get('/api/v2/directory?q=000001').json()['total'],1)
        self.assertEqual(self.c.post('/api/v2/update',json={'codes':['000001.SZ']}).status_code,200)
        for i in range(100):
            d=self.c.get('/api/v2/database').json()
            if not d['job']['running']:break
            time.sleep(.03)
        self.assertFalse(d['job']['running']);self.assertEqual(d['rows'][0]['count'],100)
        r=self.c.post('/api/v2/screen',json={'rules':[{'field':'ret20','op':'>=','value':0}]}).json();self.assertEqual(r['coverage'],1);self.assertTrue(r['rows'][0]['matched'])
        self.assertEqual(self.c.post('/api/v2/update',json={'codes':['bad']}).status_code,400)
    def test_multi(self):
        for c in ['000001.SZ','600519.SH']:v2.store(c,self.rows)
        rules=[{'field':'ret20','op':'>=','value':0}];data={'codes':['000001.SZ','600519.SH'],'rules':rules,'start':'2025-01-01','end':'2025-04-10','fee_bp':10}
        r=self.c.post('/api/v2/multi',json=data);self.assertEqual(r.status_code,200,r.text);d=r.json();self.assertEqual(len(d['stocks']),2);self.assertAlmostEqual(d['metrics']['totalReturn'],d['stocks'][0]['totalReturn']);self.assertGreaterEqual(d['metrics']['maxDrawdown'],0)
    def test_journal(self):
        d={'code':'000001.SZ','date':'2025-01-01','buy':10,'sell':11,'shares':100,'fees':5};self.assertEqual(self.c.post('/api/v2/journal',json=d).status_code,200);r=self.c.get('/api/v2/journal').json()['rows'];self.assertEqual(r[0]['buy'],10);self.c.delete('/api/v2/journal/'+str(r[0]['id']));self.assertEqual(self.c.get('/api/v2/journal').json()['rows'],[])
    def test_replace(self):
        v2.store('000001.SZ',self.rows);v2.store('000001.SZ',self.rows[-50:]);self.assertEqual(len(v2.read_bars('000001.SZ')),50)
if __name__=='__main__':unittest.main()
