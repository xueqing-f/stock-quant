"""Pure research functions, no network or trading side effects."""
import math

def mean(x): return sum(x)/len(x) if x else None

def sd(x):
    m=mean(x)
    return math.sqrt(sum((v-m)**2 for v in x)/(len(x)-1)) if len(x)>1 else None

def factors(rows):
    c=[r['close'] for r in rows]; v=[r['volume'] for r in rows]
    def ret(n): return (c[-1]/c[-n-1]-1)*100 if len(c)>n else None
    def ma(n): return mean(c[-n:]) if len(c)>=n else None
    returns=[b/a-1 for a,b in zip(c,c[1:])][-20:]
    base=mean(v[-21:-1]) if len(v)>=21 and all(x is not None for x in v[-21:]) else None
    m=ma(20); rsi=None
    if len(c)>14:
        changes=[b-a for a,b in zip(c,c[1:])]; u=mean([max(x,0) for x in changes[:14]]); d=mean([max(-x,0) for x in changes[:14]])
        for x in changes[14:]: u=(13*u+max(x,0))/14; d=(13*d+max(-x,0))/14
        rsi=100*u/(u+d) if u+d else 50
    return {'close':c[-1],'ret5':ret(5),'ret20':ret(20),'ret60':ret(60),'ma20gap':(c[-1]/m-1)*100 if m else None,'rsi14':rsi,'vol20':sd(returns)*math.sqrt(252)*100 if len(returns)==20 else None,'volumeRatio':v[-1]/base if base and v[-1] is not None else None}

def match(f, rules, relation):
    if not rules:return False
    tests=[]
    for r in rules:
        x=f.get(r['field']); y=r['value']; tests.append(x is not None and (x>=y if r['op']=='>=' else x<=y))
    return all(tests) if relation=='AND' else any(tests)

def metrics(curve):
    vals=[r['equity'] for r in curve]; peak=vals[0]; dd=0
    for v in vals: peak=max(peak,v); dd=min(dd,v/peak-1)
    ret=[b/a-1 for a,b in zip(vals,vals[1:])]; s=sd(ret)
    return {'totalReturn':(vals[-1]/vals[0]-1)*100,'annualReturn':((vals[-1]/vals[0])**(252/len(ret))-1)*100 if ret else None,'maxDrawdown':-dd*100,'sharpe':mean(ret)/s*math.sqrt(252) if s else None,'annualVol':s*math.sqrt(252)*100 if s is not None else None}

def backtest(rows,rules,relation,start,end,fee):
    # Long/flat, signal at close, next session open, proportional friction.
    cash=1.; shares=0.; pending=False; curve=[]; trades=[]
    for i,r in enumerate(rows):
        day=r['time'][:10]
        if day>end:break
        if day>=start:
            if pending and not shares:
                shares=cash/(r['open']*(1+fee));cash=0;trades.append({'time':day,'side':'BUY','price':r['open']})
            elif not pending and shares:
                cash=shares*r['open']*(1-fee);shares=0;trades.append({'time':day,'side':'SELL','price':r['open']})
            curve.append({'time':day,'equity':cash+shares*r['close'],'benchmark':r['close'],'open':r['open'],'close':r['close'],'low':r['low'],'high':r['high']})
        pending=match(factors(rows[:i+1]),rules,relation)
    if len(curve)<2:raise ValueError('回测区间内有效交易日不足')
    base=curve[0]['open'];initial={'time':'初始','equity':1.,'benchmark':1.}
    for r in curve:r['benchmark']/=base
    return {'curve':curve,'trades':trades,'metrics':metrics([initial]+curve),'benchmarkReturn':(curve[-1]['benchmark']-1)*100}

def project(v):
    u=sorted(v,reverse=True); s=0; t=0
    for i,x in enumerate(u,1):
        s+=x
        if x>(s-1)/i:t=(s-1)/i
    return [max(x-t,0) for x in v]

def portfolio(series, method):
    codes=list(series); common=sorted(set.intersection(*(set(x) for x in series.values())))
    if len(common)<61:raise ValueError('至少需要61个共同交易日')
    common=common[-121:]; rr=[[series[c][b]/series[c][a]-1 for a,b in zip(common,common[1:])] for c in codes]; n=len(codes); mu=[mean(x) for x in rr]; T=len(rr[0]); cov=[[sum((a-mu[i])*(b-mu[j]) for a,b in zip(rr[i],rr[j]))/(T-1) for j in range(n)] for i in range(n)]
    w=[1/n]*n
    if method=='inverse':
        w=[1/max(math.sqrt(cov[i][i]),1e-6) for i in range(n)]; s=sum(w);w=[x/s for x in w]
    elif method=='minvar':
        L=max(sum(abs(x) for x in row) for row in cov)
        if L:
            for _ in range(1000):w=project([w[i]-sum(cov[i][j]*w[j] for j in range(n))/L for i in range(n)])
    variance=sum(w[i]*w[j]*cov[i][j] for i in range(n) for j in range(n)); vol=math.sqrt(max(variance,0)); pr=[sum(w[i]*rr[i][t] for i in range(n)) for t in range(T)]; equity=1.;curve=[{'time':common[0],'equity':1.}]
    for day,r in zip(common[1:],pr):equity*=1+r;curve.append({'time':day,'equity':equity})
    return {'weights':[{'code':c,'weight':w[i]*100,'annualVol':math.sqrt(cov[i][i])*math.sqrt(252)*100,'riskContribution':w[i]*sum(cov[i][j]*w[j] for j in range(n))/variance*100 if variance else None} for i,c in enumerate(codes)],'annualVol':vol*math.sqrt(252)*100,'annualMean':sum(w[i]*mu[i] for i in range(n))*252*100,'sample':T,'start':common[0],'end':common[-1],'curve':curve,'metrics':metrics(curve),'correlation':[[cov[i][j]/math.sqrt(cov[i][i]*cov[j][j]) if cov[i][i]*cov[j][j]>0 else None for j in range(n)] for i in range(n)]}
