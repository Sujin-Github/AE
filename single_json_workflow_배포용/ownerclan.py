"""오너클랜 후보 검색. 실행: python ownerclan.py --category all"""
from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import tempfile
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from workflow_debug import graphql_error_summary

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=False)
LOG = logging.getLogger("ownerclan")
CATEGORIES = {
    "1": ("50000076", "수납/정리용품", "정리"),
    "2": ("50000002", "화장품/미용", "화장품"),
}
EXCLUDE_ATTRS = {
    "PROHIBIT", "ATTR_H_FOOD", "ATTR_MEDICAL",
    "ATTR_OVERSEA", "ATTR_OVERSEA_DIRECT", "ATTR_OVERSEA_DELI",
}
CODE_PATTERN = re.compile(r"W[A-Z0-9]+")
API_URL = "https://api.ownerclan.com/v1/graphql"


def setup_logging():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )


def atomic_write(path: Path, text: str):
    """같은 디렉터리에서 개별 파일을 원자적으로 교체."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=path.name + ".", suffix=".tmp", delete=False,
        ) as file:
            temporary = Path(file.name)
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def write_json(path, value):
    atomic_write(Path(path), json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def load_codes(path: Path) -> list[str]:
    """후보/제외 목록은 TXT만 지원. 누락 시 자동으로 무시하지 않음."""
    if not path.is_file():
        raise ValueError(f"목록 파일 없음: {path}. 목록이 없으면 빈 TXT 파일을 만드세요.")
    text = path.read_text(encoding="utf-8-sig")
    codes, seen = [], set()
    for line in text.splitlines():
        line = line.split("#", 1)[0]
        for token in re.split(r"[\s,;]+", line):
            key = token.strip("'\"").upper()
            if not key:
                continue
            if not CODE_PATTERN.fullmatch(key):
                raise ValueError(f"{path.name}: 잘못된 상품코드 {key[:40]!r}")
            if key not in seen:
                codes.append(key)
                seen.add(key)
    return codes


def retry_delay(response, attempt):
    raw = response.headers.get("Retry-After") if response is not None else None
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            try:
                date = parsedate_to_datetime(raw)
                if date.tzinfo is None:
                    date = date.replace(tzinfo=timezone.utc)
                return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    return min(30, 2 ** (attempt - 1)) + random.random()


def request_json(
    session, url, *, payload, headers,
    label, attempts=3, timeout=(10, 30)
):
    from ownerclan_http_patch import request_json as patched_request

    return patched_request(
        session,
        url,
        payload=payload,
        headers=headers,
        label=label,
        attempts=attempts,
        timeout=timeout,
    )


class OwnerclanClient:
    def __init__(self):
        self.session = requests.Session()
        self.token = os.getenv("OWNERCLAN_API_TOKEN", "").strip()
        self.attempts = int(os.getenv("HTTP_MAX_ATTEMPTS", "5"))
        if self.attempts < 1:
            raise ValueError("HTTP_MAX_ATTEMPTS는 1 이상이어야 합니다.")
        if self.token.lower().startswith("bearer "):
            self.token = self.token[7:].strip()

    def close(self):
        self.session.close()

    def authenticate(self):
        username = os.getenv("OWNERCLAN_USERNAME")
        password = os.getenv("OWNERCLAN_PASSWORD")
        if not username or not password:
            raise ValueError("OWNERCLAN_API_TOKEN 또는 OWNERCLAN_USERNAME/PASSWORD 필요")
        # 토큰 발급 중 응답 유실 시 자동 재발급하지 않음.
        response = self.session.post(
            "https://auth.ownerclan.com/auth",
            json={"service": "ownerclan", "userType": "seller",
                  "username": username, "password": password},
            timeout=(10, 60),
        )
        if response.status_code != 200:
            raise RuntimeError(f"오너클랜 인증 실패: HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError:
            data = response.text.strip()
        token = data if isinstance(data, str) else (
            data.get("token") or data.get("accessToken") if isinstance(data, dict) else None
        )
        if not isinstance(token, str) or not token.strip():
            raise RuntimeError("인증 응답에 토큰이 없음. OWNERCLAN_API_TOKEN을 직접 설정하세요.")
        self.token = token.strip().strip('"')
        LOG.info("[AUTH] 토큰 발급 완료 (파일에 저장하지 않음)")

    def query(self, query):
        if not self.token:
            self.authenticate()
        if not self.token.isascii() or any(c.isspace() for c in self.token):
            raise ValueError("OWNERCLAN_API_TOKEN에는 공백/비ASCII 문자를 넣을 수 없습니다.")
        data = request_json(
            self.session, API_URL, payload={"query": query},
            headers={"Authorization": f"Bearer {self.token}"}, label="오너클랜",
            attempts=self.attempts,
        )
        if data.get("errors"):
            raise RuntimeError(
                "오너클랜 GraphQL 조회 실패:\n"
                + graphql_error_summary(data["errors"])
            )
        if not isinstance(data.get("data"), dict):
            raise RuntimeError("오너클랜 GraphQL data 누락")
        return data["data"]


def search_candidates(client, choice, excluded, *, target, page_size, max_pages):
    category, name, keyword = CATEGORIES[choice]
    started = time.monotonic()
    LOG.info("[START] 그룹 %s | %s | 목표 %d건", choice, name, target)
    cat = client.query(
        "{ category(key: " + json.dumps(category) + ") { key fullName } }"
    ).get("category")
    if not cat or name.split("/")[0] not in (cat.get("fullName") or ""):
        raise RuntimeError("서버 카테고리 이름 불일치. CATEGORIES를 확인하세요.")
    found, seen, cursor = [], set(), None
    received = excluded_count = filtered = duplicate = 0
    cursors = set()
    for page in range(1, max_pages + 1):
        args = [
            f"category: {json.dumps(category)}", f"first: {page_size}",
            "status: available", "shippingLocationType: domestic", "openmarketSellable: true",
        ]
        args.append("sortBy: registerDateDesc")
        if cursor is not None:
            args.append("after: " + json.dumps(cursor))
        query = (
            "{ allItems(" + ", ".join(args) + ") { pageInfo { hasNextPage endCursor } "
            "edges { node { key status attributes openmarketSellable } } } }"
        )
        LOG.info("[FETCH] 그룹 %s | 페이지 %d/%d", choice, page, max_pages)
        result = client.query(query)["allItems"]
        edges = result["edges"]
        received += len(edges)
        for edge in edges:
            node = edge["node"]
            key = str(node["key"]).strip().upper()
            if not CODE_PATTERN.fullmatch(key):
                raise RuntimeError("서버의 상품코드 형식 오류")
            if key in seen:
                duplicate += 1
                continue
            seen.add(key)
            if key in excluded:
                excluded_count += 1
                continue
            if (node.get("status") != "available"
                    or node.get("openmarketSellable") is not True
                    or set(node.get("attributes") or []) & EXCLUDE_ATTRS):
                filtered += 1
                continue
            found.append(key)
            if len(found) == target:
                break
        LOG.info(
            "[PROGRESS] 수신 %d | 후보 %d/%d (목표 대비 %.1f%%) "
            "| 이력 제외 %d | 조건 제외 %d | 중복 %d | %.1f초",
            received, len(found), target, len(found) / target * 100,
            excluded_count, filtered, duplicate, time.monotonic() - started,
        )
        if len(found) >= target or not result["pageInfo"]["hasNextPage"]:
            return found
        cursor = result["pageInfo"]["endCursor"]
        if not cursor or cursor in cursors:
            raise RuntimeError("커서 누락/반복. 기존 후보 파일 보존")
        cursors.add(cursor)
        time.sleep(0.5)
    raise RuntimeError(f"페이지 제한 {max_pages} 도달. 불완전 조회이므로 저장하지 않음")


def main():
    setup_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--category", choices=["1", "2", "all"], default="all")
    parser.add_argument("--target", type=int, default=50)
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--max-pages", type=int, default=30)
    args = parser.parse_args()
    if args.target < 1 or not 1 <= args.page_size <= 1000 or args.max_pages < 1:
        parser.error("target/max-pages >= 1, page-size는 1~1000")
    client = None
    try:
        registered = set(load_codes(BASE_DIR / "registered_codes.txt"))
        deleted = set(load_codes(BASE_DIR / "deleted_codes.txt"))
        LOG.info("[LOAD] 등록 이력 %d | 삭제 이력 %d", len(registered), len(deleted))
        client = OwnerclanClient()
        failed = []
        choices = CATEGORIES if args.category == "all" else [args.category]
        for choice in choices:
            try:
                codes = search_candidates(
                    client, choice, registered | deleted, target=args.target,
                    page_size=args.page_size, max_pages=args.max_pages,
                )
                path = BASE_DIR / f"candidate_code_{choice}.txt"
                atomic_write(path, "\n".join(codes) + ("\n" if codes else ""))
                LOG.info("[SAVE] %d건 | %s", len(codes), path.resolve())
                if len(codes) < args.target:
                    LOG.warning("[SHORT] 검색 끝까지 조회; 목표 미달 %d/%d", len(codes), args.target)
            except (ValueError, RuntimeError, KeyError, TypeError, requests.RequestException) as exc:
                LOG.error("[FAIL] 그룹 %s | %s | 기존 결과 보존",
                          choice, type(exc).__name__ if isinstance(exc, requests.RequestException) else str(exc))
                failed.append(choice)
        LOG.info("[SUMMARY] 성공 %d | 실패 %d", len(list(choices)) - len(failed), len(failed))
        return 1 if failed else 0
    except (ValueError, OSError, requests.RequestException) as exc:
        LOG.error("[FAIL] %s", type(exc).__name__ if isinstance(exc, requests.RequestException) else str(exc))
        return 1
    finally:
        if client:
            client.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        LOG.warning("[STOP] 사용자 중단")
        raise SystemExit(130)
