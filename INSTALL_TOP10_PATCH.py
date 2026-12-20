"""Idempotent local dashboard upgrade; preserves the user's actual dashboard code and .env."""
from pathlib import Path
import re, shutil, datetime

root=Path(__file__).resolve().parent
path=root/'dashboard.py'
if not path.exists():raise SystemExit('dashboard.py가 보이지 않습니다. 패치를 AI Agent 폴더에 복사하세요.')
s=path.read_text(encoding='utf-8')
if 'with top10_tab:' in s:
    print('이미 TOP10 탭이 설치되어 있습니다. 중복 적용하지 않습니다.')
    raise SystemExit(0)
# Existing v3.0 has a single st.tabs assignment including Instagram as its last tab.
needle="(t1,tins,t2,t3,t4,t5,t6,t7)=st.tabs("
if s.count(needle)!=1 or s.count("'📸 인스타그램'])")!=1:
    raise SystemExit('탭 구조가 예상과 달라 자동 수정하지 않았습니다. 기존 파일은 그대로 보존했습니다.')
backup=path.with_name('dashboard_before_top10_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S')+'.py')
shutil.copy2(path,backup)
s=s.replace(needle,"(t1,tins,t2,t3,t4,t5,t6,t7,top10_tab)=st.tabs(",1)
s=s.replace("'📸 인스타그램'])","'📸 인스타그램','🎯 TOP10 상품 선정'])",1)
s+='\n\n# TOP10 add-on, human reviewed and safe by default\nwith top10_tab:\n    from app.top10_ui import render as render_top10\n    render_top10()\n'
path.write_text(s,encoding='utf-8')
print('TOP10 탭 설치 완료. 이전 대시보드는 다음 이름으로 백업했습니다:',backup.name)
print('START_WINDOWS.bat를 실행해 새 탭을 확인하세요. 기존 .env와 data는 수정하지 않았습니다.')
