"""Safe offline order mapping pipeline. Never sends live orders."""
import argparse,csv,json,hashlib,sqlite3
from pathlib import Path
ROOT=Path(__file__).parent

def convert_order(order, mapping):
    if order.get('status') not in ('ACCEPT','READY_FOR_SHIPMENT'):
        raise ValueError('Order not eligible for fulfilment')
    recipient=order.get('recipient',{})
    for k in ('name','phoneNumber','postalCode','address'):
        if not recipient.get(k):raise ValueError('Missing recipient field: '+k)
    products=[]
    for item in order.get('items',[]):
        sku=str(item.get('vendorItemId',''))
        if sku not in mapping:raise ValueError('Unmapped Coupang vendorItemId: '+sku)
        qty=item.get('quantity')
        if type(qty) is not int or qty<1:raise ValueError('Invalid quantity')
        products.append({'itemKey':mapping[sku],'quantity':qty,'optionAttributes':[]})
    if not products:raise ValueError('Empty order')
    return {'external_order_id':str(order['orderId']), 'ownerclan_order':{
        'recipient':{'name':recipient['name'],'phoneNumber':recipient['phoneNumber'],
          'destinationAddress':{'postalCode':recipient['postalCode'],'addr1':recipient['address']}},
        'products':products}}

def prepare(source,mapping_file,outdir):
    mapping={}
    with open(mapping_file,encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            if row['coupang_vendor_item_id'] in mapping:raise ValueError('Duplicate SKU mapping')
            mapping[row['coupang_vendor_item_id']]=row['ownerclan_item_key']
    orders=json.loads(Path(source).read_text(encoding='utf-8'))
    out=Path(outdir);out.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(out/'journal.sqlite3')
    conn.execute('CREATE TABLE IF NOT EXISTS prepared (order_id TEXT PRIMARY KEY, digest TEXT, state TEXT)')
    results=[]
    for order in orders:
        oid=str(order.get('orderId',''))
        try:
            payload=convert_order(order,mapping)
            digest=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            existing=conn.execute('SELECT digest FROM prepared WHERE order_id=?',(oid,)).fetchone()
            if existing:
                if existing[0]!=digest:raise ValueError('Order changed: manual review required')
                results.append({'orderId':oid,'result':'already_prepared'});continue
            # No supplier request is made: a human must review every prepared order.
            target=out/f'order_{oid}.json'
            target.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
            conn.execute('INSERT INTO prepared VALUES(?,?,?)',(oid,digest,'awaiting_manual_review'))
            results.append({'orderId':oid,'result':'prepared_for_review'})
        except Exception as exc:results.append({'orderId':oid,'result':'blocked','reason':str(exc)})
    conn.commit();conn.close()
    return results

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--orders',default='sample_orders.json');p.add_argument('--mapping',default='sku_mapping.csv');p.add_argument('--output',default='output');a=p.parse_args()
    print(json.dumps(prepare(a.orders,a.mapping,a.output),ensure_ascii=False,indent=2))
