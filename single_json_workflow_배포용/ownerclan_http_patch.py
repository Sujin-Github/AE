"""오너클랜 읽기 전용 HTTP 요청의 대기 로그 및 제한 재시도."""
import logging
import random
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

LOG = logging.getLogger("ownerclan")


def _delay(response, attempt):
    raw = response.headers.get("Retry-After") if response is not None else None
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            try:
                stamp = parsedate_to_datetime(raw)
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                return max(0.0, (stamp - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return min(30, 2 ** (attempt - 1)) + random.random()


def _heartbeat(stop, started, label, attempt, attempts):
    while not stop.wait(10):
        LOG.info("[WAIT] %s | 시도 %d/%d | 응답 대기 %.0f초",
                 label, attempt, attempts, time.monotonic() - started)


def request_json(session, url, *, payload, headers, label, attempts=3, timeout=(10, 30)):
    """진행 로그를 제공하며 HTTP 조회/AI 요청만 제한 재시도.

    timeout은 연결/소켓 읽기 제한이지 요청 전체의 절대 시간 제한이 아닙니다.
    등록/주문 생성 요청에 적용하지 마세요.
    """
    if attempts < 1:
        raise ValueError("attempts는 1 이상이어야 합니다.")
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        stop = threading.Event()
        heartbeat = threading.Thread(
            target=_heartbeat, args=(stop, started, label, attempt, attempts), daemon=True,
        )
        LOG.info("[HTTP] %s | 시도 %d/%d 시작 | 연결/읽기 제한 %s초",
                 label, attempt, attempts, timeout)
        heartbeat.start()
        response = None
        try:
            try:
                response = session.post(
                    url, json=payload, headers=headers, timeout=timeout,
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                reason = type(exc).__name__
            else:
                LOG.info("[HTTP] %s | HTTP %d | %.1f초 경과",
                         label, response.status_code, time.monotonic() - started)
                if response.status_code in {429, 500, 502, 503, 504}:
                    reason = f"HTTP {response.status_code}"
                elif not 200 <= response.status_code < 300:
                    raise RuntimeError(f"{label}: HTTP {response.status_code}; 인증/설정 확인")
                else:
                    try:
                        result = response.json()
                    except ValueError:
                        reason = "JSON이 아닌 응답"
                    else:
                        if not isinstance(result, dict):
                            raise RuntimeError(f"{label}: JSON 객체가 아닌 응답")
                        return result
        finally:
            stop.set()
            heartbeat.join(timeout=0.2)
        if attempt == attempts:
            raise RuntimeError(f"{label}: {reason}; 총 {attempts}회 실패")
        wait = _delay(response, attempt)
        LOG.warning("[RETRY] %s | %s | %.1f초 후 재요청", label, reason, wait)
        time.sleep(wait)
    raise RuntimeError("요청 실패")
