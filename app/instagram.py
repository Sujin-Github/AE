"""Instagram professional account organic image publishing.

Instagram API with Instagram Login (NOT paid Meta ads).
No token or PII is logged; external publishing is always human-approved.
"""
import hashlib
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps
from . import db

ROOT = Path(__file__).resolve().parent.parent
EXPORTS = ROOT / "exports"

class InstagramError(RuntimeError):
    pass


def safe_image_url(url):
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError("HTTPS 공개 이미지 URL을 입력하세요")
    p = urlsplit(url.strip())
    if p.scheme != "https" or not p.netloc or p.username or p.password or p.port not in (None, 443):
        raise ValueError("공개 HTTPS 이미지 URL만 허용합니다")
    host = (p.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith((".local", ".internal")):
        raise ValueError("로컬 주소는 Meta 서버가 접근할 수 없습니다")
    return url.strip()


def _font(size):
    for p in ["C:/Windows/Fonts/malgun.ttf", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]:
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _wrap(draw, text, font, max_width, max_lines=3):
    text = " ".join((text or "").split())
    lines, line = [], ""
    for c in text[:360]:
        if draw.textlength(line + c, font=font) > max_width and line:
            lines.append(line)
            line = c
            if len(lines) >= max_lines:
                break
        else:
            line += c
    if line and len(lines) < max_lines:
        lines.append(line)
    return lines[:max_lines]


def make_poster(sku, headline, body, price_krw, photo_bytes=None):
    """Create 1080x1350 JPEG. Photo is optional; do not fabricate products."""
    EXPORTS.mkdir(exist_ok=True)
    safe_sku = re.sub(r"[^A-Za-z0-9_-]", "_", sku)[:65]
    dest = EXPORTS / f"instagram_{safe_sku}.jpg"
    canvas = Image.new("RGB", (1080, 1350), "#f5f4ef")
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((55, 50, 1025, 132), radius=28, fill="#19314b")
    draw.text((88, 79), "PRODUCT SPOTLIGHT", fill="white", font=_font(29))
    hf = _font(63)
    for i, line in enumerate(_wrap(draw, headline, hf, 940, max_lines=2)):
        draw.text((70, 170 + 83*i), line, fill="#172c47", font=hf)

    if photo_bytes:
        import io
        with Image.open(io.BytesIO(photo_bytes)) as im:
            photo = ImageOps.exif_transpose(im).convert("RGB")
            photo.thumbnail((915, 695))
            x = (1080-photo.width)//2
            y = 366 + (695-photo.height)//2
            draw.rounded_rectangle((66, 348, 1014, 1095), radius=24, fill="white")
            canvas.paste(photo, (x,y))
    else:
        # Text-only poster; this is clearly not a product photograph.
        draw.rounded_rectangle((66, 348, 1014, 1095), radius=24, fill="#dce6ef")
        draw.text((111, 457), "PRODUCT INFO", fill="#19314b", font=_font(52))
        bf=_font(42)
        for i, line in enumerate(_wrap(draw, body, bf, 805, max_lines=6)):
            draw.text((116, 588 + i*72), line, fill="#19314b", font=bf)
    draw.rectangle((66, 1135, 1014, 1138), fill="#c5d0db")
    pf=_font(40)
    draw.text((76, 1170), f"판매가  {int(price_krw):,}원", fill="#19314b", font=pf)
    draw.text((76, 1261), "상품 정보 및 판매 조건은 게시 전 확인하세요", fill="#4d6173", font=_font(23))
    canvas.save(dest, format="JPEG", quality=92, optimize=True)
    return dest


def make_caption(payload):
    tags=[]
    for kw in payload.get("keywords", [])[:8]:
        cleaned=re.sub(r"[^0-9A-Za-z가-힣_]", "", str(kw))[:32]
        if cleaned and cleaned not in tags:tags.append(cleaned)
    caption = f"{payload.get('headline','').strip()}\n\n{payload.get('body','').strip()}"
    if tags:caption += "\n\n"+" ".join("#"+v for v in tags)
    return caption[:2200]


def cloudinary_ready():
    return all(os.getenv(k) for k in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"))


def upload_cloudinary(path):
    """Optional public CDN upload, signed with SHA-1 per Cloudinary docs."""
    if not cloudinary_ready():
        raise InstagramError("Cloudinary 설정 미완료: 공개 이미지 URL을 직접 입력할 수도 있습니다")
    p=Path(path)
    if not p.is_file() or p.suffix.lower() not in (".jpg", ".jpeg"):
        raise ValueError("JPEG 파일만 업로드할 수 있습니다")
    if p.stat().st_size > 8*1024*1024:
        raise ValueError("이미지 파일이 너무 큽니다")
    cloud=os.getenv("CLOUDINARY_CLOUD_NAME","")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",cloud):
        raise ValueError("Cloudinary cloud name 형식이 올바르지 않습니다")
    t=str(int(time.time()))
    secret=os.environ["CLOUDINARY_API_SECRET"]
    signature=hashlib.sha1((f"timestamp={t}"+secret).encode()).hexdigest()
    url=f"https://api.cloudinary.com/v1_1/{cloud}/image/upload"
    with p.open("rb") as f:
        r=requests.post(url,data={"timestamp":t,"api_key":os.environ["CLOUDINARY_API_KEY"],"signature":signature},files={"file":(p.name,f,"image/jpeg")},timeout=40)
    if not r.ok:
        raise InstagramError(f"Cloudinary 이미지 업로드 실패: HTTP {r.status_code}")
    result=r.json()
    secure_url=result.get("secure_url")
    return safe_image_url(secure_url)


class Client:
    def __init__(self):
        self.token=os.getenv("INSTAGRAM_ACCESS_TOKEN","").strip()
        self.user_id=os.getenv("INSTAGRAM_USER_ID","").strip()
        version=os.getenv("INSTAGRAM_API_VERSION","v27.0").strip()
        if not self.token or not self.user_id:
            raise InstagramError("INSTAGRAM_ACCESS_TOKEN / INSTAGRAM_USER_ID 설정이 필요합니다")
        if not re.fullmatch(r"v[0-9]{1,2}\.[0-9]", version) or not re.fullmatch(r"[0-9]{3,30}",self.user_id):
            raise InstagramError("Instagram User ID 또는 API version 형식이 잘못되었습니다")
        self.base=f"https://graph.instagram.com/{version}"

    def _request(self,method,path,data=None,params=None):
        url=f"{self.base}/{path.lstrip('/')}"
        try:
            r=requests.request(method,url,data=data,params=params,
               headers={"Authorization":"Bearer "+self.token},timeout=30)
        except requests.RequestException as e:
            raise InstagramError("Instagram 통신 실패. 게시 요청이었다면 중복 실행하지 말고 상태를 확인하세요") from e
        if not r.ok:
            # Meta error messages sometimes contain account info, do not print bodies.
            raise InstagramError(f"Instagram API HTTP {r.status_code} (계정 권한·토큰·이미지 URL 확인)")
        try: obj=r.json()
        except ValueError as e:raise InstagramError("Instagram API 응답 JSON 오류") from e
        if not isinstance(obj,dict): raise InstagramError("Instagram API 응답 형식 오류")
        return obj

    def check(self):
        data=self._request("GET", self.user_id, params={"fields":"id,username"})
        return {"id": data.get("id"), "username":data.get("username")}

    def create_container(self, image_url, caption):
        obj=self._request("POST",f"{self.user_id}/media",data={"image_url":safe_image_url(image_url),"caption":caption})
        cid=str(obj.get("id") or "")
        if not cid.isdigit():raise InstagramError("게시 컨테이너 ID를 수신하지 못했습니다")
        return cid

    def container_status(self,container_id):
        obj=self._request("GET",str(container_id),params={"fields":"status_code"})
        return str(obj.get("status_code","")).upper()

    def publish(self,container_id):
        obj=self._request("POST",f"{self.user_id}/media_publish",data={"creation_id":container_id})
        mid=str(obj.get("id") or "")
        if not mid.isdigit():raise InstagramError("게시 완료 ID를 수신하지 못했습니다. 계정에서 수동 확인하세요")
        return mid


def _ensure_table():
    with db.connect() as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS instagram_publications(
          proposal_id INTEGER PRIMARY KEY, image_url TEXT NOT NULL, container_id TEXT,
          media_id TEXT, state TEXT NOT NULL, updated_at TEXT NOT NULL
        )''')


def state(pid):
    _ensure_table()
    with db.connect() as conn:
        row=conn.execute("SELECT * FROM instagram_publications WHERE proposal_id=?",(pid,)).fetchone()
    return dict(row) if row else None


def create_post(pid,image_url,confirmation,rights_checked):
    """Create IG container only for an approved real ad proposal; never posts twice."""
    from .workflow import get_proposal
    row=get_proposal(pid)
    if row['kind']!='ad' or row['status']!='approved':raise ValueError("승인된 광고 초안만 게시할 수 있습니다")
    if row['sku'].startswith("DEMO-"):raise ValueError("시연 상품은 실제 게시할 수 없습니다")
    if os.getenv("ENABLE_INSTAGRAM_PUBLISH")!="YES":raise ValueError("ENABLE_INSTAGRAM_PUBLISH=YES 필요")
    if confirmation!="PUBLISH_INSTAGRAM" or rights_checked is not True:
        raise ValueError("게시 확인 문구와 콘텐츠 권리·가격 확인이 필요합니다")
    import json
    caption=make_caption(json.loads(row['payload_json']))
    url=safe_image_url(image_url)
    _ensure_table()
    with db.connect() as conn:
        c=conn.execute("INSERT OR IGNORE INTO instagram_publications(proposal_id,image_url,state,updated_at) VALUES(?,?,?,?)",(pid,url,'REQUEST_STARTED',db.now()))
        if c.rowcount!=1:raise ValueError("이미 게시 요청이 기록됨: 중복 실행 대신 상태 확인")
    try:
        cid=Client().create_container(url,caption)
        with db.connect() as conn:
            conn.execute("UPDATE instagram_publications SET container_id=?,state=?,updated_at=? WHERE proposal_id=?",(cid,'CONTAINER_CREATED',db.now(),pid))
        db.log('instagram',f'container_created proposal={pid}')
        return {'state':'CONTAINER_CREATED','proposal_id':pid,'container_id':cid}
    except Exception:
        with db.connect() as conn:
            conn.execute("UPDATE instagram_publications SET state=?,updated_at=? WHERE proposal_id=?",('UNKNOWN_MANUAL_CHECK',db.now(),pid))
        raise


def finish_post(pid,confirmation):
    if os.getenv("ENABLE_INSTAGRAM_PUBLISH")!="YES" or confirmation!="PUBLISH_INSTAGRAM":
        raise ValueError("게시 잠금 또는 확인 문구가 맞지 않습니다")
    _ensure_table()
    with db.connect() as conn:
        row=conn.execute("SELECT * FROM instagram_publications WHERE proposal_id=?",(pid,)).fetchone()
        if row is None or row['state']!='CONTAINER_CREATED' or not row['container_id']:
            raise ValueError("게시 준비 상태가 아니거나 이미 게시 요청을 보냈습니다")
        container=row['container_id']
    client=Client()
    status=client.container_status(container)
    if status!='FINISHED':
        if status in ('IN_PROGRESS','PUBLISHED',''):
            return {'state':'WAITING','message':'Meta 이미지 처리 중. 잠시 후 게시 완료 버튼을 다시 누르세요','meta_status':status}
        raise InstagramError('Meta 컨테이너 상태 오류: '+status)
    # Lock before posting to avoid duplicate posts after network ambiguity.
    with db.connect() as conn:
        changed=conn.execute("UPDATE instagram_publications SET state=?,updated_at=? WHERE proposal_id=? AND state=?",('PUBLISH_REQUEST_SENT',db.now(),pid,'CONTAINER_CREATED'))
        if changed.rowcount!=1:raise ValueError("동시 게시 중복 차단")
    try:
        mid=client.publish(container)
        with db.connect() as conn:
            conn.execute("UPDATE instagram_publications SET state=?,media_id=?,updated_at=? WHERE proposal_id=?",('PUBLISHED',mid,db.now(),pid))
        db.log('instagram',f'published proposal={pid} media_id={mid}')
        return {'state':'PUBLISHED','media_id':mid}
    except Exception:
        with db.connect() as conn:
            conn.execute("UPDATE instagram_publications SET state=?,updated_at=? WHERE proposal_id=?",('UNKNOWN_MANUAL_CHECK',db.now(),pid))
        raise
