import os,sys,json
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import instagram,db,demo,workflow
from PIL import Image

@pytest.fixture(autouse=True)
def isolate(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'testing.sqlite3')
    monkeypatch.setattr(instagram,'EXPORTS',tmp_path/'exports')
    monkeypatch.delenv('ENABLE_INSTAGRAM_PUBLISH',raising=False)
    db.init()

def test_url_restrictions():
    for u in ['http://example.com/1.jpg','https://localhost/abc','file:///c:/x.jpg','https://u:p@example.com/a.jpg']:
        with pytest.raises(ValueError):instagram.safe_image_url(u)
    assert instagram.safe_image_url('https://example.com/photo.jpg')=='https://example.com/photo.jpg'

def test_poster_and_caption():
    p=instagram.make_poster('SKU123','감자칼','주방 소품',4900)
    with Image.open(p) as img:assert img.size==(1080,1350) and img.format=='JPEG'
    caption=instagram.make_caption({'headline':'감자칼','body':'상품 설명','keywords':['주방 소품','감자칼','감자칼']})
    assert '#주방소품' in caption and caption.count('#감자칼')==1

def test_demo_post_blocked(monkeypatch):
    demo.seed();pid,_=workflow.propose_ad('DEMO-COTTON-02');workflow.approve(pid)
    monkeypatch.setenv('ENABLE_INSTAGRAM_PUBLISH','YES')
    with pytest.raises(ValueError,match='시연'):
        instagram.create_post(pid,'https://example.com/x.jpg','PUBLISH_INSTAGRAM',True)

def test_live_reject_without_confirmation(monkeypatch):
    db.upsert_catalog({'sku':'REAL1','name':'Item','category':'home','supplier_cost_krw':2000,'shipping_cost_krw':500,'sale_price_krw':10000,'stock':5,'fee_rate':.1,'description':'item'})
    pid,_=workflow.propose_ad('REAL1');workflow.approve(pid)
    monkeypatch.setenv('ENABLE_INSTAGRAM_PUBLISH','YES')
    with pytest.raises(ValueError):instagram.create_post(pid,'https://example.com/x.jpg','NO',True)
    assert instagram.state(pid) is None

def test_publish_two_step_mocked(monkeypatch):
    db.upsert_catalog({'sku':'REAL1','name':'Item','category':'home','supplier_cost_krw':2000,'shipping_cost_krw':500,'sale_price_krw':10000,'stock':5,'fee_rate':.1,'description':'item'})
    pid,_=workflow.propose_ad('REAL1');workflow.approve(pid)
    monkeypatch.setenv('ENABLE_INSTAGRAM_PUBLISH','YES')
    monkeypatch.setenv('INSTAGRAM_ACCESS_TOKEN','fake')
    monkeypatch.setenv('INSTAGRAM_USER_ID','123456789')
    monkeypatch.setattr(instagram.Client,'create_container',lambda self,url,cap:'12345678')
    monkeypatch.setattr(instagram.Client,'container_status',lambda self,cid:'FINISHED')
    monkeypatch.setattr(instagram.Client,'publish',lambda self,cid:'9876543')
    assert instagram.create_post(pid,'https://example.com/x.jpg','PUBLISH_INSTAGRAM',True)['state']=='CONTAINER_CREATED'
    with pytest.raises(ValueError,match='중복'):
        instagram.create_post(pid,'https://example.com/x.jpg','PUBLISH_INSTAGRAM',True)
    assert instagram.finish_post(pid,'PUBLISH_INSTAGRAM')['state']=='PUBLISHED'
    assert instagram.state(pid)['media_id']=='9876543'
