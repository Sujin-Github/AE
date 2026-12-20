"""Streamlit presentation of 100->10 shortlist without bulk publishing."""
import pandas as pd
import streamlit as st
import json, hashlib
from . import top10, db, llm


def render():
    st.markdown('### 🎯 100개 후보 → 상위 10개 선정')
    st.caption('최대 100개를 로컬에서 검토 → 1차 필터링 → 상위 20개만 POSTECH AI 한 번 호출 → 상위 10개 선정')
    c1,c2,c3=st.columns(3)
    c1.metric('최대 후보', '100개')
    c2.metric('AI 평가 대상', '20개 이하')
    c3.metric('최종 등록 후보', '10개 이하')
    source=st.radio('후보 데이터', ['CSV 업로드', '기존 로컬 카탈로그'],horizontal=True)
    products=[]
    if source=='CSV 업로드':
        uploaded=st.file_uploader('오너클랜 상품 후보 CSV (최대 100개)',type=['csv'],key='top10_catalog')
        if uploaded is not None:
            try:
                products=top10.parse_catalog_csv(uploaded.getvalue())
                st.success(f'후보 {len(products)}개를 읽었습니다. 쿠팡에는 등록되지 않았습니다.')
            except (ValueError,UnicodeDecodeError) as exc:
                st.error(str(exc))
        st.caption('CSV 형식은 기존 API·데이터 탭의 카탈로그 형식과 동일합니다. 상품명·원가·판매가·재고·수수료율이 필요합니다.')
    else:
        products=[x for x in db.rows('SELECT * FROM catalog ORDER BY sku') if not str(x['sku']).startswith('DEMO-')]
        if len(products)>100:
            st.warning('실제 상품 후보가 100개를 초과했습니다. 먼저 100개를 CSV로 선정해서 올려주세요.')
            products=[]
        else:st.info(f'로컬 카탈로그에서 조회된 실제 상품 후보 {len(products)}개')
    # Preserve the last result only for the exact candidate set that was ranked.
    dataset_fp=hashlib.sha256(json.dumps(products,ensure_ascii=False,sort_keys=True,default=str).encode('utf-8')).hexdigest()
    use_ai=st.checkbox('POSTECH AI로 재순위 지정 (실제 API 1회 호출)',value=llm.is_configured(),disabled=not llm.is_configured())
    if st.button('🔍 후보 평가하고 상위 10개 선정',type='primary',disabled=not bool(products)):
        try:
            outcome=top10.shortlist(products,use_ai=use_ai)
            st.session_state['top10_result']=outcome
            st.session_state['top10_source_fingerprint']=dataset_fp
        except (ValueError,RuntimeError) as exc:
            st.error(str(exc))
    res=st.session_state.get('top10_result')
    if not res:return
    if st.session_state.get('top10_source_fingerprint')!=dataset_fp:
        st.info('후보 목록이 변경되었습니다. 안전을 위해 다시 순위를 평가해 주세요.')
        return
    st.divider()
    st.markdown('#### 최종 선정 결과')
    a,b,c,d=st.columns(4)
    a.metric('검토 후보',res['candidates'])
    b.metric('기준 통과',res['eligible'])
    c.metric('최종 선정',len(res['selected']))
    d.metric('AI 실제 호출 횟수',res['ai_calls'])
    st.caption(f'선정 방식: {res["method"]} · AI에 전달한 후보: {res["ai_input_count"]}개')
    if res.get('warning'):st.info(res['warning'])
    if not res['selected']:
        st.warning('기준을 통과한 상품이 없습니다. 원가·판매가·배송비·재고를 다시 확인하세요.')
        return
    show=[]
    for rank,p in enumerate(res['selected'],1):
        show.append({'순위':rank,'SKU':p['sku'],'상품명':p['name'],'판매가(원)':p['sale_price_krw'],
                     '단위 기여이익(원)':p['unit_profit_krw'],'마진율(%)':round(p['margin_rate']*100,1),
                     '재고':p['stock'],'근거':p.get('ai_reason') or p['reason']})
    st.dataframe(pd.DataFrame(show),hide_index=True,use_container_width=True)
    st.caption('판매 가능성 순위는 관측된 판매량 예측이 아니라 입력된 가격·마진·재고 및 AI 정성 평가에 따른 우선 검토 순위입니다.')
    st.download_button('⬇ 상위 10개 우선순위 CSV 다운로드',top10.to_csv(res['selected']),
                       file_name='TOP10_Priority_List.csv',mime='text/csv')
    st.markdown('#### 등록 준비')
    st.write('이 단계에서는 **상위 10개만 로컬 카탈로그에 저장**합니다. 쿠팡 상품 등록이나 광고 집행은 발생하지 않습니다.')
    confirm=st.checkbox('선정된 상품만 로컬 카탈로그에 저장하는 것에 동의합니다',value=False,key='top10_confirm')
    if st.button('✅ 상위 10개만 등록 준비 목록에 저장',disabled=not confirm):
        try:
            count=top10.save_selected(res['selected'])
            st.success(f'{count}개만 로컬 카탈로그에 저장했습니다. 쿠팡 업로드 0건. 이후 상품 에이전트에서 1개씩 검토하세요.')
        except (ValueError,TypeError,KeyError,RuntimeError) as exc:
            st.error(str(exc))
    if res['alternates']:
        with st.expander('후보 11~20위 대체 상품'):
            st.dataframe(pd.DataFrame([{'SKU':p['sku'],'상품':p['name'],'점수':p['rule_score'],'단위 기여이익':p['unit_profit_krw']} for p in res['alternates']]),hide_index=True,use_container_width=True)
    if res['rejected']:
        with st.expander(f'필터에서 제외된 상품 {len(res["rejected"])}개'):
            st.dataframe(pd.DataFrame(res['rejected']),hide_index=True,use_container_width=True)
