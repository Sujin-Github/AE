"""쿠팡 Open API 연결 확인. 읽기 전용 GET 2건만 호출하며 등록/수정/삭제는 하지 않는다.

사용: python coupang_check.py            (연결 확인)
      python coupang_check.py --list     (반품지/출고지 코드, 이름, 주소 목록 + 현재 설정값 대조)
필요한 환경변수(.env 가능): COUPANG_ACCESS_KEY, COUPANG_SECRET_KEY, COUPANG_VENDOR_ID
"""
import os
import sys

import requests

from make_content import COUPANG_HOST, find_dicts, load_config, pick_address, signed_header

MEANING = {
    401: "인증 실패: 키가 틀렸거나 만료/폐기됨, 또는 서명 시각이 어긋남 (PC 시계 확인)",
    403: "접근 거부: 등록되지 않은 IP에서 호출했거나 권한이 없는 키",
    404: "경로 또는 업체코드(COUPANG_VENDOR_ID) 오류",
    429: "호출 제한: 잠시 후 다시 시도",
}


def mask(value):
    value = value or ""
    return "(없음)" if not value else (value[:4] + "…" + value[-2:] if len(value) > 8 else "****")


def public_ip():
    try:
        return requests.get("https://api.ipify.org", timeout=5).text.strip()
    except requests.RequestException:
        return "확인 실패"


def count_keys(obj, key):
    if isinstance(obj, dict):
        return (key in obj) + sum(count_keys(v, key) for v in obj.values())
    if isinstance(obj, list):
        return sum(count_keys(v, key) for v in obj)
    return 0


def call(label, path, query, key, keep=None):
    url = COUPANG_HOST + path + ("?" + query if query else "")
    try:
        response = requests.get(url, headers=signed_header("GET", path, query), timeout=15)
    except requests.RequestException as exc:
        print(f"[{label}] 연결 실패: {type(exc).__name__} (네트워크/방화벽 확인)")
        return False
    if response.status_code == 200:
        try:
            found = count_keys(response.json(), key)
        except ValueError:
            found = "?"
        print(f"[{label}] 성공 (HTTP 200) - 조회된 항목 {found}개")
        if keep is not None:
            keep.append(response.json())
        return True
    print(f"[{label}] 실패 (HTTP {response.status_code}) - {MEANING.get(response.status_code, '쿠팡 서버 응답 확인 필요')}")
    print("    응답:", response.text[:300].replace("\n", " "))
    return False


def show_list(returns, outbound):
    config = load_config().get("payload_defaults", {})
    want_r, want_o = str(config.get("returnCenterCode")), str(config.get("outboundShippingPlaceCode"))
    print("\n=== 반품지 (returnCenterCode) ===")
    codes = []
    for c in find_dicts(returns, "returnCenterCode"):
        a = pick_address(c.get("placeAddresses"))
        codes.append(str(c["returnCenterCode"]))
        print(f"  {c['returnCenterCode']}  {c.get('shippingPlaceName', '')}  사용가능={c.get('usable', True)}")
        print(f"      ({a['zip']}) {a['address']} {a['detail']}  {a['phone']}")
    print(f"  현재 설정: {want_r} -> {'계정에 있음' if want_r in codes else '계정에 없음 (수정 필요)'}")
    print("\n=== 출고지 (outboundShippingPlaceCode) ===")
    codes = []
    for c in find_dicts(outbound, "outboundShippingPlaceCode"):
        codes.append(str(c["outboundShippingPlaceCode"]))
        print(f"  {c['outboundShippingPlaceCode']}  {c.get('shippingPlaceName', '')}  사용가능={c.get('usable', True)}")
    print(f"  현재 설정: {want_o} -> {'계정에 있음' if want_o in codes else '계정에 없음 (수정 필요)'}")


def main():
    access = os.getenv("COUPANG_ACCESS_KEY", "").strip()
    secret = os.getenv("COUPANG_SECRET_KEY", "").strip()
    vendor = os.getenv("COUPANG_VENDOR_ID", "").strip()
    print("ACCESS_KEY :", mask(access))
    print("SECRET_KEY :", "설정됨" if secret else "(없음)")
    print("VENDOR_ID  :", vendor or "(없음)")
    print("이 PC의 공인 IP:", public_ip(), "  (쿠팡에 등록한 IP와 같아야 함)\n")
    if not (access and secret and vendor):
        print("환경변수가 비어 있습니다. .env 또는 시스템 환경변수를 확인하세요.")
        return 2
    kept_r, kept_o = [], []
    ok_return = call("반품지 조회", f"/v2/providers/openapi/apis/api/v4/vendors/{vendor}/returnShippingCenters",
                     "pageSize=50&pageNum=1", "returnCenterCode", kept_r)
    ok_outbound = call("출고지 조회", "/v2/providers/marketplace_openapi/apis/api/v1/vendor/shipping-place/outbound",
                       "pageSize=50&pageNum=1", "outboundShippingPlaceCode", kept_o)
    if "--list" in sys.argv and kept_r and kept_o:
        show_list(kept_r[0], kept_o[0])
    print("\n결과:", "연결 정상" if ok_return and ok_outbound else "연결 확인 필요 (위 메시지 참고)")
    return 0 if ok_return and ok_outbound else 1


if __name__ == "__main__":
    sys.exit(main())
