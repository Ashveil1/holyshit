# download BTC/ETH spot+perp 1d klines and funding 2023-01..2026-10 into /tmp/hold (public Binance data). No credentials.
import urllib.request,zipfile,io,csv,json,datetime as d,os
os.makedirs('/tmp/hold',exist_ok=True)
months=[(y,m) for y in range(2023,2027) for m in range(1,13) if (y,m)<=(2026,10)]
def day(t): t=int(t); t=t/1e6 if t>1e14 else t/1e3; return d.datetime.utcfromtimestamp(t).date().isoformat()
def z(u):
    try: return zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(u,timeout=20).read()))
    except Exception as e: print('miss',u); return None
for s in ['BTCUSDT','ETHUSDT']:
    K=[];SP=[];F=[]
    for y,m in months:
        for kind,url,out in [('k',f"futures/um/monthly/klines/{s}/1d/{s}-1d-{y}-{m:02d}.zip",K),('s',f"spot/monthly/klines/{s}/1d/{s}-1d-{y}-{m:02d}.zip",SP),('f',f"futures/um/monthly/fundingRate/{s}/{s}-fundingRate-{y}-{m:02d}.zip",F)]:
            zz=z("https://data.binance.vision/data/"+url)
            if zz:
                for r in csv.reader(io.TextIOWrapper(zz.open(zz.namelist()[0]))):
                    if r[0].isdigit(): out.append((day(r[0]),float(r[4])) if kind!='f' else (day(r[0]),float(r[2])))
    json.dump({'k':[(a,b,0) for a,b in sorted(K)],'f':F},open(f'/tmp/hold/{s}.json','w'))
    open(f'/tmp/hold/{s}_spot.csv','w').write('date,close\n'+''.join(f'{a},{b}\n' for a,b in sorted(SP)))
    print(s,len(K),len(SP),len(F))
