"""Bounded HTTP requests, local proxy preferences and verified candle shape."""
import json, math, os, subprocess, sys, threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

CONFIG=Path(__file__).parent/'data'/'feed-config.json'
LOCK=threading.Lock()
MODES=('auto','direct','system')
def mode():
    try:
        m=json.loads(CONFIG.read_text())['mode']; return m if m in MODES else 'auto'
    except (OSError,ValueError,KeyError,TypeError): return 'auto'
def set_mode(m):
    if m not in MODES: raise ValueError('代理模式无效')
    with LOCK:
        CONFIG.parent.mkdir(parents=True,exist_ok=True)
        tmp=CONFIG.with_suffix('.tmp');tmp.write_text(json.dumps({'mode':m}));os.replace(tmp,CONFIG)
def china_now(): return datetime.now(timezone(timedelta(hours=8)))
def secid(code): return ('1' if code.endswith('.SH') else '0')+'.'+code[:6]
def get_json(url,params):
    m=mode(); routes=[False,True] if m=='auto' else [m=='system']; errors=[]
    for trust in routes:
        try:
            with requests.Session() as s:
                s.trust_env=trust
                r=s.get(url,params=params,headers={'User-Agent':'Mozilla/5.0','Referer':'https://quote.eastmoney.com/'},timeout=(4,8));r.raise_for_status();d=r.json()
                if not isinstance(d,dict) or not isinstance(d.get('data'),dict):raise ValueError('供应方返回空数据')
                return d['data'], '系统网络' if trust else '直接连接'
        except (requests.RequestException,ValueError) as e:errors.append(type(e).__name__)
    raise RuntimeError('东方财富连接失败（'+ ' / '.join(errors)+'）')
def candle(t,o,c,h,l,v,source):
    try:
        o,c,h,l=map(float,(o,c,h,l));v=float(v)
        if not all(math.isfinite(x) and x>0 for x in (o,c,h,l)) or l>min(o,c) or h<max(o,c) or h<l:return None
        return dict(time=str(t),open=o,close=c,high=h,low=l,volume=v if math.isfinite(v) and v>=0 else None,source=source)
    except (ValueError,TypeError):return None
def normalize(rows):
    rows=sorted({r['time']:r for r in rows if r}.values(),key=lambda r:r['time'])
    if not rows: raise ValueError('没有有效K线')
    return rows

def east_history(code,period,adjust):
    now=china_now();start=now-timedelta(days=1100 if period in ('daily','weekly','monthly') else 30)
    p={'secid':secid(code),'klt':{'daily':101,'weekly':102,'monthly':103}.get(period,period),'fqt':{'':0,'qfq':1,'hfq':2}[adjust], 'beg':start.strftime('%Y%m%d'),'end':now.strftime('%Y%m%d'),'fields1':'f1,f2,f3,f4,f5,f6','fields2':'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61','ut':'7eea3edcaed734bea9cbfc24409ed989'}
    d,route=get_json('https://push2his.eastmoney.com/api/qt/stock/kline/get',p)
    if str(d.get('code'))!=code[:6]:raise ValueError('返回证券代码不匹配')
    rows=[]
    for x in d.get('klines') or []:
        a=x.split(',')
        if len(a)>=6:rows.append(candle(*a[:6],source='东方财富 / '+route))
    return normalize(rows)

# Isolate the optional AKShare fallback in a child process: no global proxy mutation,
# no unbounded wait in FastAPI, no changes to the user's network configuration.
def sina_history(code,adjust):
    if not code.endswith(('.SH','.SZ')):raise ValueError('备用源暂仅支持沪深股票')
    now=china_now();start=now-timedelta(days=1100)
    script='''import akshare as ak,sys,json\nsymbol,start,end,adjust=sys.argv[1:]\ndf=ak.stock_zh_a_daily(symbol=symbol,start_date=start,end_date=end,adjust=adjust)\nprint(df[['date','open','close','high','low','volume']].to_json(orient='records',date_format='iso'))'''
    env=os.environ.copy()
    if mode()=='direct':
        for k in list(env):
            if k.lower() in ('http_proxy','https_proxy','all_proxy','no_proxy'):env.pop(k,None)
        env['NO_PROXY']='*'
    p=subprocess.run([sys.executable,'-c',script,code[-2:].lower()+code[:6],start.strftime('%Y%m%d'),now.strftime('%Y%m%d'),adjust],env=env,capture_output=True,text=True,timeout=18,check=True)
    data=json.loads(p.stdout.strip().splitlines()[-1]);rows=[]
    for r in data:
        v=r['volume'];rows.append(candle(str(r['date'])[:10],r['open'],r['close'],r['high'],r['low'],float(v)/100 if v is not None else float('nan'),source='AKShare / 新浪财经'))
    return normalize(rows)
def fetch_history(code,period,adjust):
    try:return east_history(code,period,adjust)
    except Exception as e:
        print('Eastmoney history:',type(e).__name__,str(e)[:150],flush=True)
        if period=='daily':
            try:return sina_history(code,adjust)
            except Exception as alt:print('Sina history:',type(alt).__name__,flush=True)
        raise RuntimeError('历史行情暂不可用，请检查数据管理中的网络模式或使用本地缓存') from e

def valuation(code):
    d,route=get_json('https://push2.eastmoney.com/api/qt/stock/get',{'secid':secid(code),'fields':'f57,f58,f43,f162,f167','fltt':2})
    if str(d.get('f57'))!=code[:6]:raise ValueError('返回证券代码不匹配')
    def val(k):
        try:x=float(d[k]);return x if math.isfinite(x) else None
        except (ValueError,TypeError,KeyError):return None
    return {'code':code[:6],'name':str(d.get('f58','')),'price':val('f43'),'pe':val('f162'),'pb':val('f167'),'source':'东方财富单股快照 / '+route,'time':china_now().isoformat(timespec='seconds')}
