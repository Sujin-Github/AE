# POSTECH GenAI × AI Commerce Agent v3 연결 가이드

## 핵심: POSTECH 키는 OPENAI_API_KEY에 넣지 마세요

POSTECH 공식 가이드에 따라 `/chat/completions`로 POST 요청을 보내고 `x-api-key` 헤더로 인증합니다. 기존 프로그램의 일반 OpenAI Responses API 호출과 다르므로 `app/llm.py`를 수정했습니다.

## 기존 프로그램 업그레이드

1. AI Commerce Agent를 실행 중인 검은색 CMD 창에서 `Ctrl + C`로 종료합니다.
2. 기존 `Coupang_ChatGPT_AI_Agent` 폴더를 백업합니다. 특히 **`.env` 및 `data` 폴더는 절대 덮어쓰거나 삭제하지 마세요.**
3. 이 ZIP 파일의 `app` 폴더와 `dashboard.py`, `agent.py`를 기존 프로그램 폴더에 복사하고 동일 파일 덮어쓰기를 선택합니다. `.env.example`은 샘플이므로 덮어써도 기존 `.env`에 영향이 없습니다.
4. 기존 `.env`를 메모장으로 열어 아래 네 줄을 추가하거나 수정한 뒤 저장합니다.

```env
POSTECH_API_KEY=여기에_학교에서_발급받은_비밀키
POSTECH_BASE_URL=https://genai.postech.ac.kr/agent/openai_compatible/a1/v1
POSTECH_MODEL=gpt-5.6-terra
OPENAI_API_KEY=
```

- `POSTECH_API_KEY`는 발급받은 실제 키입니다. Cline 가이드의 `postech`는 빈 값을 채우기 위한 더미이므로 실제 키 대신 입력하면 안 됩니다.
- 기존에 OpenAI 직접 발급 키가 있으면 `OPENAI_API_KEY`를 지우지 않아도 됩니다. **POSTECH 키가 있으면 POSTECH를 우선 사용**합니다.
- 모델은 사용자가 제공한 학교 문서의 Chat Completions 호환 모델인 `gpt-5.6-terra`로 기본 설정했습니다. 다른 지원 모델을 쓰려면 `POSTECH_MODEL`만 수정하세요.
- `ENABLE_LIVE_WRITES=NO`를 그대로 유지하세요. 이 패치는 상품 등록이나 유료 광고 지출을 실행하지 않습니다.
- `.env`나 키를 채팅·GitHub·교수님 보고서에 올리지 마세요.

## API 연결 확인

1. 기존 `START_WINDOWS.bat`를 실행해 대시보드를 엽니다.
2. `🔌 API·데이터` 탭의 **`AI API 연결 테스트 (실제 소량 호출)`** 버튼을 누릅니다.
3. 성공하면 `AI 연결 성공!`과 `{ "provider": "POSTECH", "model": "gpt-5.6-terra", ... }`가 보입니다. 테스트는 상품/고객정보를 보내지 않습니다.
4. CMD를 이용하려면 프로젝트 폴더에서 `python agent.py ai-check`를 실행합니다.
5. `🗂 승인·이력`에서 기존의 **검토 대기(pending) 초안**을 선택한 뒤 **`🤖 선택한 초안을 새 AI로 다시 작성`**을 누르면 이전의 템플릿 문안을 POSTECH AI 문안으로 교체합니다. `source: POSTECH_GENAI`가 표시됩니다. 실제 상품 게시·광고 집행은 하지 않습니다. 이미 승인한 초안은 자동으로 덮어쓰지 않습니다.
   - 또는 CMD에서 `python agent.py refresh-ai 초안번호`를 실행하세요.
6. `LLM API 호출 사용량`에서 토큰을 확인합니다. **POSTECH 단가와 주간 예산 한도가 확인되기 전에는 USD 비용을 추정하지 않습니다.**

## 연결 실패 시

- `HTTP 401/403`: 학교 API 권한 또는 키 상태 확인. 절대 키를 채팅으로 보내지 마세요.
- `HTTP 400`: 모델 ID가 정확한지 확인하세요.
- `HTTP 429`: 주간/분당 한도 및 모델 사용량 제한 확인.
- `네트워크 오류`: 인터넷, VPN, 학교 방화벽, Base URL 확인.
- `AI가 올바른 JSON으로 응답하지 않았습니다`: 모델 출력이 JSON 계약을 지키지 않았으므로 초안 생성은 실패 처리됩니다. 무단 게시나 결제는 발생하지 않습니다.

## 호환성·제한

- POSTECH 공식 문서(사용자가 제공한 2026-10-20 가이드)를 기준으로 구현했습니다. 외부 서버에서 라이브 호출까지 성공했다고 주장하지 않습니다.
- Chat Completions만 사용하며, 학교 게이트웨이에서 일부 공급사 고유 기능은 미지원일 수 있어 `response_format`, `reasoning_effort` 등의 벤더 의존 옵션을 사용하지 않습니다.
- 상품명·광고 문구는 **검수용 초안**이며 AI가 실제 광고를 게시하지 않습니다.
- 구체적인 비용은 학교 운영 정책과 모델/사용량에 따라 달라집니다.
