import unittest, math, datetime
from research import factors, match, backtest, portfolio
class TestResearch(unittest.TestCase):
    def setUp(self):
        self.rows=[]
        for i in range(180):
            c=10+i*.02+math.sin(i/7)*.3
            self.rows.append(dict(time=str(datetime.date(2025,1,1)+datetime.timedelta(days=i)),open=c*.999,close=c,high=c*1.01,low=c*.99,volume=100+i))
    def test_factors(self):
        self.assertIsNone(factors(self.rows[:5])['ret20'])
        self.assertAlmostEqual(factors(self.rows)['ret20'],100*(self.rows[-1]['close']/self.rows[-21]['close']-1))
        self.assertFalse(match({'ret20':None},[{'field':'ret20','op':'>=','value':0}],'AND'))
    def test_backtest(self):
        rule=[dict(field='ret20',op='>=',value=-100)]
        r=backtest(self.rows,rule,'AND','2025-01-01','2025-06-29',.001)
        self.assertEqual(r['trades'][0]['time'],self.rows[21]['time'])
        self.assertEqual(r['trades'][0]['price'],self.rows[21]['open'])
        self.assertGreaterEqual(r['metrics']['maxDrawdown'],0)
    def test_portfolio(self):
        data={'a':{r['time']:r['close'] for r in self.rows},'b':{r['time']:10+i*.01+math.sin(i/9)*.5 for i,r in enumerate(self.rows)}}
        for method in ['equal','inverse','minvar']:
            p=portfolio(data,method); self.assertAlmostEqual(sum(x['weight'] for x in p['weights']),100);self.assertTrue(all(x['weight']>=0 for x in p['weights']))
if __name__=='__main__': unittest.main()
