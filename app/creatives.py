"""Generate simple locally rendered PNG ad drafts. Requires seller to verify rights and platform formats."""
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import textwrap
ROOT=Path(__file__).resolve().parent.parent

def font(size):
    import os
    for p in ['C:/Windows/Fonts/malgun.ttf','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']:
        if os.path.exists(p):return ImageFont.truetype(p,size)
    return ImageFont.load_default()

def generate(sku,headline,body,source='DRAFT'):
    out=ROOT/'exports';out.mkdir(exist_ok=True)
    image=Image.new('RGB',(1200,628),'#f4f6fb');draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((48,48,1152,580),radius=25,fill='#183153')
    draw.rounded_rectangle((78,76,365,121),radius=10,fill='#f3b544')
    draw.text((100,86),'ADVERTISEMENT DRAFT',fill='#13263d',font=font(20))
    draw.text((88,186),headline[:30],font=font(53),fill='white',stroke_width=0)
    for i,line in enumerate(textwrap.wrap(body[:100],width=27)[:3]):
        draw.text((92,299+52*i),line,font=font(29),fill='#e2e9f4')
    draw.text((93,516),f'SKU {sku} | {source} | 승인 전 초안',font=font(21),fill='#f3b544')
    path=out/f'ad_{str(sku).replace("/","_").replace("\\\\","_")}.png'
    image.save(path)
    return path
