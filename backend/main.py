from contextlib import asynccontextmanager
import math
import re
from fastapi import FastAPI, HTTPException
from WindPy import w

FIELDS = 'rt_latest,rt_open,rt_high,rt_low,rt_vol'
MAX_CODES = 50  # Application limit, not a verified Wind quota.
CODE_PATTERN = re.compile(r'^[0-9]{6}\.(SH|SZ|BJ)$')

@asynccontextmanager
async def lifespan(app):
    print('Connecting to Wind...', flush=True)
    result = w.start()
    print(result, flush=True)
    print('Wind connected:', w.isconnected(), flush=True)
    try:
        yield
    finally:
        if w.isconnected():
            w.stop()

app = FastAPI(title='Stock Quant API', lifespan=lifespan)

@app.get('/')
async def home():
    return {'message': 'Stock Quant Platform', 'status': 'running', 'version': '2.1'}

def clean(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value

def fetch_quotes(codes):
    if not w.isconnected():
        raise HTTPException(503, 'Wind 尚未连接，请确认 Wind 客户端已登录后刷新。')
    print('Fetching:', ','.join(codes), flush=True)
    try:
        data = w.wsq(','.join(codes), FIELDS)
    except Exception as exc:
        print('Wind request failed:', repr(exc), flush=True)
        raise HTTPException(502, 'Wind request failed') from exc
    if data.ErrorCode != 0:
        raise HTTPException(502, f'Wind ErrorCode={data.ErrorCode}')
    returned = {str(code).upper(): i for i, code in enumerate(data.Codes or [])}
    fields = {str(field).lower(): row for field, row in zip(data.Fields or [], data.Data or [])}
    timestamp = str(data.Times[0]) if data.Times else None
    rows = []
    for code in codes:
        idx = returned.get(code)
        quote = {}
        for field in FIELDS.split(','):
            values = fields.get(field)
            quote[field] = clean(values[idx]) if idx is not None and values is not None and idx < len(values) else None
        rows.append({'code': code, 'quote': quote, 'time': timestamp})
    return rows

@app.get('/api/quotes')
async def get_quotes(codes: str):
    items = list(dict.fromkeys(c.strip().upper() for c in codes.split(',') if c.strip()))
    if not items or len(items) > MAX_CODES or any(not CODE_PATTERN.fullmatch(c) for c in items):
        raise HTTPException(400, 'Use 1–50 A-share codes such as 000001.SZ')
    return {'rows': fetch_quotes(items)}

@app.get('/api/quote')
async def get_quote(code: str = '000001.SZ'):
    code = code.strip().upper()
    if not CODE_PATTERN.fullmatch(code):
        raise HTTPException(400, 'Invalid stock code')
    return fetch_quotes([code])[0]

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import time

from datafeed import fetch_history, mode, set_mode, valuation
from v2 import read_bars, store, chart_read, chart_record, chart_store

def fresh_history(code,period,adjust):
    rows=fetch_history(code,period,adjust)
    prev=chart_read(code,period,adjust) or (read_bars(code,adjust) if period=='daily' else [])
    if prev and (rows[-1]['time']<prev[-1]['time'] or len(rows)<len(prev)*.65):raise ValueError('新行情覆盖明显不足，保留原缓存')
    chart_store(code,period,adjust,rows)
    if period=='daily':
        try:store(code,rows,adjust)
        except ValueError as exc:print('Cache retained:',str(exc),flush=True)
    return rows

@lru_cache(maxsize=128)
def history_cached(code,period,adjust,bucket):
    return fresh_history(code,period,adjust)

def get_history_result(code,period,adjust,force=False):
    try:
        if not force:
            rec=chart_record(code,period,adjust)
            ttl=300 if period in ('daily','weekly','monthly') else 60
            if rec and rec['rows'] and 0<=(datetime.now(timezone.utc)-datetime.fromisoformat(rec['updated'])).total_seconds()<ttl:
                rows=rec['rows'];return rows,False,'近期本地缓存 / '+rows[-1].get('source','历史行情')
        rows=fresh_history(code,period,adjust) if force else history_cached(code,period,adjust,int(time.time()//60))
        return rows,False,rows[-1].get('source','历史行情')
    except Exception as exc:
        print('History error:',type(exc).__name__,str(exc)[:180],flush=True)
        rows=chart_read(code,period,adjust) or (read_bars(code,adjust) if period=='daily' else [])
        if rows:return rows,True,'本地缓存 / '+rows[-1].get('source','原有历史数据')
        raise HTTPException(502,'历史行情暂不可用，且没有对应周期及复权方式的缓存。请检查数据管理中的网络模式。') from exc

@app.get('/api/history')
def get_history(code: str, period: str='daily', adjust: str='', refresh: bool=False):
    code=code.strip().upper()
    if not CODE_PATTERN.fullmatch(code) or period not in ('daily','weekly','monthly','5','15','30','60') or adjust not in ('','qfq','hfq'):
        raise HTTPException(400,'历史行情参数无效')
    rows,stale,source=get_history_result(code,period,adjust,refresh)
    return {'code':code,'period':period,'adjust':adjust,'source':source,'stale':stale,'rows':rows}

@app.get('/api/v2/feed')
def feed():return {'mode':mode()}

@app.post('/api/v2/feed')
def change_feed(mode_name: str):
    try:set_mode(mode_name)
    except ValueError as exc:raise HTTPException(400,str(exc))
    history_cached.cache_clear()
    return {'mode':mode()}

@app.get('/api/v2/valuation')
def single_valuation(code:str):
    code=code.strip().upper()
    if not CODE_PATTERN.fullmatch(code):raise HTTPException(400,'证券代码无效')
    try:return valuation(code)
    except Exception as exc:raise HTTPException(502,'单股估值暂不可用，可手动输入研究参数。') from exc

from pydantic import BaseModel
from typing import List
from research import factors, match, backtest, portfolio

class Rule(BaseModel):
    field: str
    op: str
    value: float
class Scan(BaseModel):
    codes: List[str]
    rules: List[Rule]
    relation: str='AND'
class Test(BaseModel):
    code: str
    rules: List[Rule]
    relation: str='AND'
    start: str
    end: str
    fee_bp: float=10
class Portfolio(BaseModel):
    codes: List[str]
    method: str='minvar'

def valid_codes(codes,limit):
    codes=list(dict.fromkeys(c.strip().upper() for c in codes))
    if not codes or len(codes)>limit or any(not CODE_PATTERN.fullmatch(c) for c in codes):raise HTTPException(400,f'请输入1–{limit}只有效证券代码')
    return codes

def valid_rules(rules,relation):
    if relation not in ('AND','OR') or not 1<=len(rules)<=20 or any(r.field not in ('close','ret5','ret20','ret60','ma20gap','rsi14','vol20','volumeRatio') or r.op not in ('>=','<=') or not math.isfinite(r.value) for r in rules):raise HTTPException(400,'策略条件无效')
    return [dict(field=r.field,op=r.op,value=r.value) for r in rules]

def daily(code):
    rows,_,_=get_history_result(code,'daily','qfq')
    # Conservatively exclude current calendar day; no incomplete daily bars in research.
    today=datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d')
    return [r for r in rows if r['time'][:10]<today]

@app.get('/api/universe')
def universe():
    try:
        import akshare as ak
        df=ak.stock_info_a_code_name()
        out=[]
        for _,r in df.iterrows():
            c=str(r['code']).zfill(6); suffix='SH' if c.startswith('6') else 'SZ' if c.startswith(('0','3')) else 'BJ' if c.startswith(('4','8','9')) else ''
            if suffix:out.append({'code':c+'.'+suffix,'name':str(r['name'])})
        if not out:raise ValueError('股票清单为空')
        return {'rows':out,'source':'AKShare 当前股票清单（非历史成分）'}
    except Exception as e:raise HTTPException(502,'股票清单不可用：'+str(e)[:200])

@app.post('/api/scan')
def scan(req: Scan):
    codes=valid_codes(req.codes,50);rules=valid_rules(req.rules,req.relation);rows=[];errors=[]
    for c in codes:
        try:
            h=daily(c); f=factors(h);rows.append({'code':c,'date':h[-1]['time'],'source':h[-1].get('source','旧版缓存'),**f,'matched':match(f,rules,req.relation),'hits':sum(match(f,[r],'AND') for r in rules)})
        except Exception as e:errors.append({'code':c,'error':str(e)[:180]})
    return {'rows':rows,'errors':errors,'source':'前复权日线（不含今日，可能使用本地缓存；以数据日期为准）'}

@app.post('/api/backtest')
def test(req: Test):
    code=valid_codes([req.code],1)[0];rules=valid_rules(req.rules,req.relation)
    try:
        datetime.strptime(req.start,'%Y-%m-%d');datetime.strptime(req.end,'%Y-%m-%d')
        if req.start>=req.end or not 0<=req.fee_bp<=1000:raise ValueError('日期或成本无效')
        return backtest(daily(code),rules,req.relation,req.start,req.end,req.fee_bp/10000)
    except Exception as e:raise HTTPException(422,str(e)[:250])

@app.post('/api/portfolio')
def optimize(req: Portfolio):
    codes=valid_codes(req.codes,20)
    if req.method not in ('equal','inverse','minvar'):raise HTTPException(400,'无效方法')
    try:return portfolio({c:{r['time'][:10]:r['close'] for r in daily(c)} for c in codes},req.method)
    except Exception as e:raise HTTPException(422,str(e)[:250])

# V2 research extensions. Existing quote/history/research routes retained.
from v2 import install as install_v2
install_v2(app, lambda code: fresh_history(code,'daily','qfq'), universe)
