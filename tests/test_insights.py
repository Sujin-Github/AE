import sys
from pathlib import Path
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import insights,metrics

P1=dict(sku='REAL-1',name='상품',category='주방',sale_price_krw=10000,supplier_cost_krw=4000,shipping_cost_krw=1000,fee_rate=.1,stock=4)
P2=dict(P1,sku='DEMO-1',name='가상상품',stock=33)
S1=dict(sale_id='R-1',sold_date='2026-12-01',sku='REAL-1',quantity=3,revenue_krw=30000,cost_krw=12000,fee_krw=3000,shipping_krw=3000,status='completed')
S2=dict(S1,sale_id='DEMO-S1',sku='DEMO-1',quantity=5,revenue_krw=50000,cost_krw=20000,fee_krw=5000,shipping_krw=5000)
A1=dict(date='2026-12-01',sku='REAL-1',spend_krw=5000,impressions=1000,clicks=10,ad_orders=1,attributed_revenue_krw=10000)
A2=dict(A1,sku='DEMO-1',spend_krw=3000)

def test_data_never_mixes():
    p,s,a=insights.split_sources([P1,P2],[S1,S2],[A1,A2],'real')
    assert [r['sku'] for r in p]==['REAL-1']
    assert metrics.aggregate(s,a)['units_sold']==3
    p,s,a=insights.split_sources([P1,P2],[S1,S2],[A1,A2],'demo')
    assert metrics.aggregate(s,a)['units_sold']==5

def test_period_and_comparison():
    start,end=insights.selected_range('최근 7일',date(2026,12,1))
    assert (start.isoformat(),end.isoformat())==('2026-11-25','2026-12-01')
    s,a=insights.filter_period([S1,S2],[A1,A2],start,end)
    assert len(s)==2
    old=dict(S1,sold_date='2026-11-18',sale_id='older')
    s,a=insights.previous_period([old,S1],[A1],start,end)
    assert [r['sale_id'] for r in s]==['older']

def test_profit_and_roas_at_sku_level():
    p=insights.product_table([P1],[S1],[A1])[0]
    assert p['units']==3
    assert p['profit_krw']==7000  # 30k - 18k direct - 5k ads
    assert p['roas']==2
    assert p['cpa_krw']==5000

def test_cancelled_excluded_in_daily():
    s=dict(S1,sale_id='X',status='cancelled',quantity=20)
    d=insights.daily_table([S1,s],[A1],date(2026,12,1),date(2026,12,1))[0]
    assert d['units']==3 and d['contribution_profit_krw']==7000

def test_ad_loss_flag():
    a=dict(A1,spend_krw=19000,ad_orders=0,attributed_revenue_krw=0)
    items=insights.product_table([P1],[S1],[a])
    q=insights.action_queue(items)
    assert any(r['tag']=='손익' for r in q)
    assert any(r['tag']=='광고' for r in q)
    assert any(r['tag']=='재고' for r in q)

def test_target_pace_and_deadline():
    g=insights.goal_status([S1],date(2026,12,1))
    assert g['units']==3 and g['remaining']==97 and g['days_left']==15 and g['required_per_day']==7
    g=insights.goal_status([S1],date(2026,12,20))
    assert g['days_left']==0 and g['required_per_day']==0

def test_scenario_profit_and_zero_margin():
    x=insights.scenario(10,10000,4000,1000,10,5000)
    assert x['unit_margin_krw']==4000 and x['contribution_profit_krw']==35000 and x['breakeven_units']==2
    assert insights.scenario(1,100,100,0,0,10)['breakeven_units'] is None

def test_printable_report_does_not_inject_html():
    g=insights.goal_status([S1],date(2026,12,1))
    data=insights.product_table([{**P1,'name':'<script>bad</script>'}],[S1],[A1])
    html=insights.report_html('TEST','전체',metrics.aggregate([S1],[A1]),g,data,insights.action_queue(data))
    assert '&lt;script&gt;' in html and '<script>' not in html
    assert '7,000' in html and '실제 정산 순이익이 아닙니다' in html

def test_empty_and_unmapped_sku():
    assert insights.product_table([],[],[])==[]
    a=insights.product_table([], [S1],[])[0]
    assert a['unit_profit_krw'] is None and a['profit_krw']==12000

def test_demo_pipeline_filter_handles_proposals():
    assert insights.is_demo({'sku':'DEMO-CASE-03'})
    assert not insights.is_demo({'sku':'OTHER'})
