"""Reproducible profitability math; never let an LLM calculate monetary totals."""
from collections import defaultdict

def unit_profit(product):
    return product['sale_price_krw']-product['supplier_cost_krw']-product['shipping_cost_krw']-round(product['sale_price_krw']*product['fee_rate'])

def shortlist(products,min_profit=1500,min_margin=.12):
    items=[]
    for p in products:
        profit=unit_profit(p); margin=profit/p['sale_price_krw']
        if p['stock']>0 and profit>=min_profit and margin>=min_margin:
            items.append({**p,'unit_profit_krw':profit,'margin_rate':margin})
    return sorted(items,key=lambda x:(x['unit_profit_krw'],x['margin_rate']),reverse=True)

def aggregate(sales,ads):
    valid=[s for s in sales if s.get('status','completed')=='completed']
    units=sum(s['quantity'] for s in valid)
    revenue=sum(s['revenue_krw'] for s in valid)
    costs=sum(s['cost_krw']+s['fee_krw']+s['shipping_krw'] for s in valid)
    spend=sum(a['spend_krw'] for a in ads)
    attributed=sum(a['attributed_revenue_krw'] for a in ads)
    impressions=sum(a['impressions'] for a in ads)
    clicks=sum(a['clicks'] for a in ads)
    ad_orders=sum(a['ad_orders'] for a in ads)
    return {'units_sold':units,'orders_count':len({s['sale_id'] for s in valid}),
        'revenue_krw':revenue,'cogs_fees_shipping_krw':costs,'ad_spend_krw':spend,
        'contribution_profit_krw':revenue-costs-spend,
        'roas':attributed/spend if spend else None,
        'acos':spend/attributed if attributed else None,
        'ctr':clicks/impressions if impressions else None,
        'cpc':spend/clicks if clicks else None,
        'ad_cvr':ad_orders/clicks if clicks else None,
        'goal_pct':min(100,100*units/100), 'remaining_units':max(0,100-units),
        'impressions':impressions,'clicks':clicks}

def recommend_ad_action(sales,ads,sku,daily_budget_cap=5000):
    s=[x for x in sales if x['sku']==sku and x.get('status')=='completed']
    a=[x for x in ads if x['sku']==sku]
    gross=sum(x['revenue_krw']-x['cost_krw']-x['fee_krw']-x['shipping_krw'] for x in s)
    spend=sum(x['spend_krw'] for x in a)
    if not a:return {'action':'HOLD','reason':'광고 데이터가 없어 예산 증액 판단 보류','suggested_daily_budget_krw':0}
    if gross<spend or spend==0:return {'action':'PAUSE_OR_REVIEW','reason':'관측 기여이익이 광고비를 감당하지 못하거나 데이터 부족','suggested_daily_budget_krw':0}
    return {'action':'REVIEW_CAMPAIGN','reason':'수익성은 양수. 샘플/CSV 성과를 참고해 검토 후 집행','suggested_daily_budget_krw':min(daily_budget_cap,max(1000,round(spend/max(1,len({x['date'] for x in a})))))}
