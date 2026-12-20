"""products.json에서만 등록. 기본은 검증, --execute일 때만 실제 쿠팡 POST."""
from __future__ import annotations
import argparse
import copy
import json
import logging
import os
import sqlite3
import time
from datetime import datetime,timezone
from pathlib import Path

import requests
from make_content import (
    ROOT,COUPANG_HOST,add_registered,fetch_owner,load_registered,load_store,save_store,sha,safe,signed_header,
    store_lock,validate_payload,
)
LOG=logging.getLogger("upload")
CREATE_PATH="/v2/providers/seller_api/apis/api/v1/marketplace/seller-products"


def outcome_of(response):
    if not isinstance(response,dict): return {"status":"unknown","reason":"JSON 객체가 아닌 응답"}
    body=response.get("data") if isinstance(response.get("data"),dict) else response
    product_id=body.get("data")
    valid_id=type(product_id) is int and product_id>0
    warnings=[part[key] for part in (response,body) for key in ("details","errorItems") if part.get(key)]
    if body.get("message") not in (None,"","[]"): warnings.append(body["message"])
    if valid_id and body.get("code") in ("SUCCESS","SUCCES"):
        return {"status":"created_with_warnings" if warnings else "created",
                "sellerProductId":product_id,"warnings":warnings}
    if not valid_id and body.get("code")=="ERROR": return {"status":"rejected","reason":body.get("message",""),"details":body}
    return {"status":"unknown","sellerProductId":product_id if valid_id else None,
            "reason":"성공 여부 불명확. Wing에서 확인 전 재전송 금지"}


def check_source(session,record):
    old=record["source"]
    current=fetch_owner(session,record["code"])
    declared_none=any(c.get("certificationType")=="NOT_REQUIRED" for entry in record["payload"]["items"]
                      for c in entry.get("certifications",[]))
    if current["metadata"].get("certificateInformation")!=old["metadata"].get("certificateInformation"):
        raise ValueError("공급사 인증정보 변경; 재생성 필요")
    if declared_none and current["metadata"].get("certificateInformation"):
        raise ValueError("현재 공급사에 인증정보 존재. NOT_REQUIRED 실제 제출 전 확인 필요")
    for key in ("content","shippingFee","shippingType","pricePolicy","fixedPrice"):
        if current.get(key)!=old.get(key): raise ValueError("공급사 "+key+" 변경; 재생성 필요")
    if len(record["payload"]["items"])!=len(record["prices"]): raise ValueError("옵션/가격 계획 개수 불일치")
    for entry,plan in zip(record["payload"]["items"],record["prices"]):
        option=current["options"][plan["source_index"]]
        if option.get("price")!=plan["cost"] or option.get("optionAttributes")!=plan["source_attributes"]:
            raise ValueError("원가/원본 옵션 변경")
        if type(option.get("quantity")) is not int or option["quantity"]<entry["maximumBuyCount"]:
            raise ValueError("재고 감소; 재생성 필요")


def migrate_legacy(data):
    """이전 DB가 있으면 읽어서 단일 JSON으로 이력 이관. 삭제/초기화하지 않음."""
    if data.get("legacy_uploads_imported"): return
    legacy=ROOT/"output"/"upload_ledger.sqlite3"
    if legacy.exists():
        with sqlite3.connect("file:"+legacy.as_posix()+"?mode=ro",uri=True) as db:
            for vendor,code,state,result in db.execute("SELECT vendor,code,state,outcome FROM uploads"):
                key=str(vendor)+":"+str(code)
                data["uploads"].setdefault(key,{"status":state,"legacy_response":json.loads(result) if result else None,
                                               "imported":True})
    data["legacy_uploads_imported"]=True


def submit_one(path,data,record,execute,approve,allow_review=False):
    payload=record.get("payload")
    if not isinstance(payload,dict): return {"status":"blocked","reason":"상품 본문 없음"}
    reasons=record.get("reasons") or []
    if reasons and not allow_review:
        return {"status":"blocked","reason":reasons}
    certification_issues=[reason for reason in reasons if "인증" in str(reason)]
    if certification_issues:
        return {"status":"blocked","reason":certification_issues}
    if reasons:
        LOG.warning("[REVIEW] %s | 로컬 검토 상태만 우회 | %s",record.get("code"),safe(reasons))
    errors=validate_payload(payload)
    if errors: return {"status":"blocked","reason":errors}
    if record.get("payload_hash")!=sha(payload): return {"status":"blocked","reason":"본문이 수정됨. 재생성 필요"}
    vendor=payload["vendorId"]
    current_vendor=os.getenv("COUPANG_VENDOR_ID")
    if current_vendor and current_vendor!=vendor:
        return {"status":"blocked","reason":"현재 계정과 저장한 vendorId 불일치"}
    declared_none=any(c.get("certificationType")=="NOT_REQUIRED" for entry in payload["items"]
                      for c in entry.get("certifications",[]))
    if declared_none and record.get("source",{}).get("metadata",{}).get("certificateInformation"):
        return {"status":"blocked","reason":"인증 원본과 NOT_REQUIRED 충돌"}
    key=vendor+":"+record["code"]
    if key in data["uploads"]:
        return {"status":"skipped","previous":data["uploads"][key]}
    if record["code"].upper() in load_registered(): return {"status":"skipped","reason":"registered_codes.txt에 있는 기존 등록 이력"}
    if not execute: return {"status":"dry_run","code":record["code"],"requested":bool(approve)}
    # 이 메타데이터/원가 검증에는 LLM을 사용하지 않는다.
    with requests.Session() as session:
        check_source(session,record)
    sent=copy.deepcopy(payload); sent["requested"]=bool(approve)
    headers=signed_header("POST",CREATE_PATH) # 키 누락이면 POST 전 이력 예약도 하지 않음.
    data["uploads"][key]={"status":"in_flight","payload_hash":sha(sent),
                          "started_at":datetime.now(timezone.utc).isoformat()}
    save_store(path,data) # POST 전에 영구 기록. 강제 종료 후 재전송 방지.
    LOG.warning("[POST] 실제 등록 %s | 판매승인 요청=%s",record["code"],approve)
    try:
        response=requests.post(COUPANG_HOST+CREATE_PATH,json=sent,
                               headers=headers,timeout=(10,60),allow_redirects=False)
        try: raw=response.json()
        except ValueError: raw={"message":"JSON이 아닌 응답"}
        result=outcome_of(raw)
        result.update({"http_status":response.status_code,"response":raw})
        if not 200<=response.status_code<300 and result["status"] in ("created","created_with_warnings"):
            result["status"]="unknown"
    except requests.RequestException as exc:
        result={"status":"unknown","error_type":type(exc).__name__,"reason":"등록 여부 불확실. Wing 확인 필요"}
    result=json.loads(safe(json.dumps(result,ensure_ascii=False)))
    data["uploads"][key]=result
    save_store(path,data)
    if result["status"] in ("created","created_with_warnings"):
        if add_registered(record["code"]): LOG.info("[REGISTERED] registered_codes.txt에 추가: %s",record["code"])
    return result


def main():
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s",datefmt="%H:%M:%S")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store",default="products.json")
    parser.add_argument("--execute",action="store_true")
    parser.add_argument("--include-review",action="store_true",
                        help="review 포함. 필수 형식/인증/원본/중복 검사는 유지")
    parser.add_argument("--request-approval",action="store_true")
    parser.add_argument("--code")
    parser.add_argument("--limit",type=int,default=0)
    args=parser.parse_args()
    if args.limit<0: parser.error("limit >= 0")
    path=Path(args.store)
    if not path.is_absolute(): path=ROOT/path
    try:
        with store_lock(path):
            data=load_store(path)
            migrate_legacy(data); save_store(path,data)
            selected=dict(data["ready"])
            if args.include_review:
                for code,record in data["review"].items():
                    selected.setdefault(code,record)
            if args.code:
                code=args.code.upper()
                if code not in selected:
                    LOG.error("[NOT FOUND] %s | review이면 --include-review 필요",code)
                    return 1
                records=[selected[code]]
            else:
                records=list(selected.values())
            if args.limit: records=records[:args.limit]
            if not records: LOG.warning("[EMPTY] ready 상품 없음"); return 0
            bad=False
            for record in records:
                try: result=submit_one(path,data,record,args.execute,args.request_approval,allow_review=args.include_review)
                except Exception as exc: result={"status":"blocked","reason":safe(exc)}
                data["last_upload_check"]={"code":record["code"],"result":result}
                save_store(path,data)
                LOG.info("[RESULT] %s | %s",record["code"],result["status"])
                if result["status"] in ("blocked","rejected","unknown"): bad=True
                # 등록 POST는 재시도하지 않음. 다음 상품도 간격을 두고 진행.
                time.sleep(.5)
            return 1 if bad else 0
    except KeyboardInterrupt:
        LOG.warning("[STOP] in_flight가 있으면 Wing에서 확인하세요."); return 130
    except Exception as exc:
        LOG.error("[FAIL] %s",safe(exc)); return 1


if __name__=="__main__":
    raise SystemExit(main())
