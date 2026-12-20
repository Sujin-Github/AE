# Architecture & verified readiness

## Main flow

```text
Supplier catalog (CSV / Ownerclan read-only)
  └─> deterministic margin + inventory screening
        ├─> OpenAI Responses API (no sensitive data)
        │     ├─> product listing copy proposal
        │     └─> ad headline/body/keywords proposal
        │            └─> local Pillow PNG / campaign CSV export
        └─> SQLite proposals + audit events
                 └─> human approval
                       ├─> Coupang product creation (official full JSON,
                       │    explicit opt-in only; product approval still pending)
                       └─> Coupang Ads center MANUAL upload/create

Sales CSV + Ads CSV -> SQLite -> dashboard -> margin / ROAS / CTR / CPC / KPI
Coupang product/order GET -> read-only verification
Legacy normalized orders -> SKU mapping -> review files (NO supplier purchase)
```

## Readiness by function (2026-11-22)

| Function | Implemented | Tested here | Real-account proof |
|---|---|---|---|
| Supplier candidate ranking | Yes | Yes | No |
| LLM listing copy | Yes (requires API key) | Fallback only | No |
| LLM ad copy | Yes (requires API key) | Fallback only | No |
| PNG ad creative | Yes | Yes | Not approved platform format |
| Product proposal / approval | Yes | Yes | N/A |
| Coupang HMAC product GET | Yes | Signing tests | Blocked in prior user run by IP allowlist |
| Coupang product POST (official JSON) | Gated | No live test | No |
| Ownerclan JWT GraphQL item GET | Implemented | No live test | No |
| Ownerclan order submission | Legacy sandbox code only | No live test | No |
| Coupang order GET | Yes | No live test | No |
| Tracking invoice API | Legacy code only | No live test | No |
| Ads campaign **auto** publish | **Not implemented** | No | No approved ads campaign API confirmed |
| Orders / Ad data auto ETL | **Not implemented** | No | Manual CSV upload |
| Performance dashboard | Yes | Calculations tested | Manual/demo data only |
| Scheduled planning | Windows BAT ready | CLI tested | Windows Task Scheduler must be set manually |

## Operational guardrails

1. Supplier item ID, real shipping costs, option/stock, product claims and required notices are seller-verified inputs, not inferred by LLM.
2. Customer PII never goes to OpenAI; aggregate CSV only goes to dashboard.
3. The agent **never** auto-publishes a product merely by running daily scheduling.
4. Product submission requires fully validated official JSON, a local opt-in, a reviewed proposal and an explicit confirmation string.
5. Uncertain product submission result is not auto-retried; reconcile against Coupang Wing first.
6. The recorded financial metric is contribution profit, **not** net accounting profit.
7. No live ads spend can happen through this source code.

## Missing integrations before claiming full autonomous production

- Verify actual Coupang API key mapping and current stable IP allowlist, endpoint data schemas, permissions and the new product listing requirements.
- Verify Ownerclan product, stock, variant, shipping fee and order schemas on personal sandbox account, then implement reconciliation and vendor item/SKU mapping. Real purchases need robust financial controls and fail-safe logs.
- Confirm whether a contracted or officially supported Coupang Ads campaign-management API is available for this seller. If not, integrate an approved external campaign manager or keep manual ad launch. Do **not** guess private APIs or scrape authentication tokens.
- Obtain a permitted sales/advertising reporting interface or scheduled CSV export with documented field mappings. No claimed API metrics source until verified.
- Add webhook/polling for live order status, cancellations/returns, invoice update, claims and inventory sync; build refund and error reconciliation.
- Add taxes, VAT, coupon expenses, return reserves, storage and platform-specific fees to accounting profit.
- Validate image copyright, product licenses, category listing fields and actual ad image dimensions/approval rules.
- Deploy on an always-on machine with stable IP, credentials in a secret manager, encrypted PII, monitored logs, alerts and access control.

## Course demonstration

1. Run `python agent.py demo` and `python agent.py run-once`.
2. Show 6 generated proposals and PNG banner; approve/export one product and one ad.
3. Open Streamlit dashboard and explain 100-sales target, gross contribution after ad spend, daily trend, ROAS.
4. Open the order review tab, run sample normalized orders (1 prepared, 1 blocked).
5. Show safe API-check where credentials allow; never pretend an API is connected if it returns HTTP 403.
6. Explain the remaining Coupang Ads publish integration rather than calling a manual CSV export an automatic upload.
