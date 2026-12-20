"""Offline tests; never call the actual POSTECH gateway."""
import os
from pathlib import Path
import pytest
from types import SimpleNamespace

from app import llm,db

class FakeResponse:
    def __init__(self, content, status=200, usage=None):
        self.status_code=status
        self._data={'choices':[{'message':{'content':content}}],
                    'usage':usage if usage is not None else {'prompt_tokens':11,'completion_tokens':13}}
    def json(self):return self._data

@pytest.fixture(autouse=True)
def isolate(monkeypatch,tmp_path):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'postech-tests.sqlite3')
    monkeypatch.setenv('POSTECH_API_KEY','fake-test-secret-do-not-use')
    monkeypatch.setenv('POSTECH_BASE_URL',llm.POSTECH_DEFAULT_BASE)
    monkeypatch.setenv('POSTECH_MODEL','gpt-5.6-terra')
    monkeypatch.delenv('POSTECH_INPUT_USD_PER_1M',raising=False)
    monkeypatch.delenv('POSTECH_OUTPUT_USD_PER_1M',raising=False)
    db.init()


def test_provider_precedence_over_direct_openai(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','also-fake')
    assert llm.provider()=='POSTECH'
    assert llm.is_configured() is True
    assert llm.model_name()=='gpt-5.6-terra'


def test_check_connection_uses_x_api_key_not_bearer(monkeypatch):
    log={}
    def fake_post(url,headers,json,timeout):
        log.update(url=url,headers=headers,payload=json,timeout=timeout)
        return FakeResponse('OK')
    import requests
    monkeypatch.setattr(requests,'post',fake_post)
    result=llm.check_connection()
    assert result['provider']=='POSTECH'
    assert result['reply']=='OK'
    assert log['url']==llm.POSTECH_DEFAULT_BASE+'/chat/completions'
    assert log['headers']['x-api-key']=='fake-test-secret-do-not-use'
    assert 'Authorization' not in log['headers']
    assert 'fake-test-secret-do-not-use' not in str(log['payload'])
    assert log['payload']['stream'] is False
    assert db.rows('SELECT input_tokens,output_tokens,estimated_usd FROM ai_usage')==[
        {'input_tokens':11,'output_tokens':13,'estimated_usd':None}]


def test_copy_json_and_token_accounting(monkeypatch):
    import requests
    response='''```json\n{"headline":"자연스러운 눈매","body":"실제 상품 정보를 확인하세요.","keywords":["쌍꺼풀 테이프"]}\n```'''
    monkeypatch.setattr(requests,'post',lambda *a,**k:FakeResponse(response))
    p={'sku':'X-1','name':'투명 메쉬 쌍꺼풀 테이프','category':'뷰티',
       'description':'얇고 가벼운 제품','sale_price_krw':4900}
    result=llm.make_copy(p,'ad')
    assert result['source']=='POSTECH_GENAI'
    assert result['keywords']==['쌍꺼풀 테이프']
    assert db.rows('SELECT input_tokens,output_tokens FROM ai_usage')==[
        {'input_tokens':11,'output_tokens':13}]


def test_error_reports_status_never_key_or_response(monkeypatch):
    import requests
    monkeypatch.setattr(requests,'post',lambda *a,**k:FakeResponse('secret data',status=403))
    with pytest.raises(RuntimeError) as e:
        llm.check_connection()
    assert 'HTTP 403' in str(e.value)
    assert 'fake-test-secret' not in str(e.value)
    assert 'secret data' not in str(e.value)


def test_reject_non_postech_url(monkeypatch):
    import requests
    called={'count':0}
    def fake_post(*a,**k):
        called['count']+=1
        return FakeResponse('OK')
    monkeypatch.setattr(requests,'post',fake_post)
    monkeypatch.setenv('POSTECH_BASE_URL','https://malicious.example/v1')
    with pytest.raises(ValueError,match='POSTECH_BASE_URL'):
        llm.check_connection()
    assert called['count']==0


def test_template_fallback_when_keys_absent(monkeypatch):
    monkeypatch.delenv('POSTECH_API_KEY')
    monkeypatch.delenv('OPENAI_API_KEY',raising=False)
    assert llm.provider()=='TEMPLATE'
    result=llm.make_copy({'name':'테스트 상품'},'product')
    assert result['source']=='TEMPLATE (not AI)'


def test_no_retries_or_fallback_on_invalid_model_response(monkeypatch):
    import requests
    calls={'count':0}
    def fake_post(*a,**k):
        calls['count']+=1
        return FakeResponse('Not valid JSON')
    monkeypatch.setattr(requests,'post',fake_post)
    with pytest.raises(ValueError,match='올바른 JSON'):
        llm.make_copy({'name':'테스트'},'ad')
    assert calls['count']==1


def test_regenerate_pending_draft_with_postech(monkeypatch):
    import requests
    from app import demo,workflow
    demo.seed()
    monkeypatch.delenv('POSTECH_API_KEY')  # generate initial offline TEMPLATE drafts
    result=workflow.run_once()
    monkeypatch.setenv('POSTECH_API_KEY','fake-test-secret-do-not-use')
    pid=next(p['id'] for p in result['new_proposals'] if p['kind']=='product')
    original=workflow.get_proposal(pid)
    monkeypatch.setattr(requests,'post',lambda *a,**k: FakeResponse('{"headline":"AI 새 문안","description":"안전한 설명","keywords":["정리"]}'))
    updated=workflow.regenerate_pending(pid)
    assert updated['source']=='POSTECH_GENAI'
    row=workflow.get_proposal(pid)
    assert row['id']==original['id']
    assert row['title']=='AI 새 문안'
    assert row['status']=='pending'
    assert 'POSTECH_GENAI' in row['payload_json']
    assert db.rows('SELECT * FROM transmissions')==[]


def test_regenerate_approved_draft_is_locked(monkeypatch):
    from app import demo,workflow
    demo.seed()
    monkeypatch.delenv('POSTECH_API_KEY')  # generate initial offline TEMPLATE drafts
    result=workflow.run_once()
    monkeypatch.setenv('POSTECH_API_KEY','fake-test-secret-do-not-use')
    pid=next(p['id'] for p in result['new_proposals'] if p['kind']=='product')
    workflow.approve(pid)
    with pytest.raises(ValueError,match='pending'):
        workflow.regenerate_pending(pid)
