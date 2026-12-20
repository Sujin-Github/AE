import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.ownerclan import Client,OwnerclanError

def test_jwt_token_is_accepted_from_env(monkeypatch):
    monkeypatch.setenv('OWNERCLAN_JWT_TOKEN','Bearer example-token')
    monkeypatch.delenv('OWNERCLAN_USERNAME',raising=False)
    monkeypatch.delenv('OWNERCLAN_PASSWORD',raising=False)
    assert Client().token=='example-token'

def test_username_password_fallback(monkeypatch):
    monkeypatch.setenv('OWNERCLAN_JWT_TOKEN','')
    monkeypatch.setenv('OWNERCLAN_USERNAME','demo-seller')
    monkeypatch.setenv('OWNERCLAN_PASSWORD','a-fake-test-secret')
    client=Client()
    assert client.token is None and client.username=='demo-seller'

def test_missing_credentials_error(monkeypatch):
    for key in ('OWNERCLAN_JWT_TOKEN','OWNERCLAN_USERNAME','OWNERCLAN_PASSWORD'):
        monkeypatch.delenv(key,raising=False)
    with pytest.raises(OwnerclanError):Client()
