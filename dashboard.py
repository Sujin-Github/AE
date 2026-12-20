"""Local-first seller cockpit. Safe data visualization and human-approved actions."""
from pathlib import Path
import os, json, datetime, html
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv

ROOT=Path(__file__).parent
load_dotenv(ROOT/'.env')
from app import db,workflow,metrics,importer,demo,insights,llm

st.set_page_config(page_title='AI Commerce | Seller Command Center',page_icon='📊',layout='wide',initial_sidebar_state='expanded')
db.init()

NAVY='#152842'; BLUE='#3C68E8'; TEAL='#0D9488'; LIGHT='#EFF5FF'; MUTED='#66748A'; RED='#D75151'

st.markdown('''<style>
:root {--primary-color:#3462EA;}
html, body {font-family: "Pretendard", "Malgun Gothic", "Noto Sans KR",sans-serif;}
.main .block-container, .block-container {max-width:1450px;padding-top:1.55rem;padding-bottom:3rem;}
[data-testid="stSidebar"] {background:#f7f9fd;border-right:1px solid #e3eaf3;}
[data-testid="stSidebar"] h2,[data-testid="stSidebar"] h3 {color:#142741;}
[data-testid="stMetric"] {border:1px solid #e5eaf2;background:#ffffff;border-radius:17px;padding:17px 18px;box-shadow:0 4px 19px rgba(20,40,65,.045);min-height:116px;}
[data-testid="stMetricLabel"] {color:#64748b;font-size:.86rem;}
[data-testid="stMetricValue"] {font-size:clamp(1.3rem,2.1vw,1.9rem);color:#152842;font-weight:760;}
[data-testid="stMetricDelta"] {font-size:.77rem;}
[data-baseweb="tab-list"] {gap:6px;border-bottom:1px solid #e3eaf3;}
button[data-baseweb="tab"] {border-radius:8px 8px 0 0;padding:9px 13px;font-weight:600;}
[data-testid="stDownloadButton"] button {border-radius:11px;border-color:#adbeed;}
[data-testid="stAlert"]{border-radius:13px;}
.hero {background:linear-gradient(112deg,#0E223B 0%,#1F3E64 67%,#284E89 100%);color:white;border-radius:23px;padding:30px 35px;margin:0 0 18px;box-shadow:0 11px 33px rgba(15,35,61,.13);}
.hero .eyebrow {color:#87B5FB;font-size:12px;letter-spacing:2px;font-weight:800;text-transform:uppercase;}
.hero h1 {font-size:clamp(1.6rem,2.8vw,2.4rem);font-weight:780;line-height:1.26;color:#ffffff;margin:12px 0 7px;letter-spacing:-.7px;}
.hero p {color:#D8E6FA;font-size:.96rem;margin:0;line-height:1.65;}
.hero .herobadges {display:flex;flex-wrap:wrap;gap:8px;margin-top:18px;}
.hero .chip {padding:6px 12px;border:1px solid #7790b566;background:#f7fbff17;border-radius:30px;color:#ECF4FF;font-size:12px;}
.section-head {font-size:1.14rem;font-weight:760;color:#152842;margin:20px 0 3px;}
.section-caption {font-size:.85rem;color:#718096;margin:0 0 12px;}
.mini-panel {border:1px solid #e5eaf2;background:#fff;border-radius:15px;padding:16px 19px;margin:8px 0;}
.mini-panel strong {display:block;color:#182D46;font-size:1rem;margin:3px 0;}
.mini-panel p {margin:0;color:#6b7280;font-size:.86rem;}
.light-banner {border:1px solid #dfe8ff;background:#f5f8ff;padding:14px 19px;border-radius:14px;margin:5px 0 17px;color:#304e76;font-size:.9rem;}
.action-card {padding:14px 17px;border-radius:14px;border:1px solid #e1e9f4;background:#fff;margin:7px 0;}
.action-card .label {color:#3C68E8;letter-spacing:.02em;font-size:11px;font-weight:800;}
.action-card .title {font-weight:730;color:#1c324b;font-size:16px;margin:5px 0;}
.action-card .meta {font-size:13px;color:#65758a;line-height:1.55;}
.kicker {font-size:11px;color:#A9C6FD;letter-spacing:.1em;}
.stProgress>div>div>div>div {background-color:#406bea;}
@media (max-width: 760px){.hero{padding:21px 20px;}.hero h1{font-size:1.55rem}}
</style>''',unsafe_allow_html=True)

catalog_all=db.rows('SELECT * FROM catalog ORDER BY sku')
sales_all=db.rows('SELECT * FROM sales ORDER BY sold_date')
ads_all=db.rows('SELECT * FROM ads ORDER BY date')
proposals_all=db.rows('SELECT * FROM proposals ORDER BY id DESC')

has_demo=any(insights.is_demo(x) for x in catalog_all+sales_all+ads_all)
has_real=any(not insights.is_demo(x) for x in catalog_all+sales_all+ads_all)
options=[]
if has_real:options.append('실제 입력 자료')
if has_demo:options.append('시연 데이터 (가상)')
if not options:options=['실제 입력 자료']

with st.sidebar:
    st.markdown('<div style="font-size:22px;font-weight:830;letter-spacing:-.5px;color:#182B4A;margin:5px 0">◈ AI Commerce</div>',unsafe_allow_html=True)
    st.caption('SELLER INTELLIGENCE · v3.0')
    st.divider()
    mode_label=st.radio('📂 데이터 출처',options,help='가상 시연 데이터와 실제 CSV/DB 데이터는 절대 합산하지 않습니다.')
    mode='demo' if mode_label.startswith('시연') else 'real'
    period=st.selectbox('📅 분석 기간',['최근 7일','최근 14일','최근 30일','최근 60일','전체 기간'],index=2)
    st.divider()
    st.markdown('**🔌 시스템 상태**')
    st.caption('● POSTECH GenAI 키 설정됨 · 실연결 미검증' if llm.provider()=='POSTECH'
               else '● OpenAI API 키 설정됨 · 실연결 미검증' if llm.provider()=='OPENAI'
               else '○ 생성형 AI 키 대기 · 템플릿 모드')
    st.caption(('● Coupang 키 설정됨 · 접속 성공 미검증' if os.getenv('COUPANG_ACCESS_KEY') else '○ Coupang 미설정'))
    st.caption(('● Ownerclan 인증 설정됨 · 미검증' if os.getenv('OWNERCLAN_JWT_TOKEN') or (os.getenv('OWNERCLAN_USERNAME') and os.getenv('OWNERCLAN_PASSWORD')) else '○ Ownerclan 미설정'))
    st.caption('● 게시 잠금 해제됨 · 주의' if os.getenv('ENABLE_LIVE_WRITES')=='YES' else '● 실제 상품 게시 차단됨')
    if mode=='demo':st.warning('가상 시연 모드입니다. 아래 성과는 실제 매출이 아닙니다.',icon='⚠️')
    st.divider()
    with st.expander('🧪 데이터·테스트 관리'):
        if st.button('시연 데이터 넣기',use_container_width=True):
            st.success('시연 데이터 생성됨' if demo.seed() else '이미 생성되어 있음');st.rerun()
        if st.button('시연 데이터 삭제',use_container_width=True):
            demo.remove();st.rerun()
    st.caption('🔒 로컬 PC에서만 실행 · 고객 개인정보 업로드 금지')

products,sales_cohort,ads_cohort=insights.split_sources(catalog_all,sales_all,ads_all,mode)
start,end=insights.selected_range(period)
sales,ads=insights.filter_period(sales_cohort,ads_cohort,start,end)
summary=metrics.aggregate(sales,ads)
previous_sales,previous_ads=insights.previous_period(sales_cohort,ads_cohort,start,end)
previous_summary=metrics.aggregate(previous_sales,previous_ads)
all_time_goal=insights.goal_status(sales_cohort)
product_perf=insights.product_table(products,sales,ads)
recommendations=insights.action_queue(product_perf)
daily=insights.daily_table(sales,ads,start,end)
current_proposals=[x for x in proposals_all if (str(x['sku']).startswith('DEMO-') == (mode=='demo'))]
review_pending=len([p for p in current_proposals if p['status']=='pending'])
review_approved=len([p for p in current_proposals if p['status']=='approved'])

def won(n):return f'{n:,.0f}원'
def delta_pct(current,prior):
    if start is None or prior in (None,0):return None
    return f'{(current/prior-1)*100:+.1f}% 이전 동기간'

def panel(title,body,sub=''):
    st.markdown(f'<div class="mini-panel"><strong>{html.escape(str(title))}</strong><p>{html.escape(str(body))}</p>{("<p>"+html.escape(str(sub))+"</p>") if sub else ""}</div>',unsafe_allow_html=True)

def pretty_product(x):
    return {'상품':x['name'],'SKU':x['sku'],'판매':x['units'],'매출(원)':x['revenue_krw'],
        '광고비(원)':x['spend_krw'],'기여이익(원)':x['profit_krw'],
        '기록 ROAS':f'{x["roas"]*100:,.0f}%' if x['roas'] is not None else '—',
        '재고':x['stock'] if x['stock'] is not None else '미확인'}

mode_text='DEMO / 시연 데이터' if mode=='demo' else 'LOCAL DATA / 실제 입력 자료'
locked='실게시 차단' if os.getenv('ENABLE_LIVE_WRITES')!='YES' else '실게시 잠금 해제'
st.markdown(f'''<div class="hero"><div class="eyebrow">POSTECH PROJECT  ·  AI-POWERED COMMERCE</div>
<h1>AI Commerce Command Center</h1><p>상품 선정부터 광고 전략·수익 분석까지, 100건 판매 목표를 관리하는 의사결정 대시보드</p>
<div class="herobadges"><span class="chip">◈ {html.escape(mode_text)}</span><span class="chip">◎ {html.escape(period)}</span>
<span class="chip">⬡ {html.escape(locked)}</span><span class="chip">목표 2026.12.15</span></div></div>''',unsafe_allow_html=True)
if mode=='demo':
    st.warning('**시연 화면** · 모든 상품/판매/광고 수치는 가상 데이터입니다. 교수님께 발표할 때 실제 실적으로 설명하지 마세요.',icon='⚠️')
else:
    st.info('실제 입력 자료는 로컬 CSV/DB 기준입니다. Coupang·Ownerclan 실시간 API 동기화 또는 계정 정산 검증을 의미하지 않습니다.',icon='ℹ️')

(t1,tins,t2,t3,t4,t5,t6,t7,top10_tab)=st.tabs(['🏠 경영 대시보드','🧠 전략·시뮬레이션','📦 상품 에이전트','📣 광고 에이전트','📮 주문 검토','🔌 API·데이터','🗂 승인·이력','📸 인스타그램','🎯 TOP10 상품 선정'])

with t1:
    st.markdown('<div class="section-head">01 / Executive Performance</div>',unsafe_allow_html=True)
    st.caption(f'목표 달성률은 전체 누적 판매 기준 · 매출과 비용은 {period} 기준 · 취소/반품 제외')
    c1,c2,c3,c4,c5=st.columns(5)
    c1.metric('누적 판매 / 목표',f'{all_time_goal["units"]:,} / 100',help='실제 주문 건수가 아닌 완료 판매 수량의 합계')
    c2.metric('매출',won(summary['revenue_krw']),delta=delta_pct(summary['revenue_krw'],previous_summary['revenue_krw']))
    c3.metric('기여이익',won(summary['contribution_profit_krw']),delta=delta_pct(summary['contribution_profit_krw'],previous_summary['contribution_profit_krw']))
    c4.metric('광고비',won(summary['ad_spend_krw']))
    c5.metric('광고 ROAS',f'{summary["roas"]*100:,.0f}%' if summary['roas'] is not None else '—',help='광고 귀속 매출 ÷ 광고비. 귀속 기준은 입력 자료에 따릅니다.')
    st.progress(min(1.,all_time_goal['units']/100))
    st.caption(f'🎯 목표까지 **{all_time_goal["remaining"]}개** · 마감일까지 **{all_time_goal["days_left"]}일** · 필요 일일 판매 **{all_time_goal["required_per_day"]}개** · 최근 7일 일평균 **{all_time_goal["recent_daily_pace"]:.1f}개**')
    if all_time_goal['days_left']>0 and sales_cohort:
        if all_time_goal['likely_to_hit']:
            st.success('현재 7일 판매 속도가 유지된다면 목표를 달성할 가능성이 있습니다. 재고와 마진을 함께 확인하세요.')
        else:
            st.warning('현재 7일 판매 속도가 목표 달성에 필요한 속도보다 낮습니다. 상품·광고 개선 액션을 검토하세요.')
    left,right=st.columns([1.37,1],gap='large')
    with left:
        st.markdown('<div class="section-head">판매 추이 & 목표 트래킹</div>',unsafe_allow_html=True)
        if daily:
            dates=[d['date'] for d in daily]
            already=sum(s['quantity'] for s in sales_cohort if s['status']=='completed' and start and s.get('sold_date','')[:10]<start.isoformat()) if start else 0
            totals=[already+d['cumulative_units_in_period'] for d in daily]
            fig=go.Figure()
            fig.add_trace(go.Scatter(x=dates,y=totals,mode='lines+markers',name='누적 판매',line=dict(color=BLUE,width=3),marker=dict(size=5),fill='tozeroy',fillcolor='rgba(60,104,232,0.07)',hovertemplate='%{x}<br>누적 %{y}개<extra></extra>'))
            fig.add_hline(y=100,line_dash='dash',line_color='#F59E0B',annotation_text='100개 목표',annotation_position='top left')
            fig.update_layout(height=315,margin=dict(l=12,r=20,t=20,b=15),paper_bgcolor='rgba(0,0,0,0)',plot_bgcolor='rgba(0,0,0,0)',font=dict(color=NAVY),legend=dict(orientation='h',y=1.13),xaxis=dict(showgrid=False),yaxis=dict(gridcolor='#E8EDF5',rangemode='tozero'))
            st.plotly_chart(fig,use_container_width=True,config={'displayModeBar':False})
        else:st.info('해당 기간에 판매/광고 기록이 없습니다. CSV를 가져오거나 시연 데이터를 넣어 보세요.')
    with right:
        st.markdown('<div class="section-head">매출 → 기여이익 구조</div>',unsafe_allow_html=True)
        parts=[summary['revenue_krw'],
               -sum(s['cost_krw'] for s in sales if s['status']=='completed'),
               -sum(s['fee_krw'] for s in sales if s['status']=='completed'),
               -sum(s['shipping_krw'] for s in sales if s['status']=='completed'),
               -summary['ad_spend_krw'],summary['contribution_profit_krw']]
        if any(parts):
            fig2=go.Figure(go.Waterfall(measure=['absolute','relative','relative','relative','relative','total'],
                x=['매출','상품원가','판매수수료','배송비','광고비','기여이익'],y=parts,
                increasing=dict(marker=dict(color='#25887F')),decreasing=dict(marker=dict(color='#E7897C')),
                totals=dict(marker=dict(color=BLUE)),connector=dict(line=dict(color='#D8E1ED'))))
            fig2.update_layout(height=315,margin=dict(l=0,r=10,t=12,b=10),paper_bgcolor='rgba(0,0,0,0)',plot_bgcolor='rgba(0,0,0,0)',showlegend=False,font=dict(color=NAVY),yaxis=dict(gridcolor='#EDF2FA',tickformat=',d'))
            st.plotly_chart(fig2,use_container_width=True,config={'displayModeBar':False})
        else:st.info('분석할 매출·비용 데이터가 없습니다.')
    st.caption('기여이익 = 매출 − 상품원가 − 수수료 − 배송비 − 광고비. **세금·환불·고정비 등은 미반영**이며 회계상 순이익이 아닙니다.')
    st.divider()
    left,right=st.columns([1.35,1],gap='large')
    with left:
        st.markdown('<div class="section-head">상위 상품 성과</div>',unsafe_allow_html=True)
        st.caption('상품별 광고비를 해당 SKU에 귀속하여 계산')
        if product_perf:
            st.dataframe(pd.DataFrame([pretty_product(x) for x in product_perf[:8]]),hide_index=True,use_container_width=True,height=min(355,65+35*len(product_perf)))
        else:st.info('상품 카탈로그가 없습니다.')
    with right:
        st.markdown('<div class="section-head">AI Agent 운영 파이프라인</div>',unsafe_allow_html=True)
        l1,l2,l3=st.columns(3)
        l1.metric('카탈로그',f'{len(products)}개')
        l2.metric('검토 대기',f'{review_pending}건')
        l3.metric('승인 완료',f'{review_approved}건')
        st.caption('코드 생성 및 승인 기록 기준 · 실제 판매 채널 게시 완료 건수와 다름')
        if not llm.is_configured():
            st.info('AI API 미연결: 자동 생성은 기본 템플릿 모드로 동작합니다.')
        else:st.success(f'{llm.provider()} API 설정됨: 실제 호출 여부는 API·데이터 탭에서 확인하세요.')
    st.divider()
    st.markdown('<div class="section-head">다음 우선 검토 액션</div>',unsafe_allow_html=True)
    for i,rec in enumerate(recommendations[:3],1):
        st.markdown(f'<div class="action-card"><div class="label">#{i:02} · {html.escape(rec["tag"])} · 규칙 기반 분석</div><div class="title">{html.escape(rec["title"])} — {html.escape(rec["product"])}</div><div class="meta">{html.escape(rec["reason"])}<br>→ {html.escape(rec["action"])}</div></div>',unsafe_allow_html=True)
    with st.expander('🛍 실제 등록 상품 스냅샷 (2026-11-22 제공 화면 기준 · 미동기화)'):
        snapshot_file=ROOT/'examples'/'registered_catalog_snapshot_20261122.json'
        if snapshot_file.exists():
            snapshot=json.loads(snapshot_file.read_text(encoding='utf-8'))
            st.caption('사용자가 제공한 쿠팡 Wing 캡처 및 링크를 수동 정리한 참고 목록입니다. 현재 판매 상태·판매가·재고는 재확인 필요. 매출·수익 KPI 계산에는 포함하지 않습니다.')
            for i,entry in enumerate(snapshot,1):
                st.markdown(f'**{i}. {html.escape(entry["name"])}** · 표시 판매가 {entry["listed_price_krw_from"]:,}원부터 · [상품 페이지]({entry["url"]})')
        else:st.info('수동 스냅샷 파일이 없습니다.')
    st.markdown('<div class="section-head">교수님 보고용 출력</div>',unsafe_allow_html=True)
    a,b=st.columns([1,1.5])
    report=insights.report_html(mode_text,period,summary,all_time_goal,product_perf,recommendations)
    with a:st.download_button('📄 성과 요약 리포트 (HTML)',report,file_name='AI_Commerce_Professor_Report.html',mime='text/html',use_container_width=True)
    with b:st.caption('HTML 파일을 열어 인쇄 → PDF 저장도 가능합니다. 데이터 출처, 집계 구간, 기여이익 정의가 자동으로 표기됩니다.')

with tins:
    st.markdown('<div class="section-head">02 / Actionable Intelligence</div>',unsafe_allow_html=True)
    st.caption('AI 모델의 추측이 아닌 입력 데이터로 계산한 규칙 기반 추천입니다. 광고 실행과 가격 수정은 자동으로 하지 않습니다.')
    subt1,subt2,subt3=st.tabs(['📍 개선 우선순위','📈 상품·광고 진단','🧮 손익 시뮬레이터'])
    with subt1:
        if not recommendations:st.info('표시할 분석 결과가 없습니다.')
        for rec in recommendations:
            st.markdown(f'<div class="action-card"><div class="label">{html.escape(rec["tag"])} · {html.escape(rec["sku"])} · 우선순위 {rec["priority"]}</div><div class="title">{html.escape(rec["title"])} — {html.escape(rec["product"])}</div><div class="meta">근거: {html.escape(rec["reason"])}<br>추천: {html.escape(rec["action"])}</div></div>',unsafe_allow_html=True)
        st.markdown('<div class="section-head">채널 자동화 준비 상태</div>',unsafe_allow_html=True)
        readiness=[('상품 등록 초안',bool(products),'카탈로그를 기반으로 생성 가능'),('광고 시안',True,'이미지 초안 생성 가능'),
                   ('AI 문안 자동 생성',llm.is_configured(),'API·데이터 탭에서 실제 호출 성공 여부 확인 필요'),
                   ('쿠팡 실제 전송',False,'허용 IP·인증·카테고리 데이터 검증 필요'),
                   ('오너클랜 실발주',False,'API 주문 스키마·중복 처리·가격 확인 미검증'),
                   ('인스타그램 자동 게시',bool(os.getenv('INSTAGRAM_ACCESS_TOKEN') and os.getenv('INSTAGRAM_USER_ID')),'Meta 권한/계정 연결 검증 필요')]
        for name,ready,note in readiness:
            st.write(('🟢' if ready else '⚪')+f' **{name}** · {note}')
    with subt2:
        if product_perf:
            pframe=pd.DataFrame([pretty_product(x) for x in product_perf]);st.dataframe(pframe,hide_index=True,use_container_width=True)
            st.download_button('⬇ 상품별 성과 CSV',insights.csv_table(pframe.to_dict('records')),file_name='product_performance.csv',mime='text/csv')
            selected=st.selectbox('상세 진단할 상품', [p['sku'] for p in product_perf],format_func=lambda x:next(f'{p["name"]} ({x})' for p in product_perf if p['sku']==x))
            one=next(p for p in product_perf if p['sku']==selected)
            n1,n2,n3,n4=st.columns(4)
            n1.metric('기간 판매',f'{one["units"]}개')
            n2.metric('기여이익',won(one['profit_krw']))
            n3.metric('광고 전 단위 이익',won(one['unit_profit_krw']) if one['unit_profit_krw'] is not None else '—')
            n4.metric('광고 CPA',won(one['cpa_krw']) if one['cpa_krw'] is not None else '—')
            st.caption('CPA는 광고비 ÷ 광고 주문 건수. 광고 매출 귀속·기간 일치 여부에 따라 해석이 달라질 수 있습니다.')
            if one['ad_orders'] and one['unit_profit_krw'] is not None:
                cvr=one['ad_orders']/one['clicks'] if one['clicks'] else 0
                st.info(f'관측 광고 전환율 {cvr:.2%} 기준 손익분기 추정 CPC: **{max(0,one["unit_profit_krw"]*cvr):,.0f}원** (추정치, 고정비·반품 제외)')
            elif one['spend_krw']:
                st.warning('전환 데이터가 없거나 단위 수익성이 확인되지 않아 손익분기 CPC를 계산할 수 없습니다.')
        else:st.info('상품 데이터가 없습니다. API·데이터 탭에서 카탈로그 CSV를 업로드해 주세요.')
    with subt3:
        st.caption('예상 판매량 및 광고 예산을 조정하여 기여이익 민감도를 확인하세요. 실제 판매 성과 예측 모델은 아닙니다.')
        current=products[0] if products else None
        if products:
            candidate=st.selectbox('기준 상품 선택',[p['sku'] for p in products],format_func=lambda x:next(p['name'] for p in products if p['sku']==x),key='simulation_sku')
            current=next(p for p in products if p['sku']==candidate)
        p1,p2,p3=st.columns(3)
        with p1:
            n_units=st.number_input('가정 판매 수량 (개)',min_value=0,value=100,step=5)
            sell=st.number_input('판매가 (원)',min_value=0,value=int(current['sale_price_krw']) if current else 9000,step=500)
        with p2:
            supply=st.number_input('상품 원가 (원)',min_value=0,value=int(current['supplier_cost_krw']) if current else 3800,step=100)
            ship=st.number_input('배송비/개 (원)',min_value=0,value=int(current['shipping_cost_krw']) if current else 1000,step=100)
        with p3:
            fee=st.number_input('판매 수수료 (%)',min_value=0.0,max_value=99.0,value=round(float(current['fee_rate'])*100,1) if current else 11.0,step=0.5)
            budget=st.number_input('총 광고 예산 (원)',min_value=0,value=30000,step=5000)
        calc=insights.scenario(n_units,sell,supply,ship,fee,budget)
        d1,d2,d3=st.columns(3)
        d1.metric('예상 단위 기여이익 (광고 전)',won(calc['unit_margin_krw']))
        d2.metric('가정 기여이익 (광고 후)',won(calc['contribution_profit_krw']))
        d3.metric('광고비 회수에 필요한 판매량',f'{calc["breakeven_units"]}개' if calc['breakeven_units'] is not None else '계산 불가')
        st.caption('시뮬레이션은 회계상 순이익·매출 전망이 아니며 가격별 수요 변화, 반품, 세금, 수수료 정산 규칙 등을 반영하지 않습니다.')

with t2:
    st.subheader('상품 후보 자동 선정 + ChatGPT 상품명/설명')
    st.caption('재고, 추정 수수료, 공급가, 배송비를 기준으로 선별합니다. 실제 카테고리 규정과 판매 가능 여부는 사람이 최종 확인해야 합니다.')
    if products:
        sh=metrics.shortlist(products)
        st.dataframe(pd.DataFrame([{'SKU':p['sku'],'상품명':p['name'],'판매가':p['sale_price_krw'],
              '예상 단위 기여이익(광고 전)':p['unit_profit_krw'],'마진':f"{p['margin_rate']:.1%}",'재고':p['stock']} for p in sh]),
              use_container_width=True,hide_index=True)
        sku=st.selectbox('상품 선택 (SKU)',[p['sku'] for p in products],key='product_sku')
        if st.button('상품 등록 초안 생성'):
            try:
                pid,new=workflow.propose_product(sku);st.success(f'초안 #{pid} '+('생성됨' if new else '기존 초안 사용'))
            except Exception as e:st.error(str(e))
    else:st.info('상품 카탈로그 CSV를 먼저 가져오세요.')
    st.divider()
    st.markdown('**중요: 실제 상품 등록에는 쿠팡의 카테고리별 필수정보가 포함된 JSON이 필요합니다.**')
    st.write('생성된 상품명/설명만으로는 등록할 수 없으며, 업로드/게시 명령은 별도 승인 및 Live 실행 잠금이 필요합니다.')
    st.code('python agent.py publish-product <승인번호> examples\\your_full_coupang_payload.json --live --confirm PUBLISH',language='bat')

with t3:
    st.subheader('광고 카피·크리에이티브 제작 에이전트')
    st.caption('광고 문안·키워드·PNG 초안과 예산 제안을 자동 생성. 확인되지 않은 광고 게시 API 대신 쿠팡 광고센터용 검토 파일을 내보냅니다.')
    if products:
        sku=st.selectbox('광고할 상품 (SKU)',[p['sku'] for p in products],key='ad_sku')
        rec=metrics.recommend_ad_action(sales,ads,sku)
        st.json(rec)
        if st.button('광고 문안 + 이미지 초안 생성'):
            try:
                pid,new=workflow.propose_ad(sku);st.success(f'광고 초안 #{pid} '+('생성됨' if new else '기존 초안 사용'))
            except Exception as e:st.error(str(e))
        path=ROOT/'exports'/f'ad_{sku}.png'
        if path.exists():st.image(str(path),caption='자동 생성 광고 시안 — 쿠팡 심사 규격 적합성 확인 필요',use_container_width=True)
    st.info('광고비를 실제로 집행하는 자동 게시 기능은 연결되지 않았습니다. 쿠팡 광고센터의 공식 승인된 연동 수단 확보 후 구현이 필요합니다.')
    st.link_button('쿠팡 광고센터 열기','https://ads.coupang.com/')

    st.divider()
    st.markdown('<div class="section-head">Creative Studio · 제작된 광고 시안 갤러리</div>',unsafe_allow_html=True)
    st.caption('이전에 제작한 광고 디자인 예시입니다. 생성형 이미지가 실제 상품 외형과 다를 수 있으며, 압축률·효과·가격 등은 게시 전 반드시 확인해야 합니다. 업로드되지 않은 **로컬 시안**입니다.')
    gallery_file=ROOT/'examples'/'creative_gallery.json'
    if gallery_file.exists():
        gallery=json.loads(gallery_file.read_text(encoding='utf8'))
        gr=st.columns(3)
        for i,entry in enumerate(gallery):
            with gr[i%3]:
                path=ROOT/entry['file']
                if path.exists():
                    st.image(str(path),caption=entry['name'],use_container_width=True)
                    st.link_button('관련 상품 페이지',entry['url'])
    else:st.info('크리에이티브 샘플을 찾을 수 없습니다.')

with t4:
    st.subheader('주문 조회 · 발주 검토 (읽기 전용/시뮬레이션)')
    st.warning('실고객 주문정보는 개인정보이므로 AI에 보내지 마세요. 이 화면은 샘플 주문으로만 기본 흐름을 시연합니다.')
    if st.button('샘플 주문 → 오너클랜 발주 검토 파일 생성'):
        try:
            from legacy.integrated import prepare
            result=prepare(ROOT/'legacy'/'sample_orders.json',ROOT/'legacy'/'sku_mapping.csv',ROOT/'data'/'order_reviews')
            st.json(result)
            st.success('검토 대상만 로컬 파일로 생성했습니다. 실제 발주 없음.')
        except Exception as exc:st.error(str(exc))
    st.caption('기존 프로토타입은 주문 상태, SKU 매핑, 수량, 주소 필수 항목을 검증하고 중복을 차단합니다.')
    st.divider()
    st.markdown('**실제 쿠팡 주문 조회 (읽기 전용)**')
    c1,c2=st.columns(2)
    with c1: start=st.date_input('시작 날짜',datetime.date.today()-datetime.timedelta(days=1),key='order_start')
    with c2: end=st.date_input('종료 날짜',datetime.date.today(),key='order_end')
    if st.button('실제 주문 API 조회 테스트'):
        try:
            if end<start:raise ValueError('종료일이 시작일보다 빠릅니다')
            from app.coupang import Client
            result=Client().list_orders(start.isoformat(),end.isoformat())
            st.success('쿠팡 API 응답 수신')
            st.json({'top_level_keys':list(result.keys()) if isinstance(result,dict) else [],
                     'note':'주문자 주소/연락처 등 응답 본문은 개인정보 보호를 위해 표시하지 않습니다.'})
        except Exception as e:st.error(str(e))
    st.info('오너클랜 실발주/송장 반영은 계정별 주문 필드 및 가격·재고 검증이 완료되어야만 활성화할 수 있습니다.')

with t5:
    st.subheader('데이터 가져오기 / 라이브 읽기 테스트')
    fmt={
      'catalog':'sku,name,category,supplier_cost_krw,shipping_cost_krw,sale_price_krw,stock,fee_rate,description,ownerclan_key',
      'sales':'sale_id,sold_date,sku,quantity,revenue_krw,cost_krw,fee_krw,shipping_krw,status',
      'ads':'date,sku,impressions,clicks,ad_orders,attributed_revenue_krw,spend_krw'}
    kind=st.selectbox('CSV 유형',list(fmt),format_func=lambda k:{'catalog':'공급사 상품','sales':'실제 판매 요약','ads':'광고 성과'}[k])
    st.code(fmt[kind])
    file=st.file_uploader('CSV 파일 업로드 (개인정보 제외)',type=['csv'])
    if file is not None and st.button('선택한 CSV 가져오기'):
        try:
            fn={'catalog':importer.import_catalog,'sales':importer.import_sales,'ads':importer.import_ads}[kind]
            n=fn(file.read());st.success(f'{n}개 행을 가져왔습니다.');st.rerun()
        except Exception as e:st.error(str(e))
    st.divider()
    if st.button('쿠팡 상품 조회 API 연결 확인 (읽기 전용)'):
        try:
            from app.coupang import Client
            result=Client().list_products(3)
            st.success('쿠팡 상품 조회 요청 성공')
            st.json({'top_level_keys':list(result.keys()) if isinstance(result,dict) else []})
        except Exception as e:st.error(str(e))
    st.caption('오너클랜 상품 조회는 CMD에서 `python agent.py api-check ownerclan --key 상품코드` (기본 Sandbox)')
    st.divider()
    st.markdown('**🤖 POSTECH / OpenAI 생성형 AI 연결 테스트**')
    st.caption('현재 사용 우선순위: POSTECH GenAI → OpenAI → 템플릿. 이 버튼을 누르면 상품정보 없이 짧은 실제 AI 요청 1회가 전송되며 소량의 API 사용량이 발생할 수 있습니다.')
    st.write('선택된 공급자:',llm.provider(),'· 모델:',llm.model_name() if llm.is_configured() else '미설정')
    if st.button('AI API 연결 테스트 (실제 소량 호출)',key='genai_api_check'):
        try:
            result=llm.check_connection()
            st.success('AI 연결 성공!')
            st.json(result)
        except Exception as exc:
            st.error(f'AI 연결 실패: {exc}')


with t6:
    st.subheader('AI Agent 작업 검토함')
    if st.button('수익성 높은 상품 전체 자동 분석 / 초안 생성'):
        try:st.json(workflow.run_once())
        except Exception as e:st.error(str(e))
    prop=[r for r in db.rows('SELECT * FROM proposals ORDER BY id DESC LIMIT 100') if insights.is_demo(r)==(mode=='demo')]
    if prop:
        tbl=[{k:v for k,v in r.items() if k not in ('payload_json','error')} for r in prop]
        st.dataframe(pd.DataFrame(tbl),hide_index=True,use_container_width=True)
        chosen=st.selectbox('초안 선택', [r['id'] for r in prop],format_func=lambda x:f"#{x} ({next(r['kind'] for r in prop if r['id']==x)})")
        row=workflow.get_proposal(chosen)
        st.json(json.loads(row['payload_json']))
        if row['status']=='pending' and llm.is_configured():
            st.caption('새 AI 연결을 적용하려면 기존 검토 대기 초안을 다시 작성하세요. API 사용량이 발생하며, 실제 상품 등록·광고 게시는 하지 않습니다.')
            if st.button('🤖 선택한 초안을 새 AI로 다시 작성',key='regenerate_ai_draft'):
                try:
                    result=workflow.regenerate_pending(chosen)
                    st.success(f'새 AI 초안 생성 성공: {result["source"]}')
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        c1,c2=st.columns(2)
        with c1:
            if st.button('이 초안 승인'):
                try:workflow.approve(chosen);st.success('승인 완료. 실제 전송은 실행되지 않았습니다.');st.rerun()
                except Exception as e:st.error(str(e))
        with c2:
            if st.button('검토용 파일 내보내기'):
                try:st.success(f'파일 저장: {workflow.export_proposal(chosen)}')
                except Exception as e:st.error(str(e))
    else:st.info('생성된 초안이 없습니다. "자동 분석"을 실행해 보세요.')
    st.divider()
    st.markdown('**LLM API 호출 사용량 (POSTECH / OpenAI)**')
    usage=db.rows('SELECT * FROM ai_usage ORDER BY id DESC')
    if usage:
        total_in=sum(x['input_tokens'] for x in usage);total_out=sum(x['output_tokens'] for x in usage)
        costs=[x['estimated_usd'] for x in usage]
        st.write(f'총 Input tokens: {total_in:,} / Output tokens: {total_out:,}')
        st.write(f'단가 설정된 호출의 추정 USD: ${sum(x or 0 for x in costs):.5f}' if all(c is not None for c in costs) else 'USD 비용: 단가 미설정 호출이 있어 전체 추정 불가 (.env 단가 설정 필요)')
        st.dataframe(pd.DataFrame(usage),hide_index=True,use_container_width=True)
    else:st.write('기록된 AI API 호출 없음')
    with st.expander('최근 실행 이력'):
        ev=db.rows('SELECT * FROM events ORDER BY id DESC LIMIT 100')
        if ev:st.dataframe(pd.DataFrame(ev),hide_index=True,use_container_width=True)

    st.divider()
    st.markdown('**쿠팡 상품 게시 (고급 기능 / 명시적 승인 필요)**')
    st.caption('상품 초안 승인 + 공식 전체 상품 JSON 파일 + .env의 ENABLE_LIVE_WRITES=YES + 수동 확인을 모두 충족할 때만 실행합니다.')
    live_items=[r for r in prop if r['kind']=='product' and r['status']=='approved']
    if live_items:
        live_pid=st.selectbox('실제 게시할 승인된 상품 초안', [r['id'] for r in live_items],format_func=lambda x:f'#{x}')
        full=st.file_uploader('카테고리 필수정보가 완전한 쿠팡 공식 JSON',type=['json'],key='full_product_json')
        acknowledged=st.checkbox('게시 후 요금/재고/반품/저작권 등 의무를 확인했으며 실제로 상품을 등록하겠습니다.')
        confirmed=st.text_input('최종 확인: PUBLISH 입력',key='product_publish_confirm')
        if st.button('승인된 상품을 실제 쿠팡 API로 전송'):
            try:
                if not acknowledged or confirmed!='PUBLISH' or full is None:
                    raise ValueError('확인 체크, PUBLISH 입력, 공식 JSON 첨부 필요')
                result=workflow.publish_product(live_pid,json.loads(full.read().decode('utf-8-sig')),True,'PUBLISH')
                st.success('API 응답 수신. 반드시 Coupang Wing에서 승인/등록 상태를 별도 확인하세요.')
                st.json({'response_keys':list(result) if isinstance(result,dict) else []})
            except Exception as e:st.error(str(e))
    else:st.caption('승인된 상품 초안이 있으면 이곳에서 게시할 수 있습니다. 기본적으로 실게시 기능은 잠겨 있습니다.')
    st.divider()
    st.markdown('**주간 AI API 비용 계획 (가정 기반)**')
    cost_c1,cost_c2,cost_c3=st.columns(3)
    with cost_c1: calls=st.number_input('예상 주간 AI 호출 횟수',min_value=0,value=100,step=10)
    with cost_c2: inp=st.number_input('호출당 예상 입력 토큰',min_value=0,value=350,step=50)
    with cost_c3: out=st.number_input('호출당 예상 출력 토큰',min_value=0,value=200,step=50)
    cost_prefix='POSTECH' if llm.provider()=='POSTECH' else 'OPENAI'
    st.caption('POSTECH 호출은 학교의 주간 한도에 포함될 수 있습니다. USD 환산 단가는 별도 확인이 필요합니다.')
    try:
        rate_in=float(os.getenv(f'{cost_prefix}_INPUT_USD_PER_1M',''))
        rate_out=float(os.getenv(f'{cost_prefix}_OUTPUT_USD_PER_1M',''))
        projected=calls*(inp*rate_in+out*rate_out)/1000000
        st.metric('사용자가 입력한 단가에 따른 예상 비용 (USD)',f'${projected:.4f}')
    except ValueError:
        st.info('모델별 실제 단가를 확인하기 전까지 USD 비용은 미산정입니다. 사용량(토큰)은 기록하지만, POSTECH 주간 지원 한도는 학교 계정에서 확인해야 합니다.')


with t7:
    from app import instagram
    st.subheader('인스타그램 일반 게시물 자동 제작 · 승인 후 게시')
    st.warning('Instagram 프로페셔널 계정 + Meta 개발자 앱 + instagram_business_content_publish 권한 필요. 유료 광고 캠페인 기능이 아닙니다.')
    st.caption('실제 계정 게시 버튼은 별도 잠금 상태로 시작합니다. 시연용 DEMO 상품은 실제 게시할 수 없습니다.')
    ready=bool(os.getenv('INSTAGRAM_USER_ID') and os.getenv('INSTAGRAM_ACCESS_TOKEN'))
    st.write('Instagram 계정 연결정보:', '설정됨 (실제 연결 검증 필요)' if ready else '미설정')
    st.write('실게시 잠금:', '해제됨 (승인·최종 확인 여전히 필요)' if os.getenv('ENABLE_INSTAGRAM_PUBLISH')=='YES' else '차단됨')
    st.write('공개 이미지 호스팅(Cloudinary):','설정됨' if instagram.cloudinary_ready() else '미설정 (외부 공개 HTTPS URL 직접 입력 가능)')
    if st.button('인스타그램 계정 조회만 테스트'):
        try:st.success(f"계정 조회 성공: {instagram.Client().check()}")
        except Exception as exc:st.error(str(exc))
    items=[r for r in db.rows("SELECT * FROM proposals WHERE kind='ad' ORDER BY id DESC") if insights.is_demo(r)==(mode=='demo')]
    if not items:
        st.info('📣 광고 에이전트에서 광고 초안을 먼저 생성하세요.')
    else:
        picked=st.selectbox('광고 초안 선택', [x['id'] for x in items], format_func=lambda x: next(f'#{r["id"]} · {r["sku"]} · {r["status"]}' for r in items if r['id']==x))
        row=next(r for r in items if r['id']==picked)
        payload=json.loads(row['payload_json'])
        product=workflow.product_by_sku(row['sku'])
        caption=instagram.make_caption(payload)
        st.text_area('인스타그램 게시 문구 (읽기 전용: 변경 시 새 광고 초안을 생성하세요)',caption,height=180,disabled=True)
        pfile=st.file_uploader('직접 촬영했거나 사용 허락받은 상품 사진 (선택 사항)',type=['png','jpg','jpeg','webp'],key='ig_photo')
        if st.button('인스타그램용 1080×1350 이미지 만들기'):
            try:
                photo_bytes=pfile.getvalue() if pfile else None
                path=instagram.make_poster(row['sku'],payload.get('headline',''),payload.get('body',''),product['sale_price_krw'],photo_bytes)
                st.success('로컬 이미지 생성: '+str(path))
            except Exception as exc:st.error(str(exc))
        import re as _re
        imgpath=ROOT/'exports'/('instagram_'+_re.sub(r'[^A-Za-z0-9_-]','_',row['sku'])[:65]+'.jpg')
        if imgpath.is_file():
            st.image(str(imgpath),width=350)
            with imgpath.open('rb') as f:st.download_button('JPEG 저장',f.read(),file_name=imgpath.name,mime='image/jpeg')
        else:st.info('위 버튼을 눌러 게시용 JPEG 이미지를 먼저 생성하세요.')
        st.divider()
        st.markdown('**게시 단계: 공개 이미지 URL 확보 → 승인 → Meta 컨테이너 생성 → 실제 게시**')
        st.caption('Meta가 이미지 파일을 가져갈 수 있도록 공개 HTTPS URL이 필요합니다. Cloudinary 설정 시 이미지 호스팅 버튼으로 자동 업로드합니다.')
        default_url=st.session_state.get('ig_public_url_'+str(picked),'')
        if imgpath.is_file() and instagram.cloudinary_ready():
            if st.button('생성한 JPEG를 Cloudinary에 공개 업로드'):
                try:
                    url=instagram.upload_cloudinary(imgpath)
                    st.session_state['ig_public_url_'+str(picked)]=url
                    st.success('이미지가 공개 URL에 업로드되었습니다. 공개된 이미지는 누구나 열람할 수 있습니다.')
                    st.rerun()
                except Exception as exc:st.error(str(exc))
        public_url=st.text_input('공개 HTTPS 이미지 URL',value=default_url,key='ig_public_url_input_'+str(picked))
        if row['status']=='pending':
            st.info('이 초안은 승인 대기 중입니다. 🗂 승인·이력에서 검토 후 승인하세요.')
        elif row['status']!='approved':
            st.info('이 초안은 현재 승인된 게시 대상이 아닙니다.')
        post=instagram.state(picked)
        if post:
            st.write('현재 게시 상태:',post['state'])
            if post['state']=='PUBLISHED':st.success('Instagram 게시 응답 ID: '+str(post.get('media_id')))
            elif post['state']=='UNKNOWN_MANUAL_CHECK':st.error('API 결과가 불확실합니다. 중복 게시하지 말고 Instagram 계정을 직접 확인하세요.')
        rights=st.checkbox('상품 사진 저작권, 표시 가격·재고, 광고 문구 사실 여부를 검토했고 게시에 동의합니다.',key='ig_rights')
        confirmation=st.text_input('정말 게시하려면 PUBLISH_INSTAGRAM 입력',key='ig_confirm')
        disabled=bool(row['status']!='approved' or not ready or os.getenv('ENABLE_INSTAGRAM_PUBLISH')!='YES')
        if post is None:
            if st.button('1단계: Instagram 게시 컨테이너 생성',disabled=disabled):
                try:st.json(instagram.create_post(picked,public_url,confirmation,rights))
                except Exception as exc:st.error(str(exc))
        elif post['state']=='CONTAINER_CREATED':
            if st.button('2단계: Instagram 게시 완료 (실제로 피드에 게시)',disabled=disabled):
                try:st.json(instagram.finish_post(picked,confirmation))
                except Exception as exc:st.error(str(exc))
        st.caption('게시 실패·타임아웃 시 자동 재시도하지 않습니다. 공개 게시물은 광고 비용이 0원이며, 유료 광고는 별도 Meta Marketing API 연동이 필요합니다.')


# TOP10 add-on, human reviewed and safe by default
with top10_tab:
    from app.top10_ui import render as render_top10
    render_top10()
