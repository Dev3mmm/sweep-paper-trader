"""Paper trader: liquidity sweep + CISD + FVG. Run hourly. Ledger: paper_ledger.csv"""
import os,json,time,urllib.request,datetime as dt
import numpy as np,pandas as pd,yfinance as yf
os.chdir(os.path.dirname(os.path.abspath(__file__)))
N=5;SW_WIN=15;ENTRY_WIN=20;MAXHOLD=60;COST=0.0003;RR=2.0;BARS=1500
MARKETS=[(a,tf) for a in("BTC","GOLD","NQ") for tf in("5m","15m","30m","1h","4h")]  # all combos; NQ had no edge in backtest
def get(asset,tf):
    df=_get(asset,tf)
    if tf=="4h" and df.index.to_series().diff().median()<pd.Timedelta(hours=3):
        df=df.resample("4h").agg({"open":"first","high":"max","low":"min","close":"last"}).dropna()
    return df
def _get(asset,tf):
    if asset=="BTC":
        iv=tf
        d=None
        for host in("api.binance.com","data-api.binance.vision"):  # first is geo-blocked on US runners
            try:d=json.loads(urllib.request.urlopen(f"https://{host}/api/v3/klines?symbol=BTCUSDT&interval={iv}&limit={BARS}",timeout=20).read());break
            except Exception:pass
        if d is None:
            df=yf.download("BTC-USD",period="59d" if tf in("5m","15m","30m") else "200d",interval="60m" if tf in("1h","4h") else tf,progress=False,auto_adjust=False)
            df.columns=[c[0].lower() for c in df.columns];df=df[["open","high","low","close"]].dropna()
            df.index=df.index.tz_convert("UTC").tz_localize(None)
            return df.iloc[:-1]
        df=pd.DataFrame(d).iloc[:,:5];df.columns=["t","open","high","low","close"]
        df.index=pd.to_datetime(df.t,unit="ms");df=df.drop(columns="t").astype(float)
    else:
        tk={"GOLD":"GC=F","NQ":"NQ=F"}[asset];iv="60m" if tf in("1h","4h") else tf
        df=yf.download(tk,period="59d" if tf in("5m","15m","30m") else "200d",interval="60m" if tf in("1h","4h") else tf,progress=False,auto_adjust=False)
        df.columns=[c[0].lower() for c in df.columns];df=df[["open","high","low","close"]].dropna()
        df.index=df.index.tz_convert("UTC").tz_localize(None)
    return df.iloc[:-1]  # drop forming bar
def scan(o,h,l,c,idx,sign):
    n=len(c);out=[];pl=np.zeros(n,bool)
    for i in range(N,n-N):
        if l[i]==l[i-N:i+N+1].min():pl[i]=True
    piv=np.where(pl)[0];pp=0;last=None;swept=-1;sw_t=-1;sw_low=0;busy=-1;t=0
    while t<n:
        while pp<len(piv) and piv[pp]+N<=t:last=piv[pp];pp+=1
        if t<=busy:t+=1;continue
        if last is not None and last!=swept and l[t]<l[last] and t>last+N-1:
            swept=last;sw_t=t;sw_low=l[t]
        if sw_t>=0 and t-sw_t<=SW_WIN:
            sw_low=min(sw_low,l[t])
            if c[t]>o[t] and t>sw_t:
                j=t-1
                while j>=0 and c[j]>=o[j]:j-=1
                if j>=sw_t-3 and j>=0:
                    s=j
                    while s-1>=0 and c[s-1]<o[s-1]:s-=1
                    if c[t]>o[s]:
                        fvg=None
                        for i in range(t,max(sw_t,2)-1,-1):
                            if l[i]>h[i-2]:fvg=(h[i-2],l[i]);break
                        if fvg:
                            ent=fvg[1];stop=sw_low;risk=ent-stop
                            if risk>0:
                                tgt=ent+RR*risk;fill=-1
                                for k in range(t+1,min(n,t+1+ENTRY_WIN)):
                                    if l[k]<stop:break
                                    if l[k]<=ent:fill=k;break
                                if fill>0:
                                    res=None;k=fill
                                    for k in range(fill,min(n,fill+MAXHOLD)):
                                        if l[k]<=stop:res=-1.0;break
                                        if k>fill and h[k]>=tgt:res=RR;break
                                    status="closed"
                                    if res is None:
                                        if fill+MAXHOLD>n:status="open";k=n-1
                                        else:k=fill+MAXHOLD-1
                                        res=(c[k]-ent)/risk
                                    res-=COST*ent/risk
                                    out.append(dict(fill_time=str(idx[fill]),side="long" if sign>0 else "short",
                                        entry=sign*ent,stop=sign*stop,target=sign*tgt,status=status,R=round(res,3)))
                                    busy=k
                        sw_t=-1
        t+=1
    return out
def main():
    state=json.load(open("state.json")) if os.path.exists("state.json") else {"start":str(dt.datetime.now(dt.UTC).replace(tzinfo=None))}
    json.dump(state,open("state.json","w"))
    start=pd.Timestamp(state["start"])
    led=pd.read_csv("paper_ledger.csv") if os.path.exists("paper_ledger.csv") and os.path.getsize("paper_ledger.csv")>5 else pd.DataFrame()
    rows=[]
    for a,tf in MARKETS:
        try:df=get(a,tf)
        except Exception as e:print(a,tf,"fetch fail",e);continue
        o,h,l,c=[df[x].values for x in("open","high","low","close")]
        tr=scan(o,h,l,c,df.index,1)+scan(-o,-l,-h,-c,df.index,-1)
        for t in tr:
            if pd.Timestamp(t["fill_time"])>=start:rows.append(dict(market=a,tf=tf,**t))
    new=pd.DataFrame(rows)
    if len(led):
        key=["market","tf","fill_time","side"]
        keep=led[led.status=="closed"]
        upd=new[~new.set_index(key).index.isin(keep.set_index(key).index)] if len(new) else new
        led=pd.concat([keep,upd]).sort_values("fill_time")
    else:led=new
    if len(led):led.to_csv("paper_ledger.csv",index=False)
    print(f"paper start {start} UTC | now {dt.datetime.now(dt.UTC).replace(tzinfo=None):%Y-%m-%d %H:%M}")
    if not len(led):page(led,start);print("no trades yet");return
    cl=led[led.status=="closed"]
    for (m,tf),g in led.groupby(["market","tf"]):
        c_=g[g.status=="closed"]
        w=(c_.R>0).mean()*100 if len(c_) else 0
        print(f"{m:5s}{tf:4s} closed={len(c_):3d} open={(g.status=='open').sum()} win={w:3.0f}% totalR={c_.R.sum():+.2f}")
    page(led,start)
    print(f"ALL closed={len(cl)} win={(cl.R>0).mean()*100 if len(cl) else 0:.0f}% totalR={cl.R.sum():+.2f}")
def page(led,start):
    import html
    cl=led[led.status=="closed"] if len(led) else led
    rows="".join(f"<tr><td>{r.market} {r.tf}</td><td>{r.fill_time}</td><td>{r.side}</td><td>{r.entry:.2f}</td><td>{r.stop:.2f}</td><td>{r.target:.2f}</td><td>{r.status}</td><td>{r.R:+.2f}</td></tr>" for r in led.iloc[::-1].itertuples()) if len(led) else ""
    summ=""
    if len(led):
        for (m,tf),g in led.groupby(["market","tf"]):
            c_=g[g.status=="closed"];w=(c_.R>0).mean()*100 if len(c_) else 0
            summ+=f"<tr><td>{m} {tf}</td><td>{len(c_)}</td><td>{(g.status=='open').sum()}</td><td>{w:.0f}%</td><td>{c_.R.sum():+.2f}</td></tr>"
    os.makedirs("docs",exist_ok=True)
    open("docs/index.html","w").write(f"""<!doctype html><meta charset=utf-8><meta name=robots content=noindex><meta name=viewport content="width=device-width,initial-scale=1"><title>Sweep CISD FVG paper test</title>
<style>body{{font:14px system-ui;margin:16px;max-width:900px}}table{{border-collapse:collapse;width:100%;margin-bottom:20px}}td,th{{border:1px solid #ccc;padding:4px 8px;text-align:left}}</style>
<h2>Liquidity sweep + CISD + FVG: forward paper test</h2><p>Rules frozen, RR 2, cost 0.03%. Start {start} UTC. Updated {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC. Judge after about 30 closed trades per market. NQ is a control (backtest found no edge).</p>
<table><tr><th>Market</th><th>Closed</th><th>Open</th><th>Win</th><th>Total R</th></tr>{summ}</table>
<table><tr><th>Market</th><th>Filled (UTC)</th><th>Side</th><th>Entry</th><th>Stop</th><th>Target</th><th>Status</th><th>R</th></tr>{rows}</table>""")
if __name__=="__main__":main()
