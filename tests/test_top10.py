import io
import csv
import unittest
from unittest.mock import patch
from app import top10


def make(n=100):
    return [{'sku':f'SKU-{i:03d}','name':f'상품 {i}','category':'생활소품',
             'sale_price_krw':12000+i*30,'supplier_cost_krw':4000,
             'shipping_cost_krw':1500,'stock':15+i,'fee_rate':.11,
             'description':'', 'ownerclan_key':f'KEY{i}'} for i in range(n)]


class TestTop10(unittest.TestCase):
    def test_limit_no_100_upload(self):
        x=top10.shortlist(make(),use_ai=False)
        self.assertEqual(x['candidates'],100)
        self.assertEqual(len(x['selected']),10)
        self.assertEqual(x['ai_calls'],0)
        self.assertEqual(x['ai_input_count'],0)
    def test_deterministic_order(self):
        a=top10.shortlist(make(),use_ai=False)
        b=top10.shortlist(list(reversed(make())),use_ai=False)
        self.assertEqual([x['sku'] for x in a['selected']], [x['sku'] for x in b['selected']])
    def test_reject_outofstock(self):
        x=make(3);x[0]['stock']=0
        r=top10.shortlist(x,use_ai=False)
        self.assertEqual(len(r['rejected']),1)
    def test_incomplete(self):
        self.assertEqual(len(top10.shortlist(make(5),use_ai=False)['selected']),5)
    def test_csv_limit(self):
        buf=io.StringIO(); columns=list(make(1)[0].keys());w=csv.DictWriter(buf,fieldnames=columns);w.writeheader();w.writerows(make(101))
        with self.assertRaises(ValueError): top10.parse_catalog_csv(buf.getvalue())
    def test_csv_duplicate(self):
        buf=io.StringIO(); columns=list(make(1)[0].keys());w=csv.DictWriter(buf,fieldnames=columns);w.writeheader();w.writerows(make(1)*2)
        with self.assertRaises(ValueError): top10.parse_catalog_csv(buf.getvalue())
    def test_ai_called_once_and_returns_top10(self):
        pick=[x['sku'] for x in reversed(make(100)[-10:])]
        fake={'choices':[{'message':{'content':__import__('json').dumps({'ranking':[{'sku':s,'reason':'판매 후보'} for s in pick]})}}], 'usage':{'prompt_tokens':200,'completion_tokens':100}}
        with patch.object(top10.llm,'is_configured',return_value=True),\
             patch.object(top10.llm,'provider',return_value='POSTECH'),\
             patch.object(top10.llm,'_postech_chat',return_value=(fake['choices'][0]['message']['content'],'gpt',fake)) as api,\
             patch.object(top10.llm,'_record_postech') as usage:
            out=top10.shortlist(make(),use_ai=True)
            self.assertEqual(out['ai_calls'],1)
            self.assertEqual(out['ai_input_count'],20)
            self.assertEqual(len(out['selected']),10)
            self.assertEqual(out['method'],'POSTECH_AI')
            api.assert_called_once();usage.assert_called_once()
    def test_ai_bad_result_fallback(self):
        with patch.object(top10.llm,'is_configured',return_value=True),patch.object(top10.llm,'provider',return_value='POSTECH'),\
             patch.object(top10.llm,'_postech_chat',side_effect=RuntimeError('fail')):
            out=top10.shortlist(make(),use_ai=True)
            self.assertEqual(out['method'],'RULES_FALLBACK')
            self.assertEqual(len(out['selected']),10)
    def test_save_selected_only_10(self):
        with patch.object(top10.db,'upsert_catalog') as upsert,patch.object(top10.db,'log'):
            top10.save_selected(make(10))
            self.assertEqual(upsert.call_count,10)
            with self.assertRaises(ValueError):top10.save_selected(make(11))
            self.assertEqual(upsert.call_count,10)

if __name__=='__main__':unittest.main()
