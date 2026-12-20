"""모의 테스트: python -m unittest -v test_single_json.py (외부 API 호출 없음)."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import make_content as mc
import coupang_upload as cu

def seed():
    seller={k:"TEST" for k in ("vendorId","vendorUserId","sellerProductName","deliveryCompanyCode","returnCenterCode",
                               "returnChargeName","companyContactNumber","returnZipCode","returnAddress","returnAddressDetail")}
    seller.update({"saleStartedAt":"2026-01-01T00:00:00","saleEndedAt":"2099-01-01T23:59:59",
                   "deliveryMethod":"SEQUENCIAL","deliveryChargeType":"FREE","deliveryCharge":0,
                   "freeShipOverAmount":0,"deliveryChargeOnReturn":3000,"returnCharge":3000,
                   "remoteAreaDeliverable":"N","unionDeliveryType":"NOT_UNION_DELIVERY","outboundShippingPlaceCode":"123"})
    return {"format_version":1,"settings":{"pricing":{"fee_rate":.1,"target_margin_rate":.2},
            "seller":seller,"inventory_cap":100,"categories":{},
            "products":{"WTEST":{"import_classification_verified":True}}},
            "ready":{},"review":{},"uploads":{},"cache":{},"progress":{"remaining":[]}}

def source(certs=None):
    return {"key":"WTEST","name":"바구니","pricePolicy":"free","shippingFee":3000,"shippingType":"inAdvance",
            "taxFree":False,"adultOnly":False,"content":"안내","metadata":{"coupangCategoryCode":"64556",
            "certificateInformation":certs or []},"options":[{"price":3350,"quantity":9,"optionAttributes":[]}]}

def meta():
    return {"attributes":[{"attributeTypeName":"수량","required":"MANDATORY"}],
            "certifications":[{"certificationType":"NOT_REQUIRED"}],
            "noticeCategories":[{"noticeCategoryName":"기타재화","noticeCategoryDetails":[{"noticeCategoryDetailName":"품명 및 모델명"}]}]}

class Tests(unittest.TestCase):
    def test_price(self):
        p,d=mc.static_price(3350,3000,seed()["settings"])
        self.assertEqual(p,9900);self.assertEqual(d["estimated_profit"],2560)

    def test_price_15(self):
        data=seed();data["settings"]["pricing"]["target_margin_rate"]=.15
        self.assertEqual(mc.static_price(3350,3000,data["settings"])[0],8900)

    def test_store_round_trip(self):
        with tempfile.TemporaryDirectory(dir="/mnt/data") as tmp:
            path=Path(tmp)/"products.json"
            mc.save_store(path,seed())
            self.assertEqual(mc.load_store(path),seed())
            self.assertEqual([p.name for p in Path(tmp).iterdir()],["products.json"])

    def test_lock_cleanup(self):
        with tempfile.TemporaryDirectory(dir="/mnt/data") as tmp:
            path=Path(tmp)/"products.json"
            with mc.store_lock(path):
                with self.assertRaises(RuntimeError):
                    with mc.store_lock(path): pass
            self.assertFalse(Path(str(path)+".lock").exists())

    def test_quantity_from_metadata(self):
        attrs,errors=mc.attributes_for([],meta(),{},1)
        self.assertEqual(attrs,[{"attributeTypeName":"수량","attributeValueName":"1개"}])
        self.assertEqual(errors,[])

    def test_no_invented_attribute_without_metadata(self):
        attrs,errors=mc.attributes_for([],{}, {},1)
        self.assertFalse(attrs);self.assertTrue(errors)

    def test_source_option_value_preserved(self):
        attrs,errors=mc.attributes_for([{"name":"색상","value":"피치"}],
            {"attributes":[{"attributeTypeName":"색상"}]}, {},1)
        self.assertEqual(attrs[0]["attributeValueName"],"피치")

    def build(self,certs):
        data=seed()
        with patch.object(mc,"fetch_owner",return_value=source(certs)), \
             patch.object(mc,"category_meta",return_value=(meta(),"mock")), \
             patch.object(mc,"source_content",return_value=("https://example.com/m.jpg","<p>원본</p>",
                {"representative_url_confirmed":True,"detail_tag_confirmed":True,"detail_image_urls":[],"facts":{}})), \
             patch.object(mc,"image_error",return_value=None),patch.dict(os.environ,{"COUPANG_VENDOR_ID":"TEST"}):
            return mc.build_record(Mock(),"WTEST",data)

    def test_local_certification_not_required(self):
        record=self.build([{"certificateType":"14"}])
        self.assertEqual(record["payload"]["items"][0]["certifications"][0]["certificationType"],"NOT_REQUIRED")
        self.assertTrue(any("인증정보" in r for r in record["reasons"]))

    def test_verified_non_required_can_be_ready(self):
        record=self.build([])
        self.assertEqual(record["reasons"],[])
        self.assertEqual(record["payload"]["items"][0]["salePrice"],9900)

    def test_no_ai_default(self):
        session=Mock()
        self.assertEqual(mc.keywords(session,source(),seed(),False),[])
        session.request.assert_not_called()

    def test_departure_default(self):
        self.assertEqual(mc.departure_days(source(),{}),2)

    def test_departure_range(self):
        item=source();item["content"]="3~5일 내 출고"
        self.assertEqual(mc.departure_days(item,{}),5)

    def test_response_warning(self):
        result=cu.outcome_of({"code":"SUCCESS","data":123,"errorItems":[{"message":"확인"}]})
        self.assertEqual(result["status"],"created_with_warnings")

    def test_post_timeout_never_repeats(self):
        data=seed();record=self.build([])
        data["ready"]["WTEST"]=record
        with tempfile.TemporaryDirectory(dir="/mnt/data") as tmp:
            path=Path(tmp)/"products.json";mc.save_store(path,data)
            with patch.object(cu,"check_source"),patch.dict(os.environ,{
                    "COUPANG_ACCESS_KEY":"test-access","COUPANG_SECRET_KEY":"test-secret","COUPANG_VENDOR_ID":"TEST"}), \
                 patch.object(cu.requests,"post",side_effect=cu.requests.Timeout()) as post:
                a=cu.submit_one(path,data,record,True,False)
                b=cu.submit_one(path,data,record,True,False)
                self.assertEqual(a["status"],"unknown");self.assertEqual(b["status"],"skipped")
                self.assertEqual(post.call_count,1)
            self.assertEqual(mc.load_store(path)["uploads"]["TEST:WTEST"]["status"],"unknown")

    def test_pause_preserves_one_json(self):
        data=seed()
        with tempfile.TemporaryDirectory(dir="/mnt/data") as tmp:
            root=Path(tmp);path=root/"products.json";mc.save_store(path,data)
            (root/"candidate_code_1.txt").write_text("WONE\nWTWO\n",encoding="utf-8")
            def build(session,code,data,use_ai):
                if code=="WTWO":raise mc.PauseLLM("quota")
                return {"code":code,"payload":{},"reasons":[]}
            with patch.object(mc,"ROOT",root),patch.object(mc,"build_record",side_effect=build), \
                 patch("sys.argv",["make_content.py","--store",str(path),"--category","1"]):
                self.assertEqual(mc.main(),2)
            saved=mc.load_store(path)
            self.assertIn("WONE",saved["ready"])
            self.assertEqual(saved["progress"]["remaining"],["WTWO"])
            self.assertFalse(Path(str(path)+".lock").exists())

if __name__=="__main__":unittest.main()
