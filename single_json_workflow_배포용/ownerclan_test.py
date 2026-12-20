import csv
import io
import json
import os
import re
import time
from pathlib import Path

import requests

API_URL = "https://api.ownerclan.com/v1/graphql"
BASE_DIR = Path(__file__).resolve().parent   # 이 파일이 있는 폴더 (env 파일, 목록 파일, 결과 파일 위치)
ENV_FILE = ".env"                            # 같은 폴더의 env 파일. 안에 OWNERCLAN_API_TOKEN=토큰 한 줄
ENV_TOKEN_NAME = "OWNERCLAN_API_TOKEN"       # env 파일 안의 변수 이름

# ===== 설정 =====
# 선택지: 번호 -> (카테고리 코드, 이름, 검색어). 검색어가 ""이면 SORT 정렬을 사용합니다.
CATEGORIES = {
    "1": ("50000076", "수납/정리용품", "정리"),   # 생활/건강 > 수납/정리용품
    "2": ("50000002", "화장품/미용", "화장품"),
}
# 제외할 목록 파일 (txt 또는 csv, 오너클랜 상품코드). 상대경로는 이 파일이 있는 폴더 기준
REGISTERED_FILE = "registered_codes.txt"     # 현재 쿠팡에 등록되어 있는 상품
DELETED_FILE = "deleted_codes.txt"           # 예전에 등록했다가 삭제한 상품
CSV_CODE_HEADERS = {"key", "code", "item_code", "itemkey", "상품코드", "오너클랜상품코드", "오너클랜코드"}

TARGET = 50                  # 가져올 '신규' 상품코드 개수 (제외된 상품은 개수에 포함되지 않음)
SORT = "registerDateDesc"    # 검색어가 없을 때의 정렬 (검색어를 쓰면 서버 기본 정렬이 적용됨)
PAGE_SIZE = 100              # 한 번에 가져올 개수 (최대 1000)
MAX_PAGES = 30               # 무한 반복 방지용 안전장치 (제외 목록이 길면 늘리세요)
OUTPUT_FILE = "codes_{code}.txt"   # 카테고리별로 따로 저장 ({code}는 카테고리 코드로 바뀜)
# 쿠팡 등록에 위험한 상품 속성 (해외배송 포함)
EXCLUDE_ATTRS = {
    "PROHIBIT",              # 유통금지
    "ATTR_H_FOOD",           # 건강기능식품
    "ATTR_MEDICAL",          # 의료용품
    "ATTR_OVERSEA",          # 해외배송
    "ATTR_OVERSEA_DIRECT",   # 해외 직배송
    "ATTR_OVERSEA_DELI",     # 해외 직배송(표기 차이 대비)
}
# ================


def read_token():
    """env 파일(.env)에서 OWNERCLAN_API_TOKEN 값을 읽습니다. 파일에 없으면 시스템 환경변수를 확인합니다."""
    value = None
    path = BASE_DIR / ENV_FILE
    if path.exists():
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise SystemExit(f"{path} 파일에 한글 등 읽을 수 없는 문자가 있습니다. UTF-8로 저장하세요.")
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() != ENV_TOKEN_NAME:
                continue
            v = v.strip()
            if v[:1] in ("'", '"') and v.count(v[0]) >= 2:    # 따옴표로 감싼 값
                v = v[1:v.index(v[0], 1)]
            else:
                v = re.split(r"\s+#", v, maxsplit=1)[0].strip()   # 값 뒤의 주석 제거
            value = v                                         # 같은 이름이 여러 번이면 마지막 값 사용
    if not value:
        value = os.environ.get(ENV_TOKEN_NAME, "").strip()
    if not value:
        raise SystemExit(f"{path}에서 {ENV_TOKEN_NAME} 값을 찾지 못했습니다. 아래처럼 한 줄로 적으세요:\n{ENV_TOKEN_NAME}=토큰")
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    if not value.isascii() or " " in value:
        raise SystemExit(f"{ENV_TOKEN_NAME} 값이 토큰 형태가 아닙니다 (한글이나 공백 포함). 토큰만 적으세요.")
    return value


def ask(query):
    r = requests.post(
        API_URL,
        json={"query": query},
        headers={"Authorization": "Bearer " + read_token()},
    )
    if r.status_code != 200:
        raise SystemExit(f"요청 실패: {r.status_code} {r.text[:300]}")
    data = r.json()
    if data.get("errors"):
        raise SystemExit(f"서버 오류: {data['errors']}")
    return data["data"]


def norm(code):
    """비교용으로 공백, 따옴표를 없애고 대문자로 맞춥니다."""
    return code.strip().strip('"').strip("'").upper()


def load_code_list(filename, label):
    """txt(한 줄에 하나, 쉼표/공백 구분도 가능) 또는 csv에서 상품코드 집합을 읽습니다."""
    path = Path(filename)
    if not path.is_absolute():
        path = BASE_DIR / path
    if not path.exists():
        raise SystemExit(
            f"[{label}] 파일이 없습니다: {path}\n"
            "아직 목록이 없다면 빈 파일을 만들어 두세요. (파일이 없을 때 그냥 진행하면 이미 등록한 상품이 섞일 수 있어 중단합니다)"
        )
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = path.read_text(encoding="cp949")      # 엑셀에서 저장한 csv 대비
        except UnicodeDecodeError:
            raise SystemExit(f"[{label}] {path.name}의 글자 인코딩을 읽을 수 없습니다. UTF-8로 저장해 주세요.")

    codes = []
    if path.suffix.lower() == ".csv":
        rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
        col = 0
        if rows:
            names = [c.strip().lower().replace(" ", "") for c in rows[0]]
            hit = [i for i, n in enumerate(names) if n in CSV_CODE_HEADERS]
            if hit:
                col = hit[0]
                rows = rows[1:]
            else:
                print(f"  [{label}] 상품코드 열 이름을 찾지 못해 첫 번째 열을 사용합니다.")
        for r in rows:
            if col < len(r) and r[col].strip() and not r[col].strip().startswith("#"):
                codes.append(r[col])
    else:
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            codes += [t for t in re.split(r"[,\s;]+", line) if t]

    result = {norm(c) for c in codes if norm(c)}
    sample = ", ".join(sorted(result)[:3]) or "(비어 있음)"
    print(f"{label}: {len(result)}개 ({path.name})  예: {sample}")
    return result


def choose_category():
    """실행할 때 번호(또는 카테고리 코드)를 입력받아 (코드, 이름, 검색어)를 돌려줍니다."""
    print("카테고리를 선택하세요.")
    for key, (code, name, _) in CATEGORIES.items():
        print(f"  {key}. {name} ({code})")
    while True:
        choice = input("번호 입력: ").strip()
        if choice in CATEGORIES:
            return CATEGORIES[choice]
        for item in CATEGORIES.values():
            if choice == item[0]:
                return item
        print("목록에 있는 번호를 입력하세요.")


def main():
    # 제외 목록은 네트워크 호출 전에 먼저 읽습니다 (파일 문제를 빨리 발견하기 위해)
    registered = load_code_list(REGISTERED_FILE, "현재 등록 목록")
    deleted = load_code_list(DELETED_FILE, "삭제 이력 목록")
    print()

    code, name, search = choose_category()
    print(f"\n선택: {name} ({code})")

    # 카테고리 확인 (토큰이 유효한지도 함께 확인됨)
    cat = ask('{ category(key: "%s") { key fullName } }' % code)["category"]
    if not cat:
        raise SystemExit(f"카테고리 코드 {code}를 찾을 수 없습니다.")
    print("대상 카테고리:", cat["fullName"], "\n")
    keyword = name.split("/")[0]
    if keyword not in cat["fullName"]:
        print(f"[경고] 서버의 카테고리 이름이 예상('{name}')과 다릅니다. 코드가 맞는지 확인하세요.")
        if input("그래도 계속할까요? (y/n): ").strip().lower() != "y":
            raise SystemExit("중단했습니다.")

    codes = []
    seen = set()
    skipped_reg = skipped_del = skipped_filter = 0
    exhausted = False
    after = None
    for page in range(1, MAX_PAGES + 1):
        args = [
            'category: "%s"' % code,
            "first: %d" % PAGE_SIZE,
            "status: available",
            "shippingLocationType: domestic",   # 해외배송 제외
        ]
        if search:
            args.append("search: %s" % json.dumps(search))
        else:
            args.append("sortBy: %s" % SORT)
        if after:
            args.append('after: "%s"' % after)

        query = (
            "{ allItems(" + ", ".join(args) + ") {"
            " pageInfo { hasNextPage endCursor }"
            " edges { node { key status attributes openmarketSellable } } } }"
        )
        result = ask(query)["allItems"]

        for edge in result["edges"]:
            n = edge["node"]
            key = norm(n["key"])
            if key in seen:
                continue
            seen.add(key)
            if key in registered:
                skipped_reg += 1
                continue
            if key in deleted:
                skipped_del += 1
                continue
            attrs = set(n.get("attributes") or [])
            if (n.get("status") != "available"
                    or n.get("openmarketSellable") is not True
                    or attrs & EXCLUDE_ATTRS):
                skipped_filter += 1
                continue
            codes.append(n["key"])
            if len(codes) >= TARGET:
                break

        print(f"페이지 {page} 완료 (신규 {len(codes)}개)")
        if len(codes) >= TARGET:
            break
        if not result["pageInfo"]["hasNextPage"]:
            exhausted = True
            break
        after = result["pageInfo"]["endCursor"]
        time.sleep(0.5)

    print(f"\n=== 신규 상품코드 {len(codes)}개 ===")
    for c in codes:
        print(c)
    print(f"\n제외: 현재 등록 {skipped_reg}개, 삭제 이력 {skipped_del}개, "
          f"조건 불일치(품절·해외배송·판매불가 등) {skipped_filter}개")
    if len(codes) < TARGET:
        if exhausted:
            print(f"[알림] 조회 가능한 상품을 끝까지 확인했지만 신규 상품이 {len(codes)}개뿐입니다.")
        else:
            print(f"[알림] MAX_PAGES({MAX_PAGES})에 도달해 {len(codes)}개만 찾았습니다. 더 찾으려면 MAX_PAGES를 늘리세요.")

    out_path = BASE_DIR / OUTPUT_FILE.format(code=code)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(codes))
    print(f"\n{out_path} 저장 완료")


if __name__ == "__main__":
    main()