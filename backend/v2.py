"""Local research database; no trading or external write operations."""
import sqlite3, json, math, re, threading
from pathlib import Path
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from pydantic import BaseModel
from typing import List, Optional
from research import factors, match, metrics
DB=Path(__file__).parent/'data'/'research-v2.db'
LOCK=threading.Lock()
def now(): return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
def connect():
    DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(str(DB),timeout=30); c.row_factory=sqlite3.Row
    c.execute('CREATE TABLE IF NOT EXISTS bars(code TEXT, adjust TEXT, day TEXT, payload TEXT, PRIMARY KEY(code,adjust,day))')
    c.execute('CREATE TABLE IF NOT EXISTS updates(code TEXT, adjust TEXT, updated TEXT, PRIMARY KEY(code,adjust))')
    c.execute('CREATE TABLE IF NOT EXISTS directory(code TEXT PRIMARY KEY,name TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS chart_cache(code TEXT, period TEXT, adjust TEXT, updated TEXT, payload TEXT, PRIMARY KEY(code,period,adjust))')
    c.execute('CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, payload TEXT)')
    return c
from contextlib import contextmanager
@contextmanager
def db():
    c=connect()
    try:
        with c: yield c
    finally:c.close()
def read_bars(code,adjust='qfq'):
    with db() as c:return [json.loads(r[0]) for r in c.execute('SELECT payload FROM bars WHERE code=? AND adjust=? ORDER BY day',(code,adjust))]
def chart_record(code,period,adjust):
    with db() as c:
        r=c.execute('SELECT updated,payload FROM chart_cache WHERE code=? AND period=? AND adjust=?',(code,period,adjust)).fetchone()
        return {'updated':r[0],'rows':json.loads(r[1])} if r else None
def chart_read(code,period,adjust):
    r=chart_record(code,period,adjust)
    return r['rows'] if r else []
def chart_store(code,period,adjust,rows):
    with db() as c:
        old=c.execute('SELECT payload FROM chart_cache WHERE code=? AND period=? AND adjust=?',(code,period,adjust)).fetchone()
        if old:
            prev=json.loads(old[0])
            if prev and (rows[-1]['time']<prev[-1]['time'] or len(rows)<len(prev)*.65):return
        c.execute('INSERT OR REPLACE INTO chart_cache VALUES(?,?,?,?,?)',(code,period,adjust,now(),json.dumps(rows,allow_nan=False)))
def store(code,rows,adjust='qfq'):
    # Replace the entire downloaded window: forward adjustment can revise history.
    today=now()[:10]; rows=[r for r in rows if r['time'][:10]<today]
    if not rows:raise ValueError('没有已收盘日线')
    with db() as c:
        old=c.execute('SELECT MAX(day) FROM bars WHERE code=? AND adjust=?',(code,adjust)).fetchone()[0]
        if old and rows[-1]['time'][:10]<old:raise ValueError('新数据末日早于原缓存，保留原缓存')
        c.execute('DELETE FROM bars WHERE code=? AND adjust=?',(code,adjust))
        c.executemany('INSERT INTO bars VALUES(?,?,?,?)',[(code,adjust,r['time'][:10],json.dumps(r,allow_nan=False)) for r in rows]);c.execute('INSERT OR REPLACE INTO updates VALUES(?,?,?)',(code,adjust,now()))
    return rows
class Codes(BaseModel):
    codes: List[str]
class Screen(BaseModel):
    rules: List[dict]
    relation: str='AND'
    codes: Optional[List[str]]=None
class Multi(Screen):
    start:str
    end:str
    fee_bp:float=10
class Entry(BaseModel):
    code:str
    date:str
    buy:float
    sell:float
    shares:int
    fees:float=0
    note:str=''
def validate(codes,limit=6000):
    out=list(dict.fromkeys(x.strip().upper() for x in codes));
    if not out or len(out)>limit or any(not re.fullmatch(r'\d{6}\.(SH|SZ|BJ)',x) for x in out):raise HTTPException(400,'证券代码无效或数量超限')
    return out
def rules_ok(rules,relation):
    if relation not in ('AND','OR') or not 1<=len(rules)<=20:raise HTTPException(400,'规则无效')
    for r in rules:
        if r.get('field') not in ('close','ret5','ret20','ret60','ma20gap','rsi14','vol20','volumeRatio') or r.get('op') not in ('>=','<=') or not isinstance(r.get('value'),(int,float)) or not math.isfinite(r['value']):raise HTTPException(400,'规则字段或阈值无效')
def multi_test(hist,rules,relation,start,end,fee):
    # Equal initial sleeves, no cross-sleeve rebalancing, common trading dates only.
    from research import backtest
    results={c:backtest(h,rules,relation,start,end,fee) for c,h in hist.items()}
    maps={c:{r['time']:r for r in v['curve']} for c,v in results.items()}
    dates=sorted(set.intersection(*(set(m) for m in maps.values())))
    if len(dates)<2:raise ValueError('共同交易日不足')
    curve=[{'time':'初始','equity':1.,'benchmark':1.}]+[{'time':d,'equity':sum(m[d]['equity'] for m in maps.values())/len(maps),'benchmark':sum(m[d]['benchmark'] for m in maps.values())/len(maps)} for d in dates]
    return {'curve':curve,'metrics':metrics(curve),'benchmarkReturn':(curve[-1]['benchmark']-1)*100,'stocks':[{'code':c,**v['metrics'],'trades':len(v['trades']),'start':v['curve'][0]['time'],'end':v['curve'][-1]['time']} for c,v in results.items()],'actualStart':dates[0],'actualEnd':dates[-1]}
def install(app,download,directory):
    state={'running':False,'total':0,'done':0,'errors':[],'current':'','cancel':False}
    @app.get('/api/v2/database')
    def database():
        with db() as c:
            rows=[dict(r) for r in c.execute("SELECT b.code,COUNT(*) AS count,MIN(day) AS start,MAX(day) AS end,u.updated,COALESCE(d.name,b.code) AS name,(SELECT payload FROM bars last WHERE last.code=b.code AND last.adjust=b.adjust ORDER BY day DESC LIMIT 1) AS last_payload FROM bars b LEFT JOIN updates u ON u.code=b.code AND u.adjust=b.adjust LEFT JOIN directory d ON d.code=b.code WHERE b.adjust='qfq' GROUP BY b.code ORDER BY b.code")]; total=c.execute('SELECT COUNT(*) FROM directory').fetchone()[0]
        for row in rows:row['source']=json.loads(row.pop('last_payload') or '{}').get('source','旧版缓存')
        return {'rows':rows,'directoryCount':total,'job':dict(state),'source':'多数据源前复权日线 · 本地 SQLite'}
    @app.post('/api/v2/directory')
    def load_directory():
        rows=directory()['rows']
        with db() as c:
            c.execute('DELETE FROM directory');c.executemany('INSERT INTO directory VALUES(?,?)',[(r['code'],r['name']) for r in rows])
        return {'count':len(rows)}
    @app.get('/api/v2/directory')
    def get_directory(q:str='',limit:int=100,offset:int=0):
        with db() as c:
            args=('%'+q+'%','%'+q+'%');rows=[dict(r) for r in c.execute('SELECT * FROM directory WHERE code LIKE ? OR name LIKE ? ORDER BY code LIMIT ? OFFSET ?',(*args,max(1,min(limit,6000)),max(0,offset)))];total=c.execute('SELECT COUNT(*) FROM directory WHERE code LIKE ? OR name LIKE ?',args).fetchone()[0]
        return {'rows':rows,'total':total}
    @app.post('/api/v2/update')
    def update(req:Codes):
        codes=validate(req.codes)
        with LOCK:
            if state['running']:raise HTTPException(409,'已有更新任务')
            state.update(running=True,total=len(codes),done=0,errors=[],current='',cancel=False)
        def work():
            import time
            try:
                for code in codes:
                    if state['cancel']:break
                    state['current']=code
                    try:store(code,download(code),'qfq')
                    except Exception as e:state['errors'].append({'code':code,'error':str(e)[:180]})
                    state['done']+=1;time.sleep(.35)
            finally:state.update(running=False,current='')
        threading.Thread(target=work,daemon=True).start();return {'started':True}
    @app.post('/api/v2/cancel')
    def cancel():state['cancel']=True;return {'requested':True}
    @app.post('/api/v2/screen')
    def screen(req:Screen):
        rules_ok(req.rules,req.relation)
        with db() as c: avail=[r[0] for r in c.execute("SELECT DISTINCT code FROM bars WHERE adjust='qfq'")]
        codes=validate(req.codes) if req.codes is not None else avail;out=[];errors=[]
        with db() as c:names={r[0]:r[1] for r in c.execute('SELECT * FROM directory')}
        for code in codes:
            h=read_bars(code)
            if not h:errors.append({'code':code,'error':'本地未缓存'});continue
            f=factors(h);out.append({'code':code,'name':names.get(code,code),'date':h[-1]['time'],'source':h[-1].get('source','旧版缓存'),**f,'matched':match(f,req.rules,req.relation),'hits':sum(match(f,[r],'AND') for r in req.rules)})
        out.sort(key=lambda r:(r['matched'],r['hits'],r['ret20'] if r['ret20'] is not None else -math.inf),reverse=True)
        return {'rows':out,'errors':errors,'coverage':len(out)}
    @app.post('/api/v2/multi')
    def multi(req:Multi):
        rules_ok(req.rules,req.relation);codes=validate(req.codes or [],50)
        try:
            datetime.strptime(req.start,'%Y-%m-%d');datetime.strptime(req.end,'%Y-%m-%d')
            if req.start>=req.end or not 0<=req.fee_bp<=1000:raise ValueError('日期或费用无效')
            hist={c:read_bars(c) for c in codes}
            missing=[c for c,h in hist.items() if not h or sum(req.start<=r['time'][:10]<=req.end for r in h)<2]
            if missing:raise HTTPException(409,'以下股票缺少回测区间日线，请先在数据管理中更新：'+ '、'.join(missing))
            return multi_test(hist,req.rules,req.relation,req.start,req.end,req.fee_bp/10000)
        except ValueError as e:raise HTTPException(422,str(e))
    @app.get('/api/v2/market')
    def market():
        import akshare as ak
        try:
            df=ak.stock_zh_a_spot_em(); rows=[]
            for _,r in df.iterrows():
                def val(k):
                    try:x=float(r[k]);return x if math.isfinite(x) else None
                    except (ValueError,TypeError,KeyError):return None
                rows.append({'code':str(r['代码']),'name':str(r['名称']),'price':val('最新价'),'change':val('涨跌幅'),'amount':val('成交额'),'pe':val('市盈率-动态'),'pb':val('市净率')})
            if not rows:raise ValueError('行情为空')
            changes=[r['change'] for r in rows if r['change'] is not None];return {'rows':rows,'up':sum(x>0 for x in changes),'down':sum(x<0 for x in changes),'flat':sum(x==0 for x in changes),'missing':len(rows)-len(changes),'amount':sum(r['amount'] or 0 for r in rows),'time':now(),'source':'AKShare 东方财富全市场快照；涨跌幅较昨收'}
        except Exception as e:raise HTTPException(502,str(e)[:200])
    @app.get('/api/v2/industry')
    def industry():
        import akshare as ak
        try:
            df=ak.stock_board_industry_name_em();out=[]
            for _,r in df.iterrows():
                def n(k):
                    try:x=float(r[k]);return x if math.isfinite(x) else None
                    except (ValueError,TypeError,KeyError):return None
                out.append({'name':str(r['板块名称']),'change':n('涨跌幅'),'up':n('上涨家数'),'down':n('下跌家数')})
            return {'rows':out,'time':now()}
        except Exception as e:raise HTTPException(502,str(e)[:200])
    @app.get('/api/v2/fundamental')
    def fundamental(code:str):
        code=validate([code],1)[0]
        try:
            import akshare as ak
            df=ak.stock_financial_abstract(symbol=code[:6])
            # Keep vendor labels and reporting dates; no inferred units or report publication dates.
            dates=sorted([str(x) for x in df.columns if re.fullmatch(r'\d{8}',str(x))],reverse=True)[:8]
            if not dates or '指标' not in df.columns:raise ValueError('财务摘要字段与当前版本不匹配')
            out=[]
            for _,r in df.iterrows():
                values=[]
                for d in dates:
                    x=r[d]; text=str(x)
                    values.append(None if text.lower() in ('nan','none','nat','<na>','--') else text)
                out.append({'group':str(r.get('选项','')),'name':str(r['指标']),'values':values})
            return {'dates':dates,'rows':out,'source':'AKShare / 新浪财经财务摘要，保留来源指标名称与值，未做单位转换'}
        except Exception as e:raise HTTPException(502,'财务摘要不可用：'+str(e)[:180])
    @app.get('/api/v2/index')
    def index():
        import akshare as ak
        result=[]; errors=[]
        for code,name in [('sh000001','上证指数'),('sz399001','深证成指'),('sh000300','沪深300'),('sz399006','创业板指')]:
            try:
                df=ak.stock_zh_index_daily_em(symbol=code)
                rows=[]
                for _,r in df.tail(121).iterrows():
                    x=float(r['close'])
                    if math.isfinite(x) and x>0:rows.append({'date':str(r['date'])[:10],'close':x})
                if len(rows)<2:raise ValueError('指数数据不足')
                result.append({'code':code,'name':name,'rows':rows})
            except Exception as e:errors.append({'code':code,'error':str(e)[:160]})
        return {'rows':result,'errors':errors,'source':'AKShare / 东方财富指数日线，末日可能尚未收盘'}
    @app.get('/api/v2/journal')
    def journal():
        with db() as c:return {'rows':[{'id':r[0],**json.loads(r[1])} for r in c.execute('SELECT * FROM journal ORDER BY id DESC')]}
    @app.post('/api/v2/journal')
    def add(req:Entry):
        validate([req.code]);
        try:datetime.strptime(req.date,'%Y-%m-%d')
        except ValueError:raise HTTPException(400,'日期无效')
        if req.shares<=0 or not all(math.isfinite(v) for v in (req.buy,req.sell,req.fees)) or min(req.buy,req.sell)<=0 or req.fees<0:raise HTTPException(400,'价格、数量或费用无效')
        with db() as c:c.execute('INSERT INTO journal(payload) VALUES(?)',(req.json(),))
        return {'saved':True}
    @app.delete('/api/v2/journal/{id}')
    def delete(id:int):
        with db() as c:c.execute('DELETE FROM journal WHERE id=?',(id,))
        return {'deleted':True}
