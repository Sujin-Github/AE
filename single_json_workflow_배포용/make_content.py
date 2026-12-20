"""한 파일 products.json에 모든 상품 저장. 기본: AI 없이 생성만 수행."""
from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import io
import json
import logging
import os
import re
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from urllib.parse import urlsplit

import bleach
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from PIL import Image

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=False)
LOG = logging.getLogger("products")
OWNER_API = "https://api.ownerclan.com/v1/graphql"
COUPANG_HOST = "https://api-gateway.coupang.com"
META_PATH = "/v2/providers/seller_api/apis/api/v1/marketplace/meta/category-related-metas/display-category-codes/{code}"
EXCLUDED = {"PROHIBIT","ATTR_H_FOOD","ATTR_MEDICAL","ATTR_OVERSEA","ATTR_OVERSEA_DIRECT","ATTR_OVERSEA_DELI"}
FIELDS = """
key name model production origin content images(size: auto) pricePolicy fixedPrice
shippingFee shippingType status openmarketSellable attributes adultOnly taxFree
searchKeywords metadata options { price quantity optionAttributes { name value } }
"""

class PauseLLM(RuntimeError):
    pass


def safe(value):
    text = str(value)
    secrets = [v for k,v in os.environ.items() if len(v)>=4 and any(t in k.upper() for t in ("KEY","SECRET","TOKEN","PASSWORD"))]
    for secret in sorted(secrets,key=len,reverse=True):
        text = text.replace(secret,"[REDACTED]")
    return re.sub(r"(?i)Bearer\s+\S+","Bearer [REDACTED]",text)


def sha(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def save_store(path,data):
    """JSON 전체를 임시 파일에 작성 후 원자적으로 교체. 비밀키는 저장하지 않음."""
    path=Path(path)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,
                                        prefix=path.name+".",suffix=".tmp",delete=False) as f:
            tmp=Path(f.name)
            json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
            f.write("\n"); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp and tmp.exists():
            tmp.unlink()


def load_store(path):
    data=json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if data.get("format_version")!=1:
        raise ValueError("지원하지 않는 products.json 형식")
    for key in ("settings","ready","review","uploads","cache"):
        if not isinstance(data.get(key),dict):
            raise ValueError(f"products.json의 {key} 객체가 필요합니다.")
    return data


@contextmanager
def store_lock(path):
    """동시 실행 금지. 잠금파일은 정상 종료 시 제거."""
    lock=Path(str(path)+".lock")
    try:
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError:
        raise RuntimeError(f"다른 실행 또는 이전 강제 종료 잠금: {lock}. 프로세스 확인 후 제거하세요.")
    try:
        with os.fdopen(fd,"w") as f:
            f.write(str(os.getpid()))
        yield
    finally:
        lock.unlink(missing_ok=True)


def signed_header(method,path,query=""):
    access=os.getenv("COUPANG_ACCESS_KEY","").strip()
    secret=os.getenv("COUPANG_SECRET_KEY","").strip()
    if not access or not secret:
        raise ValueError("COUPANG_ACCESS_KEY/COUPANG_SECRET_KEY 필요")
    date=datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
    signature=hmac.new(secret.encode(),(date+method+path+query).encode(),hashlib.sha256).hexdigest()
    return {"Authorization":f"CEA algorithm=HmacSHA256, access-key={access}, signed-date={date}, signature={signature}",
            "Accept":"application/json","Content-Type":"application/json"}


def request_json(session,method,url,*,payload=None,headers=None,ai=False):
    """GET/공급사 조회만 제한 재시도. 쿠팡 생성 POST에는 사용하지 않음."""
    for attempt in range(1,3):
        LOG.info("[HTTP] %s | 시도 %d/2", "AI 키워드" if ai else method,attempt)
        response=None
        try:
            response=session.request(method,url,json=payload,headers=headers,timeout=(10,60),allow_redirects=False)
            LOG.info("[HTTP] %s",response.status_code)
            try:
                result=response.json()
            except ValueError:
                result=None
            error=result.get("error") if isinstance(result,dict) else None
            if ai and (response.status_code in (402,429) or re.search(r"quota|budget|token.{0,15}limit",str(error),re.I)):
                raise PauseLLM(f"LLM 한도/속도제한 HTTP {response.status_code}")
            if response.status_code==200 and isinstance(result,dict):
                if error:
                    raise RuntimeError(safe(error))
                return result
            if response.status_code not in (429,500,502,503,504):
                message=result.get("message","") if isinstance(result,dict) else "JSON 아닌 응답"
                raise RuntimeError(f"HTTP {response.status_code}: {safe(message)[:700]}")
            reason=f"HTTP {response.status_code}"
        except (requests.Timeout,requests.ConnectionError) as exc:
            reason=type(exc).__name__
        if attempt==2:
            raise RuntimeError(reason)
        delay=2
        if response is not None:
            try: delay=max(delay,float(response.headers.get("Retry-After",2)))
            except ValueError: pass
        LOG.warning("[RETRY] %s | %.1f초 대기",reason,delay)
        time.sleep(delay)
    raise RuntimeError("요청 실패")


def owner_token():
    token=os.getenv("OWNERCLAN_API_TOKEN","").strip()
    if token.lower().startswith("bearer "): token=token[7:].strip()
    if not token:
        raise ValueError("단순 버전은 OWNERCLAN_API_TOKEN이 필요합니다.")
    return token


def owner_error_message(session,code,token,detail):
    """GraphQL 오류가 나면 상품 자체가 없는지, 상세 필드만 문제인지 가려서 알려준다."""
    try:
        probe=request_json(session,"POST",OWNER_API,payload={"query":"{ item(key: "+json.dumps(code)+") { key status } }"},
                           headers={"Authorization":"Bearer "+token})
        found=((probe.get("data") or {}).get("item") or {})
    except (RuntimeError,ValueError,requests.RequestException):
        found={}
    if found.get("key"):
        return "공급사 상세 필드 조회 오류(상품은 존재, status="+str(found.get("status"))+"): "+detail
    return "공급사 API에서 상품을 찾을 수 없음(삭제/비공개 가능): "+detail


def owner_images(session,code,size):
    """대표이미지 크기별 URL을 따로 조회. 일부 상품은 특정 크기 조회가 오류라서, 실패하면 빈 목록을 돌려준다."""
    if size not in ("xlarge","large"): return []
    try:
        data=request_json(session,"POST",OWNER_API,
                          payload={"query":"{ item(key: "+json.dumps(code)+") { images(size: "+size+") } }"},
                          headers={"Authorization":"Bearer "+owner_token()})
    except (RuntimeError,ValueError,requests.RequestException):
        return []
    if data.get("errors"): return []
    return list(((data.get("data") or {}).get("item") or {}).get("images") or [])[:1]


def fetch_owner(session,code):
    token=owner_token()
    data=request_json(session,"POST",OWNER_API,payload={"query":"{ item(key: "+json.dumps(code)+") { "+FIELDS+" } }"},
                      headers={"Authorization":"Bearer "+token})
    if data.get("errors"):
        errors=[e.get("message","") for e in data["errors"] if isinstance(e,dict)]
        raise RuntimeError(owner_error_message(session,code,token,safe("; ".join(errors))[:600]))
    item=(data.get("data") or {}).get("item")
    if not item or item.get("status")!="available" or item.get("openmarketSellable") is not True:
        raise ValueError("품절/판매불가")
    if set(item.get("attributes") or []) & EXCLUDED:
        raise ValueError("제외 대상 상품")
    meta=item.get("metadata") or {}
    item["metadata"]=json.loads(meta) if isinstance(meta,str) else meta
    return item


def category_meta(session,code,data):
    override=data["settings"].get("categories",{}).get(str(code))
    if isinstance(override,dict) and override.get("verified") is True:
        return override,"verified_local_settings"
    cached=data["cache"].get("categories",{}).get(str(code))
    if cached and time.time()-cached["saved_at"]<86400:
        return cached["value"],"coupang_api_cache"
    template=data["settings"].get("category_metadata_path",META_PATH)
    path=template.format(code=code)
    if not path.startswith("/v2/") or "?" in path:
        raise ValueError("category_metadata_path 경로 형식 오류")
    response=request_json(session,"GET",COUPANG_HOST+path,headers=signed_header("GET",path))
    value=response.get("data",response)
    if isinstance(value,dict) and isinstance(value.get("data"),dict):
        value=value["data"]
    if not isinstance(value,dict) or not isinstance(value.get("attributes"),list):
        raise ValueError("카테고리 메타 응답에 attributes 배열 없음. 실제 API 규격을 확인하세요.")
    data["cache"].setdefault("categories",{})[str(code)]={"saved_at":time.time(),"value":value}
    return value,"coupang_api"


CONFIG_FILE="content_config.json"
PLACEHOLDER="상세페이지 참조"
WARRANTY_TEXT="제품 이상 시 공정거래위원회 고시 소비자분쟁해결기준에 의거 보상합니다."
RETURN_PATH="/v2/providers/openapi/apis/api/v4/vendors/{vendor}/returnShippingCenters"
OUTBOUND_PATH="/v2/providers/marketplace_openapi/apis/api/v1/vendor/shipping-place/outbound"
COLOR_WORDS=sorted(set("""스카이블루 네이비 베이지 아이보리 브라운 버건디 카키 민트 피치 핑크 레드 블루 그린 옐로우 오렌지
퍼플 바이올렛 라벤더 화이트 블랙 그레이 실버 골드 차콜 크림 투명 코랄 와인 올리브 연두 하늘 보라 분홍 주황 노랑 빨강 파랑
초록 검정 흰색 회색 갈색 금색 은색""".split()),key=len,reverse=True)
SIZE_DIM=re.compile(r"\d+(?:\.\d+)?\s*(?:cm|mm)?\s*[xX×*]\s*\d+(?:\.\d+)?(?:\s*(?:cm|mm)?\s*[xX×*]\s*\d+(?:\.\d+)?)?\s*(?:cm|mm)",re.I)
SIZE_WORDS=("특대형","대형","중형","소형","미니")
COUNTRIES=(("중국",("중국","CHINA")),("한국",("한국","대한민국","KOREA","국내산","국산")),("베트남",("베트남","VIETNAM")),
           ("일본",("일본","JAPAN")),("대만",("대만","TAIWAN")),("미국",("미국","USA","U.S.A")),("태국",("태국","THAILAND")),
           ("인도네시아",("인도네시아","INDONESIA")),("인도",("인도","INDIA")),("터키",("터키","튀르키예","TURKEY")),
           ("독일",("독일","GERMANY")),("이탈리아",("이탈리아","ITALY")),("프랑스",("프랑스","FRANCE")),
           ("말레이시아",("말레이시아","MALAYSIA")),("필리핀",("필리핀","PHILIPPINES")),("영국",("영국","ENGLAND")))
# 오너클랜 certificateType -> 쿠팡 certificationType. 1:1로 확실한 것만 매핑한다.
CERT_MAP={"9":"KC_KID_CERTIFICATION","10":"KC_KID_CONFIRM","11":"KC_KID_PROVIDER",
          "12":"KC_HOUSEHOLD_CERTIFICATION","13":"KC_HOUSEHOLD_CONFIRM","14":"KC_HOUSEHOLD_QUALITY",
          "15":"KC_HOUSEHOLD_PACKAGING","16":"KC_ELECTRONICS_CERTIFICATION","17":"KC_ELECTRONICS_CONFIRM",
          "18":"KC_ELECTRONICS_PROVIDER","19":"COMMUNICATION_EQUIPMENT","20":"COMMUNICATION_EQUIPMENT",
          "21":"COMMUNICATION_EQUIPMENT","82":"MEDICAL_DEVICE_PERMISSION"}


def load_config():
    path=ROOT/CONFIG_FILE
    if not path.exists(): return {}
    config=json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(config,dict): raise ValueError(CONFIG_FILE+" 형식 오류")
    return config


def effective_settings(data):
    """products.json의 settings 위에 content_config.json(있을 때)을 덮어쓴다. 저장된 settings 자체는 바꾸지 않는다."""
    settings=copy.deepcopy(data["settings"])
    config=load_config()
    if isinstance(config.get("pricing"),dict): settings["pricing"]={**settings.get("pricing",{}),**config["pricing"]}
    if "inventory_cap" in config: settings["inventory_cap"]=config["inventory_cap"]
    if isinstance(config.get("payload_defaults"),dict): settings["seller"]={**settings.get("seller",{}),**config["payload_defaults"]}
    for key in ("categories","products"):
        if isinstance(config.get(key),dict): settings[key]={**settings.get(key,{}),**config[key]}
    settings["item_defaults"]=config.get("item_defaults") or {}
    settings["shipping_policy"]=config.get("shipping_policy") or {}
    return settings


def fact_value(facts,*keywords,skip=()):
    for key,value in (facts or {}).items():
        if any(k in key for k in keywords) and not any(s in key for s in skip) and isinstance(value,str) and value.strip():
            return value.strip()
    return ""


def derive_color(ctx):
    value=fact_value(ctx.get("facts"),"색상","컬러")
    if value and 1<=len(value)<=30 and not re.fullmatch(r"\d+\s*(?:종류|가지|색|개|종)?",value): return value
    found=[]
    for token in re.split(r"[\s/,+&·()\[\]]+",ctx.get("name","")):
        for cand in (token,re.sub(r"(?:색상|색|컬러)$","",token)):
            if cand in COLOR_WORDS and cand not in found:
                found.append(cand); break
    if not found: return ""
    return "멀티" if len(found)>2 else "/".join(found)


def derive_size(ctx):
    value=fact_value(ctx.get("facts"),"사이즈","크기","규격","치수",skip=("종류",))
    if value and 1<=len(value)<=30: return value
    match=SIZE_DIM.search(ctx.get("text",""))
    if match:
        text=re.sub(r"\s+","",match.group())
        if len(text)<=30: return text
    for token in re.split(r"[\s/,+&·()\[\]]+",ctx.get("name","")):
        if token in SIZE_WORDS: return token
    return ""


def detect_country(item,facts):
    origin=item.get("origin")
    sources=[fact_value(facts,"제조국","원산지"),origin if origin not in (None,"","기타") else "",fact_value(facts,"제조자","수입자","제조사")]
    for text in sources:
        upper=str(text).upper()
        for country,aliases in COUNTRIES:
            for alias in aliases:
                if alias.isascii(): hit=re.search(r"(?<![A-Z])"+re.escape(alias.upper())+r"(?![A-Z])",upper)
                else: hit=alias in upper
                if hit: return country
    return ""


def parallel_hint(text):
    return bool(re.search(r"병행\s*수입|구매\s*대행|해외\s*직구|해외\s*직배송",text or ""))


def certifications_for(supplier,meta):
    """공급사 인증정보를 쿠팡 certificationType으로 변환. 없으면 카테고리가 허용할 때만 NOT_REQUIRED."""
    none=[{"certificationType":"NOT_REQUIRED","certificationCode":""}]
    specs={c.get("certificationType"):c for c in (meta.get("certifications") or []) if isinstance(c,dict)}
    certs=[]; problems=[]
    for source in supplier if isinstance(supplier,list) else []:
        kind=str(source.get("certificateType")) if isinstance(source,dict) else ""
        target=CERT_MAP.get(kind)
        if not target:
            problems.append("공급사 인증정보를 쿠팡 인증유형으로 변환 불가(type "+kind+")"); continue
        if specs and target not in specs:
            problems.append("카테고리가 허용하지 않는 인증유형: "+target); continue
        code=str(source.get("certificateCode") or "")
        needs_code=(specs.get(target) or {}).get("dataType")=="CODE"
        if needs_code and not code:
            problems.append("인증번호 누락: "+target); continue
        entry={"certificationType":target,"certificationCode":code if needs_code else ""}
        if entry not in certs: certs.append(entry)
    if certs: return certs,problems
    if supplier: return none,problems or ["공급사 인증정보 확인 필요"]
    mandatory=[t for t,c in specs.items() if str(c.get("required","")).upper().startswith("MANDATORY")]
    if mandatory: return none,["카테고리 필수 인증 확인 필요: "+", ".join(mandatory)]
    if not specs: return none,["인증 비대상 카테고리 여부 확인 필요"]
    if "NOT_REQUIRED" not in specs: return none,["카테고리가 인증 비대상을 허용하지 않음: 필수 인증 확인 필요"]
    return none,[]


def cert_labels(certs,meta):
    names={c.get("certificationType"):c.get("name") for c in (meta.get("certifications") or []) if isinstance(c,dict)}
    return [names.get(c["certificationType"]) or c["certificationType"] for c in certs if c.get("certificationType")!="NOT_REQUIRED"]


def find_dicts(obj,key):
    if isinstance(obj,dict):
        if key in obj: yield obj
        for value in obj.values(): yield from find_dicts(value,key)
    elif isinstance(obj,list):
        for value in obj: yield from find_dicts(value,key)


def pick_address(addresses):
    items=[a for a in (addresses or []) if isinstance(a,dict)]
    best=next((a for a in items if str(a.get("addressType","")).upper()=="ROADNAME"),items[0] if items else {})
    return {"zip":str(best.get("returnZipCode") or ""),"address":best.get("returnAddress") or "",
            "detail":best.get("returnAddressDetail") or "","phone":best.get("companyContactNumber") or ""}


def shipping_places(session,data,vendor):
    cached=data["cache"].get("shipping_places")
    if cached and cached.get("vendorId")==vendor and time.time()-cached["saved_at"]<3600: return cached["value"]
    query="pageSize=50&pageNum=1"
    rpath=RETURN_PATH.format(vendor=vendor)
    returns=request_json(session,"GET",COUPANG_HOST+rpath+"?"+query,headers=signed_header("GET",rpath,query))
    outbound=request_json(session,"GET",COUPANG_HOST+OUTBOUND_PATH+"?"+query,headers=signed_header("GET",OUTBOUND_PATH,query))
    value={"return":[],"outbound":[]}
    for c in find_dicts(returns,"returnCenterCode"):
        value["return"].append({"code":str(c["returnCenterCode"]),"name":c.get("shippingPlaceName") or "",
                                "usable":c.get("usable",True) is not False,**pick_address(c.get("placeAddresses"))})
    for c in find_dicts(outbound,"outboundShippingPlaceCode"):
        value["outbound"].append({"code":str(c["outboundShippingPlaceCode"]),"name":c.get("shippingPlaceName") or "",
                                  "usable":c.get("usable",True) is not False})
    data["cache"]["shipping_places"]={"saved_at":time.time(),"vendorId":vendor,"value":value}
    return value


RETURN_FIELDS=(("returnChargeName","name"),("returnZipCode","zip"),("returnAddress","address"),
               ("returnAddressDetail","detail"),("companyContactNumber","phone"))


def apply_return_center(payload,center):
    """반품지 코드와 그 반품지의 이름/주소/연락처를 쿠팡 계정 값으로 맞추고, 바뀐 필드 이름을 돌려준다."""
    payload["returnCenterCode"]=center["code"]; changed=[]
    for field,key in RETURN_FIELDS:
        if center.get(key) and payload.get(field)!=center[key]:
            payload[field]=center[key]; changed.append(field)
    return changed


def verify_shipping_places(session,data,payload,warnings):
    """설정된 반품지/출고지 코드가 쿠팡 계정에 실제로 있는지 확인. 조회 실패는 경고만 남긴다."""
    reasons=[]
    vendor=payload.get("vendorId")
    if not vendor or not os.getenv("COUPANG_ACCESS_KEY") or not os.getenv("COUPANG_SECRET_KEY"):
        warnings.append("출고지/반품지 코드 검증 생략(쿠팡 키/업체코드 없음)"); return reasons
    try:
        places=shipping_places(session,data,vendor)
    except (ValueError,RuntimeError,requests.RequestException) as exc:
        warnings.append("출고지/반품지 조회 실패로 코드 검증 생략: "+safe(exc)[:200]); return reasons
    returns,outbound=places["return"],places["outbound"]
    if not returns or len(returns)>=50:
        warnings.append("반품지 목록을 확정적으로 읽지 못해 반품지 코드 검증 생략")
    else:
        known={c["code"]:c for c in returns}; code=str(payload.get("returnCenterCode"))
        if code not in known:
            usable=[c for c in returns if c["usable"]]
            if len(usable)==1:
                apply_return_center(payload,usable[0])
                warnings.append("반품지 코드 "+code+"가 계정에 없어 유일한 반품지 "+usable[0]["code"]+"로 교체")
            else:
                reasons.append("반품지 코드 불일치: "+code+" (계정의 코드: "+", ".join(known)+")")
        else:
            changed=apply_return_center(payload,known[code])
            if changed: warnings.append("반품지 "+code+"의 "+", ".join(changed)+"을(를) 쿠팡 계정에 등록된 값으로 맞춤")
    if not outbound or len(outbound)>=50:
        warnings.append("출고지 목록을 확정적으로 읽지 못해 출고지 코드 검증 생략")
    else:
        known={c["code"]:c for c in outbound}; code=str(payload.get("outboundShippingPlaceCode"))
        if code not in known:
            usable=[c for c in outbound if c["usable"]]
            if len(usable)==1:
                payload["outboundShippingPlaceCode"]=usable[0]["code"]
                warnings.append("출고지 코드 "+code+"가 계정에 없어 유일한 출고지 "+usable[0]["code"]+"로 교체")
            else:
                reasons.append("출고지 코드 불일치: "+code+" (계정의 코드: "+", ".join(known)+")")
    return reasons


def pick_representative(session,main,item,fetch_alt=None):
    """대표이미지 조건(JPEG/PNG, 정사각형 500~5000px, 3MB 이하)을 만족하는 URL을 고른다.
    기본 URL이 맞지 않을 때만 크기별 URL(xlarge/large)을 따로 조회해 후보로 쓴다."""
    seen=[]; first_error=None
    def check(url):
        nonlocal first_error
        if not url or url in seen: return False
        seen.append(url)
        error=image_error(session,url)
        if not error: return True
        first_error=first_error or error
        return False
    if check(main): return main,None
    api_main=(item.get("images") or [None])[0]
    if check(api_main): return api_main,None
    if fetch_alt:
        for size in ("xlarge","large"):
            for url in fetch_alt(size):
                if check(url): return url,None
    return main,first_error or "대표이미지 URL 형식/길이 오류"


def static_price(cost,shipping,settings):
    p=settings["pricing"]
    c,s,f,m,e=[Decimal(str(v)) for v in (cost,shipping,p["fee_rate"],p["target_margin_rate"],p.get("extra_cost",0))]
    if not all(v.is_finite() for v in (c,s,f,m,e)) or c<=0 or s<0 or e<0 or f<0 or m<0 or f+m>=1:
        raise ValueError("가격/비율 설정 오류")
    base=(c+s+e)/(1-f-m)
    price=max(900,1000*int(((base-900)/1000).to_integral_value(rounding=ROUND_CEILING))+900)
    profit=Decimal(price)*(1-f)-c-s-e
    return price,{"supplier_cost":float(c),"supplier_shipping":float(s),"estimated_fee":float(Decimal(price)*f),
                  "estimated_profit":float(profit),"estimated_margin":float(profit/price)}


def clean_html(value):
    soup=BeautifulSoup(value or "","html.parser")
    for tag in soup(["script","style","iframe","object","embed","form"]): tag.decompose()
    return bleach.clean(str(soup),tags=["img","div","span","p","br","ul","ol","li","h2","h3","b","strong",
                                      "table","thead","tbody","tr","th","td"],
                        attributes={"img":["src","alt","width","height"]},protocols=["http","https"],strip=True)


def valid_url(value):
    if not isinstance(value,str) or any(c in value for c in '\r\n"<>'):
        return False
    try:
        parts=urlsplit(value)
        return parts.scheme in ("http","https") and bool(parts.hostname) and not parts.username and parts.port in (None,80,443)
    except ValueError:
        return False


def labelled_input(soup,label):
    values=[]
    for node in soup.find_all(string=re.compile(re.escape(label),re.I)):
        scope=node.parent
        for _ in range(3):
            if scope is None or scope.name in ("body","html"): break
            els=scope.select("input[value],textarea")
            if len(els)==1:
                value=els[0].get("value") if els[0].name=="input" else els[0].get_text()
                if value: values.append(value.strip())
                break
            if len(els)>1: break
            scope=scope.parent
    return list(dict.fromkeys(values))


def source_content(session,item,override):
    main=override.get("representative_image_url")
    detail=override.get("detail_page_html") or ""
    exact_main=bool(main)
    exact_detail=bool(detail)
    if override.get("detail_page_url") and not detail:
        import html
        detail='<img src="'+html.escape(override["detail_page_url"],quote=True)+'">'
        exact_detail=True
    if not main or not detail:
        try:
            response=session.get("https://www.ownerclan.com/V2/product/view.php",
                                 params={"selfcode":item["key"]},timeout=(10,30))
            if response.status_code==200:
                soup=BeautifulSoup(response.content,"html.parser")
                if not main:
                    values=[v for v in labelled_input(soup,"대표이미지 URL") if valid_url(v)]
                    if len(values)==1: main=values[0]; exact_main=True
                if not detail:
                    values=labelled_input(soup,"상세페이지 HTML태그")
                    if len(values)==1: detail=values[0]; exact_detail=True
        except requests.RequestException:
            LOG.warning("[PAGE] 원본 입력란 자동 조회 실패")
    main_source="override_or_page" if exact_main else "api"
    detail_source="override_or_page" if exact_detail else "api"
    main=main or next(iter(item.get("images") or []),None)
    detail=detail or item.get("content") or ""
    import html
    body="<h2>"+html.escape(item["name"])+"</h2>"+clean_html(detail)
    original=BeautifulSoup(item.get("content") or "","html.parser")
    facts={tr.find(["th","td"]).get_text(strip=True):tr.find_all(["th","td"])[-1].get_text(strip=True)
           for tr in original.select("tr") if len(tr.find_all(["th","td"]))>=2}
    # 원본 상세 HTML태그에 없는 공급사 사실표 보존.
    if exact_detail and original.select("table"):
        body+=clean_html("".join(str(t) for t in original.select("table")))
    urls=[img["src"] for img in BeautifulSoup(body,"html.parser").select("img[src]") if valid_url(img["src"])]
    # 공급사 API의 images/content도 공식 제공값이므로 확인된 것으로 본다(출처는 *_source에 기록).
    return main,body,{"representative_url_confirmed":exact_main or bool(main),
                      "detail_tag_confirmed":exact_detail or bool(str(detail).strip()),
                      "representative_source":main_source,"detail_source":detail_source,
                      "detail_image_urls":urls,"facts":facts}


def image_error(session,url):
    if not valid_url(url) or len(url)>200: return "대표이미지 URL 형식/길이 오류"
    try:
        with session.get(url,stream=True,timeout=(10,30)) as response:
            if response.status_code!=200: return f"대표이미지 HTTP {response.status_code}"
            content=bytearray()
            for part in response.iter_content(65536):
                content.extend(part)
                if len(content)>3*1024*1024: return "대표이미지 3MB 초과"
        with Image.open(io.BytesIO(content)) as image:
            fmt,w,h=image.format,*image.size
            image.verify()
            if fmt not in ("JPEG","PNG") or w!=h or not 500<=w<=5000:
                return "대표이미지 JPEG/PNG 및 500~5000px 정사각형 조건 불충족"
    except Exception as exc:
        return "대표이미지 검증 실패: "+type(exc).__name__
    return None


def departure_days(item,override,default_days=2):
    if override.get("outbound_shipping_days") is not None:
        days=override["outbound_shipping_days"]
        if not isinstance(days,int) or isinstance(days,bool) or days<1: raise ValueError("출고일은 1 이상 정수")
        return days
    text=BeautifulSoup((item.get("content") or "")+" "+str(item["metadata"].get("vendorNotice") or ""),"html.parser").get_text(" ",strip=True)
    candidates=[]
    for sentence in re.split(r"[,;\n.!?]",text):
        if not re.search(r"출고|발송",sentence) or re.search(r"반품|교환",sentence): continue
        if re.search(r"당일\s*출고|익일\s*출고",sentence): candidates.append(1)
        for m in re.finditer(r"(\d{1,2})\s*(?:[~∼\-]\s*(\d{1,2}))?\s*일",sentence):
            before=sentence[:m.start()]
            labels=list(re.finditer(r"배송|출고|발송",before))
            if labels and labels[-1].group()=="배송" and not re.search(r"출고|발송",sentence[m.end():]): continue
            candidates.append(max(int(m[1]),int(m[2] or m[1])))
    return max(candidates) if candidates else default_days


def normalized_tags(tags):
    out=[]
    for tag in tags if isinstance(tags,list) else []:
        if not isinstance(tag,str): continue
        tag=re.sub(r"[^가-힣A-Za-z0-9\s]","",tag).strip()
        if 1<=len(tag)<=20 and tag not in out: out.append(tag)
    return out[:10]


def keywords(session,item,data,use_ai):
    tags=normalized_tags(item.get("searchKeywords") or [])
    if tags or not use_ai: return tags
    key=os.getenv("POSTECH_AI_API_KEY","").strip()
    if not key: raise ValueError("--ai-keywords에 POSTECH_AI_API_KEY 필요")
    cache_key=sha({"name":item["name"],"category":item.get("category")})
    if cache_key in data["cache"].get("keywords",{}): return data["cache"]["keywords"][cache_key]
    result=request_json(session,"POST","https://genai.postech.ac.kr/agent/openai_compatible/a1/v1/chat/completions",
        payload={"model":os.getenv("POSTECH_AI_MODEL","claude-haiku-5-5"),"stream":False,"max_tokens":160,
                 "messages":[{"role":"system","content":"JSON 객체만: {\"keywords\":[\"검색어\"]}. 상품명 기반 검색어 10개 이하, 각 20자 이하. 다른 정보는 만들지 마라."},
                             {"role":"user","content":item["name"][:100]}]},
        headers={"x-api-key":key,"Content-Type":"application/json"},ai=True)
    usage=result.get("usage") or {}
    data["progress"]["llm_tokens"]=data["progress"].get("llm_tokens",0)+int(usage.get("total_tokens") or 0)
    choice=result["choices"][0]
    if choice.get("finish_reason") in ("length","max_tokens"): raise PauseLLM("키워드 출력 토큰 한도")
    text=re.sub(r"^```(?:json)?\s*|\s*```$","",choice["message"]["content"].strip())
    tags=normalized_tags(json.loads(text).get("keywords",[]))
    data["cache"].setdefault("keywords",{})[cache_key]=tags
    return tags


ATTR_SYNONYMS={"색상":("색상","컬러","color","colour"),"사이즈":("사이즈","크기","규격","size")}
QUANTITY_NAMES=("수량","총수량","개수","총개수","상품수량","수량개","총수량개")
NOTICE_RULES=(("refurb",r"재공급|리퍼"),("name",r"품명|모델"),("cert",r"인증|허가|심사|KC"),("country",r"제조국|원산지"),
              ("maker",r"제조자|제조업자|수입자|제조판매|판매업자"),("contact",r"전화|상담|연락처|A/S"),("color",r"색상|컬러"),
              ("size",r"크기|사이즈|규격"),("material",r"재질|소재"),("weight",r"중량|무게|용량"),
              ("warranty",r"품질보증"),("ingredient",r"성분"))
NOTICE_KEYWORDS={1:("의류",),2:("구두","신발"),3:("가방",),4:("패션잡화",),5:("침구",),6:("가구",),7:("영상가전",),
                 8:("가정용 전기",),9:("계절",),10:("사무용",),11:("광학",),12:("소형전자",),13:("휴대폰",),
                 14:("내비게이션",),15:("자동차용품",),16:("의료기기",),17:("주방용품",),18:("화장품",),
                 19:("귀금속","보석"),20:("농수산물","식품(농"),21:("가공식품",),22:("건강기능식품",),
                 23:("어린이제품","영유아"),24:("악기",),25:("스포츠",),26:("서적",),35:("기타",)}
# 오너클랜 정보고시 항목 이름(코드별, categorySpecific 순서). 가이드 문서에 있는 코드 중 실제 사용하는 것만 적었다.
OWNER_NOTICE_NAMES={
    6:["품명","KC 인증 필 유무","색상","구성품","주요소재","제조자/수입자","제조국","크기","배송/설치비용","품질보증기준","A/S 책임자와 전화번호","예상 배송기간"],
    17:["품명 및 모델명","재질","구성품","크기","동일모델의 출시년월","제조자/수입자","제조국","수입 기구/용기","품질보증기준","A/S 책임자와 전화번호","예상 배송기간"],
    18:["용량 또는 중량","제품 주요 사양","사용기한 또는 개봉 후 사용기간","사용방법","제조자 및 제조판매업자","제조국","주요성분","기능성 화장품 심사 필 유무","사용할 때 주의사항","품질보증기준","소비자상담관련 전화번호","예상 배송기간"],
    35:["품명 및 모델명","허가 관련","제조자/수입자","제조국 또는 원산지","관련 연락처","예상 배송기간"],
}
PLACEHOLDER_HINTS=("별도 표기","별도표기","상세설명","상세정보","상세페이지","연락처 참고","참조")


def is_required(spec):
    return str(spec.get("required","")).upper() in ("MANDATORY","REQUIRED","TRUE") or spec.get("required") is True


def split_combined(raw):
    """'색상 / 사이즈' 처럼 이름과 값이 같은 개수로 묶여 있으면 분리한다."""
    out=[]
    for original in raw:
        names=[p.strip() for p in str(original["name"]).split("/")]
        values=[p.strip() for p in str(original["value"]).split("/")]
        if len(names)>1 and len(names)==len(values): out+=[{"name":n,"value":v} for n,v in zip(names,values)]
        else: out.append(original)
    return out


def canonical_attr_name(name,by_name):
    if name in by_name: return name
    compact=re.sub(r"[\s/()]","",name).lower()
    for target,synonyms in ATTR_SYNONYMS.items():
        if target in by_name and any(s in compact for s in synonyms): return target
    return None


def valid_attr_value(spec,value):
    if not isinstance(value,str): return None
    value=value.strip()
    if not 1<=len(value)<=30: return None
    options=spec.get("inputValues") or []
    if spec.get("inputType")=="SELECT" and options and value not in options: return None
    if spec.get("dataType")=="NUMBER" and not re.match(r"\d",value): return None
    return value


TIER_NAME=re.compile(r"단\s*수|단수|층\s*수|층수")
TIER_VALUE=re.compile(r"(\d+)\s*단(?!계)")
MULTI_TIER_HINT=re.compile(r"다단|여러\s*단|단\s*수|단\s*조절|\d\s*층")
SIZE_LABEL=re.compile(r"\d+\s*(?:cm|mm|칸|단|P|p|매|개|호|L|ml)|소형|중형|대형|특대|미니|라지|스몰|미듐|XL|\b[SML]\b")


def pack_unit(spec):
    usable=spec.get("usableUnits") or []
    basic=spec.get("basicUnit")
    if basic and basic!="없음" and (not usable or basic in usable): return basic
    return usable[0] if usable else (basic if basic and basic!="없음" else "개")


def unit_for(spec):
    usable=spec.get("usableUnits") or []
    if TIER_NAME.search(spec.get("attributeTypeName","")) and (not usable or "단" in usable): return "단"
    return pack_unit(spec)


def number_with_unit(spec,text):
    match=re.search(r"\d+(?:\.\d+)?",str(text))
    return match.group()+unit_for(spec) if match else None


def derive_tier(ctx):
    """단 수: 상품명/표/옵션에 'N단'이 있으면 그 값. 단 구분 언급이 전혀 없으면 1단, 다단 표현만 있으면 판단 보류."""
    text=ctx.get("text","")
    match=TIER_VALUE.search(text)
    if match: return match.group(1)
    if MULTI_TIER_HINT.search(text):
        ctx["tier_ambiguous"]=True
        return None
    ctx["tier_default"]=True
    return "1"


def has_color_word(text):
    return bool(derive_color({"facts":{},"name":text}))


def fit(value):
    return re.sub(r"\s+"," ",str(value)).strip()[:30].rstrip()


def derive_attr_value(spec,ctx):
    name=spec["attributeTypeName"]; compact=re.sub(r"[\s()]","",name)
    if TIER_NAME.search(name):
        number=derive_tier(ctx)
        value=number_with_unit(spec,number) if number else None
    elif re.search("사이즈|크기|규격",compact): value=derive_size(ctx)
    elif re.search("색상|컬러",compact): value=derive_color(ctx)
    else: return None
    return valid_attr_value(spec,value)


def attributes_for(raw,meta,override,unit,ctx=None,filler=None):
    """구매옵션 생성.
    1) 공급사 옵션 이름이 카테고리 속성과 맞으면(동의어 포함) 그대로 사용
    2) 맞지 않는 옵션(선택/옵션/종류/칸 등)은 값을 읽어 단 수는 단 수 속성에, 나머지 문구는 색상/사이즈에 넣는다
    3) 필수속성이 비면 공급사 표/상품명에서 찾고, 그래도 없으면 AI(선택) 또는 자리표시 문구"""
    ctx=ctx if ctx is not None else {}
    notes=ctx.setdefault("notes",[])
    base=copy.deepcopy(override.get("attributes",meta.get("default_attributes",[])))
    problems=[]
    specs=[a for a in meta.get("attributes",[]) if isinstance(a,dict) and a.get("attributeTypeName")]
    by_name={a["attributeTypeName"]:a for a in specs}
    mapping=meta.get("option_attribute_mapping",{})
    assigned={a["attributeTypeName"]:str(a["attributeValueName"]) for a in base
              if isinstance(a,dict) and a.get("attributeTypeName") and a.get("attributeValueName")}
    left_names=[]; left_values=[]
    for original in split_combined(raw):
        name=mapping.get(original["name"],original["name"])
        target=canonical_attr_name(name,by_name)
        value=str(original["value"]).strip()
        if target:
            if by_name[target].get("dataType")=="NUMBER": value=number_with_unit(by_name[target],value) or value
            assigned[target]=value
        else:
            left_names.append(name); left_values.append(value)
    label=" ".join(v for v in left_values if v)
    if label:
        tier_spec=next((s for s in specs if s.get("dataType")=="NUMBER" and TIER_NAME.search(s["attributeTypeName"])),None)
        if tier_spec and tier_spec["attributeTypeName"] not in assigned:
            match=TIER_VALUE.search(label)
            if match: assigned[tier_spec["attributeTypeName"]]=number_with_unit(tier_spec,match.group(1)+"단")
        free=[n for n in ("색상","사이즈") if n in by_name and by_name[n].get("exposed")=="EXPOSED"
              and by_name[n].get("inputType")=="INPUT" and by_name[n].get("dataType")=="STRING"]
        order=["사이즈","색상"] if SIZE_LABEL.search(label) and not has_color_word(label) else ["색상","사이즈"]
        candidates=[n for n in order if n in free]
        if not candidates:
            problems.append("카테고리 옵션명 미확인: "+" / ".join(dict.fromkeys(left_names)))
        else:
            target=next((n for n in candidates if n not in assigned),candidates[0])
            assigned[target]=(assigned[target]+" "+label) if target in assigned else label
    for spec in specs:
        name=spec["attributeTypeName"]
        if re.sub(r"[\s()]","",name) in QUANTITY_NAMES and name not in assigned:
            assigned[name]=str(unit)+pack_unit(spec)
    missing=[]
    for spec in specs:
        name=spec["attributeTypeName"]
        if is_required(spec) and not assigned.get(name):
            value=derive_attr_value(spec,ctx)
            if value:
                assigned[name]=value
                if ctx.pop("tier_default",None):
                    note="필수속성 '"+name+"'은 단 구분 언급이 없어 '"+value+"'으로 입력"
                    if note not in notes: notes.append(note)
            else: missing.append(spec)
    if missing and filler:
        got=filler(missing) or {}
        for spec in list(missing):
            value=valid_attr_value(spec,got.get(spec["attributeTypeName"]))
            if value: assigned[spec["attributeTypeName"]]=value; missing.remove(spec)
    for spec in missing:
        name=spec["attributeTypeName"]
        if spec.get("dataType")=="STRING" and spec.get("inputType")=="INPUT":
            assigned[name]=PLACEHOLDER
            note="필수속성 '"+name+"'은 근거를 찾지 못해 '"+PLACEHOLDER+"'로 입력"
            if note not in notes: notes.append(note)
        else:
            hint=""
            if TIER_NAME.search(name) and ctx.get("tier_ambiguous"):
                hint=" (상품명에 '다단'만 있고 단 수가 없음. content_config.json의 products.<코드>.attributes로 지정하세요)"
            problems.append("카테고리 필수속성 누락: "+name+hint)
    attrs=base
    for name,value in assigned.items():
        if len(fit(value))<len(re.sub(r"\s+"," ",str(value)).strip()):
            note="옵션값 '"+name+"'이 30자를 넘어 잘라서 입력"
            if note not in notes: notes.append(note)
        entry={"attributeTypeName":name,"attributeValueName":fit(value)}
        if by_name.get(name,{}).get("exposed")=="NONE": entry["exposed"]="NONE"
        attrs=[a for a in attrs if a.get("attributeTypeName")!=name]+[entry]
    if not attrs: problems.append("구매속성 템플릿 없음; 임의로 '개'를 타입명으로 만들지 않음")
    return attrs,problems


def make_unique(items,labels):
    """구매옵션(노출 속성) 조합이 겹치면 색상/사이즈 값을 옵션 전체 문구로 바꿔 구분한다."""
    if len(items)<2: return False
    def key(item):
        return json.dumps(sorted((a["attributeTypeName"],a["attributeValueName"]) for a in item["attributes"]
                                 if a.get("exposed")!="NONE"),ensure_ascii=False)
    if len({key(i) for i in items})==len(items): return False
    for item,label in zip(items,labels):
        for name in ("색상","사이즈"):
            hit=next((a for a in item["attributes"] if a["attributeTypeName"]==name and a.get("exposed")!="NONE"),None)
            if hit and label: hit["attributeValueName"]=fit(label); break
    return len({key(i) for i in items})==len(items)


def ai_attribute_values(session,item,data,specs,facts):
    """근거로 채우지 못한 필수속성만 저가 모델에 묻는다. 상품명과 공급사 표에 있는 정보만 쓰도록 제한."""
    key=os.getenv("POSTECH_AI_API_KEY","").strip()
    if not key: raise ValueError("--ai-attributes에 POSTECH_AI_API_KEY 필요")
    names=[s["attributeTypeName"] for s in specs]
    options={s["attributeTypeName"]:s["inputValues"] for s in specs if s.get("inputValues")}
    cache=data["cache"].setdefault("attributes",{})
    cache_key=sha({"name":item["name"],"facts":facts,"names":names})
    if cache_key in cache: return cache[cache_key]
    user=json.dumps({"상품명":item["name"][:100],"공급사표":dict(list((facts or {}).items())[:12]),
                     "채울속성":names,"선택지":options},ensure_ascii=False)
    result=request_json(session,"POST","https://genai.postech.ac.kr/agent/openai_compatible/a1/v1/chat/completions",
        payload={"model":os.getenv("POSTECH_AI_MODEL","claude-haiku-5-5"),"stream":False,"max_tokens":300,
                 "messages":[{"role":"system","content":"JSON 객체만 출력. 키는 채울속성 이름, 값은 상품명과 공급사표에 명시된 정보만 사용. 근거가 없으면 빈 문자열. 선택지가 있으면 그중 하나만."},
                             {"role":"user","content":user}]},
        headers={"x-api-key":key,"Content-Type":"application/json"},ai=True)
    usage=result.get("usage") or {}
    data["progress"]["llm_tokens"]=data["progress"].get("llm_tokens",0)+int(usage.get("total_tokens") or 0)
    choice=result["choices"][0]
    if choice.get("finish_reason") in ("length","max_tokens"): raise PauseLLM("속성 출력 토큰 한도")
    text=re.sub(r"^```(?:json)?\s*|\s*```$","",choice["message"]["content"].strip())
    parsed=json.loads(text)
    values={k:v for k,v in parsed.items() if k in names and isinstance(v,str)} if isinstance(parsed,dict) else {}
    cache[cache_key]=values
    return values


def notice_key(name):
    for key,pattern in NOTICE_RULES:
        if re.search(pattern,name,re.I): return key
    return re.sub(r"[\s()/·∙,]","",name)


def is_placeholder(value):
    text=str(value or "").strip()
    return not text or any(h in text for h in PLACEHOLDER_HINTS)


def pick_notice_category(categories,code):
    for keyword in NOTICE_KEYWORDS.get(code,()):
        for category in categories:
            if keyword in category.get("noticeCategoryName",""): return category
    return next((c for c in categories if "기타" in c.get("noticeCategoryName","")),None)


def notices_for(item,meta,override,facts,contact="",cert_text=""):
    """쿠팡 고시정보. 카테고리가 허용하는 고시 분류 중 오너클랜 분류에 맞는 것을 고르고, 모든 세부항목에 값을 채운다."""
    if override.get("notices") is not None: return override["notices"]
    categories=[n for n in (meta.get("noticeCategories") or []) if isinstance(n,dict)]
    info=item["metadata"].get("productNotificationInformation") or {}
    chosen=pick_notice_category(categories,info.get("code"))
    if not chosen: return []
    details=chosen.get("noticeCategoryDetailNames") or chosen.get("noticeCategoryDetails") or chosen.get("details") or []
    names=OWNER_NOTICE_NAMES.get(info.get("code"),[])
    values=info.get("categorySpecific") or []
    pairs=[(n,v) for n,v in zip(names,values) if not is_placeholder(v)]
    model=str(item.get("model") or "").strip()
    derived={"name":item["name"]+(" / "+model if model else ""),
             "cert":cert_text or PLACEHOLDER,
             "country":detect_country(item,facts) or PLACEHOLDER,
             "maker":fact_value(facts,"제조자","수입자","제조사") or str(item.get("production") or "") or PLACEHOLDER,
             "contact":contact or PLACEHOLDER,
             "color":derive_color({"facts":facts,"name":item["name"]}) or PLACEHOLDER,
             "size":derive_size({"facts":facts,"name":item["name"],"text":item["name"]}) or PLACEHOLDER,
             "material":fact_value(facts,"재질","소재") or PLACEHOLDER,
             "weight":fact_value(facts,"무게","중량","용량") or PLACEHOLDER,
             "warranty":WARRANTY_TEXT,"refurb":"해당 없음"}
    out=[]
    for detail in details:
        name=detail.get("noticeCategoryDetailName") if isinstance(detail,dict) else str(detail)
        if not name: continue
        key=notice_key(name)
        if key=="contact" and contact: content=contact   # 쿠팡 소비자상담 번호는 판매자 연락처를 우선 사용
        else: content=next((v for n,v in pairs if notice_key(n)==key),None) or derived.get(key) or PLACEHOLDER
        out.append({"noticeCategoryName":chosen["noticeCategoryName"],"noticeCategoryDetailName":name,"content":str(content)})
    return out


def validate_payload(payload):
    issues=[]
    strings=("vendorId","vendorUserId","sellerProductName","saleStartedAt","saleEndedAt","deliveryMethod",
             "deliveryCompanyCode","deliveryChargeType","remoteAreaDeliverable","unionDeliveryType",
             "returnCenterCode","returnChargeName","companyContactNumber","returnZipCode","returnAddress")
    for field in strings:
        if not isinstance(payload.get(field),str) or not payload[field]: issues.append("필수 문자열 누락: "+field)
    if not isinstance(payload.get("returnAddressDetail"),str): issues.append("returnAddressDetail 문자열 필요")
    for field in ("deliveryCharge","freeShipOverAmount","deliveryChargeOnReturn","returnCharge"):
        if not isinstance(payload.get(field),int) or isinstance(payload[field],bool) or payload[field]<0: issues.append("필수 금액 오류: "+field)
    if payload.get("remoteAreaDeliverable") not in ("Y","N"): issues.append("remoteAreaDeliverable=Y/N")
    if payload.get("unionDeliveryType") not in ("UNION_DELIVERY","NOT_UNION_DELIVERY"): issues.append("unionDeliveryType 오류")
    if payload.get("unionDeliveryType")=="UNION_DELIVERY" and not payload.get("outboundShippingPlaceCode"): issues.append("묶음배송 출고지 코드 필요")
    if payload.get("deliveryMethod") not in ("SEQUENCIAL","COLD_FRESH","MAKE_ORDER","AGENT_BUY","VENDOR_DIRECT"): issues.append("deliveryMethod 오류")
    if payload.get("deliveryChargeType") not in ("FREE","NOT_FREE","CHARGE_RECEIVED","CONDITIONAL_FREE"): issues.append("deliveryChargeType 오류")
    try:
        start=datetime.strptime(payload["saleStartedAt"],"%Y-%m-%dT%H:%M:%S")
        end=datetime.strptime(payload["saleEndedAt"],"%Y-%m-%dT%H:%M:%S")
        if not start<end or end.year>2099: issues.append("판매기간 오류")
    except (ValueError,KeyError,TypeError): issues.append("판매기간 형식 오류")
    if not payload.get("displayCategoryCode"): issues.append("카테고리 코드 필요")
    items=payload.get("items") or []
    if not 1<=len(items)<=200: issues.append("옵션 수 1~200 필요")
    seen=set()
    for item in items:
        attrs=item.get("attributes") or []
        exposed=sorted((a.get("attributeTypeName",""),a.get("attributeValueName","")) for a in attrs if a.get("exposed")!="NONE")
        if not exposed: issues.append("구매속성 최소 1개 필요")
        fingerprint=json.dumps(exposed,ensure_ascii=False)
        if fingerprint in seen: issues.append("구매옵션 조합 중복")
        seen.add(fingerprint)
        for a in attrs:
            if not 1<=len(a.get("attributeTypeName",""))<=25 or not 1<=len(a.get("attributeValueName",""))<=30:
                issues.append("옵션명/옵션값 길이 오류")
        for field in ("salePrice","originalPrice","maximumBuyCount","outboundShippingTimeDay","unitCount"):
            if type(item.get(field)) is not int or item[field]<1: issues.append("아이템 숫자 오류: "+field)
        if item.get("maximumBuyCount",0)>99999: issues.append("재고 최대 99999")
        if not item.get("images") or not any(i.get("imageType")=="REPRESENTATION" for i in item["images"]): issues.append("대표이미지 필수")
        if not item.get("notices"): issues.append("고시정보 필수 확인")
        if not item.get("contents"): issues.append("상세정보 없음")
        if item.get("taxType") not in ("TAX","FREE") or item.get("adultOnly") not in ("ADULT_ONLY","EVERYONE"):
            issues.append("과세/성인 분류 오류")
        if item.get("parallelImported") not in ("PARALLEL_IMPORTED","NOT_PARALLEL_IMPORTED"):
            issues.append("병행수입 분류 오류")
        if item.get("pccNeeded") not in ("true","false"): issues.append("pccNeeded 문자열 오류")
        if item.get("overseasPurchased") not in ("OVERSEAS_PURCHASED","NOT_OVERSEAS_PURCHASED"):
            issues.append("해외구매대행 분류 오류")
        if item.get("originalPrice",0)<item.get("salePrice",0): issues.append("정가가 판매가보다 낮음")
        certs=item.get("certifications")
        if not certs or not all(isinstance(c,dict) and c.get("certificationType") for c in certs): issues.append("인증정보 필수")
        for notice in item.get("notices") or []:
            if not (notice.get("noticeCategoryName") and notice.get("noticeCategoryDetailName") and str(notice.get("content","")).strip()):
                issues.append("고시정보 항목/내용 누락"); break
        tags=item.get("searchTags") or []
        if len(tags)>20 or any(not isinstance(t,str) or not 1<=len(t)<=20 for t in tags): issues.append("검색태그 형식 오류")
        for block in item.get("contents") or []:
            if not any(isinstance(d,dict) and str(d.get("content","")).strip() for d in block.get("contentDetails") or []):
                issues.append("상세정보 내용 없음")
        for image in item.get("images") or []:
            path=image.get("vendorPath")
            if not valid_url(path) or len(path)>200: issues.append("이미지 경로 오류")
    if len(str(payload.get("sellerProductName",""))) > 100: issues.append("sellerProductName 100자 초과")
    return sorted(set(issues))


def build_record(session,code,data,use_ai=False,use_ai_attrs=False):
    settings=effective_settings(data)
    item=fetch_owner(session,code)
    override=settings.get("products",{}).get(code,{})
    category_code=str(override.get("displayCategoryCode") or item["metadata"].get("coupangCategoryCode") or "")
    reasons=[]; warnings=[]
    try:
        if not category_code.isdigit(): raise ValueError("공급사 카테고리 코드 없음")
        meta,meta_source=category_meta(session,category_code,data)
    except (ValueError,RuntimeError,requests.RequestException) as exc:
        meta={}; meta_source="unverified"
        reasons.append("카테고리 메타정보 확인 실패: "+safe(exc))
    main,body,content_info=source_content(session,item,override)
    if not content_info["representative_url_confirmed"]: reasons.append("대표이미지 URL 입력란과 일치 확인 필요")
    if not content_info["detail_tag_confirmed"]: reasons.append("상세페이지 HTML태그 확인 필요")
    original_main=main
    main,problem=pick_representative(session,main,item,lambda size: owner_images(session,code,size))
    if problem: reasons.append(problem)
    elif main!=original_main and original_main: warnings.append("지정/원본 대표이미지가 조건에 맞지 않아 같은 상품의 다른 크기 이미지로 교체")
    content_info["representative_url"]=main
    if "api" in (content_info.get("representative_source"),content_info.get("detail_source")):
        warnings.append("대표이미지/상세페이지는 공급사 API 값 사용 (상품 페이지 복사 버튼 값과 동일한지는 자동 확인 불가)")
    tags=keywords(session,item,data,use_ai)
    payload=copy.deepcopy(settings["seller"])
    payload.update(override.get("seller_overrides",{}))
    payload["vendorId"]=os.getenv("COUPANG_VENDOR_ID") or payload.get("vendorId")
    payload.update({"sellerProductName":item["name"][:100],"requested":False,"items":[]})
    if category_code.isdigit(): payload["displayCategoryCode"]=int(category_code)
    if payload.get("outboundShippingPlaceCode") is not None: payload["outboundShippingPlaceCode"]=str(payload["outboundShippingPlaceCode"])
    else: payload.pop("outboundShippingPlaceCode",None)
    reasons+=verify_shipping_places(session,data,payload,warnings)
    idef=settings.get("item_defaults") or {}
    unit=override.get("unit_count",idef.get("unitCount",1))
    if type(unit) is not int or unit<1: raise ValueError("unit_count는 1 이상 정수")
    days=departure_days(item,override,int((settings.get("shipping_policy") or {}).get("default_days",2)))
    shipping=0 if item.get("shippingType")=="free" else item.get("shippingFee")
    if type(shipping) not in (int,float) or shipping<0: raise ValueError("공급사 배송비 미확인")
    if item.get("shippingType")=="uponArrival": reasons.append("공급사 착불비용 확인 필요")
    facts=content_info["facts"]
    plain=BeautifulSoup(body,"html.parser").get_text(" ",strip=True)
    # 인증: 공급사 인증정보가 있으면 쿠팡 인증유형으로 변환해 제출하고, 없을 때만 카테고리가 허용하면 NOT_REQUIRED.
    certs,cert_problems=certifications_for(item["metadata"].get("certificateInformation") or [],meta)
    reasons+=cert_problems
    if re.fullmatch(r"A\d+", str(payload.get("vendorUserId") or "")):
        warnings.append("vendorUserId가 업체코드 형식입니다. 실제 Wing 로그인 ID인지 확인하세요.")
    contact=str(override.get("contact") or payload.get("companyContactNumber") or "")
    notices=notices_for(item,meta,override,facts,contact,", ".join(cert_labels(certs,meta)))
    option_text=" ".join(str(a.get("value")) for o in (item.get("options") or []) for a in (o.get("optionAttributes") or []))
    ctx={"name":item["name"],"facts":facts,"notes":[],
         "text":item["name"]+" "+option_text+" "+" ".join(str(k)+" "+str(v) for k,v in facts.items())}
    ai_cache={}

    def filler(specs):
        if not use_ai_attrs: return {}
        names=tuple(s["attributeTypeName"] for s in specs)
        if names not in ai_cache:
            try: ai_cache[names]=ai_attribute_values(session,item,data,specs,facts)
            except PauseLLM: raise
            except Exception as exc:
                warnings.append("AI 속성 보완 실패: "+safe(exc)[:200]); ai_cache[names]={}
        return ai_cache[names]

    parallel=override.get("parallelImported","NOT_PARALLEL_IMPORTED")
    prices=[]; labels=[]
    for index,option in enumerate(item.get("options") or []):
        attrs=option.get("optionAttributes") or []
        qty,cost=option.get("quantity"),option.get("price")
        if any(a.get("value") is None for a in attrs): warnings.append("입력형 옵션 제외"); continue
        if type(qty) is not int or qty<=0: continue
        if type(cost) not in (int,float) or cost<=0: continue
        price,detail=static_price(cost,shipping,settings)
        if item.get("pricePolicy")=="fixed":
            fixed=item.get("fixedPrice")
            if type(fixed) not in (int,float) or fixed<=0: reasons.append("준수가격 미확인")
            else:
                required_price=price
                price=int(fixed)
                if fixed!=price: reasons.append("준수가격이 원 단위 정수가 아님")
                if price%1000!=900: reasons.append("준수가격과 …900원 규칙 충돌")
                if price<required_price: reasons.append("준수가격이 목표 이익 하한보다 낮음")
                fee=Decimal(str(settings["pricing"]["fee_rate"]))
                total_cost=Decimal(str(cost))+Decimal(str(shipping))+Decimal(str(settings["pricing"].get("extra_cost",0)))
                detail["estimated_fee"]=float(Decimal(price)*fee)
                detail["estimated_profit"]=float(Decimal(price)*(1-fee)-total_cost)
                detail["estimated_margin"]=float(Decimal(str(detail["estimated_profit"]))/price)
        elif item.get("pricePolicy")!="free": reasons.append("공급사 가격정책 미확인")
        attributes,problems=attributes_for(attrs,meta,override,unit,ctx,filler)
        reasons+=problems
        label=" / ".join(str(a["value"]) for a in attrs)
        name=(item["name"]+(" / "+label if label else ""))[:135]+f" / SKU{index+1}"
        sku=f"{code}-{index}-{sha(attrs)[:8]}"
        entry={"itemName":name,"salePrice":price,"originalPrice":price,
               "maximumBuyCount":min(qty,int(settings.get("inventory_cap",100)),99999),
               "maximumBuyForPerson":idef.get("maximumBuyForPerson",0),
               "maximumBuyForPersonPeriod":idef.get("maximumBuyForPersonPeriod",1),
               "outboundShippingTimeDay":days,"unitCount":unit,
               "adultOnly":"ADULT_ONLY" if item.get("adultOnly") else "EVERYONE",
               "taxType":"FREE" if item.get("taxFree") else "TAX",
               "parallelImported":parallel,
               "overseasPurchased":"NOT_OVERSEAS_PURCHASED","pccNeeded":"false",
               "externalVendorSku":sku,"certifications":copy.deepcopy(certs),"attributes":attributes,
               "notices":copy.deepcopy(notices),
               "images":([{"imageOrder":0,"imageType":"REPRESENTATION","vendorPath":main}] if main else []),
               "contents":[{"contentsType":"TEXT","contentDetails":[{"content":body,"detailType":"TEXT"}]}]}
        if tags: entry["searchTags"]=tags
        payload["items"].append(entry); labels.append(label)
        prices.append({"source_index":index,"source_attributes":attrs,"cost":cost,"price":price,**detail})
    if make_unique(payload["items"],labels): warnings.append("옵션 구분을 위해 색상/사이즈 값을 옵션 전체 문구로 바꿈")
    warnings+=ctx["notes"]
    # 병행수입/구매대행: 공급사 상품에 해당 문구가 없으면 '병행수입 아님'으로 확정, 문구가 있으면 사람이 확인.
    hint=parallel_hint(item["name"]+" "+plain+" "+str(item["metadata"].get("vendorNotice") or ""))
    if override.get("import_classification_verified") is not True:
        if hint: reasons.append("병행수입/구매대행 관련 문구 발견: 분류 확인 필요")
        elif parallel!="NOT_PARALLEL_IMPORTED": reasons.append("병행수입 분류 확인 필요")
    if type(item.get("taxFree")) is not bool or type(item.get("adultOnly")) is not bool: reasons.append("과세/성인 여부 확인 필요")
    if override.get("requiredDocuments") is not None: payload["requiredDocuments"]=override["requiredDocuments"]
    mandatory_docs=[d.get("templateName") for d in (meta.get("requiredDocumentNames") or []) if isinstance(d,dict) and (
        str(d.get("required"))=="MANDATORY" or (str(d.get("required"))=="MANDATORY_PARALLEL_IMPORTED" and parallel=="PARALLEL_IMPORTED"))]
    if (mandatory_docs or meta.get("requiredDocumentTemplates")) and not payload.get("requiredDocuments"):
        reasons.append("카테고리 필수서류 확인 필요")
    reasons+=validate_payload(payload)
    labels=cert_labels(certs,meta)
    return {"code":code,"name":item["name"],"updated_at":datetime.now(timezone.utc).isoformat(),
            "payload":payload,"payload_hash":sha(payload),"reasons":sorted(set(reasons)),
            "warnings":list(dict.fromkeys(warnings)),
            "certification_display":", ".join(labels) if labels else "인증 비대상 (카테고리 메타 허용 확인)",
            "category_source":meta_source,"source":item,"content_source":content_info,"prices":prices}


REGISTERED_FILE="registered_codes.txt"


def load_registered(path=None):
    """이미 쿠팡에 올린 상품코드 집합. 한 줄에 하나(쉼표/공백 구분, # 주석 가능)."""
    path=Path(path) if path else ROOT/REGISTERED_FILE
    if not path.exists(): return set()
    codes=set()
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        for token in re.split(r"[\s,;]+",line.split("#",1)[0]):
            token=token.strip("'\"").upper()
            if token: codes.add(token)
    return codes


def add_registered(code,path=None):
    """등록 완료한 코드를 목록에 추가(이미 있으면 추가하지 않음). 추가했으면 True."""
    path=Path(path) if path else ROOT/REGISTERED_FILE
    code=str(code).strip().upper()
    if not code or code in load_registered(path): return False
    existing=path.read_text(encoding="utf-8-sig") if path.exists() else ""
    prefix="" if not existing or existing.endswith("\n") else "\n"
    with open(path,"a",encoding="utf-8") as f: f.write(prefix+code+"\n")
    return True


def candidates(category,limit,code):
    if code:
        if not re.fullmatch(r"W[A-Z0-9]+",code.upper()): raise ValueError("상품코드 형식 오류")
        return [code.upper()]
    values=[]; registered=load_registered(); skipped=set()
    for group in ("1","2") if category=="all" else (category,):
        for line in (ROOT/f"candidate_code_{group}.txt").read_text(encoding="utf-8-sig").splitlines():
            for value in re.split(r"[\s,;]+",line.split("#",1)[0]):
                value=value.strip("'\"").upper()
                if not value: continue
                if not re.fullmatch(r"W[A-Z0-9]+",value): raise ValueError("후보코드 형식 오류")
                if value in registered: skipped.add(value); continue
                if value not in values: values.append(value)
    if skipped: LOG.info("[SKIP] registered_codes.txt에 있는 %d개는 후보에서 제외",len(skipped))
    return values[:limit] if limit else values


def main():
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s",datefmt="%H:%M:%S")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store",default="products.json")
    parser.add_argument("--category",choices=["1","2","all"],default="all")
    parser.add_argument("--all",action="store_true")
    parser.add_argument("--code")
    parser.add_argument("--limit",type=int,default=0)
    parser.add_argument("--resume",action="store_true")
    parser.add_argument("--ai-keywords",action="store_true",help="누락 키워드만 선택적 AI 보완")
    parser.add_argument("--ai-attributes",action="store_true",help="근거로 못 채운 필수 구매속성(색상/사이즈 등)만 선택적 AI 보완")
    parser.add_argument("--no-ai",action="store_true",help="기본 동작과 동일; AI 호출 없음")
    args=parser.parse_args()
    if args.limit<0: parser.error("limit >= 0")
    if (args.ai_keywords or args.ai_attributes) and args.no_ai: parser.error("--ai-*와 --no-ai는 함께 사용할 수 없습니다.")
    path=Path(args.store)
    if not path.is_absolute(): path=ROOT/path
    try:
        with store_lock(path):
            data=load_store(path)
            if args.resume and data.get("progress",{}).get("remaining"):
                todo=data["progress"]["remaining"]
            else:
                todo=candidates("all" if args.all else args.category,args.limit,args.code)
            registered=load_registered()
            if args.code and args.code.upper() in registered:
                LOG.warning("[SKIP] %s는 registered_codes.txt에 있어 생성하지 않음",args.code.upper())
            todo=[c for c in todo if c not in registered]
            for old in [c for c in list(data["ready"])+list(data["review"]) if c in registered]:
                data["ready"].pop(old,None); data["review"].pop(old,None)
                LOG.info("[PRUNE] 등록 완료 상품을 ready/review에서 제거: %s (이력은 uploads에 보존)",old)
            data["progress"]={"remaining":todo.copy(),"completed":False,
                              "llm_tokens":data.get("progress",{}).get("llm_tokens",0),"last_error":None}
            save_store(path,data)
            with requests.Session() as session:
                for i,code in enumerate(todo,1):
                    LOG.info("[PRODUCT] %d/%d | %s",i,len(todo),code)
                    try:
                        record=build_record(session,code,data,args.ai_keywords,args.ai_attributes)
                        group="review" if record["reasons"] else "ready"
                        data["ready"].pop(code,None); data["review"].pop(code,None)
                        data[group][code]=record
                        data["progress"]["remaining"].remove(code)
                        save_store(path,data)
                        LOG.info("[SAVE] %s | %s | 사유 %d",group,code,len(record["reasons"]))
                    except PauseLLM as exc:
                        data["progress"]["last_error"]=safe(exc)
                        save_store(path,data)
                        LOG.warning("[PAUSE] 이전 결과 저장됨; --resume으로 재개")
                        return 2
                    except Exception as exc:
                        previous=data["ready"].pop(code,None) or data["review"].get(code) or {"code":code,"payload":None,"reasons":[]}
                        previous["reasons"]=list(dict.fromkeys(previous.get("reasons",[])+["이번 갱신 실패: "+safe(exc)]))
                        data["review"][code]=previous
                        data["progress"]["last_error"]=safe(exc)
                        save_store(path,data)
                        LOG.error("[FAIL] %s | %s",code,safe(exc))
                data["progress"]["completed"]=not data["progress"]["remaining"]
                save_store(path,data)
            LOG.info("[DONE] ready=%d review=%d | %s",len(data["ready"]),len(data["review"]),path.resolve())
            return 0 if data["progress"]["completed"] else 1
    except KeyboardInterrupt:
        LOG.warning("[STOP] 저장된 products.json의 remaining부터 --resume 가능")
        return 130
    except Exception as exc:
        LOG.error("[FAIL] %s",safe(exc)); return 1


if __name__=="__main__":
    raise SystemExit(main())
