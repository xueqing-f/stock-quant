import unittest,tempfile,datetime
from unittest.mock import patch,MagicMock
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
import datafeed,v2
class FeedTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=v2.DB;self.cfg=datafeed.CONFIG
        v2.DB=Path(self.tmp.name)/'test.db';datafeed.CONFIG=Path(self.tmp.name)/'feed.json'
    def tearDown(self):v2.DB=self.db;datafeed.CONFIG=self.cfg;self.tmp.cleanup()
    def test_modes(self):
        self.assertEqual(datafeed.mode(),'auto');datafeed.set_mode('direct');self.assertEqual(datafeed.mode(),'direct')
        with self.assertRaises(ValueError):datafeed.set_mode('bad')
    def test_retry(self):
        a,b=MagicMock(),MagicMock();a.__enter__.return_value=a;b.__enter__.return_value=b
        a.get.side_effect=datafeed.requests.exceptions.ProxyError('failed');b.get.return_value.json.return_value={'data':{'code':'000001'}}
        with patch('datafeed.requests.Session',side_effect=[a,b]):
            d,route=datafeed.get_json('https://example.com',{});self.assertEqual(d['code'],'000001');self.assertFalse(a.trust_env);self.assertTrue(b.trust_env)
    def test_candle_and_source(self):
        with patch('datafeed.get_json',return_value=({'code':'000001','klines':['2025-01-01,10,11,12,9,100','2025-01-02,10,11,9,8,100']},'直接连接')):
            r=datafeed.east_history('000001.SZ','daily','qfq');self.assertEqual(len(r),1);self.assertEqual(r[0]['volume'],100);self.assertIn('直接连接',r[0]['source'])
    def test_sina_fallback(self):
        with patch('datafeed.east_history',side_effect=RuntimeError('failed')),patch('datafeed.sina_history',return_value=[{'time':'2025-01-01'}]):
            self.assertEqual(datafeed.fetch_history('000001.SZ','daily','qfq')[0]['time'],'2025-01-01')
    def test_cache_isolation(self):
        r=[datafeed.candle('2025-01-01',10,11,12,9,100,'测试')]
        v2.chart_store('000001.SZ','daily','qfq',r);self.assertEqual(v2.chart_read('000001.SZ','daily','qfq'),r)
        self.assertEqual(v2.chart_read('000001.SZ','daily',''),[]);self.assertEqual(v2.chart_read('000001.SZ','weekly','qfq'),[])
    def test_missing_history_conflict(self):
        app=FastAPI();v2.install(app,lambda c:[],lambda:{'rows':[]})
        with TestClient(app) as c:
            r=c.post('/api/v2/multi',json={'codes':['000001.SZ'],'rules':[{'field':'ret20','op':'>=','value':0}],'start':'2025-01-01','end':'2025-02-01'})
            self.assertEqual(r.status_code,409);self.assertIn('000001.SZ',r.json()['detail'])
    def test_valuation(self):
        with patch('datafeed.get_json',return_value=({'f57':'000001','f58':'测试','f43':10.2,'f162':8.1,'f167':0.8},'直接连接')):
            r=datafeed.valuation('000001.SZ');self.assertEqual(r['pe'],8.1);self.assertEqual(r['pb'],.8)
if __name__=='__main__':unittest.main()
