"""Coupang Marketplace API + supplier purchase adapter. Python 3.10+, stdlib only.
All mutations require --execute AND an exact confirmation token.
"""
import argparse, datetime as dt, hashlib, hmac, json, os, sqlite3, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path

BASE = 'https://api-gateway.coupang.com'
PRODUCTS = '/v2/providers/seller_api/apis/api/v1/marketplace/seller-products'

class ApiError(Exception): pass

def signed_header(access, secret, method, path, query='', timestamp=None):
    stamp = timestamp or dt.datetime.now(dt.timezone.utc).strftime('%y%m%dT%H%M%SZ')
    digest = hmac.new(secret.encode(), (stamp + method.upper() + path + query).encode(), hashlib.sha256).hexdigest()
    return f'CEA algorithm=HmacSHA256, access-key={access}, signed-date={stamp}, signature={digest}'

def request(method, url, headers=None, payload=None):
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = resp.read().decode('utf-8')
            return json.loads(data) if data else {}
    except urllib.error.HTTPError as exc:
        error = exc.read().decode('utf-8', errors='replace')[:1200]
        raise ApiError(f'HTTP {exc.code}: {error}') from None

class Coupang:
    def __init__(self, access, secret, vendor):
        if not all([access, secret, vendor]): raise ApiError('Set COUPANG_ACCESS_KEY, COUPANG_SECRET_KEY, COUPANG_VENDOR_ID')
        self.access, self.secret, self.vendor = access, secret, vendor
    def call(self, method, path, params=None, payload=None):
        query = urllib.parse.urlencode(params or {}, doseq=True)
        headers = {'Authorization': signed_header(self.access, self.secret, method, path, query),
                   'X-Requested-By': self.vendor, 'X-MARKET': 'KR', 'Content-Type': 'application/json;charset=UTF-8'}
        return request(method, BASE + path + ('?' + query if query else ''), headers, payload)
    def list_products(self, limit=10, token=None):
        p = {'vendorId': self.vendor, 'maxPerPage': limit}
        if token: p['nextToken'] = token
        return self.call('GET', PRODUCTS, p)
    def get_product(self, product_id): return self.call('GET', PRODUCTS + '/' + str(int(product_id)))
    def create_product(self, data):
        if data.get('vendorId') != self.vendor: raise ApiError('vendorId mismatch')
        for key in ('sellerProductName','saleStartedAt','saleEndedAt','items','returnCenterCode','outboundShippingPlaceCode'):
            if not data.get(key): raise ApiError(f'Missing product field: {key}')
        if not isinstance(data['items'], list): raise ApiError('items must be an array')
        return self.call('POST', PRODUCTS, payload=data)
    def orders(self, from_date, to_date, status='ACCEPT'):
        if status not in ('ACCEPT','INSTRUCT','DEPARTURE','DELIVERING','FINAL_DELIVERY','NONE_TRACKING'):
            raise ApiError('Invalid status')
        return self.call('GET', f'/v2/providers/openapi/apis/api/v5/vendors/{self.vendor}/ordersheets',
                         {'createdAtFrom': from_date, 'createdAtTo': to_date, 'status': status, 'maxPerPage': 50})
    def order(self, order_id):
        return self.call('GET', f'/v2/providers/openapi/apis/api/v5/vendors/{self.vendor}/{int(order_id)}/ordersheets')
    def upload_invoice(self, body):
        if not isinstance(body, list) or not body: raise ApiError('Invoice payload must be a nonempty array')
        return self.call('POST', f'/v2/providers/openapi/apis/api/v4/vendors/{self.vendor}/orders/invoices', payload=body)

class Journal:
    def __init__(self, filename):
        self.db = sqlite3.connect(filename)
        self.db.execute('CREATE TABLE IF NOT EXISTS events (key TEXT PRIMARY KEY, status TEXT NOT NULL, response TEXT)')
        self.db.commit()
    def get(self, key): return self.db.execute('SELECT status,response FROM events WHERE key=?',(key,)).fetchone()
    def put(self, key, status, response):
        self.db.execute('INSERT OR REPLACE INTO events VALUES (?,?,?)', (key,status,json.dumps(response,ensure_ascii=False)))
        self.db.commit()

class Supplier:
    """Configurable HTTPS JSON supplier API. No universal supplier endpoint exists."""
    def __init__(self, url, token):
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != 'https' or not parsed.netloc: raise ApiError('SUPPLIER_ORDER_URL must be HTTPS')
        if not token: raise ApiError('SUPPLIER_API_TOKEN required')
        self.url, self.token = url, token
    def place_order(self, body, key):
        headers = {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json', 'Idempotency-Key': key}
        return request('POST', self.url, headers, body)

def load(path): return json.loads(Path(path).read_text(encoding='utf-8'))
def write(path, obj): Path(path).write_text(json.dumps(obj,ensure_ascii=False,indent=2), encoding='utf-8')

def main(argv=None):
    p=argparse.ArgumentParser(description='Coupang seller API / supplier ordering')
    sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('products')
    a=sub.add_parser('product'); a.add_argument('id')
    a=sub.add_parser('orders'); a.add_argument('from_date'); a.add_argument('to_date'); a.add_argument('--status',default='ACCEPT')
    a=sub.add_parser('order'); a.add_argument('id')
    a=sub.add_parser('register'); a.add_argument('json_file'); a.add_argument('--execute',action='store_true'); a.add_argument('--confirm',default='')
    a=sub.add_parser('supplier-order'); a.add_argument('json_file'); a.add_argument('--key',required=True); a.add_argument('--execute',action='store_true'); a.add_argument('--confirm',default='')
    a=sub.add_parser('invoice'); a.add_argument('json_file'); a.add_argument('--execute',action='store_true'); a.add_argument('--confirm',default='')
    args=p.parse_args(argv)
    if args.cmd in ('register','supplier-order','invoice'):
        body=load(args.json_file)
        token={'register':'REGISTER','supplier-order':'PURCHASE','invoice':'SHIP'}[args.cmd]
        if not (args.execute and args.confirm == token):
            print(json.dumps({'mode':'DRY_RUN','action':args.cmd,'input_file':args.json_file,
                              'message':f'No request sent. To execute, add --execute --confirm {token}'},ensure_ascii=False,indent=2))
            return
        if args.cmd == 'supplier-order':
            key='supplier:'+args.key
            journal=Journal(os.getenv('AGENT_DB','agent_events.sqlite3'))
            if journal.get(key): raise ApiError('Order key already used; review supplier status before retrying')
            journal.put(key,'PENDING',{'warning':'Request may have reached supplier; check before retry'})
            supplier=Supplier(os.getenv('SUPPLIER_ORDER_URL',''),os.getenv('SUPPLIER_API_TOKEN',''))
            result=supplier.place_order(body,args.key)
            journal.put(key,'SENT',result)
            print(json.dumps(result,ensure_ascii=False,indent=2)); return
    c=Coupang(os.getenv('COUPANG_ACCESS_KEY'),os.getenv('COUPANG_SECRET_KEY'),os.getenv('COUPANG_VENDOR_ID'))
    if args.cmd=='products': result=c.list_products()
    elif args.cmd=='product': result=c.get_product(args.id)
    elif args.cmd=='orders': result=c.orders(args.from_date,args.to_date,args.status)
    elif args.cmd=='order': result=c.order(args.id)
    elif args.cmd=='register': result=c.create_product(body)
    elif args.cmd=='invoice': result=c.upload_invoice(body)
    else: raise ApiError('Unknown command')
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':
    try: main()
    except (ApiError, ValueError, KeyError, OSError) as e:
        print('ERROR:',str(e),file=sys.stderr); sys.exit(1)
