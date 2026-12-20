"""Validated CSV ingestion. Uploaded performance files should be aggregated, without PII."""
import csv,io
from . import db

def _records(content):
    if isinstance(content,bytes):content=content.decode('utf-8-sig')
    return csv.DictReader(io.StringIO(content.lstrip('\ufeff')))

def import_catalog(content):
    db.init();ok=0
    for item in _records(content):
        p={'sku':item['sku'].strip(),'name':item['name'].strip(),'category':item['category'].strip(),
           'supplier_cost_krw':int(item['supplier_cost_krw']),'shipping_cost_krw':int(item['shipping_cost_krw']),
           'sale_price_krw':int(item['sale_price_krw']),'stock':int(item['stock']),
           'fee_rate':float(item.get('fee_rate') or .11),'description':item.get('description',''),
           'ownerclan_key':item.get('ownerclan_key','')}
        db.upsert_catalog(p);ok+=1
    db.log('import',f'catalog rows={ok}');return ok

def import_sales(content):
    db.init();ok=0
    with db.connect() as conn:
        for row in _records(content):
            sku=row['sku'];qty=int(row['quantity']);amounts=[int(row[k]) for k in ('revenue_krw','cost_krw','fee_krw','shipping_krw')]
            if qty<1 or any(x<0 for x in amounts):raise ValueError('Invalid sales row')
            if row.get('status','completed') not in ('completed','cancelled','returned'):raise ValueError('Invalid status')
            conn.execute('INSERT INTO sales VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(sale_id) DO UPDATE SET sold_date=excluded.sold_date,sku=excluded.sku,quantity=excluded.quantity,revenue_krw=excluded.revenue_krw,cost_krw=excluded.cost_krw,fee_krw=excluded.fee_krw,shipping_krw=excluded.shipping_krw,status=excluded.status',
                 (row['sale_id'],row['sold_date'],sku,qty,*amounts,row.get('status','completed')))
            ok+=1
    db.log('import',f'sales rows={ok}');return ok

def import_ads(content):
    db.init();ok=0
    with db.connect() as conn:
        for row in _records(content):
            numbers=[int(row[k]) for k in ('impressions','clicks','ad_orders','attributed_revenue_krw','spend_krw')]
            if any(x<0 for x in numbers) or numbers[1]>numbers[0] or numbers[2]>numbers[1]:raise ValueError('Invalid ad counts')
            conn.execute('INSERT INTO ads VALUES(?,?,?,?,?,?,?) ON CONFLICT(date,sku) DO UPDATE SET impressions=excluded.impressions,clicks=excluded.clicks,ad_orders=excluded.ad_orders,attributed_revenue_krw=excluded.attributed_revenue_krw,spend_krw=excluded.spend_krw',
                         (row['date'],row['sku'],*numbers));ok+=1
    db.log('import',f'ad rows={ok}');return ok
