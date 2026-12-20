"""Deterministic decision-support metrics for the dashboard.

No network calls, hidden AI guesses, or mutable side effects. Monetary figures are
contribution profit, NOT net income. Fake DEMO data must never mix with real data.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta
from math import ceil
from html import escape
import csv
import io
from . import metrics

GOAL_UNITS = 100
DEADLINE = date(2026, 12, 15)


def is_demo(item):
    return str(item.get('sku','')).startswith('DEMO-') or str(item.get('sale_id','')).startswith('DEMO-')


def split_sources(catalog, sales, ads, mode):
    """Returns a consistent, non-mixed source cohort."""
    if mode not in ('demo', 'real'):
        raise ValueError('mode must be demo or real')
    desired = (mode == 'demo')
    return ([x for x in catalog if is_demo(x) == desired],
            [x for x in sales if is_demo(x) == desired],
            [x for x in ads if is_demo(x) == desired])


def selected_range(period, today=None):
    today = today or date.today()
    if period == '전체 기간':
        return None, None
    days = {'최근 7일':7, '최근 14일':14, '최근 30일':30, '최근 60일':60}.get(period)
    if days is None:
        raise ValueError('Unknown period')
    return today-timedelta(days=days-1),today


def in_period(record, column, start, end):
    if start is None:
        return True
    try: current = date.fromisoformat(str(record[column])[:10])
    except (ValueError,TypeError,KeyError):return False
    return start <= current <= end


def filter_period(sales, ads, start=None, end=None):
    return ([r for r in sales if in_period(r,'sold_date',start,end)],
            [r for r in ads if in_period(r,'date',start,end)])


def previous_period(sales, ads, start, end):
    if start is None or end is None:
        return [], []
    days = (end-start).days+1
    return filter_period(sales,ads,start-timedelta(days=days),start-timedelta(days=1))


def daily_table(sales,ads,start=None,end=None):
    """Calendar-aligned display data, showing zero days in bounded windows."""
    days = defaultdict(lambda:dict(units=0,revenue_krw=0,direct_cost_krw=0,ad_spend_krw=0))
    if start and end:
        for n in range((end-start).days+1):
            days[(start+timedelta(days=n)).isoformat()]
    for r in sales:
        if r.get('status')!='completed':continue
        key=str(r.get('sold_date',''))[:10]
        if not key: continue
        d=days[key]
        d['units'] += r['quantity']
        d['revenue_krw'] += r['revenue_krw']
        d['direct_cost_krw'] += r['cost_krw']+r['fee_krw']+r['shipping_krw']
    for r in ads:
        key=str(r.get('date',''))[:10]
        if key:days[key]['ad_spend_krw']+=r['spend_krw']
    out=[]
    running=0
    for day,values in sorted(days.items()):
        running+=values['units']
        out.append(dict(date=day,**values,
                        contribution_profit_krw=values['revenue_krw']-values['direct_cost_krw']-values['ad_spend_krw'],
                        cumulative_units_in_period=running))
    return out


def product_table(catalog,sales,ads):
    """Per-SKU economics. All advertising spend assigned to the listed SKU."""
    bysku={p['sku']:dict(sku=p['sku'],name=p['name'],category=p.get('category',''),
                           stock=p.get('stock'),sale_price_krw=p['sale_price_krw'],
                           unit_profit_krw=metrics.unit_profit(p),
                           unit_margin=metrics.unit_profit(p)/p['sale_price_krw']) for p in catalog}
    def get(sku):
        if sku not in bysku:
            bysku[sku]=dict(sku=sku,name='카탈로그에 없는 SKU',category='미분류',stock=None,sale_price_krw=None,unit_profit_krw=None,unit_margin=None)
        row=bysku[sku]
        for k in ('units','revenue_krw','direct_cost_krw','spend_krw','impressions','clicks','ad_orders','attributed_revenue_krw'):
            row.setdefault(k,0)
        return row
    for p in catalog:get(p['sku'])
    for s in sales:
        if s.get('status')!='completed':continue
        r=get(s['sku']);r['units']+=s['quantity'];r['revenue_krw']+=s['revenue_krw'];r['direct_cost_krw']+=s['cost_krw']+s['fee_krw']+s['shipping_krw']
    for a in ads:
        r=get(a['sku'])
        for key in ('spend_krw','impressions','clicks','ad_orders','attributed_revenue_krw'):r[key]+=a[key]
    for row in bysku.values():
        get(row['sku'])
        row['profit_krw']=row['revenue_krw']-row['direct_cost_krw']-row['spend_krw']
        row['roas']=row['attributed_revenue_krw']/row['spend_krw'] if row['spend_krw'] else None
        row['ctr']=row['clicks']/row['impressions'] if row['impressions'] else None
        row['cpc_krw']=row['spend_krw']/row['clicks'] if row['clicks'] else None
        row['cpa_krw']=row['spend_krw']/row['ad_orders'] if row['ad_orders'] else None
    return sorted(bysku.values(),key=lambda x:(x['profit_krw'],x['revenue_krw']),reverse=True)


def action_queue(items, max_actions=6):
    """Rules are explanatory, never imply an LLM performed live analysis."""
    findings=[]
    for x in items:
        sku=x['sku'];name=x['name']
        if x['unit_profit_krw'] is not None and (x['unit_profit_krw']<1500 or x['unit_margin']<.12):
            findings.append(dict(priority=1,tag='수익성',sku=sku,product=name,
                title='가격·원가 재검토',reason=f'광고 전 예상 단위 기여이익 {x["unit_profit_krw"]:,.0f}원 / 마진율 {x["unit_margin"]:.1%}',
                action='가격, 공급가, 수수료, 배송비를 확인하고 등록·광고 확대를 보류'))
        if x['spend_krw']>0 and x['profit_krw']<0:
            findings.append(dict(priority=1,tag='손익',sku=sku,product=name,
                title='광고 집행 효율 재검토',reason=f'집계 기여이익 {x["profit_krw"]:,.0f}원 / 광고비 {x["spend_krw"]:,.0f}원',
                action='성과 귀속과 원가 자료를 대조하고 예산 변경 여부를 수동 검토'))
        if x['spend_krw']>=10000 and x['ad_orders']==0:
            findings.append(dict(priority=1,tag='광고',sku=sku,product=name,
                title='광고 전환 부족',reason=f'광고비 {x["spend_krw"]:,.0f}원, 기록된 광고 주문 0건',
                action='키워드·소재·전환 측정 설정 확인 후 캠페인 조정'))
        if x['stock'] is not None and 0 <= x['stock'] <= 5 and x['units']>0:
            findings.append(dict(priority=2,tag='재고',sku=sku,product=name,
                title='재고 소진 위험',reason=f'현재 입력 재고 {x["stock"]}개, 해당 기간 판매 {x["units"]}개',
                action='오너클랜 실재고 확인 후 품절·재주문 대응'))
        if x['units']>0 and x['spend_krw']==0 and x['unit_profit_krw'] is not None and x['unit_profit_krw']>=2000:
            findings.append(dict(priority=3,tag='기회',sku=sku,product=name,
                title='유기적 판매 상품 분석',reason=f'광고 지출 기록 없이 판매 {x["units"]}개',
                action='검색 키워드와 상품명 성과를 확인하고 소액 광고 테스트 검토'))
    findings.sort(key=lambda x:(x['priority'],x['sku'],x['tag']))
    if not findings:
        return [dict(priority=3,tag='데이터',sku='',product='공통',title='분석 자료 보강',
           reason='현재 조건에 해당하는 개선 신호가 없습니다.',action='실제 매출·광고 CSV를 업로드하여 성과를 점검')]
    return findings[:max_actions]


def goal_status(all_sales,today=None,goal=GOAL_UNITS,deadline=DEADLINE):
    today=today or date.today()
    units=sum(int(r['quantity']) for r in all_sales if r.get('status')=='completed')
    remaining=max(0,goal-units)
    days_left=max(0,(deadline-today).days+1)
    recent_start=today-timedelta(days=6)
    recent_units=sum(int(r['quantity']) for r in all_sales if r.get('status')=='completed' and in_period(r,'sold_date',recent_start,today))
    recent_pace=recent_units/7
    required_pace=ceil(remaining/days_left) if days_left and remaining else 0
    projected=units+round(recent_pace*days_left)
    return dict(units=units,goal=goal,remaining=remaining,days_left=days_left,
        required_per_day=required_pace,recent_units=recent_units,recent_daily_pace=recent_pace,
        projection=projected,likely_to_hit=recent_pace*days_left>=remaining if days_left else remaining==0,
        deadline=deadline.isoformat())


def scenario(units,price,supplier_cost,shipping,fee_pct,ad_budget_total):
    if min(units,price,supplier_cost,shipping,fee_pct,ad_budget_total)<0 or fee_pct>=100:
        raise ValueError('Invalid scenario inputs')
    per_unit=price-supplier_cost-shipping-round(price*fee_pct/100)
    profit=per_unit*units-ad_budget_total
    breakeven=ceil(ad_budget_total/per_unit) if per_unit>0 else None
    return dict(unit_margin_krw=per_unit,contribution_profit_krw=profit,
                breakeven_units=breakeven,margin_pct=per_unit/price*100 if price else None)


def csv_table(rows):
    if not rows:return '\ufeff'
    stream=io.StringIO(); w=csv.DictWriter(stream,fieldnames=list(rows[0]),extrasaction='ignore')
    w.writeheader();w.writerows(rows)
    return '\ufeff'+stream.getvalue()


def report_html(mode_label,period_label,summary,goal,items,actions,now=None):
    """Print-friendly, portable report; text escaped and no credentials/PII."""
    stamp=(now or datetime.now()).strftime('%Y-%m-%d %H:%M')
    safe=lambda v:escape(str(v))
    card=[('판매 수량(누적)', f'{goal["units"]} / {goal["goal"]}'),
          ('집계 매출',f'{summary["revenue_krw"]:,.0f}원'),
          ('광고비',f'{summary["ad_spend_krw"]:,.0f}원'),
          ('기여이익',f'{summary["contribution_profit_krw"]:,.0f}원'),
          ('목표까지',f'{goal["remaining"]}개'),
          ('필요 일일 판매량',f'{goal["required_per_day"]}개')]
    htmlcards=''.join(f'<div class="card"><span>{safe(a)}</span><strong>{safe(b)}</strong></div>' for a,b in card)
    headings=('SKU','상품','판매수량','매출','광고비','기여이익')
    body=''.join('<tr>'+''.join('<td>'+safe(t)+'</td>' for t in (p['sku'],p['name'],p['units'],f'{p["revenue_krw"]:,}',f'{p["spend_krw"]:,}',f'{p["profit_krw"]:,}'))+'</tr>' for p in items[:10])
    actionhtml=''.join('<li><b>'+safe(a['title'])+'</b> · '+safe(a['product'])+' — '+safe(a['reason'])+'</li>' for a in actions)
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><title>AI Commerce - 교수님 보고 요약</title><style>
body{{font-family:Arial,'Malgun Gothic',sans-serif;color:#14243e;max-width:970px;margin:36px auto;padding:0 24px;line-height:1.55}}
header{{background:#132740;color:#fff;padding:28px 32px;border-radius:20px}}h1{{margin:0 0 10px}}header p{{margin:3px 0;color:#d4e5f8}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:24px 0}}.card{{border:1px solid #dfe6f2;border-radius:13px;padding:18px}}
.card span{{font-size:13px;color:#617187;display:block}}.card strong{{font-size:23px}}h2{{margin:28px 0 8px}}table{{border-collapse:collapse;width:100%;font-size:12px}}
th,td{{border-bottom:1px solid #dfe6f2;padding:8px;text-align:left}}th{{background:#f2f6fb}}small,.note{{color:#6b7280}}
@media print{{header{{-webkit-print-color-adjust:exact;print-color-adjust:exact}}}}
</style><header><h1>AI Commerce | 주간 성과 리포트</h1><p>{safe(mode_label)} · 집계 구간: {safe(period_label)}</p><p>생성 시각: {safe(stamp)}</p></header>
<div class="grid">{htmlcards}</div><h2>상품별 기여이익 TOP 10</h2><table><tr>{''.join('<th>'+safe(h)+'</th>' for h in headings)}</tr>{body}</table>
<h2>추천 검토 항목 (규칙 기반)</h2><ol>{actionhtml}</ol><p class="note">기여이익 = 매출 − 상품원가 − 판매수수료 − 배송비 − 광고비. 세금·고정비·반품 비용은 제외. 실제 정산 순이익이 아닙니다.</p>
<p class="note">시연 모드라면 위 수치는 모두 가상입니다. 실제 데이터 모드는 로컬 업로드 CSV/DB 기준이며 실시간 API 동기화나 실제 광고 집행을 의미하지 않습니다.</p>
<small>Generated locally. No credentials or customer information included.</small></html>'''
