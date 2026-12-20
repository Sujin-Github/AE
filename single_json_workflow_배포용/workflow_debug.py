"""진단 로그 보조 함수. 로컬 변수·응답 전체·인증 헤더는 출력하지 않습니다."""
import json
import os
import re
import traceback


def sanitize_text(text):
    text = str(text)
    # 환경변수에 들어 있는 실제 비밀값을 마스킹합니다.
    secrets = []
    for name, value in os.environ.items():
        if any(term in name.upper() for term in ("KEY", "TOKEN", "PASSWORD", "SECRET")):
            if value and len(value) >= 4:
                secrets.append(value)
    for value in sorted(secrets, key=len, reverse=True):
        text = text.replace(value, "[REDACTED]")
    text = re.sub(r"(?i)\bBearer\s+[^\s\"'<>]+", "Bearer [REDACTED]", text)
    text = re.sub(
        r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b",
        "[REDACTED_JWT]", text,
    )
    text = re.sub(
        r"""(?i)((?:x-api-key|access[_-]?key|secret[_-]?key|api[_-]?token|password)\s*["']?\s*[:=]\s*["']?)[^\s"',;<>}]+""",
        r"\1[REDACTED]", text,
    )
    return text


def safe_exception_text(exc):
    """예외 종류·메시지·파일·줄 번호·호출 흐름. 로컬 변수 덤프는 하지 않음."""
    result = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return sanitize_text(result)


def graphql_error_summary(errors):
    """GraphQL의 message/path/code만 추출. 응답 전체나 extensions 전체는 출력하지 않음."""
    if not isinstance(errors, list):
        return "GraphQL errors 형식 오류"
    result = []
    for index, error in enumerate(errors[:10], 1):
        if not isinstance(error, dict):
            result.append(f"{index}. 오류 객체 형식 불일치")
            continue
        message = sanitize_text(error.get("message", "메시지 없음"))[:1200]
        path = json.dumps(error.get("path", []), ensure_ascii=False)
        extensions = error.get("extensions")
        error_code = extensions.get("code") if isinstance(extensions, dict) else None
        result.append(
            f"{index}. message={message}; path={sanitize_text(path)}; "
            f"code={sanitize_text(error_code)}"
        )
    return "\n".join(result)
