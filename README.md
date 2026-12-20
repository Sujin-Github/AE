# AI Commerce Agent v3 — 대시보드 고도화 (2026-12-01)

**업그레이드 적용 방법과 새 기능은 먼저 [`UPDATE_GUIDE_KO.md`](UPDATE_GUIDE_KO.md)를 읽어 주세요.** 이 버전은 이전 MVP에 Instagram 자동 게시 패치와 Ownerclan JWT 패치를 병합하고, 경영 대시보드·전략 분석을 추가했습니다. 기존 `.env`와 `data` 폴더를 보존하세요.

---

# Coupang × Ownerclan × ChatGPT AI Agent

**실행 가능한 통합 프로토타입(MVP)** · Windows 10/11 · Python 3.10+ · SQLite + Streamlit · 2026-11-22

> **실제 판매 성과가 검증된 무인 운영 시스템은 아닙니다.** 이 패키지는 상품 후보 선정, ChatGPT 기반 상품/광고 문안 생성, 광고 이미지 시안 제작, 판매·광고 CSV 대시보드, 초안 승인, 쿠팡 API 조회 및 **검증된 정식 상품 JSON을 이용한 선택적 상품 게시**를 제공합니다. 오너클랜 구매 실행 및 쿠팡 광고 캠페인 자동 게시 기능은 **연결·검증되지 않았습니다**. 실제 거래는 별도 검증이 필요합니다.

## 1. 가장 쉬운 실행 순서 (Windows)

1. 압축을 풀고 `Coupang_ChatGPT_AI_Agent` 폴더를 엽니다.
2. `START_WINDOWS.bat` 파일을 **더블클릭**합니다. 필요한 패키지를 설치하고 브라우저 대시보드를 엽니다. Windows에서 Python을 못 찾는다면 [python.org](https://www.python.org/downloads/)에서 Python 3.10 이상 설치 후 다시 실행합니다.
3. 대시보드 왼쪽 **시연 데이터 넣기** 버튼을 누릅니다.
4. **🗂 승인·이력 → 수익성 높은 상품 전체 자동 분석**을 누르면 상품 등록 초안과 광고 초안이 생성됩니다. API 키가 없다면 `TEMPLATE (not ChatGPT)`로 표시되는 기본 문안만 생성됩니다.
5. **📊 KPI·손익**에서 판매 100건 목표, 매출, 상품원가, 배송비, 수수료, 광고비, 기여이익 및 광고 ROAS/CTR/CPC를 확인합니다.
6. 실제 CSV를 사용할 때는 **먼저 왼쪽 시연 데이터 삭제**를 클릭합니다. 시연 데이터는 `DEMO-`로 시작하며 실제 판매가 아닙니다.

### CMD에서 직접 실행하기

```cmd
cd /d C:\Users\user\Downloads\Coupang_ChatGPT_AI_Agent
python -m pip install -r requirements.txt
python agent.py demo
python agent.py run-once
python -m streamlit run dashboard.py --server.address localhost
```

## 2. ChatGPT(OpenAI API) 연결

1. `.env.example` 파일을 복사하여 같은 폴더에 **`.env`** 이름으로 저장합니다. Windows 메모장에서 `다른 이름으로 저장 → 모든 파일` 선택을 이용하면 `.env.txt`가 되는 것을 피할 수 있습니다.
2. `.env`에 `OPENAI_API_KEY` 값을 입력합니다. 이미 ChatGPT Plus를 구독하더라도 **OpenAI API 사용료는 별도**일 수 있습니다. POSTECH 계정이 OpenAI API를 제공하는지 확인합니다.
3. `OPENAI_MODEL`은 조직이 허용하는 모델로 설정합니다. 기본값 `gpt-4.1-mini`는 예시입니다.
4. `OPENAI_INPUT_USD_PER_1M`, `OPENAI_OUTPUT_USD_PER_1M`은 **실제로 적용되는 사용자별 단가**를 확인한 후 입력합니다. 비어 있으면 비용을 미산정으로 표시하고, 토큰만 추적합니다.
5. 프로그램을 다시 시작해 초안을 생성하면 `OPENAI_API`라고 표시됩니다.

개인정보(주문자 이름, 주소, 연락처), 미공개 사업자료, 제3자 콘텐츠 사용권 증빙 등은 **절대로 AI 프롬프트에 전송하지 않습니다**. 모델 출력은 승인 대상이지 검증된 제품 사실이 아닙니다.

## 3. 쿠팡 Open API 연결과 실제 상품 등록

`.env`에 `COUPANG_ACCESS_KEY`, `COUPANG_SECRET_KEY`, `COUPANG_VENDOR_ID` 입력. **이미 대화에 노출된 키는 담당자와 협의해 교체**하세요. 기존 자동 연동이 사용하는 키를 독단적으로 폐기하지 마세요. IP 허용 목록에는 **현재 실제 실행 머신의 공인 IP**가 있어야 합니다.

읽기 전용 상품 조회 테스트:

```cmd
python agent.py api-check coupang
```

**실제 상품 등록은 단순히 상품명만으로 불가능합니다.** 쿠팡의 최신 카테고리 메타데이터와 출고지/반품지, 필수 고시정보, 옵션, 판매기간, 배송/반품 설정, 이미지 URL, 기타 상품별 필수값을 포함한 **검증된 공식 JSON**이 필요합니다. `examples/product_payload_TEMPLATE.json`은 구조 이해를 위한 미완성 예시이며 **실제 전송할 수 없습니다**. 가짜 코드나 placeholder는 절대 사용하지 마세요.

상품 등록 절차:

```cmd
python agent.py propose product REAL-SKU-001
python agent.py approve 7
python agent.py export 7
```

- 등록 문안/가격/재고/규제 확인 후 카테고리별 필수정보가 포함된 완전한 JSON 파일을 직접 준비합니다.
- JSON의 `sellerProductName`이 **승인된 초안의 `suggested_name`과 일치**해야 합니다.
- `.env`에 `ENABLE_LIVE_WRITES=YES`를 **직접 변경**합니다.
- 한 건만 최종 확인 후 아래와 같이 수행합니다. 아래 `7`은 예시 ID입니다.

```cmd
python agent.py publish-product 7 examples\my_verified_product.json --live --confirm PUBLISH
```

접속 실패나 타임아웃이 발생하면 요청이 실제로 접수되었을 수 있어 **자동 재시도하지 않습니다**. 쿠팡 Wing 상품 등록 현황을 직접 확인해야 합니다. API의 성공 응답도 최종 판매 승인 완료를 보장하지 않습니다. 상품 게시 전 인증, 저작권, 브랜드권, 상품표시 의무, 공급사 허락을 확인하세요.

> 오너클랜 상품 조회부터 쿠팡 등록까지를 목표 개수만큼 자동으로 반복하는 별도 스크립트(`auto_register.py`)는 **12장**을 참고하세요. 이 스크립트는 `agent.py`·대시보드와 독립적으로 동작합니다.

## 4. 오너클랜 API 연결

`.env`에 `OWNERCLAN_USERNAME`, `OWNERCLAN_PASSWORD` 입력 후 **Sandbox(기본)** 상품 정보만 조회:

```cmd
python agent.py api-check ownerclan --key W000000
```

`W000000`은 공식 문서에 나오는 **예시 코드**로 실제 존재를 보장하지 않습니다. 개인 계정에 존재하는 상품 Key로 교체합니다. Production 읽기만 하려면 `--production`을 추가합니다. 인증 응답/필드 스키마는 실제 계정으로 검증되지 않았습니다.

`legacy/integrated.py`는 기존 주문 JSON을 SKU 매핑 후 **발주 검토 파일로만 변환**합니다. `legacy/ownerclan_bridge.py`는 기존 Sandbox 주문 시뮬레이션 예제로 유지했습니다. 실발주 로직은 최종 구매 승인, 재고 및 실시간 가격 재확인, 중복 방지 및 개인정보 처리 점검 전까지 **대시보드에 연결하지 않았습니다**.

## 5. 광고 에이전트: 현재 가능한 범위

- 상품 정보를 읽어 ChatGPT가 **광고 헤드라인·설명·키워드** 초안 작성
- Pillow를 사용해 **PNG 광고 이미지 시안** 생성(`exports/ad_<SKU>.png`)
- 기존 광고성과(CSV)와 손익을 바탕으로 **예산 유지/검토/중단 추천**
- `exports/ad_campaign_<ID>.csv` + JSON 검토 파일 내보내기
- 초안을 승인한 뒤 쿠팡 [광고센터](https://ads.coupang.com/)에서 **직접 캠페인 생성**

**중요:** 공개적으로 확인 가능한 쿠팡 광고센터 자료는 웹 UI에서 캠페인을 생성하도록 설명합니다. 해당 Wing API 키로 광고 캠페인을 생성하는 공인 공개 API의 사용 가능 여부/사양은 확인되지 않았습니다. 따라서 이 코드에는 **광고 캠페인을 자동 업로드하거나 광고비를 자동 지출하는 기능이 없습니다**. 외부 API를 추측하거나 비공식 엔드포인트를 호출하지 않습니다. 공식 파트너 API 권한 또는 쿠팡이 승인한 연동 방식이 확인되면 `ads_publisher` 어댑터를 추가해야 합니다. PNG도 플랫폼이 정한 실제 게재 규격을 충족한다는 보장은 없습니다.

## 6. 성과 대시보드와 데이터 형식

`examples/` 폴더의 CSV 파일을 복사해 자신의 데이터로 채우고, 대시보드 **🔌 API·데이터**에서 업로드합니다. CSV import는 중복 키를 갱신합니다.

| CSV | 필수 열 | 주의 |
|---|---|---|
| `catalog` | `sku,name,category,supplier_cost_krw,shipping_cost_krw,sale_price_krw,stock,fee_rate` | 원화, 수수료율 0~1 |
| `sales` | `sale_id,sold_date,sku,quantity,revenue_krw,cost_krw,fee_krw,shipping_krw,status` | 주문·고객 개인정보 제외. 주문별 복수 상품이면 고유 `sale_id`를 상품행마다 부여 |
| `ads` | `date,sku,impressions,clicks,ad_orders,attributed_revenue_krw,spend_krw` | 쿠팡 광고 보고서에서 열 이름과 단위를 맞춰 변환 |

**계산 방식**: 매출은 완료 건만, 취소·반품 제외. 기여이익 = 매출 − 원가 − 수수료 − 배송비 − 광고비. 광고 ROAS = 광고기여매출 ÷ 광고비, CTR = 클릭 ÷ 노출, CPC = 광고비 ÷ 클릭. 세금·환불 충당·보관비 등은 별도. 광고기여매출과 전체매출은 중복 합산하지 않습니다. 100 KPI는 판매 상품 수량 기준이며 주문건수도 별도 보여 줍니다.

**데이터의 실제 연계 상태**: 쿠팡 판매 실적과 광고 실적을 자동 수집하는 API/커넥터는 아직 구현되지 않았습니다. 따라서 **CSV import나 샘플 DB 기준 대시보드**입니다. 외부에서 API 전송을 검증했다고 주장할 수 없습니다.

## 7. 자동 실행과 보호 장치

- `python agent.py run-once`: 상품 수익성 선별→상품 문안 초안→광고 초안 및 PNG 생성→SQLite 이력. **실제 게시, 주문, 과금 없음**.
- `AUTO_PLAN_WINDOWS.bat`: 동일한 안전 작업을 반복 실행할 때 사용합니다. Windows **작업 스케줄러**에 이 파일을 매일 등록하면 되며, 여기서는 시스템 작업을 자동 등록하지 않습니다.
- DB 중복 초안 방지, 상품등록 서버 요청 전 상태 예약, 예외 시 수동 조정 요구, API 키 환경변수 관리, 수익성 기준 미달 시 후보 제외.
- 광고에 실제 지출을 발생시키거나 공급처에 실제 주문을 생성하지 않습니다. 시스템 운영용 윈도우 PC가 계속 켜져 있어야 예정 실행이 됩니다.
- 로컬 실행용 UI이므로 공용 서버에 노출하지 마세요. 세부 개인데이터를 다루려면 별도의 보안·개인정보 보호 설계가 필요합니다.

## 8. 비용·진행 목표

최종 KPI: 판매 100건 및 기여이익 개선. API 호출 단가를 설정하면 Responses API의 실제 입력/출력 토큰 수를 로컬 DB에 기록하여 추정 비용을 계산합니다. POSTECH 주간 한도는 실제 계정 이용약관으로 확인해야 하고 코드에서는 임의 금액을 가정하지 않습니다. 광고 집행 비용은 AI API 비용과 별개입니다.

## 9. 테스트

```cmd
python -m pytest -q
python agent.py demo
python agent.py run-once
python agent.py report
```

주요 테스트는 이익 계산, 손실상품 차단, 취소 주문 제외, HMAC 구성, 초안 중복 방지, 승인, 실게시 차단 및 CSV 검증을 확인합니다. **실 계정 연동 테스트는 포함하지 않습니다**.

## 10. 공식 참고 문서

- Coupang Product Creation: https://developers.coupang.com/ko/api/products/product-creation
- Coupang Open API index: https://developers.coupang.com/ko/api
- Ownerclan JWT / GraphQL: https://ownerclan.com/V2/service/api-center-guide.php
- Ownerclan Order API guide: https://ownerclan.com/V2/service/api-center-order.php
- Coupang Ads campaign workflow: https://ads.coupang.com/settings/aps
- OpenAI Responses API: https://developers.openai.com/api/docs/guides/text?lang=python

## 11. 주문 시연과 운영 체크리스트

대시보드 **📮 주문 검토**에서 `샘플 주문 → 오너클랜 발주 검토 파일 생성`을 누르면 기존 `integrated.py`의 SKU 매핑/주문 상태 확인 로직이 실행됩니다. 이때 실제 공급처 주문은 나가지 않습니다. 실제 쿠팡 주문 API 읽기 테스트 버튼도 있지만 주문자 개인정보는 UI에 출력하지 않습니다. 기술적 미검증 사항과 과제 시연 순서는 `docs/ARCHITECTURE_AND_GAPS.md`에 정리했습니다.

대시보드 **🗂 승인·이력**에서 승인된 상품 초안과 쿠팡 공식 완전한 상품 JSON을 함께 제공하면, 기본 잠금 해제 및 확인 후 상품 게시 API로 전송할 수 있습니다. **AI가 임의로 등록하기 위한 가짜 JSON 생성은 지원하지 않습니다.**

---

## 12. 통합 자동 등록 스크립트 (`auto_register.py`)

오너클랜에서 상품을 조회하고, 한 상품씩 쿠팡 등록 정보를 만들어 쿠팡에 등록하는 과정을 **목표 개수만큼 성공할 때까지 반복**하는 실행 파일입니다. 기존 모듈의 함수를 그대로 호출합니다.

> **`agent.py`·대시보드와는 별개로 동작합니다.** 이 파이프라인은 오너클랜 상품 정보와 쿠팡 카테고리 메타데이터로 등록 JSON을 **자동 생성**합니다. 3장의 "검증된 공식 JSON을 직접 준비" 원칙은 `agent.py publish-product`에 적용되고, 이 스크립트에는 적용되지 않습니다. 인증·저작권·브랜드권·상품표시 의무 확인은 사용자 책임입니다.
>
> **실제 쿠팡·오너클랜 서버로 전체 흐름을 시험한 결과는 아닙니다.** 저장된 데이터와 모의 서버로 검증했습니다. 처음에는 반드시 검증 모드(기본값)로 실행하고, 실제 등록은 소량(`--target 1~3`)부터 시작하세요.

### 12.1 준비

같은 폴더에 아래 파일이 있어야 합니다.

| 파일 | 역할 |
|---|---|
| `auto_register.py` | 통합 실행 (이 장의 주인공) |
| `ownerclan_test.py` | 후보 조회용 `ask`(재시도 포함), 카테고리 목록(`CATEGORIES`), 제외 속성 |
| `make_content.py` | 상품별 등록 정보 생성 (`build_record`): 카테고리 메타 조회, 옵션·고시·인증 매핑, 가격 계산 |
| `coupang_upload.py` | 검증과 쿠팡 상품 생성 요청 (`submit_one`), 등록 성공 시 `registered_codes.txt` 기록 |
| `coupang_check.py` | 쿠팡 연결 점검 (`--execute` 시작 전에 자동 실행) |
| `content_config.json` | 판매자·배송·반품지·가격 설정 (`payload_defaults`, `pricing` 등) |
| `.env` | 키 (아래) |
| `registered_codes.txt` | 이미 등록한 상품코드. 한 줄에 하나 (없으면 빈 목록) |
| `deleted_codes.txt` | 예전에 등록했다가 삭제한 상품코드. 후보에서 제외 (없으면 빈 목록) |
| `skipped_codes.txt` | 실패한 상품코드. 후보에서 제외 (실패 시 자동 기록) |
| `products.json` | 작업 저장소. 없으면 자동으로 새로 만듭니다 |

`.env` 변수:

```ini
OWNERCLAN_API_TOKEN=오너클랜_JWT_토큰
COUPANG_ACCESS_KEY=...
COUPANG_SECRET_KEY=...
COUPANG_VENDOR_ID=...
# AI 보완 옵션(--ai-keywords, --ai-attributes)을 쓸 때만
POSTECH_AI_API_KEY=...
```

`agent.py`가 쓰는 `OWNERCLAN_USERNAME`/`OWNERCLAN_PASSWORD`와는 별개입니다. 추가 패키지: `python -m pip install requests bleach python-dotenv beautifulsoup4 pillow`

목록 파일은 한 줄에 상품코드 하나이며 `#` 뒤는 주석, 쉼표·공백 구분도 읽습니다. 대소문자는 구분하지 않습니다.

### 12.2 빠른 시작

```cmd
python coupang_check.py
python auto_register.py --target 3 --category 1
python auto_register.py --target 3 --category 1 --execute
```

1. `coupang_check.py`로 쿠팡 IP·키·업체코드 연결을 먼저 확인합니다. 반품지·출고지 코드 목록은 `--list` 옵션으로 확인합니다.
2. 옵션 없이 실행하면 **검증 모드**입니다. 상품 생성과 등록 검증까지 하되, 쿠팡에 등록하지 않으며 `registered`/`skipped` 파일도 바꾸지 않습니다.
3. 결과가 괜찮으면 `--execute`로 실제 등록합니다. 시작 전에 쿠팡 연결을 점검하고 `계속할까요? (y/n)`을 묻습니다.

인자 없이 `python auto_register.py`만 실행하면 카테고리와 목표 개수를 대화형으로 묻습니다.

### 12.3 작동 원리

```text
후보 조회(약 50개) ─▶ [한 상품씩] 상품 생성 ─▶ 쿠팡 등록
   ▲                       │                     │
   │                       │ 사유 있음            ├─ 성공: registered_codes.txt에 기록
   │                       ▼                     └─ 실패: skipped_codes.txt에 기록
   └─ 후보가 떨어지면    다음 상품으로                      ▼
      다음 후보 조회                              다음 상품으로
            목표 개수만큼 '등록 성공'이 쌓이면 종료
```

1. **시작 점검**: 제외 목록을 읽고, 카테고리 이름을 서버에서 확인합니다. 이름이 예상과 다르면 계속할지 묻습니다. `--execute`이면 쿠팡 연결을 점검합니다.
2. **후보 조회**: 카테고리에서 **국내배송·판매중·오픈마켓 판매가능** 상품만 가져오고, 건강기능식품·의료용품·유통금지·해외배송 속성 상품은 뺍니다. `registered`, `skipped`, `deleted`에 있는 코드도 뺍니다. 페이지 단위로 조회하므로 한 번에 약 `--batch`개(기본 50)를 확보합니다. 제외 목록은 조회할 때마다 다시 읽습니다.
3. **상품 생성** (`make_content.build_record`): 공급사 상품 조회 → 쿠팡 카테고리 메타 조회 → 가격·옵션·고시정보·인증 매핑 → 검증. 사유(`reasons`)가 하나라도 남으면 등록하지 않고 `products.json`의 `review`에 저장한 뒤 실패로 처리합니다.
4. **쿠팡 등록** (`coupang_upload.submit_one`): 사유가 없으면 `ready`에 저장하고 공급사 원본 변경(가격·재고·인증)을 다시 확인한 뒤 생성 요청을 보냅니다. **요청은 재시도하지 않습니다.**
5. **반복**: 성공 수가 `--target`에 도달하면 종료합니다. 후보를 다 쓰면 이어서 다음 후보를 조회합니다. 중간에 종료했다가 같은 명령을 다시 실행해도 `registered`/`skipped`가 반영되어 이어서 진행합니다.

진행 상황은 한 상품마다 콘솔에 표시됩니다.

```text
[시도 7] ████░░░░░░░░░░░░░░░░ 성공 2/10 | 실패 5 | 경과 3분 12초 | WXXXXXX 처리 중...
  ✔ WXXXXXX 등록 성공 sellerProductId=123456789
  ✘ WYYYYYY [permanent] 생성 결과 사유: 카테고리 필수속성 누락: 단 수 ...
```

### 12.4 실행 옵션

| 옵션 | 설명 | 기본값 |
|---|---|---|
| `--target N` | 등록에 **성공해야 하는** 상품 수. 없으면 실행할 때 입력 | 입력 |
| `--category 1\|2\|코드` | 카테고리 번호 또는 코드. 없으면 실행할 때 선택. 번호 목록은 `ownerclan_test.py`의 `CATEGORIES` | 선택 |
| `--execute` | **실제로 쿠팡에 등록.** 없으면 검증만 하고 파일 기록 없음 | 검증 모드 |
| `--request-approval` | 등록과 함께 판매승인 요청. 없으면 상품만 생성(`requested: false`)되므로 Wing에서 승인 요청을 따로 해야 합니다 | 승인 요청 안 함 |
| `--batch N` | 한 번에 확보할 후보 수 (50~100 권장) | 50 |
| `--max-tries N` | 시도할 상품 수 상한 | 300 |
| `--stop-after-failures N` | 연속 실패가 N개에 이르면 중단 | 30 |
| `--store 파일` | 작업 저장소 파일 | `products.json` |
| `--ai-keywords` | 키워드가 부족할 때만 AI 보완 (`POSTECH_AI_API_KEY` 필요) | 끔 |
| `--ai-attributes` | 근거로 못 채운 필수 구매속성만 AI 보완 | 끔 |
| `--yes` | 시작 전 확인 질문 생략 (스케줄러 등 무인 실행용) | 질문함 |
| `--verbose` | `make_content`·`coupang_upload`의 상세 로그도 표시 | 끔 |

파일 맨 위 상수로도 조정합니다: `BATCH_SIZE`, `PAUSE_SECONDS`(상품 간 대기, 기본 1초), `MAX_TRANSIENT_IN_ROW`(일시 오류 연속 허용 횟수, 기본 3), `MAX_TOTAL_PAGES`(후보 조회 페이지 상한, 기본 300). 후보 조회 페이지 크기와 정렬은 `ownerclan_test.py`의 `PAGE_SIZE`, `SORT`입니다.

종료 코드: 목표 달성 `0`, 목표 미달 또는 중단 `1`.

### 12.5 생성·수정되는 파일

| 파일 | 내용 | 검증 모드 |
|---|---|---|
| `registered_codes.txt` | 등록 성공한 코드 추가 | 안 바뀜 |
| `skipped_codes.txt` | 실패한 코드 추가 (한 줄에 하나) | 안 바뀜 |
| `skipped_log.txt` | 실패 기록. 탭으로 구분: `시각  코드  구분  사유` | 안 바뀜 |
| `products.json` | 생성 결과: `ready`(등록 대기), `review`(사유 있음), `uploads`(쿠팡 응답 이력) | 바뀜 |
| `products.json.lock` | 실행 중 동시 실행을 막는 잠금 파일. 정상 종료하면 삭제됨 | 생성/삭제 |

### 12.6 실패 분류와 기록 규칙

환경 문제로 생긴 실패까지 `skipped`에 넣으면 멀쩡한 상품이 영구히 제외됩니다. 그래서 실패를 4가지로 나눕니다.

| 구분 | 예 | `skipped` 기록 | 동작 |
|---|---|---|---|
| `permanent` (상품 문제) | 품절·판매불가, 필수속성 누락, 쿠팡 검증 거절, 원본 변경 | **기록** | 다음 상품으로 |
| `ambiguous` (결과 불확실) | 쿠팡 응답이 5xx이거나 성공 여부를 알 수 없음 | **기록** (재전송 방지) | 다음 상품으로. **Wing에서 실제 등록 여부 확인 필요** |
| `transient` (일시·환경) | 쿠팡 401/403/429(IP·키·호출제한), 네트워크 오류, 오너클랜 5xx | 기록 안 함 | 3번 연속이면 중단 |
| `config` (설정) | 반품지·출고지 코드 불일치, `vendorId`/`vendorUserId`, 토큰 누락 | 기록 안 함 | **즉시 중단** (모든 상품이 같은 이유로 실패하므로) |

쿠팡이 401/403/429로 거절한 경우는 상품이 만들어지지 않은 것이므로 `products.json`의 `uploads` 이력도 지워서 나중에 다시 시도할 수 있게 합니다.

### 12.7 종료 조건

`--target`개 등록 성공 / 후보 소진 / `--max-tries` 도달 / 연속 실패가 `--stop-after-failures`개 / 일시·환경 오류 3번 연속 / 설정 문제 / 오너클랜 조회 오류(토큰 만료 등) / AI 호출 한도 / `Ctrl+C`. 어느 경우든 마지막에 성공·실패 목록과 종료 사유를 출력하며, 처리한 결과는 이미 저장되어 있습니다.

### 12.8 자주 하는 작업

- **이어서 실행**: 같은 명령을 다시 실행합니다. 이미 처리한 상품은 목록 파일 덕분에 건너뜁니다.
- **실패 상품 다시 시도**: `skipped_codes.txt`에서 그 줄을 지웁니다. 실패 이유는 `skipped_log.txt`와 `products.json`의 `review`에서 봅니다.
- **`ambiguous` 상품**: Wing 상품 목록에서 실제로 만들어졌는지 확인합니다. 있으면 `registered_codes.txt`에 추가하고, 없으면 `skipped_codes.txt`에서 지우고 `products.json`의 `uploads`에서 해당 `업체코드:상품코드` 항목도 지웁니다.
- **비정상 종료 후 잠금 오류**: 다른 실행이 없는지 확인한 뒤 `products.json.lock`을 삭제합니다.
- **카테고리 추가**: `ownerclan_test.py`의 `CATEGORIES`에 `(카테고리 코드, 이름, 검색어)`를 추가합니다.
- **반품지·출고지 코드 확인**: `python coupang_check.py --list`

### 12.9 주의사항

- **판매승인**: 기본은 상품 생성만 합니다. 쿠팡의 승인 상태는 Wing에서 확인하며, API 성공 응답이 판매 승인 완료를 뜻하지 않습니다.
- **카테고리 정확도**: 오너클랜이 주는 쿠팡 카테고리 코드는 참고용입니다. 상품과 맞지 않는 카테고리로 등록될 수 있으므로 소량 등록 후 Wing에서 카테고리와 고시정보를 확인하세요.
- **자리표시 값**: 상품에서 근거를 찾지 못한 사이즈·색상 등은 `상세페이지 참조`로 입력되고 `products.json`의 `warnings`에 남습니다.
- **이미지·상세페이지**: 오너클랜 API가 주는 대표이미지 URL과 상세 HTML을 그대로 사용합니다.
- **개인정보·키**: `.env`, `products.json`, 목록 파일을 공개 저장소에 올리지 마세요.
