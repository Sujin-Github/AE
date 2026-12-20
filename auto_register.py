"""오너클랜 조회 -> 상품 생성(make_content) -> 쿠팡 등록(coupang_upload)을 한 상품씩 반복하는 통합 실행 파일.

흐름
  1) 후보 조회: 카테고리에서 약 BATCH_SIZE개를 조회 (registered / skipped / deleted 목록에 있는 상품 제외)
  2) 후보를 한 상품씩 make_content.build_record -> coupang_upload.submit_one
  3) 등록 성공: registered_codes.txt에 기록하고 다음 상품으로
     등록 실패: skipped_codes.txt에 기록하고 다음 상품으로 (사유는 skipped_log.txt)
  4) '등록 성공' 수가 목표에 도달할 때까지 반복. 후보가 떨어지면 다음 후보를 더 조회

사용
  python auto_register.py                              # 대화형(카테고리/목표 입력), 검증만(dry-run)
  python auto_register.py --target 10 --category 1     # 검증만: 실제 등록/기록 없음
  python auto_register.py --target 10 --category 1 --execute                      # 실제 쿠팡 등록
  python auto_register.py --target 10 --category 1 --execute --request-approval   # 등록 + 판매승인 요청
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import requests

import coupang_check as cc
import coupang_upload as up
import make_content as mc
import ownerclan_test as ot

# ===== 설정 =====
BATCH_SIZE = 50                  # 한 번에 확보할 후보 수 (50~100 권장. 페이지 단위로 조회하므로 조금 넘을 수 있음)
STORE_FILE = "products.json"     # make_content / coupang_upload와 같은 저장소
SKIPPED_FILE = "skipped_codes.txt"   # 실패한 상품코드 (한 줄에 하나)
SKIPPED_LOG = "skipped_log.txt"      # 실패 사유 기록 (시각, 코드, 구분, 사유)
DELETED_FILE = ot.DELETED_FILE       # 예전에 등록했다가 삭제한 상품 (후보에서 제외)
PAUSE_SECONDS = 1.0              # 상품 사이 대기 (쿠팡 호출 간격)
MAX_TRANSIENT_IN_ROW = 3         # 일시/환경 오류가 연속 이 횟수에 이르면 중단
DEFAULT_MAX_TRIES = 300          # 시도할 상품 수 상한
DEFAULT_STOP_AFTER_FAILURES = 30 # 연속 실패가 이 횟수에 이르면 중단 (생성 로직 문제 가능성)
MAX_TOTAL_PAGES = 300            # 후보 조회 페이지 상한 (안전장치)
# ================

SUCCESS = ("created", "created_with_warnings")
# 상품과 무관하게 환경/서버 때문에 생긴 오류: 재시도하면 될 수 있으므로 skipped에 기록하지 않는다
TRANSIENT = re.compile(r"HTTP (?:401|403|429|5\d\d)\b|Timeout|ConnectionError|연결 오류|서버 일시 오류", re.I)
# 모든 상품에 똑같이 생기는 설정 문제: 계속하면 후보가 전부 소진되므로 즉시 중단한다
CONFIG_REASON = re.compile(r"반품지 코드 불일치|출고지 코드 불일치|vendorId|vendorUserId|COUPANG_|OWNERCLAN_API_TOKEN")
COUNTS_TOWARD_ABORT = ("transient", "unexpected", "ambiguous")


class Abort(Exception):
    """더 진행하면 안 되는 상황 (설정/인증/환경 문제)"""


def path_of(name):
    return mc.ROOT / name


def make_session():
    return requests.Session()


def short(text, n=300):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:n]


# ---------------------------------------------------------------- 제외 목록 / 기록
def load_set(name, label, announce=False):
    path = path_of(name)
    if not path.exists():
        if announce:
            print(f"[알림] {label} 파일이 없어 빈 목록으로 진행합니다: {path.name}")
        return set()
    codes = mc.load_registered(path)
    if announce:
        print(f"{label}: {len(codes)}개 ({path.name})")
    return codes


def exclusions(extra=()):
    return (mc.load_registered() | load_set(SKIPPED_FILE, "skipped") | load_set(DELETED_FILE, "deleted") | {str(c).upper() for c in extra})


def record_skip(cfg, state, code, kind, reason):
    """실패 상품 기록. dry-run과 일시/환경 오류는 파일에 남기지 않는다(이번 실행에서만 제외)."""
    state.done.add(code)
    if not cfg.execute or kind not in ("permanent", "ambiguous"):
        return
    mc.add_registered(code, path_of(SKIPPED_FILE))
    line = "\t".join([datetime.now().isoformat(timespec="seconds"), code, kind, short(reason)])
    with open(path_of(SKIPPED_LOG), "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------------------------------------------------------------- 후보 조회
def candidate_query(category, search, after):
    args = ['category: "%s"' % category, "first: %d" % ot.PAGE_SIZE, "status: available",
            "shippingLocationType: domestic"]      # 해외배송 제외
    args.append("search: %s" % json.dumps(search) if search else "sortBy: %s" % ot.SORT)
    if after:
        args.append('after: "%s"' % after)
    return ("{ allItems(" + ", ".join(args) + ") { pageInfo { hasNextPage endCursor }"
            " edges { node { key status attributes openmarketSellable } } } }")


def find_candidates(state, limit):
    """커서를 이어가며 신규 후보를 limit개 이상(페이지 단위) 모은다. 제외 목록은 호출할 때마다 다시 읽는다."""
    codes, blocked = [], exclusions(state.done)
    while len(codes) < limit and not state.exhausted:
        if state.pages >= MAX_TOTAL_PAGES:
            print(f"[알림] 후보 조회가 최대 {MAX_TOTAL_PAGES}페이지에 도달해 더 찾지 않습니다.")
            state.exhausted = True
            break
        state.pages += 1
        print(f"  [후보 조회] 페이지 {state.pages} (신규 {len(codes)}/{limit})", flush=True)
        result = ot.ask(candidate_query(state.category, state.search, state.cursor))["allItems"]
        for edge in result["edges"]:
            node = edge["node"]
            key = ot.norm(node["key"])
            if key in state.seen:
                continue
            state.seen.add(key)
            if key in blocked:
                state.excluded += 1
                continue
            attrs = set(node.get("attributes") or [])
            if (node.get("status") != "available" or node.get("openmarketSellable") is not True
                    or attrs & ot.EXCLUDE_ATTRS):
                state.filtered += 1
                continue
            codes.append(node["key"])
        if result["pageInfo"]["hasNextPage"]:
            state.cursor = result["pageInfo"]["endCursor"]
            time.sleep(0.5)
        else:
            state.exhausted = True
    return codes


# ---------------------------------------------------------------- 실패 분류
def reasons_kind(reasons):
    text = " | ".join(map(str, reasons))
    if CONFIG_REASON.search(text):
        return "config"
    return "transient" if TRANSIENT.search(text) else "permanent"


def classify_exception(exc):
    if isinstance(exc, requests.RequestException):
        return "transient"
    if isinstance(exc, (ValueError, RuntimeError)):
        text = str(exc)
        if CONFIG_REASON.search(text):
            return "config"
        if isinstance(exc, ValueError):
            return "permanent"
        return "transient" if TRANSIENT.search(text) else "permanent"
    return "unexpected"


def fail(kind, reason):
    return {"ok": False, "kind": kind, "reason": short(reason, 600)}


# ---------------------------------------------------------------- 저장소
def ensure_store(path):
    """products.json이 없으면 빈 저장소를 만든다. 판매자/가격 설정은 content_config.json이 덮어쓴다."""
    if path.exists():
        return
    mc.save_store(path, {
        "format_version": 1,
        "settings": {"pricing": {"fee_rate": 0.1, "target_margin_rate": 0.2, "extra_cost": 0}, "inventory_cap": 100,
                     "seller": {}, "category_metadata_path": None, "categories": {}, "products": {}},
        "progress": {"remaining": [], "completed": False, "llm_tokens": 0, "last_error": None},
        "ready": {}, "review": {}, "uploads": {}, "cache": {}, "legacy_uploads_imported": False})
    print(f"[알림] {path.name}이 없어 새로 만들었습니다. 판매자/가격 설정은 content_config.json에서 읽습니다.")


# ---------------------------------------------------------------- 상품 1개 처리
def process(code, cfg, ctx):
    data, path, session = ctx.data, ctx.path, ctx.session
    # 1) make_content: 상품 생성
    try:
        record = mc.build_record(session, code, data, cfg.ai_keywords, cfg.ai_attributes)
    except mc.PauseLLM:
        raise
    except Exception as exc:
        text = mc.safe(exc)
        previous = data["ready"].pop(code, None) or data["review"].get(code) or {"code": code, "payload": None, "reasons": []}
        previous["reasons"] = list(dict.fromkeys(previous.get("reasons", []) + ["이번 갱신 실패: " + text]))
        data["review"][code] = previous
        mc.save_store(path, data)
        return fail(classify_exception(exc), "생성 실패: " + text)
    data["ready"].pop(code, None)
    data["review"].pop(code, None)
    if record["reasons"]:
        data["review"][code] = record
        mc.save_store(path, data)
        return fail(reasons_kind(record["reasons"]), "생성 결과 사유: " + " / ".join(record["reasons"]))
    data["ready"][code] = record
    mc.save_store(path, data)

    # 2) coupang_upload: 등록 (execute가 아니면 검증만)
    try:
        result = up.submit_one(path, data, record, cfg.execute, cfg.approve)
    except Exception as exc:
        return fail(classify_exception(exc), "등록 전 검증/전송 실패: " + mc.safe(exc))
    status = result["status"]
    if status in SUCCESS:
        data["ready"].pop(code, None)
        mc.add_registered(code)      # submit_one이 이미 기록하지만, 중복 없이 한 번 더 보장
        mc.save_store(path, data)
        return {"ok": True, "id": result.get("sellerProductId"), "warnings": result.get("warnings")}
    if status == "dry_run":
        return {"ok": True, "id": None, "dry": True}
    if status == "skipped":
        previous = result.get("previous") or {}
        if previous.get("status") in SUCCESS:
            mc.add_registered(code)
            return {"ok": False, "already": True, "reason": "이전에 등록된 이력이 있어 registered에 추가"}
        return fail("permanent", "이전 업로드 이력/등록 이력으로 건너뜀: " + short(result.get("reason") or previous.get("status")))
    if status == "blocked":
        reason = result.get("reason")
        text = " / ".join(map(str, reason)) if isinstance(reason, list) else str(reason)
        return fail("config" if CONFIG_REASON.search(text) else "permanent", "등록 차단: " + text)
    if status == "rejected":
        return fail("permanent", "쿠팡 거절: " + str(result.get("reason") or result.get("details")))
    if status == "unknown":
        if result.get("http_status") in (401, 403, 429):      # 요청이 처리되기 전에 거절됨: 상품은 만들어지지 않았다
            data["uploads"].pop(record["payload"]["vendorId"] + ":" + code, None)
            mc.save_store(path, data)
            return fail("transient", f"쿠팡 접근 거부(HTTP {result['http_status']}): IP/키/호출 제한 확인")
        return fail("ambiguous", "등록 여부 불확실 - Wing에서 확인 필요: " + short(result.get("reason") or result.get("error_type")))
    return fail("permanent", "알 수 없는 결과: " + short(result))


# ---------------------------------------------------------------- 진행 표시
def bar(done, total, width=20):
    filled = int(width * (min(done / total, 1) if total else 0))
    return "█" * filled + "░" * (width - filled)


def fmt_time(sec):
    m, s = divmod(int(sec), 60)
    return f"{m}분 {s}초" if m else f"{s}초"


def print_summary(cfg, st, reason):
    print("\n" + "=" * 60)
    print(f"종료 사유: {reason}")
    mode = "실제 등록" if cfg.execute else "검증만(dry-run: 파일 기록 없음)"
    print(f"모드: {mode} | 목표 {cfg.target}개 | 성공 {len(st.successes)}개 | 실패 {len(st.failures)}개 "
          f"| 시도 {st.tries}개 | 소요 {fmt_time(time.time() - st.started)}")
    for code, pid in st.successes:
        print(f"  성공  {code}" + (f"  (sellerProductId {pid})" if pid else ""))
    if st.failures:
        print("실패 목록:")
        for code, kind, reason_text in st.failures[:50]:
            print(f"  {code} [{kind}] {short(reason_text, 160)}")
        if len(st.failures) > 50:
            print(f"  ... 외 {len(st.failures) - 50}개 (skipped_log.txt 참고)")
    if cfg.execute and st.failures:
        print(f"실패 중 '일시/환경 오류'는 skipped에 기록하지 않았습니다. 기록 파일: {SKIPPED_FILE}, {SKIPPED_LOG}")
    print("=" * 60)


# ---------------------------------------------------------------- 실행 본체
def run(cfg):
    path = Path(cfg.store)
    if not path.is_absolute():
        path = mc.ROOT / path
    st = SimpleNamespace(successes=[], failures=[], tries=0, started=time.time(), done=set(), seen=set(),
                         category=cfg.category[0], search=cfg.category[2], cursor=None, exhausted=False,
                         pages=0, excluded=0, filtered=0)
    exit_reason, queue = "", []
    in_row_transient = in_row_fail = 0
    try:
        ensure_store(path)
        with mc.store_lock(path):
            data = mc.load_store(path)
            up.migrate_legacy(data)
            mc.save_store(path, data)
            with make_session() as session:
                ctx = SimpleNamespace(data=data, path=path, session=session)
                while len(st.successes) < cfg.target:
                    if st.tries >= cfg.max_tries:
                        exit_reason = f"시도 상한({cfg.max_tries}개)에 도달"
                        break
                    if not queue:
                        if st.exhausted:
                            exit_reason = "조회 가능한 후보를 모두 소진"
                            break
                        queue = find_candidates(st, cfg.batch)
                        print(f"  → 후보 {len(queue)}개 확보 (확인 {len(st.seen)}개, 제외 목록 {st.excluded}개, 조건 불일치 {st.filtered}개)\n")
                        continue
                    code = queue.pop(0)
                    st.tries += 1
                    ok = len(st.successes)
                    print(f"[시도 {st.tries}] {bar(ok, cfg.target)} 성공 {ok}/{cfg.target} | 실패 {len(st.failures)} | "
                          f"경과 {fmt_time(time.time() - st.started)} | {code} 처리 중...", flush=True)
                    outcome = process(code, cfg, ctx)
                    if outcome["ok"]:
                        st.successes.append((code, outcome.get("id")))
                        st.done.add(code)
                        in_row_transient = in_row_fail = 0
                        tail = "(검증 통과, 실제 등록 안 함)" if outcome.get("dry") else f"등록 성공 sellerProductId={outcome.get('id')}"
                        print(f"  ✔ {code} {tail}")
                        if outcome.get("warnings"):
                            print(f"    경고: {short(outcome['warnings'], 200)}")
                    elif outcome.get("already"):
                        st.done.add(code)
                        print(f"  = {code} {outcome['reason']}")
                    else:
                        kind, reason = outcome["kind"], outcome["reason"]
                        st.failures.append((code, kind, reason))
                        in_row_fail += 1
                        print(f"  ✘ {code} [{kind}] {short(reason, 400)}")
                        if kind == "config":
                            record_skip(cfg, st, code, "transient", reason)     # 기록하지 않고 중단
                            raise Abort("설정 문제로 모든 상품이 같은 이유로 실패합니다. 아래 사유를 고친 뒤 다시 실행하세요: " + short(reason, 300))
                        record_skip(cfg, st, code, kind, reason)
                        in_row_transient = in_row_transient + 1 if kind in COUNTS_TOWARD_ABORT else 0
                        if in_row_transient >= MAX_TRANSIENT_IN_ROW:
                            raise Abort(f"일시/환경 오류가 {MAX_TRANSIENT_IN_ROW}번 연속 발생했습니다. 쿠팡 IP/키(python coupang_check.py), "
                                        "오너클랜 토큰, 네트워크를 확인하세요. 이 상품들은 skipped에 기록하지 않았습니다.")
                        if in_row_fail >= cfg.stop_after_failures:
                            raise Abort(f"연속 {in_row_fail}개가 실패했습니다. 생성 로직/카테고리 문제일 수 있으니 skipped_log.txt를 확인하세요.")
                    time.sleep(PAUSE_SECONDS)
                else:
                    exit_reason = f"목표 {cfg.target}개 " + ("등록 완료" if cfg.execute else "검증 통과(실제 등록 안 함)")
    except Abort as exc:
        exit_reason = "중단: " + str(exc)
    except ot.ApiError as exc:
        exit_reason = f"중단: 오너클랜 조회 오류 - {exc}"
    except mc.PauseLLM as exc:
        exit_reason = f"중단: AI 호출 한도/속도제한 - {mc.safe(exc)}"
    except KeyboardInterrupt:
        exit_reason = "사용자가 중단(Ctrl+C). 처리한 결과는 저장되어 있습니다"
    print_summary(cfg, st, exit_reason)
    return 0 if len(st.successes) >= cfg.target else 1


# ---------------------------------------------------------------- CLI
def resolve_category(value):
    if value is None:
        return ot.choose_category()
    for key, item in ot.CATEGORIES.items():
        if value in (key, item[0]):
            return item
    raise SystemExit("--category는 목록의 번호(1, 2) 또는 카테고리 코드여야 합니다.")


def verify_category(item, yes):
    code, name, _ = item
    try:
        cat = ot.ask('{ category(key: "%s") { key fullName } }' % code)["category"]
    except ot.ApiError as exc:
        raise SystemExit(f"[오류] {exc}")
    if not cat:
        raise SystemExit(f"카테고리 코드 {code}를 찾을 수 없습니다.")
    print("대상 카테고리:", cat["fullName"])
    if name.split("/")[0] not in cat["fullName"]:
        print(f"[경고] 서버의 카테고리 이름이 예상('{name}')과 다릅니다. 코드가 맞는지 확인하세요.")
        if not yes and input("그래도 계속할까요? (y/n): ").strip().lower() != "y":
            raise SystemExit("중단했습니다.")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--target", type=int, help="등록에 성공해야 하는 상품 수 (없으면 실행할 때 입력)")
    p.add_argument("--category", help="카테고리 번호(1, 2) 또는 코드 (없으면 실행할 때 선택)")
    p.add_argument("--execute", action="store_true", help="실제로 쿠팡에 등록. 없으면 검증만 하고 어떤 파일에도 기록하지 않음")
    p.add_argument("--request-approval", action="store_true", dest="approve", help="등록과 함께 판매승인 요청 (기본: 승인 요청 없이 생성만)")
    p.add_argument("--batch", type=int, default=BATCH_SIZE, help=f"한 번에 조회할 후보 수 (기본 {BATCH_SIZE})")
    p.add_argument("--max-tries", type=int, default=DEFAULT_MAX_TRIES, help="시도할 상품 수 상한")
    p.add_argument("--stop-after-failures", type=int, default=DEFAULT_STOP_AFTER_FAILURES, help="연속 실패 허용 횟수")
    p.add_argument("--store", default=STORE_FILE)
    p.add_argument("--ai-keywords", action="store_true")
    p.add_argument("--ai-attributes", action="store_true")
    p.add_argument("--yes", action="store_true", help="실행 전 확인 질문을 건너뜀")
    p.add_argument("--verbose", action="store_true", help="make_content/coupang_upload의 상세 로그도 표시")
    args = p.parse_args(argv)
    if args.batch < 1 or args.max_tries < 1 or args.stop_after_failures < 1:
        p.error("--batch, --max-tries, --stop-after-failures는 1 이상이어야 합니다.")
    return args


def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    target = args.target
    if target is None:
        while True:
            raw = input("등록 목표 개수(등록에 성공해야 하는 상품 수): ").strip()
            if raw.isdigit() and int(raw) > 0:
                target = int(raw)
                break
            print("1 이상의 숫자를 입력하세요.")
    if target < 1:
        raise SystemExit("--target은 1 이상이어야 합니다.")
    category = resolve_category(args.category)
    cfg = SimpleNamespace(target=target, category=category, execute=args.execute, approve=args.approve,
                          batch=args.batch, max_tries=args.max_tries, stop_after_failures=args.stop_after_failures,
                          store=args.store, ai_keywords=args.ai_keywords, ai_attributes=args.ai_attributes)

    print(f"\n카테고리: {category[1]} ({category[0]}) | 목표 {target}개 | 후보 {args.batch}개씩 조회")
    load_set(DELETED_FILE, "삭제 이력", announce=True)
    print(f"등록 완료: {len(mc.load_registered())}개 | skipped: {len(load_set(SKIPPED_FILE, 'skipped'))}개")
    verify_category(category, args.yes)

    if cfg.execute:
        print("\n[쿠팡 연결 사전 점검]")
        if cc.main() != 0:
            raise SystemExit("쿠팡 연결 점검에 실패해 중단합니다. 위 메시지를 확인하세요 (IP 등록, 키, 업체코드).")
        print(f"\n실제로 쿠팡에 등록합니다. 판매승인 요청: {'예' if cfg.approve else '아니오(생성만)'}")
        if not args.yes and input("계속할까요? (y/n): ").strip().lower() != "y":
            raise SystemExit("중단했습니다.")
    else:
        print("\n[검증만 실행(dry-run)] 쿠팡에 등록하지 않으며 registered/skipped 파일도 바꾸지 않습니다. 실제 등록은 --execute")
    print()
    return run(cfg)


if __name__ == "__main__":
    sys.exit(main())
