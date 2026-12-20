"""Coupang official HMAC integration. GET supported; product POST requires full seller-provided API payload + approval."""
import datetime,hashlib,hmac,json,os,gzip,urllib.parse,urllib.request,urllib.error

BASE='https://api-gateway.coupang.com'
PRODUCTS='/v2/providers/seller_api/apis/api/v1/marketplace/seller-products'
class CoupangError(RuntimeError):pass

def sign(access,secret,method,path,query='',stamp=None):
    date=stamp or datetime.datetime.now(datetime.timezone.utc).strftime('%y%m%dT%H%M%SZ')
    digest=hmac.new(secret.encode('utf-8'),(date+method.upper()+path+query).encode('utf-8'),hashlib.sha256).hexdigest()
    return f'CEA algorithm=HmacSHA256, access-key={access}, signed-date={date}, signature={digest}'

def _request(req):
    try:
        with urllib.request.urlopen(req,timeout=25) as resp:
            raw=resp.read()
            if resp.headers.get('Content-Encoding','').lower()=='gzip' or raw[:2]==b'\x1f\x8b': raw=gzip.decompress(raw)
            return json.loads(raw.decode('utf-8')) if raw else {}
    except urllib.error.HTTPError as exc:
        raw=exc.read(); raw=gzip.decompress(raw) if raw[:2]==b'\x1f\x8b' else raw
        detail=raw.decode('utf-8',errors='replace')[:500]
        # API errors do not include client secret; never print headers or credentials.
        raise CoupangError(f'HTTP {exc.code}: {detail}') from None
    except urllib.error.URLError as exc:raise CoupangError(f'Network error: {exc.reason}') from None

class Client:
    def __init__(self):
        self.access=os.getenv('COUPANG_ACCESS_KEY','');self.secret=os.getenv('COUPANG_SECRET_KEY','');self.vendor=os.getenv('COUPANG_VENDOR_ID','')
        if not self.access or not self.secret or not self.vendor:raise CoupangError('COUPANG_ACCESS_KEY, COUPANG_SECRET_KEY, COUPANG_VENDOR_ID required')
    def call(self,method,path,params=None,body=None):
        if not path.startswith('/v2/'):raise CoupangError('Invalid Coupang path')
        query=urllib.parse.urlencode(params or {},doseq=True)
        payload=json.dumps(body,ensure_ascii=False).encode('utf-8') if body is not None else None
        headers={'Authorization':sign(self.access,self.secret,method,path,query),
                 'X-Requested-By':self.vendor,'X-MARKET':'KR','Content-Type':'application/json;charset=UTF-8','Accept-Encoding':'gzip'}
        request=urllib.request.Request(BASE+path+('?' + query if query else ''),data=payload,method=method,headers=headers)
        return _request(request)
    def list_products(self,limit=10):
        return self.call('GET',PRODUCTS,{'vendorId':self.vendor,'maxPerPage':min(int(limit),100)})
    def create_product(self,payload):
        if not isinstance(payload,dict):raise CoupangError('Payload must be object')
        if str(payload.get('vendorId'))!=str(self.vendor):raise CoupangError('vendorId mismatch')
        # This is deliberately not a schema substitution: actual required category/product notices
        # and image attributes must be supplied based on Coupang category metadata.
        for field in ('sellerProductName','saleStartedAt','saleEndedAt','items','returnCenterCode','outboundShippingPlaceCode'):
            if not payload.get(field):raise CoupangError(f'Missing {field}')
        if not isinstance(payload['items'],list) or not payload['items']:raise CoupangError('items must be a nonempty list')
        if len(str(payload['sellerProductName']))>100:raise CoupangError('sellerProductName too long')
        return self.call('POST',PRODUCTS,body=payload)
    def list_orders(self,date_from,date_to,status='ACCEPT'):
        if status not in ('ACCEPT','INSTRUCT','DEPARTURE','DELIVERING','FINAL_DELIVERY','NONE_TRACKING'):
            raise CoupangError('Unsupported order status')
        return self.call('GET',f'/v2/providers/openapi/apis/api/v5/vendors/{self.vendor}/ordersheets',
            {'createdAtFrom':date_from,'createdAtTo':date_to,'status':status,'maxPerPage':50})
