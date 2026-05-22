cat > bot.py << 'EOF'
"""
╔══════════════════════════════════════════════════════════════════╗
║  MEME COIN SNIPER BOT v5.3 — BLUEPRINT ALIGNED (ALL-IN-ONE)     ║
╚══════════════════════════════════════════════════════════════════╝
"""

import requests, time, threading
import telebot
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

BOT_TOKEN = "YOUR TOKEN"
CHAT_ID   = "ID CHAT TELEGRAM"
SOLSCAN_API_KEY = "GENERATE ON SOLSCAN"

SEND_INTERVAL = 180
CHAINS        = ["solana"]

MIN_LIQUIDITY   = 8_000
MIN_MARKETCAP   = 15_000
MAX_MARKETCAP   = 30_000_000
MIN_BUY_TX_5M   = 3
MIN_BUY_TX_1H   = 10
MIN_VOL_5M      = 500
MIN_VOL_1H      = 2_000
MIN_VR5M        = 0.005
MIN_VR1H        = 0.1
MIN_RUNNER_RANK = 2
MIN_CONFIDENCE  = 40

VIRAL_SCORE_MIN  = 25
AVG_TX_MAX_WHALE = 5_000
AVG_TX_RETAIL    = 500

CHAIN_DNA = {
    "solana": {"bp5m_weight":1.4,"bv_weight":1.3,"vg_weight":1.3,"va_weight":1.2,
               "ofs_weight":1.5,"bp1h_weight":0.9,"fake_weight":1.3,
               "desc":"Velocity + Retail Heavy + Sniper War"},
}

def get_chain_dna(chain):
    return CHAIN_DNA.get(chain.lower(), {"bp5m_weight":1.0,"bv_weight":1.0,"vg_weight":1.0,"va_weight":1.0,"ofs_weight":1.0,"bp1h_weight":1.0,"fake_weight":1.0,"desc":"Unknown Chain"})

class RateLimiter:
    def __init__(self, calls_per_second):
        self.lock = Lock()
        self.min_interval = 1.0/calls_per_second
        self.last_call = 0.0
    def wait(self):
        with self.lock:
            now = time.time()
            elapsed = now - self.last_call
            if elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
            self.last_call = time.time()

gt_rate_limiter = RateLimiter(0.5)
gt_session = requests.Session()
gt_session.headers.update({"Accept": "application/json;version=20230302"})

sol_rate_limiter = RateLimiter(5)
sol_session = requests.Session()
sol_session.headers.update({"Authorization": f"Bearer {SOLSCAN_API_KEY}"})

def now_str(): return datetime.now().strftime("%H:%M:%S")
def ts_str():   return datetime.now().strftime("%d/%m/%Y %H:%M:%S")
def safe_div(a,b,default=0.0):
    try: a=float(a or 0); b=float(b or 0); return a/b if b!=0 else default
    except: return default
def safe_int(val, default=0):
    try:
        if isinstance(val, dict): val = val.get('count', val.get('holders',0))
        return int(float(val))
    except: return default
def get_chat_ids(): return [x.strip() for x in str(CHAT_ID).split(",") if x.strip()]

# ══════════════════════════════════════════════════════════════════
# GECKOTERMINAL API
# ══════════════════════════════════════════════════════════════════
GT = "https://api.geckoterminal.com/api/v2"
def gt_get(url, params=None, retries=3):
    gt_rate_limiter.wait()
    for attempt in range(retries):
        try:
            r = gt_session.get(url, params=params, timeout=10)
            if r.status_code==200: return r.json()
            if r.status_code==429: time.sleep(2)
        except Exception as e: print(f"[GT] retry {attempt+1}: {e}"); time.sleep(1)
    return None
def gt_trending(network, page=1):
    d = gt_get(f"{GT}/networks/{network}/trending_pools", params={"page":page,"include":"base_token"})
    return (d or {}).get("data",[])
def gt_new(network):
    d = gt_get(f"{GT}/networks/{network}/new_pools", params={"include":"base_token"})
    return (d or {}).get("data",[])
def gt_ohlcv(network, pool_addr, timeframe="minute", aggregate=5, limit=6):
    d = gt_get(f"{GT}/networks/{network}/pools/{pool_addr}/ohlcv/{timeframe}", params={"aggregate":aggregate,"limit":limit,"currency":"usd"})
    return (d or {}).get("data",{}).get("attributes",{}).get("ohlcv_list",[])
def gt_trades(network, pool_addr):
    d = gt_get(f"{GT}/networks/{network}/pools/{pool_addr}/trades", params={"trade_volume_in_usd_greater_than":0})
    return (d or {}).get("data",[])
def gt_token_info(network, token_addr):
    if not token_addr: return {}
    d = gt_get(f"{GT}/networks/{network}/tokens/{token_addr}/info")
    return (d or {}).get("data",{}).get("attributes",{})
def gt_token_holders(network, token_addr):
    if not token_addr: return {}
    d = gt_get(f"{GT}/networks/{network}/tokens/{token_addr}")
    return (d or {}).get("data",{}).get("attributes",{})

# ══════════════════════════════════════════════════════════════════
# SOLSCAN API
# ══════════════════════════════════════════════════════════════════
SOLSCAN_BASE = "https://api.solscan.io/v2"
def solscan_token_holders(token_address, limit=10):
    sol_rate_limiter.wait()
    url = f"{SOLSCAN_BASE}/token/holders"
    params = {"token": token_address, "limit": limit, "offset": 0}
    try:
        r = sol_session.get(url, params=params, timeout=10)
        if r.status_code==200:
            data = r.json()
            if data.get("success"):
                d = data.get("data",{})
                return d.get("total",0), d.get("items",[])
    except: pass
    return 0,[]
def solscan_token_meta(token_address):
    sol_rate_limiter.wait()
    url = f"{SOLSCAN_BASE}/token/meta"
    params = {"token": token_address}
    try:
        r = sol_session.get(url, params=params, timeout=10)
        if r.status_code==200:
            data = r.json()
            if data.get("success"): return data.get("data",{})
    except: pass
    return {}
def estimate_top10_pct(token_address, total_holders):
    if total_holders==0: return 30.0
    _, top_holders = solscan_token_holders(token_address, limit=10)
    if not top_holders or len(top_holders)<3:
        if total_holders<=10: return 70.0
        elif total_holders<=30: return 45.0
        elif total_holders<=50: return 35.0
        return 30.0
    total_amount = sum(float(h.get("amount",0)) for h in top_holders)
    meta = solscan_token_meta(token_address)
    supply = float(meta.get("supply",1e9) or 1e9)
    if supply>0: return min(95, max(5, (total_amount/supply)*100))
    return 35.0

# ══════════════════════════════════════════════════════════════════
# PUMP.FUN SOCIAL CHECK
# ══════════════════════════════════════════════════════════════════
PF_API = "https://frontend-api-v3.pump.fun"
def check_pumpfun_socials(mint_address, is_pumpfun=False):
    if not mint_address:
        return {"has_social": False, "twitter": None, "telegram": None, "website": None}
    try:
        r = requests.get(f"{PF_API}/coins/{mint_address}", timeout=10)
        if r.status_code == 200:
            data = r.json()
            tw = data.get("twitter") or data.get("twitter_link")
            tg = data.get("telegram") or data.get("telegram_link")
            web = data.get("website") or data.get("website_link")
            has_any = bool(tw or tg or web)
            return {"has_social": has_any, "twitter": tw, "telegram": tg, "website": web}
        else:
            return {"has_social": not is_pumpfun, "twitter": None, "telegram": None, "website": None}
    except:
        return {"has_social": not is_pumpfun, "twitter": None, "telegram": None, "website": None}

# ══════════════════════════════════════════════════════════════════
# PARSE POOL
# ══════════════════════════════════════════════════════════════════
def parse_pool(pool, network):
    try:
        attr = pool.get("attributes",{}) or {}
        rel  = pool.get("relationships",{}) or {}
        pool_addr = attr.get("address","")
        name      = attr.get("name","?")
        symbol    = name.split("/")[0].strip() if "/" in name else name
        price = float(attr.get("base_token_price_usd",0) or 0)
        mc    = float(attr.get("market_cap_usd",0) or attr.get("fdv_usd",0) or 0)
        liq   = float(attr.get("reserve_in_usd",0) or 0)
        vol   = attr.get("volume_usd",{}) or {}
        vol_m5  = float(vol.get("m5",0) or 0)
        vol_h1  = float(vol.get("h1",0) or 0)
        vol_h6  = float(vol.get("h6",0) or 0)
        vol_h24 = float(vol.get("h24",0) or 0)
        pc   = attr.get("price_change_percentage",{}) or {}
        pc_m5  = float(pc.get("m5",0) or 0)
        pc_h1  = float(pc.get("h1",0) or 0)
        pc_h24 = float(pc.get("h24",0) or 0)
        tx    = attr.get("transactions",{}) or {}
        m5t   = tx.get("m5",{}) or {}
        h1t   = tx.get("h1",{}) or {}
        h6t   = tx.get("h6",{}) or {}
        buy_tx5m   = int(m5t.get("buys",0) or 0)
        sell_tx5m  = int(m5t.get("sells",0) or 0)
        buy_tx1h   = int(h1t.get("buys",0) or 0)
        sell_tx1h  = int(h1t.get("sells",0) or 0)
        ubuy_h1  = int(h1t.get("buyers",0) or h1t.get("unique_buyers",0) or 0)
        ubuy_m5  = int(m5t.get("buyers",0) or m5t.get("unique_buyers",0) or 0)
        buy_tx6h  = int(h6t.get("buys",0) or 0)
        base_id    = rel.get("base_token",{}).get("data",{}).get("id","")
        token_addr = base_id.split("_")[-1] if base_id else ""
        created    = attr.get("pool_created_at","")
        dex_id     = attr.get("dex_id","").lower()
        is_pumpfun = "pump" in dex_id
        vds_ticker = calc_vds_ticker(symbol)
        holder_count = 0
        top10_pct_est = 30.0
        if token_addr:
            total_holders, _ = solscan_token_holders(token_addr, limit=5)
            if total_holders > 0:
                holder_count = total_holders
                top10_pct_est = estimate_top10_pct(token_addr, total_holders)
            else:
                gt_holders = gt_token_holders(network, token_addr)
                h = safe_int(gt_holders.get("holders", gt_holders.get("holder_count", 0)))
                if h > 0: holder_count = h
        return {
            "symbol":symbol, "name":name, "address":token_addr, "pair_addr":pool_addr,
            "network":network, "chain":network, "dex":dex_id, "price":price,
            "pc_m5":pc_m5, "pc_h1":pc_h1, "pc_h24":pc_h24, "mc":mc, "liq":liq,
            "vol_m5":vol_m5, "vol_h1":vol_h1, "vol_h6":vol_h6, "vol_h24":vol_h24,
            "buy_vol5m":0.0, "sell_vol5m":0.0, "buy_vol1h":0.0, "sell_vol1h":0.0,
            "buy_tx5m":buy_tx5m, "sell_tx5m":sell_tx5m, "buy_tx1h":buy_tx1h,
            "sell_tx1h":sell_tx1h, "buy_tx24h":0, "sell_tx24h":0, "buy_tx6h":buy_tx6h,
            "ubuy_h1":ubuy_h1, "usell_h1":0, "ubuy_m5":ubuy_m5,
            "created_at":created, "is_pumpfun":is_pumpfun,
            "url": f"https://dexscreener.com/{network}/{pool_addr}",
            "has_real_vol":False, "avg_tx_size":0.0, "unique_buy_ratio":0.0,
            "holder_count":holder_count, "top10_pct":top10_pct_est, "gt_score":0.0,
            "viral_score":0, "age_minutes":9999, "wallet_diversity":0.5,
            "hgr_signal":"stagnan", "vds_ticker":vds_ticker, "data_quality":"low",
        }
    except Exception as e: print(f"[PARSE] {e}"); return None

# ══════════════════════════════════════════════════════════════════
# VDS TICKER & PRE-FILTER
# ══════════════════════════════════════════════════════════════════
def calc_vds_ticker(symbol):
    s = symbol.upper().strip(); score = 0; tags = []
    if len(s)<=3: score+=20; tags.append("Ultra short ticker 🎯")
    elif len(s)<=5: score+=15; tags.append("Short ticker 🟢")
    elif len(s)<=8: score+=8; tags.append("Medium ticker")
    else: score+=2
    animals = ["DOG","CAT","DOGE","SHIB","PEPE","FROG","APE","BEAR","BULL","WOLF","FOX","RAT","MOUSE","PIG","COW","FISH","SHARK","WHALE","MONKEY","GORILLA","DUCK","CHICKEN","BIRD","SNAKE","LION","TIGER"]
    if any(a in s for a in animals): score+=15; tags.append("Animal meme ✅")
    memes = ["MOON","WEN","SER","GM","GN","FREN","WAGMI","NGMI","VIBES","COPE","REKT","BASED","CHAD","ALPHA","SIGMA","PUMP","SEND","GIGACHAD","WOJAK","DEGEN","APU","MFER","INU","NEIRO","AI"]
    if any(m in s for m in memes): score+=12; tags.append("Meme culture word ✅")
    absurd = ["TOILET","POOP","BONK","HONK","SKIBIDI","RIZZ","NPC","SIGMA","BASED","BRAINROT","OHIO","SUSSY","BRAIN"]
    if any(a in s for a in absurd): score+=18; tags.append("Absurdity factor 🤪")
    if s.isalpha() and 4<=len(s)<=7 and s not in animals+memes+absurd: score+=8; tags.append("Personal name meme 🙋")
    if any(c.isdigit() for c in s): score+=5; tags.append("Number meme")
    if len(set(s))<len(s)*0.6: score+=8; tags.append("Repetitive pattern meme")
    return {"score": min(score,50), "tags":tags}

def pre_filter(d):
    if not d: return False
    if d["mc"]<MIN_MARKETCAP or d["mc"]>MAX_MARKETCAP: return False
    if d["liq"]<MIN_LIQUIDITY: return False
    if d["vol_m5"]<MIN_VOL_5M or d["vol_h1"]<MIN_VOL_1H: return False
    if d["buy_tx5m"]<MIN_BUY_TX_5M or d["buy_tx1h"]<MIN_BUY_TX_1H: return False
    if d["pc_m5"]==0 and d["pc_h1"]==0 and d["pc_h24"]==0: return False
    vr5m = safe_div(d["vol_m5"], d["mc"])
    vr1h = safe_div(d["vol_h1"], d["mc"])
    if vr5m<MIN_VR5M and vr1h<MIN_VR1H: return False
    if d["pc_h1"]<-50 and d["pc_h24"]<-70: return False
    return True

# ══════════════════════════════════════════════════════════════════
# AGE & OHLCV
# ══════════════════════════════════════════════════════════════════
def calc_age_minutes(created_at):
    if not created_at: return 9999
    try:
        dt = datetime.strptime(str(created_at)[:19],"%Y-%m-%dT%H:%M:%S")
        return max(1, int((datetime.now(timezone.utc).replace(tzinfo=None)-dt).total_seconds())//60)
    except: return 9999
def age_fmt(created):
    mins = calc_age_minutes(created)
    if mins>=9999: return "?"
    if mins<60: return f"{mins}m"
    if mins<1440: return f"{mins//60}h{mins%60}m"
    return f"{mins//1440}d"
def ohlcv_split(candle):
    if not candle or len(candle)<6: return 0.0,0.0
    try:
        o,h,l,c,vol = float(candle[1]),float(candle[2]),float(candle[3]),float(candle[4]),float(candle[5])
        hl = h-l
        if hl>0:
            body_ratio = min(abs(c-o)/hl,1.0)
            if c>=o: buy_pct = 0.5 + body_ratio*0.4 + (1-(h-c)/hl)*0.1
            else: buy_pct = 0.5 - body_ratio*0.4 + (abs(l-c)/hl)*0.1
        else: buy_pct = 0.5
        buy_pct = max(0.05,min(0.95,buy_pct))
        return max(vol*buy_pct,0.0), max(vol*(1-buy_pct),0.0)
    except: return 0.0,0.0
def ohlcv_multi_split(candles):
    tb,ts=0.0,0.0
    for c in candles:
        bv,sv=ohlcv_split(c); tb+=bv; ts+=sv
    return tb,ts
def fetch_real_volume(d):
    net=d["network"]; addr=d["pair_addr"]; got_real=False
    if not addr: return d
    try:
        c5=gt_ohlcv(net,addr,timeframe="minute",aggregate=5,limit=5)
        if c5:
            bv_l,sv_l=ohlcv_split(c5[0]); bv_avg,sv_avg=ohlcv_multi_split(c5); n=max(len(c5),1)
            d["buy_vol5m"]=bv_l*0.6+(bv_avg/n)*0.4; d["sell_vol5m"]=sv_l*0.6+(sv_avg/n)*0.4
            if d["buy_vol5m"]+d["sell_vol5m"]>0: got_real=True
        c1h=gt_ohlcv(net,addr,timeframe="hour",aggregate=1,limit=3)
        if c1h:
            bv,sv=ohlcv_multi_split(c1h); n=max(len(c1h),1)
            d["buy_vol1h"]=bv/n; d["sell_vol1h"]=sv/n
            if d["buy_vol1h"]+d["sell_vol1h"]>0: got_real=True
    except: pass
    if not got_real or d["buy_vol5m"]+d["sell_vol5m"]==0:
        vol5m=d["vol_m5"]; tx_b5=max(d["buy_tx5m"],1); tx_s5=max(d["sell_tx5m"],1)
        r5=max(0.35,min(0.80,tx_b5/(tx_b5+tx_s5)))
        d["buy_vol5m"]=vol5m*r5; d["sell_vol5m"]=vol5m*(1-r5)
    if not got_real or d["buy_vol1h"]+d["sell_vol1h"]==0:
        vol1h=d["vol_h1"]; tx_b1=max(d["buy_tx1h"],1); tx_s1=max(d["sell_tx1h"],1)
        r1=max(0.35,min(0.80,tx_b1/(tx_b1+tx_s1)))
        d["buy_vol1h"]=vol1h*r1; d["sell_vol1h"]=vol1h*(1-r1)
    d["has_real_vol"]=got_real
    return d

# ══════════════════════════════════════════════════════════════════
# ENRICH VIRAL DATA
# ══════════════════════════════════════════════════════════════════
def enrich_viral_data(d):
    net=d["network"]; pair_addr=d["pair_addr"]; tok_addr=d["address"]
    d["age_minutes"]=calc_age_minutes(d["created_at"])
    dq=0
    try:
        trades=gt_trades(net,pair_addr)
        if trades and len(trades)>0:
            buy_trades=[t for t in trades if (t.get("attributes")or{}).get("kind")=="buy"]
            total_trades=len(trades); vols=[]
            for t in trades[:100]:
                attr=t.get("attributes")or{}
                v=float(attr.get("volume_in_usd")or attr.get("price_to_in_usd")or attr.get("amount_in_usd")or attr.get("usd_price")or 0)
                if v>0: vols.append(v)
            if vols: d["avg_tx_size"]=sum(vols)/len(vols); dq+=2
            else:
                total_tx=max(d["buy_tx5m"]+d["sell_tx5m"],1)
                d["avg_tx_size"]=safe_div(d["vol_m5"],total_tx)
            d["unique_buy_ratio"]=safe_div(len(buy_trades),max(total_trades,1))
            unique_wallets=len(set(
                (t.get("attributes")or{}).get("tx_from_address")or
                (t.get("attributes")or{}).get("from_token_address")or
                (t.get("attributes")or{}).get("wallet_address")or""
                for t in buy_trades[:50]
                if any([(t.get("attributes")or{}).get("tx_from_address"),
                        (t.get("attributes")or{}).get("from_token_address"),
                        (t.get("attributes")or{}).get("wallet_address")])))
            if unique_wallets>0: d["wallet_diversity"]=safe_div(unique_wallets,max(len(buy_trades[:50]),1)); dq+=2
        else:
            total_tx=max(d["buy_tx5m"]+d["sell_tx5m"],1)
            d["avg_tx_size"]=safe_div(d["vol_m5"],total_tx)
            if d["ubuy_h1"]>0: d["unique_buy_ratio"]=safe_div(d["ubuy_h1"],max(d["buy_tx1h"],1))
            else: d["unique_buy_ratio"]=0.4
    except: pass
    ubuy=d.get("ubuy_h1",0); btx6h=d.get("buy_tx6h",0); btx1h=d.get("buy_tx1h",0); holders=d.get("holder_count",0)
    if holders>0 and ubuy>0:
        growth_rate=safe_div(ubuy,holders)
        if growth_rate>0.1: d["hgr_signal"]="naik cepat"
        elif growth_rate>0.03: d["hgr_signal"]="naik perlahan"
        else: d["hgr_signal"]="stagnan"
    elif ubuy>0:
        avg_h=safe_div(btx6h,6)
        if avg_h>0:
            if ubuy>avg_h*1.5: d["hgr_signal"]="naik cepat"
            elif ubuy>avg_h*1.1: d["hgr_signal"]="naik perlahan"
            else: d["hgr_signal"]="stagnan"
        else:
            if ubuy>btx1h*0.7: d["hgr_signal"]="naik perlahan"
            else: d["hgr_signal"]="stagnan"
    elif btx1h>0 and btx6h>0:
        avg_per_h=safe_div(btx6h,6)
        if btx1h>avg_per_h*1.5: d["hgr_signal"]="naik perlahan"
        else: d["hgr_signal"]="stagnan"
    else: d["hgr_signal"]="stagnan"
    if dq>=8: d["data_quality"]="high"
    elif dq>=4: d["data_quality"]="medium"
    else: d["data_quality"]="low"
    return d

# ══════════════════════════════════════════════════════════════════
# FORMULA ENGINE v5.3
# ══════════════════════════════════════════════════════════════════
def run_formula(d):
    bv5m_r=d["buy_vol5m"]; sv5m_r=d["sell_vol5m"]; bv1h_r=d["buy_vol1h"]; sv1h_r=d["sell_vol1h"]
    mc=d["mc"]; liq=d["liq"]; chain_dna=get_chain_dna(d["network"])
    BP5M=safe_div(bv5m_r,sv5m_r); BP1H=safe_div(bv1h_r,sv1h_r); BP=safe_div(bv5m_r+bv1h_r,sv5m_r+sv1h_r)
    t5=bv5m_r+sv5m_r; t1=bv1h_r+sv1h_r
    BD5M=safe_div(bv5m_r,t5)*100 if t5>0 else 50.0; BD1H=safe_div(bv1h_r,t1)*100 if t1>0 else 50.0
    VR5M=safe_div(d["vol_m5"],mc); VR1H=safe_div(d["vol_h1"],mc); VR6H=safe_div(d["vol_h6"],mc); VR24H=safe_div(d["vol_h24"],mc)
    BV5M=safe_div(d["buy_tx5m"],5); BV1M=BV5M*1.2; BV1H=safe_div(d["buy_tx1h"],60)
    avg_btx_5m=safe_div(d["buy_tx1h"],12); VG=safe_div(d["buy_tx5m"],avg_btx_5m) if avg_btx_5m>0.5 else 1.0
    avg_vol_5m=safe_div(d["vol_h1"],12); VA=safe_div(d["vol_m5"],avg_vol_5m) if avg_vol_5m>10 else 1.0
    BSR5M=safe_div(d["buy_tx5m"],max(d["sell_tx5m"],1)); BSR1H=safe_div(d["buy_tx1h"],max(d["sell_tx1h"],1))
    LH=safe_div(liq,mc); WC=d.get("top10_pct",30.0)
    mcs=0.0
    if BP5M>1.4 and BP1H>1.4: mcs+=0.4
    elif BP5M>1.4 and BP1H>1.0: mcs+=0.25
    elif BP5M>1.0 and BP1H>1.0: mcs+=0.15
    if VG>1.5: mcs+=0.2
    elif VG>1.0: mcs+=0.1
    if VA>1.5: mcs+=0.2
    elif VA>1.0: mcs+=0.1
    if BSR5M>1.5 and BSR1H>1.2: mcs+=0.2
    MCS=min(mcs,1.0)
    if BP5M>1.4 and BP1H>1.2: MC_SCORE=1.5
    elif BP5M>1.4 and BP1H<1.0: MC_SCORE=0.5
    elif BP5M<1.0: MC_SCORE=0.3
    else: MC_SCORE=1.0
    PM=0.0
    if d["pc_m5"]>5 and d["pc_h1"]>10: PM=3.0
    elif d["pc_m5"]>2 and d["pc_h1"]>5: PM=2.0
    elif d["pc_m5"]>0 and d["pc_h1"]>0: PM=1.0
    hgr_map={"naik cepat":2.0,"naik perlahan":1.3,"stagnan":0.8}
    HGR_val=hgr_map.get(d.get("hgr_signal","stagnan"),0.8)
    CFS=(BP1H+VR1H+HGR_val)/3
    ubuy_r=d.get("unique_buy_ratio",0.4); wallet_div=d.get("wallet_diversity",0.5)
    hgr_s=d.get("hgr_signal","stagnan"); ubuy_h1=d.get("ubuy_h1",0); holders=d.get("holder_count",0)
    has_social = bool(d.get("twitter") or d.get("telegram"))
    ofs_comp=[]
    if ubuy_h1>0 and holders>0:
        ratio=safe_div(ubuy_h1,holders)
        if ratio>0.1: ofs_comp.append(35)
        elif ratio>0.05: ofs_comp.append(25)
        elif ratio>0.02: ofs_comp.append(15)
        else: ofs_comp.append(5)
    else:
        proxy = min(ubuy_r * 35, 25)
        if BSR5M > 1.2 and BSR5M <= 2.5 and BP5M > 1.3: proxy += 5
        ofs_comp.append(min(proxy, 30))
    if wallet_div>0.7: ofs_comp.append(25)
    elif wallet_div>0.5: ofs_comp.append(18)
    elif wallet_div>0.3: ofs_comp.append(10)
    else: ofs_comp.append(3)
    if hgr_s=="naik cepat": ofs_comp.append(25)
    elif hgr_s=="naik perlahan": ofs_comp.append(15)
    elif holders>0: ofs_comp.append(8)
    else: ofs_comp.append(2)
    if 1.0<=BSR5M<=2.5: ofs_comp.append(15)
    elif BSR5M>2.5: ofs_comp.append(8)
    else: ofs_comp.append(3)
    OFS=sum(ofs_comp)
    LDR=safe_div(d["vol_h1"],liq)
    avg_tx=d.get("avg_tx_size",0)
    smi=0.4
    if avg_tx>0:
        if 300<avg_tx<3000 and ubuy_r>0.5: smi=0.8
        elif avg_tx<200 and ubuy_r>0.6: smi=0.6
        elif avg_tx>5000: smi=0.2
    else: est_avg=safe_div(d["vol_m5"],max(d["buy_tx5m"],1)); smi=0.5 if est_avg<500 else 0.3
    SMI=smi
    drs=0.0
    if d["sell_tx1h"]>d["buy_tx1h"]*1.3: drs+=0.3
    if BP<1.0: drs+=0.2
    if LDR>2.0: drs+=0.2
    if WC>30: drs+=0.2
    if d["pc_h1"]<-20 and d["pc_m5"]>5: drs+=0.1
    DRS=min(drs,1.0)
    rsi_m=0.0
    if VR1H>1.5: rsi_m+=0.4
    if d["pc_h24"]>500: rsi_m+=0.3
    if BP<1.2 and VR5M>0.5: rsi_m+=0.3
    RSI_MEME=min(rsi_m,1.0)
    age=d.get("age_minutes",9999)
    if age<30: age_factor=2.0
    elif age<60: age_factor=1.8
    elif age<180: age_factor=1.5
    elif age<360: age_factor=1.2
    elif age<720: age_factor=1.0
    elif age<1440: age_factor=0.8
    else: age_factor=0.6
    AMM=min(BP5M*age_factor*(VR5M+0.01)*10,100)
    smp=0.0
    if ubuy_h1>50 and wallet_div>0.7: smp=0.9
    elif ubuy_h1>20 and wallet_div>0.5: smp=0.6
    elif BSR5M>2.0 and VG>1.5: smp=0.5
    elif BV5M>30: smp=0.4
    else: smp=0.2
    SMP=smp
    vds_ticker_score=d.get("vds_ticker",{}).get("score",0)
    vds_beh=0
    if OFS>70: vds_beh+=20
    elif OFS>50: vds_beh+=12
    if CFS>1.5: vds_beh+=20
    elif CFS>1.2: vds_beh+=10
    if SMP>0.7: vds_beh+=10
    if has_social: vds_beh+=10
    VDS_FULL=min(vds_ticker_score+vds_beh,100)
    eqs=0.0
    eqs+=min(BP5M*10,25); eqs+=min(VR5M*30,15); eqs+=min(OFS/5,20); eqs+=min(MCS*20,20)
    eqs-=DRS*20; eqs-=RSI_MEME*15; eqs+=min(SMI*10,10)
    EQS=max(0,min(100,eqs))
    return {"BP":BP,"BP5M":BP5M,"BP1H":BP1H,"BD5M":BD5M,"BD1H":BD1H,
            "VR5M":VR5M,"VR1H":VR1H,"VR6H":VR6H,"VR24H":VR24H,
            "BV1M":BV1M,"BV5M":BV5M,"BV1H":BV1H,"VG":VG,"VA":VA,
            "BSR5M":BSR5M,"BSR1H":BSR1H,"LH":LH,"WC":WC,"CFS":CFS,"OFS":OFS,
            "MCS":MCS,"SMI":SMI,"DRS":DRS,"LDR":LDR,"RSI_MEME":RSI_MEME,"AMM":AMM,"SMP":SMP,
            "VDS_FULL":VDS_FULL,"EQS":EQS,"MC_SCORE":MC_SCORE,"PM":PM,"HGR_val":HGR_val}

# ══════════════════════════════════════════════════════════════════
# Parabolic, Fake Pump, Elite, TF Signal
# ══════════════════════════════════════════════════════════════════
def detect_parabolic_phase(f,d):
    bp5m=f["BP5M"]; bp1h=f["BP1H"]; vr5m=f["VR5M"]; vr1h=f["VR1H"]
    bv5m=f["BV5M"]; bd5m=f["BD5M"]; va=f["VA"]; vg=f["VG"]; hgr=d.get("hgr_signal","stagnan")
    bp=f["BP"]; drs=f["DRS"]
    if (drs>0.5 or (bp<1.0 and vr1h>0.5 and d["sell_tx1h"]>d["buy_tx1h"]*1.2)): return 5,"⚠️ PHASE 5 — DISTRIBUTION","🔴 JANGAN ENTRY"
    if bp>2.5 and vr5m>0.6 and bv5m>60 and va>2.0: return 4,"🔥 PHASE 4 — VIRAL EXPANSION","🟠 HIGH RISK HIGH REWARD"
    if bp5m>1.5 and bp1h>1.5 and bv5m>30 and bd5m>60: return 3,"💥 PHASE 3 — TRENDING","🟡 STRONG"
    if bp1h>1.3 and vr1h>0.3 and hgr in ["naik cepat","naik perlahan"]: return 2,"✅ PHASE 2 — EARLY CULT","🟢 BEST ENTRY"
    if bp5m>1.2 and vg>1.3: return 1,"🌱 PHASE 1 — IGNITION","🔵 EARLY ENTRY"
    return 0,"😴 NO PHASE","⚪ Belum ada sinyal"
def detect_fake_pump(f,d):
    flags=[]
    bp5m=f["BP5M"]; bp1h=f["BP1H"]; vr5m=f["VR5M"]; vr1h=f["VR1H"]
    lh=f["LH"]; bsr5m=f["BSR5M"]; bd5m=f["BD5M"]; va=f["VA"]; wc=f["WC"]; ldr=f["LDR"]; drs=f["DRS"]
    avg_tx=d.get("avg_tx_size",0); hgr=d.get("hgr_signal","stagnan"); wallet_div=d.get("wallet_diversity",0.5)
    if bp5m>1.5 and vr5m<0.02 and vr1h<0.2: flags.append("BP tinggi tapi volume sangat lemah")
    if d["vol_m5"]>5000 and d["buy_tx5m"]<5: flags.append("Volume besar tapi tx sedikit")
    if bp5m>1.7 and bp1h<1.0: flags.append("Momentum tidak sustain")
    if hgr=="stagnan" and bp5m>1.5 and d.get("holder_count",0)>20: flags.append("Buyer masuk tapi holder tidak tumbuh")
    if lh<0.05: flags.append("Liquidity berbahaya")
    if wc>40: flags.append(f"Whale concentration tinggi ({wc:.0f}%)")
    if wallet_div<0.3 and d.get("unique_buy_ratio",0.5)<0.4: flags.append("Wallet sinkron — bot/whale")
    if d.get("unique_buy_ratio",0.5)<0.3 and bp5m>1.5: flags.append("Unique buyer rendah")
    if avg_tx>AVG_TX_MAX_WHALE and vr5m>0.3: flags.append(f"Whale dominated (avg tx ${avg_tx:,.0f})")
    if bd5m>82 and lh<0.05: flags.append("FOMO + liq rendah = JEBAKAN")
    if va>8.0 and bsr5m>5.0 and vr5m>1.0: flags.append("Volume explosion mencurigakan")
    if ldr>3.0: flags.append(f"Volume menguras liq cepat (LDR={ldr:.1f}x)")
    if drs>0.6: flags.append(f"Distribution signal kuat")
    if d["pc_h24"]<-40 and d["pc_m5"]>10 and bp5m>2.0: flags.append("Dead cat bounce")
    if d.get("data_quality")=="low" and bp5m>2.0 and vr5m<0.02: flags.append("Data rendah, sinyal tidak terverifikasi")
    return flags
def check_elite_runner(f,d):
    if d["mc"] >= 80000: return False,0,0,{}
    checks={
        "BP5M≥1.7":f["BP5M"]>=1.7,"BP1H≥1.5":f["BP1H"]>=1.5,"VR5M≥0.3":f["VR5M"]>=0.3,
        "VR1H≥0.5":f["VR1H"]>=0.5,"BV≥30":f["BV5M"]>=30,"VG≥1.5":f["VG"]>=1.5,
        "VA≥1.5":f["VA"]>=1.5,"HGR Naik":d.get("hgr_signal") in ["naik cepat","naik perlahan"],
        "OFS≥60":f["OFS"]>=60,"WC<30%":f["WC"]<30,"Viral≥60":d.get("viral_score",0)>=60,
        "Multi-TF Bull":f["BP5M"]>1.4 and f["BP1H"]>1.2,"MCS≥0.7":f["MCS"]>=0.7,
        "DRS<0.3":f["DRS"]<0.3,"EQS≥60":f["EQS"]>=60}
    passed=sum(1 for v in checks.values() if v); total=len(checks)
    return passed==total,passed,total,checks
def tf_signal(f):
    bp5m=f["BP5M"]; bp1h=f["BP1H"]; vr5m=f["VR5M"]; bv1m=f["BV1M"]; bv5m=f["BV5M"]; mcs=f["MCS"]; drs=f["DRS"]; eqs=f["EQS"]
    if drs>0.6: return "⛔ DISTRIBUTION RISK"
    if bp5m>1.5 and bp1h<1.0: return "⚡ SHORT PUMP"
    if bp5m>1.4 and bp1h>1.2 and vr5m>0.15 and eqs>60:
        if bv5m>30: return "🔥 FULL SEND"
        return "✅ CONFIRMED MOMENTUM"
    if mcs>0.7 and bp5m>1.3: return "🎯 MULTI-TF ALIGNED"
    if bv1m>60: return "⚡ VELOCITY SPIKE 1M"
    if bp5m>1.2: return "👀 EARLY MOMENTUM 5M"
    return "😴 NO SIGNAL"
def calc_viral_score(d,f):
    score=0; signals=[]
    age=d.get("age_minutes",9999); mc=d["mc"]; liq=d["liq"]; vol5=d["vol_m5"]
    btx5=d["buy_tx5m"]; avg_tx=d.get("avg_tx_size",0); ubuy_r=d.get("unique_buy_ratio",0.5)
    gt_sc=d.get("gt_score",0); top10=d.get("top10_pct",30); pf=d.get("is_pumpfun",False)
    bp5m=f["BP5M"]; bp1h=f["BP1H"]; vr5m=f["VR5M"]; bsr5m=f["BSR5M"]
    lh=f["LH"]; pm=f["PM"]; ofs=f["OFS"]; cfs=f["CFS"]; vds_full=f["VDS_FULL"]; smp=f["SMP"]; amm=f["AMM"]; eqs=f["EQS"]
    if avg_tx>0:
        if avg_tx<100: score+=20; signals.append("Retail swarm 🐜")
        elif avg_tx<300: score+=16; signals.append("Strong retail")
        elif avg_tx<500: score+=12; signals.append("Retail activity")
        elif avg_tx<AVG_TX_RETAIL: score+=8; signals.append("Moderate retail")
        elif avg_tx>AVG_TX_MAX_WHALE: score-=8; signals.append("Whale dominated")
    else:
        est_avg=safe_div(vol5,max(btx5,1))
        if est_avg<200: score+=10; signals.append("Est. strong retail")
        elif est_avg<500: score+=6; signals.append("Est. retail tx")
    if vr5m>0.5: score+=20; signals.append("Viral velocity 🚀")
    elif vr5m>0.3: score+=16; signals.append("Strong velocity")
    elif vr5m>0.15: score+=12; signals.append("Good velocity")
    elif vr5m>0.08: score+=8; signals.append("Early velocity")
    elif vr5m>0.03: score+=4
    if bp5m>2.0 and bp1h>1.4 and bsr5m>2.0: score+=20; signals.append("Perfect buy alignment ✅")
    elif bp5m>1.5 and bp1h>1.2: score+=14; signals.append("Consistent buy pressure")
    elif bp5m>1.3 and bsr5m>1.5: score+=10; signals.append("Good buy momentum")
    elif bp5m>1.1: score+=5
    if amm>50: score+=15; signals.append(f"AMM kuat ({amm:.0f}) ⚡")
    elif amm>30: score+=10; signals.append(f"AMM bagus ({amm:.0f})")
    elif amm>15: score+=6; signals.append(f"AMM early ({amm:.0f})")
    elif amm>5: score+=3
    if vds_full>60: score+=15; signals.append(f"Viral DNA kuat 🧬")
    elif vds_full>40: score+=10; signals.append(f"VDS bagus")
    elif vds_full>20: score+=6; signals.append(f"VDS moderate")
    else: score+=2
    ticker_tags=d.get("vds_ticker",{}).get("tags",[])
    if ticker_tags: signals.append("Ticker: " + " | ".join(ticker_tags[:2]))
    if d.get("twitter"): score+=5; signals.append("Social Presence 🐦")
    if smp>0.8: score+=10; signals.append("Social momentum tinggi 📱")
    elif smp>0.6: score+=7; signals.append("Social spread terdeteksi")
    elif smp>0.4: score+=4
    else: score+=2
    if gt_sc>70: score+=5; signals.append(f"High GT Score")
    elif gt_sc>50: score+=3
    if top10<25: score+=5; signals.append("Well distributed 🟢")
    elif top10>60: score-=6; signals.append("⚠️ Concentrated")
    if eqs>70: score+=5; signals.append(f"Entry Quality tinggi 🎯")
    elif eqs>50: score+=3
    if pf and age<120: score+=5; signals.append("Pump.fun native 🎯")
    if pm>=3.0: score+=4; signals.append("Strong price confirmation")
    if ubuy_r>0.7: score+=4; signals.append("High unique buyer ratio")
    if cfs>1.5: score+=3; signals.append(f"Cult formation kuat")
    if bp5m>2.0 and bp1h<0.9: score-=15; signals.append("❌ Short pump")
    if vol5<1000: score-=5
    if lh<0.03: score-=20; signals.append("❌ Liquidity rug risk")
    if f["DRS"]>0.5: score-=10; signals.append("❌ Distribution risk")
    if f["RSI_MEME"]>0.7: score-=8; signals.append("⚠️ Retail saturasi")
    return max(0,min(100,score)), signals
def viral_label(vs):
    if vs>=80: return "🧬 VIRAL CANDIDATE"
    if vs>=60: return "🔥 TRENDING STRONG"
    if vs>=40: return "📈 EARLY SIGNAL"
    if vs>=25: return "👀 WATCHING"
    return "❄️ NO VIRAL SIGNAL"
def calc_confidence_v5(f,d,viral_score,fake_flags):
    score=0.0; chain_dna=get_chain_dna(d["network"])
    bp5m=f["BP5M"]; bp1h=f["BP1H"]; bp5m_w=chain_dna.get("bp5m_weight",1.0); bp1h_w=chain_dna.get("bp1h_weight",1.0)
    bp_s=0
    for v,p in [(3.0,20),(2.5,18),(2.0,15),(1.7,12),(1.4,9),(1.2,6),(1.0,3)]:
        if bp5m>=v: bp_s=p; break
    if bp1h>=1.7: bp_s=min(bp_s+int(5*bp1h_w),20)
    elif bp1h>=1.4: bp_s=min(bp_s+int(3*bp1h_w),20)
    elif bp1h>=1.2: bp_s=min(bp_s+int(1*bp1h_w),20)
    if bp5m>1.4 and bp1h<1.0: bp_s=max(bp_s-8,0)
    score+=min(bp_s*f["MC_SCORE"]*bp5m_w*0.7,20)
    vr5m=f["VR5M"]; vr1h=f["VR1H"]; vr_s=0
    for v,p in [(1.0,13),(0.6,11),(0.3,8),(0.15,5),(0.05,2)]:
        if vr5m>=v: vr_s=p; break
    if vr1h>=0.5: vr_s=min(vr_s+2,13)
    score+=min(vr_s,15)
    bd5m=f["BD5M"]; dom_s=0
    if bd5m>70: dom_s=10
    elif bd5m>62: dom_s=8
    elif bd5m>55: dom_s=5
    elif bd5m>50: dom_s=2
    score+=min(dom_s,10)
    bv5m=f["BV5M"]; bv_w=chain_dna.get("bv_weight",1.0); vel_s=0
    for v,p in [(100,8),(60,7),(30,5),(15,3),(5,1)]:
        if bv5m>=v: vel_s=p; break
    score+=min(vel_s*bv_w,10)
    vg=f["VG"]; vg_s=0
    for v,p in [(3.0,5),(2.0,4),(1.5,3),(1.0,1)]:
        if vg>=v: vg_s=p; break
    score+=min(vg_s,5)
    va=f["VA"]; va_s=0
    for v,p in [(3.0,5),(2.0,4),(1.5,3),(1.0,1)]:
        if va>=v: va_s=p; break
    score+=min(va_s,5)
    lh=f["LH"]; lh_w=chain_dna.get("lh_weight",1.0)
    lh_s=(10 if lh>0.25 else 8 if lh>0.15 else 6 if lh>0.10 else 3 if lh>0.05 else 0)
    score+=min(lh_s*lh_w,10)
    hgr_s=d.get("hgr_signal","stagnan"); hgr_w=chain_dna.get("hgr_weight",1.0)
    hgr_pts=(10 if hgr_s=="naik cepat" else 6 if hgr_s=="naik perlahan" else 1)
    score+=min(hgr_pts*hgr_w,10)
    ofs=f["OFS"]; ofs_w=chain_dna.get("ofs_weight",1.0); score+=min((ofs/10)*ofs_w,15)
    vds_full=f["VDS_FULL"]; vds_w=chain_dna.get("vds_weight",1.0); score+=min((vds_full/10)*vds_w,10)
    wc=f["WC"]; wc_w=chain_dna.get("wc_weight",1.0)
    if wc>30: score-=10*wc_w
    elif wc>20: score-=5*wc_w
    if lh<0.03: score-=15
    elif lh<0.05: score-=8
    nflags=len(fake_flags); fw=chain_dna.get("fake_weight",1.0)
    if nflags>=4: score-=10*fw
    elif nflags>=2: score-=5*fw
    elif nflags>=1: score-=2*fw
    if f["MC_SCORE"]<0.5: score-=8
    if f["DRS"]>0.5: score-=12
    if f["EQS"]<30: score-=5
    if f["LDR"]>3.0: score-=5
    return max(0,min(100,int(score)))
def runner_status(f,d):
    bp5m=f["BP5M"]; bp1h=f["BP1H"]; vr5m=f["VR5M"]; bv5m=f["BV5M"]; bd5m=f["BD5M"]; va=f["VA"]; mcs=f["MCS"]; eqs=f["EQS"]
    hgr = d.get("hgr_signal","stagnan")
    holder_ok = hgr in ["naik cepat","naik perlahan"]
    if bp5m>2.5 and vr5m>0.4 and bv5m>30 and bd5m>65 and bp1h>1.4: return "🚀 PARABOLIC",5
    if bp5m>=2.0 and bp1h>=1.3 and bv5m>15 and va>1.3 and holder_ok: return "💥 STRONG RUNNER",4
    if bp5m>=1.5 and bp1h>=1.1 and bd5m>=55 and mcs>0.4 and holder_ok: return "✅ CONFIRMED RUNNER",3
    if bp5m>=1.2 and vr5m>=0.05 and bv5m>=3 and bd5m>=50: return "🌱 EARLY RUNNER",2
    if bp5m>=1.0: return "📋 WATCHLIST",1
    return "😴 IDLE",0
def bp_lbl(v):
    if v>3.0: return "PARABOLIC/FOMO 🔴"
    if v>2.5: return "VERY STRONG 🟠"
    if v>2.0: return "STRONG 🟡"
    if v>1.5: return "HEALTHY 🟢"
    if v>1.2: return "WATCHLIST 🔵"
    return "WEAK ⚪"
def vr_lbl(v):
    if v>1.0: return "PARABOLIC 🔴"
    if v>0.6: return "STRONG RUNNER 🟠"
    if v>0.3: return "TRENDING 🟡"
    if v>0.15: return "HEALTHY 🟢"
    if v>0.05: return "MULAI HIDUP 🔵"
    return "SEPI ⚪"
def ofs_lbl(v):
    if v>=70: return "HIGH (organic viral) 🌱"
    if v>=45: return "MEDIUM (mixed) 🟡"
    return "LOW (manipulated?) ⚠️"
def eqs_lbl(v):
    if v>=80: return "EXCELLENT 🏆"
    if v>=60: return "GOOD 🟢"
    if v>=40: return "MODERATE 🟡"
    return "POOR ⚠️"
def wc_lbl(v):
    if v>30: return "DANGEROUS ❌"
    if v>20: return "RISKY ⚠️"
    return "HEALTHY 🟢"
def phase_emoji(phase_no):
    return ["⚪","🔵","🟢","🟡","🟠","🔴"][min(phase_no,5)]

def analyze(d):
    if not d: return None
    f=run_formula(d)
    ffl=detect_fake_pump(f,d)
    vs,vsigs=calc_viral_score(d,f); d["viral_score"]=vs
    conf=calc_confidence_v5(f,d,vs,ffl)
    rs,rank=runner_status(f,d)
    tfs=tf_signal(f)
    phase_no,phase_name,phase_action=detect_parabolic_phase(f,d)
    is_elite,elite_passed,elite_total,elite_checks=check_elite_runner(f,d)
    if rank<MIN_RUNNER_RANK: return None
    if vs<VIRAL_SCORE_MIN: return None
    if len(ffl)>=5: return None
    if phase_no==5: return None
    if f["VG"]<0.8 and f["VR5M"]<0.01 and f["BP5M"]>1.5: return None
    if conf < MIN_CONFIDENCE: return None
    return {"d":d,"f":f,"conf":conf,"runner":rs,"runner_rank":rank,"ffl":ffl,"is_fake":len(ffl)>=3,
            "tfs":tfs,"viral_score":vs,"viral_label":viral_label(vs),
            "viral_signals":vsigs,"phase_no":phase_no,"phase_name":phase_name,
            "phase_action":phase_action,"is_elite":is_elite,"elite_passed":elite_passed,
            "elite_total":elite_total,"elite_checks":elite_checks}

def format_token(rank_no, result):
    d=result["d"]; f=result["f"]; c=result["conf"]
    vs=result["viral_score"]; vl=result["viral_label"]; pno=result["phase_no"]
    elite_line = "🏆 *ELITE RUNNER!*\n" if result["is_elite"] else ""
    fake_warn = ""
    if result["ffl"]: fake_warn = "⚠️ *Risk:* " + ", ".join(result["ffl"][:2]) + "\n"
    bar_filled=int(c/10); conf_bar="█"*bar_filled+"░"*(10-bar_filled)
    ofs_bar="█"*int(f["OFS"]/10)+"░"*(10-int(f["OFS"]/10))
    eqs_bar="█"*int(f["EQS"]/10)+"░"*(10-int(f["EQS"]/10))
    holders=d.get("holder_count",0); top10=d.get("top10_pct",0)
    hgr_s=d.get("hgr_signal","stagnan"); hgr_emoji="🚀" if hgr_s=="naik cepat" else ("📈" if hgr_s=="naik perlahan" else "😐")
    tw=d.get("twitter",""); tg=d.get("telegram",""); web=d.get("website","")
    social_txt=""
    if tw: social_txt += f"[𝕏]({tw}) "
    if tg: social_txt += f"[✈️]({tg}) "
    if web: social_txt += f"[🌐]({web})"
    if social_txt: social_line = f"🌍 {social_txt.strip()}\n"
    else: social_line = ""
    return (
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"#{rank_no} {result['runner']}\n"
        f"*{d['symbol']}*  ⚡SOL  •  Age: {age_fmt(d['created_at'])}\n"
        f"{social_line}"
        f"{elite_line}"
        f"{phase_emoji(pno)} {result['phase_name']} — {result['phase_action']}\n"
        f"🧬 VIRAL: {vs}/100 {vl}\n"
        f"💰 MCap: ${d['mc']:,.0f} | Liq: ${d['liq']:,.0f}\n"
        f"📈 5M: {d['pc_m5']:+.1f}% | 1H: {d['pc_h1']:+.1f}% | 24H: {d['pc_h24']:+.1f}%\n"
        f"⚡ BP5M: {f['BP5M']:.2f} {bp_lbl(f['BP5M'])} | BP1H: {f['BP1H']:.2f} {bp_lbl(f['BP1H'])}\n"
        f"🌱 OFS: {f['OFS']:.0f}/100 {ofs_lbl(f['OFS'])} `[{ofs_bar}]`\n"
        f"🎯 EQS: {f['EQS']:.0f}/100 {eqs_lbl(f['EQS'])} `[{eqs_bar}]`\n"
        f"👥 Holders: {holders:,} | Top10: {top10:.0f}% {wc_lbl(top10)}\n"
        f"🔄 HGR: {hgr_s} {hgr_emoji}\n"
        f"{fake_warn}"
        f"🎯 CONFIDENCE: {c}/100 `[{conf_bar}]`\n"
        f"`{d['address'] or d['pair_addr']}`"
    )

bot=telebot.TeleBot(BOT_TOKEN, parse_mode="Markdown")
paused=False
def send_all(text):
    for cid in get_chat_ids():
        try: bot.send_message(cid, text, parse_mode="Markdown", disable_web_page_preview=True); time.sleep(0.4)
        except: pass

scan_count=0
def collect_all_pools():
    all_pools=[]; net="solana"
    trending1=gt_trending(net,1); trending2=gt_trending(net,2); new_pools=gt_new(net)
    for p in trending1: all_pools.append((p,net))
    for p in trending2: all_pools.append((p,net))
    for p in new_pools: all_pools.append((p,net))
    return all_pools
def enrich_single(d):
    d=fetch_real_volume(d)
    d=enrich_viral_data(d)
    return d

def run_top5_scan():
    global scan_count
    if paused: return
    scan_count+=1
    print(f"\n[{now_str()}] ═══ SCAN #{scan_count} MULAI ═══")
    pool_list=collect_all_pools()
    print(f"[{now_str()}] Pool terkumpul: {len(pool_list)}")
    candidates=[]; seen_addr=set(); seen_sym=set()
    for pool, net in pool_list:
        try:
            pa=(pool.get("attributes")or{}).get("address","")
            if not pa or pa in seen_addr: continue
            seen_addr.add(pa)
            d=parse_pool(pool,net)
            if not d: continue
            sym=d["symbol"].upper()
            if sym in seen_sym: continue
            seen_sym.add(sym)
            if not pre_filter(d): continue
            candidates.append(d)
        except: pass
    print(f"[{now_str()}] Kandidat awal: {len(candidates)}")
    social_filtered=[]; social_skip=0
    for d in candidates:
        mint=d.get("address","")
        is_pf=d.get("is_pumpfun", False)
        social=check_pumpfun_socials(mint, is_pf)
        if social["has_social"]:
            d["twitter"]=social["twitter"]; d["telegram"]=social["telegram"]; d["website"]=social["website"]
            social_filtered.append(d)
        else: social_skip+=1
    candidates=social_filtered
    print(f"[{now_str()}] Social filter: {social_skip} skipped, {len(candidates)} remain")
    enriched=[]
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures=[executor.submit(enrich_single, d) for d in candidates]
        for future in as_completed(futures): enriched.append(future.result())
    enriched = [d for d in enriched if not (d.get("age_minutes",0)>60 and d.get("pc_h24",0)<-50)]
    results=[]
    for d in enriched:
        r=analyze(d)
        if r: results.append(r)
    print(f"[{now_str()}] Lolos analisa: {len(results)}")
    if not results:
        send_all(f"⏰ *SCAN #{scan_count}* — `{ts_str()}`\n\n😔 Tidak ada VIRAL RUNNER.\n_/pause | /scan | /status | /help_")
        return
    results.sort(key=lambda x:(x["is_elite"], x["runner_rank"], x["f"]["EQS"], x["viral_score"], x["conf"]), reverse=True)
    top5=results[:5]
    send_all(f"🏆 *TOP {len(top5)} RUNNER — SCAN #{scan_count}*\n⏰ `{ts_str()}`\n{'━'*30}")
    time.sleep(1)
    for i,r in enumerate(top5,1):
        send_all(format_token(i, r)); time.sleep(1.5)
    elite_count=sum(1 for r in top5 if r["is_elite"])
    send_all(f"✅ *Scan #{scan_count} selesai*\n🏆 Runner: `{len(results)}` | ⭐ Elite: `{elite_count}`\n🧬 Top Viral: `{top5[0]['viral_score']}/100`\n_/pause | /scan | /status | /help_")
    print(f"[{now_str()}] ═══ SCAN #{scan_count} SELESAI ═══\n")

def scan_loop():
    time.sleep(10)
    while True:
        try: run_top5_scan()
        except: time.sleep(30)
        time.sleep(SEND_INTERVAL)

@bot.message_handler(commands=["status"])
def cmd_status(msg):
    bot.send_message(msg.chat.id, f"🤖 *SNIPER BOT v5.3*\n▶️ Status: {'⏸ PAUSED' if paused else '✅ RUNNING'}\n🔁 Interval: `{SEND_INTERVAL}s`\n📈 Scan ke: `#{scan_count}`\n/pause | /scan | /status | /help", parse_mode="Markdown")

@bot.message_handler(commands=["scan"])
def cmd_scan_now(msg):
    bot.send_message(msg.chat.id, "🔄 Manual scan...")
    threading.Thread(target=run_top5_scan, daemon=True).start()

@bot.message_handler(commands=["pause"])
def cmd_pause(msg):
    global paused; paused=not paused
    bot.send_message(msg.chat.id, f"Bot {'⏸ DIJEDA' if paused else '▶️ DILANJUTKAN'}.")

@bot.message_handler(func=lambda m: True)
def handle_any(msg):
    bot.send_message(msg.chat.id, "Perintah:\n/status | /scan | /pause | /help")

def main():
    print("="*65)
    print("  MEME COIN SNIPER BOT v5.3 — READY")
    print("="*65)
    send_all(f"🚀 *SNIPER BOT v5.3 AKTIF*\n⏰ `{ts_str()}`\n/status | /scan | /pause | /help")
    threading.Thread(target=scan_loop, daemon=True).start()
    print(f"[{now_str()}] Scan thread aktif.")
    try: bot.infinity_polling(timeout=30, long_polling_timeout=20)
    except KeyboardInterrupt: print(f"\n[{now_str()}] Bot dihentikan.")
    except: time.sleep(5); main()

if __name__=="__main__":
    main()
EOF