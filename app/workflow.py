"""AI-backed plan -> human approval -> controlled publication, with idempotency ledger."""
import json,os,csv,datetime
from pathlib import Path
from . import db,metrics,llm
from .creatives import generate

ROOT=Path(__file__).resolve().parent.parent
EXPORTS=ROOT/'exports'

def product_by_sku(sku):
    matches=db.rows('SELECT * FROM catalog WHERE sku=?',(sku,))
    if not matches:raise ValueError('Unknown SKU: '+sku)
    return matches[0]

def propose_product(sku):
    product=product_by_sku(sku)
    if product['stock']<=0:raise ValueError('Out of stock')
    profit=metrics.unit_profit(product)
    if profit<1500 or profit/product['sale_price_krw']<.12:raise ValueError('Profit/margin below safety threshold')
    old=db.rows("SELECT id FROM proposals WHERE sku=? AND kind='product' AND status IN ('pending','approved','publishing')",(sku,))
    if old:return int(old[0]['id']),False
    copy=llm.make_copy(product,'product')
    data={'sku':sku,'suggested_name':copy['headline'],'description':copy['description'],
          'keywords':copy['keywords'],'estimated_unit_profit_krw':profit,
          'source':copy['source'],
          'notice':'This is copy only, NOT a valid Coupang product-registration payload. Full category-specific seller JSON required.'}
    pid,new=db.create_proposal(sku,'product',data['suggested_name'],data)
    db.log('proposal',f'product proposal id={pid} sku={sku}')
    return pid,new

def propose_ad(sku):
    product=product_by_sku(sku)
    if product['stock']<=0:raise ValueError('Out of stock')
    old=db.rows("SELECT id FROM proposals WHERE sku=? AND kind='ad' AND status IN ('pending','approved','publishing')",(sku,))
    if old:return int(old[0]['id']),False
    sale=db.rows('SELECT * FROM sales'); ads=db.rows('SELECT * FROM ads')
    rec=metrics.recommend_ad_action(sale,ads,sku)
    copy=llm.make_copy(product,'ad')
    data={'sku':sku,'headline':copy['headline'],'body':copy['body'],'keywords':copy['keywords'],
          'decision':rec,'source':copy['source'],
          'publishing_note':'This draft can be exported, but Coupang Ads auto-upload is not wired to an approved public ads API.'}
    pid,new=db.create_proposal(sku,'ad',copy['headline'],data)
    if new:
        img=generate(sku,copy['headline'],copy['body'],copy['source'])
        db.log('proposal',f'ad proposal id={pid}, creative={img.name}')
    return pid,new

def run_once():
    catalog=db.rows('SELECT * FROM catalog')
    eligible=metrics.shortlist(catalog)
    created=[]; problems=[]
    for p in eligible:
        for kind,fn in [('product',propose_product),('ad',propose_ad)]:
            try:
                pid,is_new=fn(p['sku'])
                if is_new:created.append({'id':pid,'kind':kind,'sku':p['sku']})
            except Exception as exc:
                problems.append({'sku':p['sku'],'kind':kind,'error':str(exc)[:160]})
    db.log('cycle',f'run_once: {len(created)} new proposals, {len(problems)} errors')
    return {'eligible_products':len(eligible),'new_proposals':created,'errors':problems,
       'note':'No product or advertising content was posted and no payment occurred.'}

def regenerate_pending(pid):
    """Explicitly replace ONLY an unapproved draft with a fresh AI copy.

    Old pending proposals block normal run_once() to prevent duplicates, so this
    enables current users to exercise their newly added POSTECH AI connector.
    No publish, supplier order, or payment is performed.
    """
    if not llm.is_configured():
        raise ValueError('POSTECH/OpenAI AI 키를 먼저 설정하세요')
    row=get_proposal(pid)
    if row['status']!='pending':
        raise ValueError('검토 대기(pending) 상태의 초안만 다시 작성할 수 있습니다')
    product=product_by_sku(row['sku'])
    if product['stock']<=0:
        raise ValueError('재고 없는 상품의 초안은 다시 생성할 수 없습니다')
    if row['kind']=='product':
        profit=metrics.unit_profit(product)
        if profit<1500 or profit/product['sale_price_krw']<.12:
            raise ValueError('상품의 손익/마진이 기준 미달입니다')
        copy=llm.make_copy(product,'product')
        data={'sku':row['sku'],'suggested_name':copy['headline'],
              'description':copy['description'],'keywords':copy['keywords'],
              'estimated_unit_profit_krw':profit,'source':copy['source'],
              'notice':'This is copy only, NOT a valid Coupang product-registration payload. Full category-specific seller JSON required.'}
    else:
        rec=metrics.recommend_ad_action(db.rows('SELECT * FROM sales'),
                                        db.rows('SELECT * FROM ads'),row['sku'])
        copy=llm.make_copy(product,'ad')
        data={'sku':row['sku'],'headline':copy['headline'],'body':copy['body'],
              'keywords':copy['keywords'],'decision':rec,'source':copy['source'],
              'publishing_note':'Review only. No automatic advertising campaign upload.'}
    with db.connect() as conn:
        cur=conn.execute('UPDATE proposals SET title=?,payload_json=?,updated_at=? WHERE id=? AND status=?',
                         (copy['headline'],json.dumps(data,ensure_ascii=False),db.now(),pid,'pending'))
        if cur.rowcount!=1:
            raise ValueError('상태가 변경되어 초안을 덮어쓰지 않았습니다')
    if row['kind']=='ad':
        try:
            generate(row['sku'],copy['headline'],copy['body'],copy['source'])
        except OSError as exc:
            db.log('warning',f'Ad creative image failed for proposal {pid}: {type(exc).__name__}')
    db.log('regenerate',f'AI revised pending proposal={pid} sku={row["sku"]} source={copy["source"]}')
    return {'id':int(pid),'kind':row['kind'],'sku':row['sku'],
            'source':copy['source'],'note':'Draft updated; no publication or payment.'}

def get_proposal(pid):
    found=db.rows('SELECT * FROM proposals WHERE id=?',(int(pid),))
    if not found:raise ValueError('Proposal not found')
    return found[0]

def approve(pid):
    if not db.change_proposal(pid,'pending','approved'):raise ValueError('Only pending proposals can be approved')
    db.log('approval',f'approved proposal id={pid}')

def export_proposal(pid):
    row=get_proposal(pid);data=json.loads(row['payload_json'])
    EXPORTS.mkdir(exist_ok=True)
    path=EXPORTS/f'{row["kind"]}_proposal_{pid}.json'
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    if row['kind']=='ad':
        csvpath=EXPORTS/f'ad_campaign_{pid}.csv'
        with open(csvpath,'w',newline='',encoding='utf-8-sig') as f:
            w=csv.DictWriter(f,fieldnames=['sku','headline','body','keywords','suggested_daily_budget_krw','action'])
            w.writeheader();w.writerow({'sku':data['sku'],'headline':data['headline'],'body':data['body'],
                'keywords':'; '.join(data['keywords']), 'suggested_daily_budget_krw':data['decision']['suggested_daily_budget_krw'],
                'action':data['decision']['action']})
    db.log('export',f'exported proposal id={pid} to {path.name}')
    return path

def publish_product(pid,full_payload,live_flag,confirmation):
    """Only approved proposals; explicit opt-in; no retry after uncertain network result."""
    row=get_proposal(pid)
    if row['kind']!='product':raise ValueError('Not a product proposal')
    if row['status']!='approved':raise ValueError('Product proposal must be approved first')
    if os.getenv('ENABLE_LIVE_WRITES')!='YES':raise ValueError('ENABLE_LIVE_WRITES=YES required')
    if live_flag is not True or confirmation!='PUBLISH':raise ValueError('Explicit --live --confirm PUBLISH required')
    if not isinstance(full_payload,dict):raise ValueError('Full official product JSON is required')
    product=product_by_sku(row['sku'])
    # No reliance on model for actual validated SKU, pricing, supplier item, shipping or regulatory notices.
    if product['stock']<=0:raise ValueError('Supplier stock unavailable')
    proposal=json.loads(row['payload_json'])
    if full_payload.get('sellerProductName')!=proposal['suggested_name']:
        raise ValueError('Product JSON name must match approved proposal name')
    from .coupang import Client
    client=Client()
    client.create_product  # Verify callable before acquiring idempotency reservation.
    if not db.change_proposal(pid,'approved','publishing'):raise ValueError('Concurrent action blocked')
    with db.connect() as conn:
        conn.execute('INSERT INTO transmissions(proposal_id,state,updated_at) VALUES(?,?,?)', (pid,'UNKNOWN_UNTIL_CONFIRMED',db.now()))
    try:
        result=client.create_product(full_payload)
        with db.connect() as conn:
            conn.execute('UPDATE transmissions SET state=?,external_response_json=?,updated_at=? WHERE proposal_id=?',
                ('RESPONSE_RECEIVED',json.dumps(result,ensure_ascii=False)[:5000],db.now(),pid))
            conn.execute('UPDATE proposals SET status=?,external_id=?,updated_at=? WHERE id=?',
                ('published_response_received',str(result.get('data',''))[:120],db.now(),pid))
        db.log('publish',f'product submission id={pid}: response received; check Coupang approval status')
        return result
    except Exception as exc:
        # Request might have reached Coupang; never silently auto-retry.
        with db.connect() as conn:
            conn.execute('UPDATE proposals SET status=?,error=?,updated_at=? WHERE id=?',
                ('UNKNOWN_MANUAL_RECONCILIATION',str(exc)[:350],db.now(),pid))
        db.log('error',f'product submission id={pid}: unknown; manual reconciliation required')
        raise
