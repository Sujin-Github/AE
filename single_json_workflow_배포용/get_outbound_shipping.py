"""쿠팡 출고지 목록 GET 조회. 상품 등록/수정 및 설정 변경을 하지 않습니다."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import random
import tempfile
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
HOST = "https://api-gateway.coupang.com"
API_PATH = "/v2/providers/openapi/apis/api/v5/vendors/A01318129/returnShippingCenters"
LOG = logging.getLogger("coupang_outbound")


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent,
            prefix=path.name + ".", suffix=".tmp", delete=False,
        ) as file:
            temporary = Path(file.name)
            json.dump(value, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def authorization(access_key, secret_key, path, query, signed_date=None):
    """UTC 일시 + GET + 경로 + 쿼리 문자열. '?'는 서명 문자열에 넣지 않음."""
    signed_date = signed_date or datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
    message = signed_date + "GET" + path + query
    signature = hmac.new(
        secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256,
    ).hexdigest()
    return (
        "CEA algorithm=HmacSHA256, "
        f"access-key={access_key}, signed-date={signed_date}, signature={signature}"
    )


def retry_delay(response, attempt):
    raw = response.headers.get("Retry-After") if response is not None else None
    if raw:
        try:
            delay = float(raw)
            if delay >= 0:
                return delay
        except ValueError:
            try:
                stamp = parsedate_to_datetime(raw)
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                return max(0.0, (stamp - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return min(30, 2 ** (attempt - 1)) + random.random()


def heartbeat(stop, started):
    while not stop.wait(10):
        LOG.info("[WAIT] 응답 대기 %.0f초", time.monotonic() - started)


def error_detail(response, access_key, secret_key):
    """오류의 code/message만 표시. 인증 헤더는 출력하지 않음."""
    try:
        data = response.json()
    except ValueError:
        return "JSON이 아닌 오류 응답"
    if not isinstance(data, dict):
        return "예상하지 못한 오류 응답"
    detail = json.dumps(
        {key: data[key] for key in ("code", "message", "requestId") if key in data},
        ensure_ascii=False,
    )
    for value in (access_key, secret_key):
        detail = detail.replace(value, "[REDACTED]")
    return detail[:1000]


def fetch_page(session, page, page_size, access_key, secret_key, attempts):
    for attempt in range(1, attempts + 1):
        # 실제로 전송할 URL의 경로·쿼리로 서명.
        prepared = session.prepare_request(requests.Request(
            "GET", HOST + API_PATH,
            params=[("pageSize", page_size), ("pageNum", page)],
            headers={"Accept": "application/json"},
        ))
        parts = urlsplit(prepared.url)
        prepared.headers["Authorization"] = authorization(
            access_key, secret_key, parts.path, parts.query,
        )
        LOG.info("[GET] 페이지 %d | 시도 %d/%d", page, attempt, attempts)
        response = None
        started = time.monotonic()
        stop = threading.Event()
        worker = threading.Thread(target=heartbeat, args=(stop, started), daemon=True)
        worker.start()
        try:
            try:
                response = session.send(prepared, timeout=(10, 60), allow_redirects=False)
            except (requests.Timeout, requests.ConnectionError) as exc:
                reason = type(exc).__name__
            else:
                LOG.info("[HTTP] %d | %.1f초", response.status_code, time.monotonic() - started)
                if response.status_code in {429, 500, 502, 503, 504}:
                    reason = f"HTTP {response.status_code}"
                elif response.status_code != 200:
                    raise RuntimeError(
                        f"HTTP {response.status_code}: {error_detail(response, access_key, secret_key)}"
                    )
                else:
                    try:
                        data = response.json()
                    except ValueError:
                        reason = "HTTP 200이지만 JSON이 아님"
                    else:
                        if not isinstance(data, dict):
                            raise RuntimeError("응답이 JSON 객체가 아닙니다.")
                        return data
        finally:
            stop.set()
            worker.join(timeout=0.2)
        if attempt == attempts:
            raise RuntimeError(f"{reason}; {attempts}회 시도 후 실패")
        delay = retry_delay(response, attempt)
        LOG.warning("[RETRY] %s | %.1f초 후 재시도", reason, delay)
        time.sleep(delay)
    raise RuntimeError("조회 실패")


def unpack_page(data):
    # 첨부 문서는 content/pagination이 최상위에 있는 형식.
    # 동일한 구조를 data로 감싼 응답에도 대응.
    body = data
    if "content" not in body and isinstance(body.get("data"), dict):
        body = body["data"]
    if not isinstance(body.get("content"), list):
        raise RuntimeError("응답에 content 배열이 없습니다. 저장한 페이지 JSON을 확인하세요.")
    pagination = body.get("pagination")
    if not isinstance(pagination, dict):
        raise RuntimeError("응답에 pagination이 없습니다.")
    total = pagination.get("totalPages")
    if not isinstance(total, int) or isinstance(total, bool) or total < 0:
        raise RuntimeError("totalPages 형식이 올바르지 않습니다.")
    for item in body["content"]:
        if not isinstance(item, dict):
            raise RuntimeError("content 요소가 객체가 아닙니다.")
    return body["content"], total


def main():
    load_dotenv(BASE_DIR / ".env", override=False)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page-size", type=int, default=50)
    parser.add_argument("--max-pages", type=int, default=100)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--print-json", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.page_size <= 50 or args.max_pages < 1 or args.attempts < 1:
        parser.error("page-size는 1~50, max-pages/attempts는 1 이상")
    access_key = os.getenv("COUPANG_ACCESS_KEY", "").strip()
    secret_key = os.getenv("COUPANG_SECRET_KEY", "").strip()
    if not access_key or not secret_key:
        LOG.error("[CONFIG] .env에 COUPANG_ACCESS_KEY와 COUPANG_SECRET_KEY가 필요합니다.")
        return 1
    if not access_key.isascii() or any(c.isspace() for c in access_key):
        LOG.error("[CONFIG] Access Key 형식을 확인하세요.")
        return 1

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = BASE_DIR / "coupang_logistics" / run_id
    try:
        places = []
        with requests.Session() as session:
            for page in range(1, args.max_pages + 1):
                data = fetch_page(session, page, args.page_size, access_key, secret_key, args.attempts)
                path = output / f"outbound_page_{page}.json"
                save_json(path, data)
                LOG.info("[SAVE] %s", path.resolve())
                if args.print_json:
                    print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)
                rows, total_pages = unpack_page(data)
                places.extend(rows)
                if page >= total_pages:
                    break
                time.sleep(0.3)
            else:
                raise RuntimeError("페이지 제한 도달. 완전한 목록으로 저장하지 않습니다. max-pages를 늘리세요.")

        save_json(output / "outbound_all.json", {
            "completed": True, "count": len(places), "content": places,
        })
        print("\n=== 출고지 목록 ===", flush=True)
        for place in places:
            status = "사용 가능" if place.get("usable") is True else "사용 가능 여부 확인 필요"
            print(
                f"code={place.get('outboundShippingPlaceCode')} | "
                f"name={place.get('shippingPlaceName')} | {status}",
                flush=True,
            )
        if not places:
            LOG.warning("[EMPTY] 등록된 출고지가 없습니다. 계정과 등록 상태를 확인하세요.")
        LOG.info("[DONE] %d건 | %s", len(places), output.resolve())
        return 0
    except (RuntimeError, ValueError, OSError, requests.RequestException) as exc:
        message = type(exc).__name__ if isinstance(exc, requests.RequestException) else str(exc)
        for value in (access_key, secret_key):
            message = message.replace(value, "[REDACTED]")
        LOG.error("[FAIL] %s", message)
        return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        LOG.warning("[STOP] 사용자 중단")
        raise SystemExit(130)
