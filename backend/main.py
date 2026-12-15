from contextlib import asynccontextmanager
import math
import re
from fastapi import FastAPI, HTTPException
from WindPy import w
from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
import importlib.util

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
PAGES_ORIGIN = 'https://xueqing-f.github.io'
ALLOWED_ORIGINS = {PAGES_ORIGIN, 'http://localhost:5173', 'http://127.0.0.1:5173', 'http://localhost:8000', 'http://127.0.0.1:8000'}

@app.middleware('http')
async def protect_local_api(request: Request, call_next):
    origin = request.headers.get('origin')
    if origin and origin not in ALLOWED_ORIGINS:
        return JSONResponse({'detail': 'Origin not allowed'}, status_code=403)
    if request.url.path.startswith('/api/') and request.method != 'OPTIONS':
        if origin == PAGES_ORIGIN and request.headers.get('x-quant-client') != 'pages-v11':
            return JSONResponse({'detail': 'Update the web client'}, status_code=403)
        if request.headers.get('sec-fetch-site') == 'cross-site' and not origin:
            return JSONResponse({'detail': 'Cross-site request blocked'}, status_code=403)
    response = await call_next(request)
    return response

app.add_middleware(CORSMiddleware, allow_origins=list(ALLOWED_ORIGINS), allow_methods=['GET','POST'], allow_headers=['Content-Type','X-Quant-Client'], allow_credentials=False)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost','127.0.0.1'])

@app.get('/api/health')
async def health():
    return {'status':'running','version':'1.1','wind':bool(w.isconnected()),'akshare_installed':importlib.util.find_spec('akshare') is not None}

@app.get('/api/health/history')
def history_health():
    try:
        rows = history_cached('000001.SZ','daily','',int(time.time()//60))
        return {'status':'ok','rows':len(rows),'last':rows[-1]['time']}
    except Exception as exc:
        raise HTTPException(502, 'AKShare history unavailable: '+str(exc)[:200])


@app.get('/')
async def home():
    return {'message': 'Stock Quant Platform', 'status': 'running', 'version': '1.1'}

def clean(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value

def fetch_quotes(codes):
    if not w.isconnected():
        raise HTTPException(503, 'Wind not connected')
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

@lru_cache(maxsize=128)
def history_cached(code, period, adjust, bucket):
    import akshare as ak
    now = datetime.now(timezone(timedelta(hours=8)))
    if period in ('daily', 'weekly', 'monthly'):
        start = now - timedelta(days=1100)
        df = ak.stock_zh_a_hist(symbol=code[:6], period=period, start_date=start.strftime('%Y%m%d'), end_date=now.strftime('%Y%m%d'), adjust=adjust)
        date_col = '日期'
    else:
        start = now - timedelta(days=30)
        df = ak.stock_zh_a_hist_min_em(symbol=code[:6], period=period, start_date=start.strftime('%Y-%m-%d 00:00:00'), end_date=now.strftime('%Y-%m-%d %H:%M:%S'), adjust=adjust)
        date_col = '时间'
    rows = []
    for _, r in df.iterrows():
        try:
            o,c,h,l = [float(r[k]) for k in ('开盘','收盘','最高','最低')]
            if not all(math.isfinite(v) and v>0 for v in (o,c,h,l)) or l>min(o,c) or h<max(o,c):
                continue
            v = float(r['成交量'])
            rows.append(dict(time=str(r[date_col]),open=o,close=c,high=h,low=l,volume=v if math.isfinite(v) and v>=0 else None))
        except (ValueError, TypeError, KeyError):
            continue
    rows = sorted({r['time']:r for r in rows}.values(),key=lambda r:r['time'])
    if not rows:
        raise ValueError('No valid historical candles returned')
    return rows

@app.get('/api/history')
def get_history(code: str, period: str='daily', adjust: str=''):
    code = code.strip().upper()
    if not CODE_PATTERN.fullmatch(code) or period not in ('daily','weekly','monthly','5','15','30','60') or adjust not in ('','qfq','hfq'):
        raise HTTPException(400,'Invalid history parameters')
    try:
        rows = history_cached(code,period,adjust,int(time.time()//60))
    except ImportError as exc:
        raise HTTPException(503,'AKShare is not installed in the backend Python environment') from exc
    except Exception as exc:
        print('History error:',repr(exc),flush=True)
        raise HTTPException(502,'Historical data unavailable: '+str(exc)[:300]) from exc
    return {'code':code,'period':period,'adjust':adjust,'source':'AKShare / Eastmoney','rows':rows}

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
    rows=history_cached(code,'daily','qfq',int(time.time()//300))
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
            h=daily(c); f=factors(h);rows.append({'code':c,'date':h[-1]['time'],**f,'matched':match(f,rules,req.relation),'hits':sum(match(f,[r],'AND') for r in rules)})
        except Exception as e:errors.append({'code':c,'error':str(e)[:180]})
    return {'rows':rows,'errors':errors,'source':'AKShare 前复权日线（不含今日）'}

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
