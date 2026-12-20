"""Ownerclan GraphQL bridge. Default is offline dry-run; no purchase without explicit flags."""
import os, json, argparse, sqlite3, hashlib, sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT=Path(__file__).parent
DB=ROOT/'orders.sqlite3'

def post(url, payload, headers=None):
    req=Request(url, data=json.dumps(payload,ensure_ascii=False).encode(),headers={'Content-Type':'application/json',**(headers or {})},method='POST')
    try:
        with urlopen(req,timeout=25) as r: return json.loads(r.read().decode())
    except HTTPError as e: raise RuntimeError(f'HTTP {e.code}: {e.read().decode()[:300]}') from e

class Ownerclan:
    def __init__(self, sandbox=True):
        self.sandbox=sandbox
        self.base='https://api-sandbox.ownerclan.com/v1/graphql' if sandbox else 'https://api.ownerclan.com/v1/graphql'
        self.auth_url='https://auth-sandbox.ownerclan.com/auth' if sandbox else 'https://auth.ownerclan.com/auth'
        self.token=None
    def login(self):
        username=os.getenv('OWNERCLAN_USERNAME'); password=os.getenv('OWNERCLAN_PASSWORD')
        if not username or not password: raise ValueError('Set OWNERCLAN_USERNAME and OWNERCLAN_PASSWORD locally; never paste into chat.')
        response=post(self.auth_url,{'service':'ownerclan','userType':'seller','username':username,'password':password})
        # Authentication response may differ across versions; accept common structures only.
        self.token=response.get('token') or response.get('accessToken') or (response.get('data') or {}).get('token')
        if not self.token: raise RuntimeError('Auth response has no recognized token field; inspect official schema securely.')
    def gql(self,query,variables=None):
        if not self.token:self.login()
        result=post(self.base,{'query':query,'variables':variables or {}},{'Authorization':f'Bearer {self.token}'})
        if result.get('errors'):raise RuntimeError('GraphQL errors: '+json.dumps(result['errors'],ensure_ascii=False))
        return result['data']
    def item(self,key):
        return self.gql('query Item($key:String!){item(key:$key){key name price shippingFee status options{price quantity optionAttributes{name value}}}}',{'key':key})['item']
    def search(self,term,limit=10):
        return self.gql('query Search($search:String!,$first:Int!){allItems(search:$search,first:$first){edges{node{key name price shippingFee status}}pageInfo{hasNextPage endCursor}}}',{'search':term,'first':limit})['allItems']
    def simulate(self,order):
        return self.gql('mutation Simulate($input:OrderInput!){simulateCreateOrder(input:$input){itemAmounts{amount itemKey} shippingAmount extraShippingFeeExists}}',{'input':order})['simulateCreateOrder']
    def create(self,order):
        return self.gql('mutation Create($input:OrderInput!){createOrder(input:$input){key status note}}',{'input':order})['createOrder']
    def order(self,key):
        return self.gql('query Order($key:String!){order(key:$key){key status products{itemKey quantity trackingNumber shippingCompanyName}}}',{'key':key})['order']

def validate(order):
    recipient=order.get('recipient') or {}; addr=recipient.get('destinationAddress') or {}
    for name,value in [('recipient.name',recipient.get('name')),('recipient.phoneNumber',recipient.get('phoneNumber')),('postalCode',addr.get('postalCode')),('addr1',addr.get('addr1'))]:
        if not value:raise ValueError('Missing '+name)
    if not order.get('products'):raise ValueError('No products')
    for p in order['products']:
        if not p.get('itemKey') or not isinstance(p.get('quantity'),int) or p['quantity']<1:raise ValueError('Invalid product')
        p.setdefault('optionAttributes',[])

def db():
    conn=sqlite3.connect(DB)
    conn.execute('CREATE TABLE IF NOT EXISTS order_log (external_id TEXT PRIMARY KEY, digest TEXT NOT NULL, status TEXT NOT NULL, supplier_response TEXT)')
    conn.commit();return conn

def main():
    parser=argparse.ArgumentParser(description='Ownerclan API safe bridge')
    parser.add_argument('command',choices=['search','item','simulate','purchase','status'])
    parser.add_argument('--value',help='search keyword / product key / supplier order key')
    parser.add_argument('--order',help='path to JSON order file')
    parser.add_argument('--production',action='store_true',help='Use real production API')
    parser.add_argument('--confirm-purchase',action='store_true',help='Required to place an actual supplier order')
    parser.add_argument('--max-total',type=int,default=0,help='Maximum simulated order total in KRW')
    args=parser.parse_args(); client=Ownerclan(sandbox=not args.production)
    if args.command in ('search','item','status'):
        if not args.value:parser.error('--value is required')
        result=client.search(args.value) if args.command=='search' else client.item(args.value) if args.command=='item' else client.order(args.value)
        print(json.dumps(result,ensure_ascii=False,indent=2));return
    if not args.order:parser.error('--order is required')
    data=json.loads(Path(args.order).read_text(encoding='utf-8'))
    external_id=data['external_order_id']; order=data['ownerclan_order'];validate(order)
    digest=hashlib.sha256(json.dumps(order,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    if args.command=='purchase':
        if not (args.production and args.confirm_purchase and args.max_total>0):
            raise SystemExit('PURCHASE BLOCKED: require --production --confirm-purchase --max-total AMOUNT')
    conn=db();existing=conn.execute('SELECT status,digest FROM order_log WHERE external_id=?',(external_id,)).fetchone()
    if existing and args.command=='purchase':raise SystemExit('DUPLICATE BLOCKED: '+external_id+' status='+existing[0])
    simulation=client.simulate(order)
    amount=sum(int(x['amount']) for group in simulation for x in group['itemAmounts'])+sum(int(x['shippingAmount']) for x in simulation)
    print(json.dumps({'external_order_id':external_id,'simulation':simulation,'estimated_total_krw':amount},ensure_ascii=False,indent=2))
    if args.command=='simulate':return
    if amount>args.max_total:raise SystemExit(f'PURCHASE BLOCKED: {amount} > max {args.max_total}')
    # Reserve the ID before calling remote API: uncertain network failures require manual reconciliation.
    conn.execute('INSERT INTO order_log VALUES(?,?,?,?)',(external_id,digest,'pending',None));conn.commit()
    try:
        response=client.create(order)
        conn.execute('UPDATE order_log SET status=?,supplier_response=? WHERE external_id=?',('submitted',json.dumps(response,ensure_ascii=False),external_id));conn.commit()
        print('SUBMITTED:',json.dumps(response,ensure_ascii=False,indent=2))
    except Exception:
        conn.execute('UPDATE order_log SET status=? WHERE external_id=?',('unknown_check_manually',external_id));conn.commit()
        raise

if __name__=='__main__':main()
