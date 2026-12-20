"""Local SQLite source of truth. Customer private data is never saved in dashboards."""
import os, json, sqlite3, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / 'data' / 'agent.sqlite3'

def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')

def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db=sqlite3.connect(DB_PATH, timeout=20)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA foreign_keys=ON')
    return db

def init():
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS catalog(
           sku TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
           supplier_cost_krw INTEGER NOT NULL, shipping_cost_krw INTEGER NOT NULL,
           sale_price_krw INTEGER NOT NULL, stock INTEGER NOT NULL,
           fee_rate REAL NOT NULL DEFAULT .11, description TEXT NOT NULL DEFAULT '',
           ownerclan_key TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS proposals(
           id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL, kind TEXT NOT NULL,
           title TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL,
           external_id TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
           UNIQUE(sku,kind,status) ON CONFLICT FAIL
        );
        CREATE TABLE IF NOT EXISTS sales(
           sale_id TEXT PRIMARY KEY, sold_date TEXT NOT NULL, sku TEXT NOT NULL,
           quantity INTEGER NOT NULL, revenue_krw INTEGER NOT NULL,
           cost_krw INTEGER NOT NULL, fee_krw INTEGER NOT NULL, shipping_krw INTEGER NOT NULL,
           status TEXT NOT NULL DEFAULT 'completed'
        );
        CREATE TABLE IF NOT EXISTS ads(
           date TEXT NOT NULL, sku TEXT NOT NULL, impressions INTEGER NOT NULL,
           clicks INTEGER NOT NULL, ad_orders INTEGER NOT NULL,
           attributed_revenue_krw INTEGER NOT NULL, spend_krw INTEGER NOT NULL,
           PRIMARY KEY(date, sku)
        );
        CREATE TABLE IF NOT EXISTS ai_usage(
           id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
           model TEXT NOT NULL, input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
           estimated_usd REAL
        );
        CREATE TABLE IF NOT EXISTS events(
           id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
           category TEXT NOT NULL, message TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS transmissions(
           proposal_id INTEGER PRIMARY KEY, state TEXT NOT NULL,
           external_response_json TEXT, updated_at TEXT NOT NULL
        );
        ''')

def rows(query, params=()):
    init()
    with connect() as db: return [dict(r) for r in db.execute(query,params).fetchall()]

def log(category, message):
    init()
    with connect() as db: db.execute('INSERT INTO events(created_at,category,message) VALUES(?,?,?)',(now(),category,message[:500]))

def upsert_catalog(product):
    init()
    keys=('sku','name','category','supplier_cost_krw','shipping_cost_krw','sale_price_krw','stock','fee_rate','description','ownerclan_key')
    values=[product.get(k, '' if k in ('description','ownerclan_key') else .11 if k=='fee_rate' else None) for k in keys]
    if not product.get('sku') or not product.get('name') or not product.get('category'):raise ValueError('SKU, name and category required')
    for k in ('supplier_cost_krw','shipping_cost_krw','sale_price_krw','stock'):
        if type(product.get(k)) is not int or product[k]<0:raise ValueError('Invalid '+k)
    if product['sale_price_krw']<=0:raise ValueError('Price must be positive')
    if not 0<=float(product.get('fee_rate',.11))<1:raise ValueError('Invalid fee_rate')
    with connect() as db:
        db.execute('''INSERT INTO catalog(sku,name,category,supplier_cost_krw,shipping_cost_krw,sale_price_krw,stock,fee_rate,description,ownerclan_key,updated_at)
         VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(sku) DO UPDATE SET
          name=excluded.name,category=excluded.category,supplier_cost_krw=excluded.supplier_cost_krw,
          shipping_cost_krw=excluded.shipping_cost_krw,sale_price_krw=excluded.sale_price_krw,
          stock=excluded.stock,fee_rate=excluded.fee_rate,description=excluded.description,
          ownerclan_key=excluded.ownerclan_key,updated_at=excluded.updated_at''',(*values,now()))

def create_proposal(sku,kind,title,payload):
    init()
    if kind not in ('product','ad'):raise ValueError('Unsupported proposal kind')
    with connect() as db:
        match=db.execute("SELECT id FROM proposals WHERE sku=? AND kind=? AND status IN ('pending','approved','publishing')",(sku,kind)).fetchone()
        if match:return int(match['id']),False
        cur=db.execute('INSERT INTO proposals(sku,kind,title,payload_json,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',
          (sku,kind,title,json.dumps(payload,ensure_ascii=False),'pending',now(),now()))
        return cur.lastrowid,True

def change_proposal(pid,from_status,to_status):
    init()
    with connect() as db:
        cur=db.execute('UPDATE proposals SET status=?,updated_at=? WHERE id=? AND status=?',(to_status,now(),pid,from_status))
        return cur.rowcount==1

def record_ai(model,usage,prices=None):
    prices=prices or {}; inp=int(getattr(usage,'input_tokens',0) or 0);out=int(getattr(usage,'output_tokens',0) or 0)
    a=prices.get('input_per_million');b=prices.get('output_per_million')
    cost=(inp*a+out*b)/1_000_000 if a is not None and b is not None else None
    with connect() as db:db.execute('INSERT INTO ai_usage(created_at,model,input_tokens,output_tokens,estimated_usd) VALUES(?,?,?,?,?)',(now(),model,inp,out,cost))
    return cost
