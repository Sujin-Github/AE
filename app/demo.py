"""Clearly separated fake demo metrics, never represented as real sales."""
import random,datetime
from . import db

SAMPLE=[
 {'sku':'DEMO-POTATO-01','name':'스테인리스 Y형 감자칼','category':'주방용품','description':'스테인리스 칼날, Y형 손잡이. 크기와 소재는 실제 제품정보 확인 필요.','supplier_cost_krw':2900,'shipping_cost_krw':1200,'sale_price_krw':7900,'stock':30,'fee_rate':.11},
 {'sku':'DEMO-COTTON-02','name':'순면 면봉 1000개','category':'생활용품','description':'면봉 1000개 구성. 상세 규격은 공급사 정보 확인 필요.','supplier_cost_krw':3500,'shipping_cost_krw':800,'sale_price_krw':9500,'stock':80,'fee_rate':.11},
 {'sku':'DEMO-CASE-03','name':'다용도 소형 정리함','category':'생활용품','description':'다용도 정리함. 실제 색상과 크기 확인 필요.','supplier_cost_krw':4500,'shipping_cost_krw':1300,'sale_price_krw':11900,'stock':40,'fee_rate':.11}
]

def seed():
    db.init()
    if db.rows("SELECT sku FROM catalog WHERE sku LIKE 'DEMO-%'"):return False
    for p in SAMPLE:db.upsert_catalog(p)
    rng=random.Random(12);today=datetime.date.today()
    with db.connect() as conn:
        for i in range(21):
            day=(today-datetime.timedelta(days=20-i)).isoformat()
            for p in SAMPLE:
                sold=rng.randint(0,2)
                if sold:
                    price=p['sale_price_krw'];fee=round(price*p['fee_rate']);
                    conn.execute('INSERT OR IGNORE INTO sales VALUES(?,?,?,?,?,?,?,?,?)',
                      (f'DEMO-{day}-{p["sku"]}',day,p['sku'],sold,sold*price,sold*p['supplier_cost_krw'],sold*fee,sold*p['shipping_cost_krw'],'completed'))
                imps=rng.randint(100,1300);clicks=rng.randint(1,max(1,int(imps*.025)))
                ad_orders=min(clicks,rng.randint(0,1));spend=clicks*rng.randint(140,320)
                conn.execute('INSERT OR IGNORE INTO ads VALUES(?,?,?,?,?,?,?)',
                      (day,p['sku'],imps,clicks,ad_orders,ad_orders*p['sale_price_krw'],spend))
    db.log('demo','FAKE DEMO DATA CREATED: not real revenue')
    return True

def remove():
    db.init()
    with db.connect() as conn:
        conn.execute("DELETE FROM sales WHERE sale_id LIKE 'DEMO-%'")
        conn.execute("DELETE FROM ads WHERE sku LIKE 'DEMO-%'")
        conn.execute("DELETE FROM proposals WHERE sku LIKE 'DEMO-%'")
        conn.execute("DELETE FROM catalog WHERE sku LIKE 'DEMO-%'")
    db.log('demo','FAKE DEMO DATA REMOVED')
