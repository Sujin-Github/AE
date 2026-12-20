"""Command-line control panel. `python agent.py --help`"""
import argparse,json,sys,os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).with_name('.env'))
from app import db,demo,importer,workflow,metrics

def display(v):print(json.dumps(v,ensure_ascii=False,indent=2,default=str))

def main():
    p=argparse.ArgumentParser(description='Coupang + Ownerclan + ChatGPT AI Agent (local, safe by default)')
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('init');sub.add_parser('demo');sub.add_parser('run-once');sub.add_parser('report');sub.add_parser('ai-check')
    a=sub.add_parser('clear-demo');a.add_argument('--confirm',default='')
    a=sub.add_parser('import');a.add_argument('type',choices=['catalog','sales','ads']);a.add_argument('file')
    a=sub.add_parser('propose');a.add_argument('kind',choices=['product','ad']);a.add_argument('sku')
    a=sub.add_parser('refresh-ai');a.add_argument('id',type=int)
    a=sub.add_parser('approve');a.add_argument('id',type=int)
    a=sub.add_parser('export');a.add_argument('id',type=int)
    a=sub.add_parser('api-check');a.add_argument('service',choices=['coupang','ownerclan']);a.add_argument('--key',default='');a.add_argument('--production',action='store_true')
    a=sub.add_parser('publish-product');a.add_argument('id',type=int);a.add_argument('json_file');a.add_argument('--live',action='store_true');a.add_argument('--confirm',default='')
    args=p.parse_args();db.init()
    if args.command=='init':print('Database ready. Use demo for fake sample data, or import your own CSV.')
    elif args.command=='demo':print('Demo data created' if demo.seed() else 'Demo data already present')
    elif args.command=='clear-demo':
        if args.confirm!='REMOVE_DEMO':raise ValueError('Use --confirm REMOVE_DEMO')
        demo.remove();print('Removed fake demo catalog/sales/ads/proposals')
    elif args.command=='run-once':display(workflow.run_once())
    elif args.command=='ai-check':
        from app import llm
        display(llm.check_connection())
    elif args.command=='report':display(metrics.aggregate(db.rows('SELECT * FROM sales'),db.rows('SELECT * FROM ads')))
    elif args.command=='import':
        content=Path(args.file).read_bytes()
        fn={'catalog':importer.import_catalog,'sales':importer.import_sales,'ads':importer.import_ads}[args.type]
        print(f'Imported {fn(content)} rows')
    elif args.command=='propose':
        fn=workflow.propose_product if args.kind=='product' else workflow.propose_ad
        display(dict(zip(['id','is_new'],fn(args.sku))))
    elif args.command=='refresh-ai':display(workflow.regenerate_pending(args.id))
    elif args.command=='approve':workflow.approve(args.id);print('Approved; no live action has run')
    elif args.command=='export':print(workflow.export_proposal(args.id))
    elif args.command=='api-check':
        if args.service=='coupang':
            from app.coupang import Client
            result=Client().list_products(limit=3)
            # Do not print personal information / whole product content by default.
            print('Coupang product GET succeeded. Top-level response keys:',list(result.keys()) if isinstance(result,dict) else type(result).__name__)
        else:
            if not args.key:raise ValueError('Ownerclan requires --key ITEM_KEY')
            from app.ownerclan import Client
            result=Client(production=args.production).get_item(args.key)
            display({'name':result.get('name'),'options_count':len(result.get('options') or []),'environment':'production' if args.production else 'sandbox'})
    elif args.command=='publish-product':
        if not args.live or args.confirm!='PUBLISH':
            print('DRY RUN: no request sent. Requires --live --confirm PUBLISH and ENABLE_LIVE_WRITES=YES')
            return
        full=json.loads(Path(args.json_file).read_text(encoding='utf-8'))
        result=workflow.publish_product(args.id,full,args.live,args.confirm)
        display({'status':'Coupang API response received; confirm seller listing/approval in Wing',
                 'response_keys':list(result) if isinstance(result,dict) else []})

if __name__=='__main__':
    try:main()
    except (ValueError,RuntimeError,OSError,KeyError,TypeError) as e:
        print('ERROR:',e,file=sys.stderr);sys.exit(1)
