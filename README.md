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
