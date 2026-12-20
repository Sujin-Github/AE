import os,sys,json,datetime
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import db,metrics,workflow,demo,importer
from app.coupang import sign,Client,CoupangError

@pytest.fixture(autouse=True)
def isolated_db(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'test.sqlite3')
    monkeypatch.setattr(workflow,'EXPORTS',tmp_path/'exports')
    monkeypatch.delenv('OPENAI_API_KEY',raising=False)
    monkeypatch.delenv('ENABLE_LIVE_WRITES',raising=False)
    db.init()

def test_unit_profit():
    p={'sale_price_krw':10000,'supplier_cost_krw':4000,'shipping_cost_krw':1000,'fee_rate':.1}
    assert metrics.unit_profit(p)==4000

def test_shortlist_blocks_loss_and_out_of_stock():
    ok={'sku':'A','sale_price_krw':10000,'supplier_cost_krw':4000,'shipping_cost_krw':1000,'fee_rate':.1,'stock':5}
    assert len(metrics.shortlist([ok,{**ok,'sku':'B','stock':0},{**ok,'sku':'C','supplier_cost_krw':9000}]))==1

def test_kpis_exclude_cancelled():
    s=[dict(sale_id='a',quantity=2,revenue_krw=20000,cost_krw=8000,fee_krw=2000,shipping_krw=2000,status='completed'),
       dict(sale_id='b',quantity=20,revenue_krw=100000,cost_krw=0,fee_krw=0,shipping_krw=0,status='cancelled')]
    a=[dict(spend_krw=1000,attributed_revenue_krw=5000,impressions=100,clicks=10,ad_orders=1)]
    m=metrics.aggregate(s,a)
    assert m['units_sold']==2 and m['contribution_profit_krw']==7000 and m['roas']==5

def test_signature_deterministic():
    result=sign('ac','sec','GET','/v2/test','v=1','261122T120000Z')
    assert result.startswith('CEA algorithm=HmacSHA256, access-key=ac, signed-date=261122T120000Z')
    assert len(result.split('signature=')[1])==64

def test_demo_cycle_creates_six_drafts_no_live():
    assert demo.seed() is True
    result=workflow.run_once()
    assert len(result['new_proposals'])==6
    assert len(workflow.run_once()['new_proposals'])==0
    assert {r['status'] for r in db.rows('SELECT status FROM proposals')}=={'pending'}
    assert db.rows('SELECT * FROM transmissions')==[]

def test_approval_and_export(tmp_path):
    demo.seed();pid,_=workflow.propose_ad('DEMO-COTTON-02')
    workflow.approve(pid)
    assert workflow.get_proposal(pid)['status']=='approved'
    assert workflow.export_proposal(pid).is_file()
    assert (tmp_path/'exports'/f'ad_campaign_{pid}.csv').is_file()
    with pytest.raises(ValueError):workflow.approve(pid)

def test_publication_locked_even_if_approved():
    demo.seed();pid,_=workflow.propose_product('DEMO-COTTON-02')
    workflow.approve(pid)
    with pytest.raises(ValueError,match='ENABLE_LIVE_WRITES'):
        workflow.publish_product(pid,{},True,'PUBLISH')
    assert not db.rows('SELECT * FROM transmissions')

def test_import_validation():
    txt='sku,name,category,supplier_cost_krw,shipping_cost_krw,sale_price_krw,stock,fee_rate\nA,Item,Home,1000,500,5000,3,0.1\n'
    assert importer.import_catalog(txt)==1
    assert db.rows('SELECT name FROM catalog WHERE sku=?',('A',))[0]['name']=='Item'
    bad='date,sku,impressions,clicks,ad_orders,attributed_revenue_krw,spend_krw\n2026-11-22,A,10,20,1,1000,300\n'
    with pytest.raises(ValueError):importer.import_ads(bad)

def test_live_coupang_needs_credentials(monkeypatch):
    monkeypatch.delenv('COUPANG_ACCESS_KEY',raising=False)
    monkeypatch.delenv('COUPANG_SECRET_KEY',raising=False)
    monkeypatch.delenv('COUPANG_VENDOR_ID',raising=False)
    with pytest.raises(CoupangError):Client()

def test_demo_removal_preserves_non_demo_catalog():
    demo.seed()
    importer.import_catalog('sku,name,category,supplier_cost_krw,shipping_cost_krw,sale_price_krw,stock\nREAL-1,Item,Home,1000,500,5000,3\n')
    demo.remove()
    assert db.rows('SELECT sku FROM catalog')==[{'sku':'REAL-1'}]
