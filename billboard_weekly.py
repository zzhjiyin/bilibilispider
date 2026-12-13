"""
Billboard 每周自动转载：B 站「木JJ」美国单曲周榜 -> zzhjiyin.tk WordPress

用法：
    python billboard_weekly.py              # 正常运行（发现新视频就发布）
    python billboard_weekly.py --dry-run    # 只打印将要发布的内容，不发布
    python billboard_weekly.py --force-bvid BV1xxxx   # 手动补发指定视频（仍会做 WP 去重）

配置见同目录下 .env（模板 .env.example）。
"""
import argparse
import base64
import datetime as dt
import hashlib
import html
import logging
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# ---------------- 配置 ----------------
UP_MID = int(os.getenv("BILI_MID", "20927"))
TITLE_KEYWORD = os.getenv("BILI_TITLE_KEYWORD", "美国单曲周榜")
MAX_AGE_DAYS = int(os.getenv("MAX_AGE_DAYS", "14"))  # 只处理最近 N 天内发布的视频，防止误补发很久以前的
BILI_COOKIE = os.getenv("BILI_COOKIE", "").strip()

WP_BASE = os.getenv("WP_BASE", "https://zzhjiyin.tk").rstrip("/")
WP_USER = os.getenv("WP_USER", "")
WP_APP_PASSWORD = os.getenv("WP_APP_PASSWORD", "")
WP_CATEGORIES = [int(x) for x in os.getenv("WP_CATEGORIES", "7,8").split(",")]  # 转载, 音乐
WP_TAGS = [int(x) for x in os.getenv("WP_TAGS", "16,45").split(",")]  # billboard, 木JJ

MYSQL_ENABLED = os.getenv("MYSQL_ENABLED", "1") == "1"
MYSQL = dict(
    host=os.getenv("MYSQL_HOST", "127.0.0.1"),
    user=os.getenv("MYSQL_USER", "root"),
    password=os.getenv("MYSQL_PASSWORD", ""),
    db=os.getenv("MYSQL_DB", "bilibili"),
    charset="utf8mb4",
)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")
CST = dt.timezone(dt.timedelta(hours=8))
TITLE_TEMPLATE = "转载：Billboard {year}第{week}周「木JJ出品」"

# 文案：标题中「第X周」之后、「木JJ出品」之前的部分。X 可以是阿拉伯数字或中文数字。
CAPTION_RE = re.compile(r"第\s*[0-9０-９零〇一二两三四五六七八九十百]+\s*周(.*?)「\s*木JJ出品\s*」", re.S)

WBI_TAB = [46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49, 33, 9, 42, 19,
           29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
           22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52]

# ---------------- 日志 ----------------
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler(LOG_DIR / f"billboard_{dt.date.today():%Y%m}.log", encoding="utf-8")]
    + ([logging.StreamHandler(sys.stdout)] if sys.stdout else []),  # pythonw 下没有控制台
)
log = logging.getLogger("billboard")
if sys.stdout:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


# ---------------- 通知 ----------------
def notify(title: str, message: str) -> None:
    """Windows 右下角桌面通知（失败也不影响主流程）。"""
    def ps_quote(s: str) -> str:
        return "'" + s.replace("'", "''") + "'"
    t = html.escape(title)
    m = html.escape(message)
    script = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml({ps_quote(f'<toast><visual><binding template="ToastGeneric"><text>{t}</text><text>{m}</text></binding></visual></toast>')})
$appId = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""
    try:
        encoded = base64.b64encode(script.encode("utf-16-le")).decode()
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            timeout=30, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as e:
        log.warning(f"桌面通知失败: {e}")


# ---------------- B 站 ----------------
class BiliError(RuntimeError):
    pass


def bili_session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False  # 直连，不走系统代理
    s.headers.update({
        "User-Agent": UA,
        "Referer": f"https://space.bilibili.com/{UP_MID}/video",
        "Origin": "https://space.bilibili.com",
    })
    if BILI_COOKIE:
        s.headers["Cookie"] = BILI_COOKIE
    return s


def wbi_key(s: requests.Session) -> str:
    r = s.get("https://api.bilibili.com/x/web-interface/nav", timeout=15).json()
    data = r.get("data") or {}
    if not data.get("isLogin"):
        log.warning("B 站 Cookie 未登录或已失效，将尝试以游客身份请求（可能触发 -352 风控）")
    img = data["wbi_img"]
    raw = img["img_url"].rsplit("/", 1)[1].split(".")[0] + img["sub_url"].rsplit("/", 1)[1].split(".")[0]
    return "".join(raw[i] for i in WBI_TAB)[:32]


def wbi_sign(params: dict, key: str) -> dict:
    params = dict(params, wts=int(time.time()))
    params = {k: re.sub(r"[!'()*]", "", str(v)) for k, v in sorted(params.items())}
    query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    params["w_rid"] = hashlib.md5((query + key).encode()).hexdigest()
    return params


def fetch_uploads(s: requests.Session) -> list[dict]:
    key = wbi_key(s)
    params = wbi_sign({
        "mid": UP_MID, "ps": 30, "pn": 1, "order": "pubdate", "platform": "web",
        "web_location": "1550101", "order_avoided": "true",
        "dm_img_list": "[]",
        "dm_img_str": "V2ViR0wgMS4wIChPcGVuR0wgRVMgMi4wIENocm9taXVtKQ",
        "dm_cover_img_str": "QU5HTEUgKE5WSURJQSwgTlZJRElBIEdlRm9yY2UgUlRYIDQwNzAgKDB4MDAwMDI3ODYpIERpcmVjdDNEMTEgdnNfNV8wIHBzXzVfMCwgRDNEMTEpR29vZ2xlIEluYy4gKE5WSURJQS",
        "dm_img_inter": '{"ds":[],"wh":[0,0,0],"of":[0,0,0]}',
    }, key)
    r = s.get("https://api.bilibili.com/x/space/wbi/arc/search", params=params, timeout=20).json()
    if r.get("code") != 0:
        raise BiliError(f"投稿列表获取失败 code={r.get('code')} {r.get('message')}（Cookie 可能失效，运行 extract_bili_cookie 流程更新）")
    return r["data"]["list"]["vlist"]


def fetch_video(s: requests.Session, bvid: str) -> dict:
    r = s.get("https://api.bilibili.com/x/web-interface/view", params={"bvid": bvid}, timeout=15).json()
    if r.get("code") != 0:
        raise BiliError(f"视频 {bvid} 信息获取失败 code={r.get('code')} {r.get('message')}")
    d = r["data"]
    return {"bvid": d["bvid"], "aid": d["aid"], "title": d["title"], "created": d["pubdate"], "cid": d["cid"]}


def get_cid(s: requests.Session, bvid: str) -> int:
    r = s.get("https://api.bilibili.com/x/player/pagelist", params={"bvid": bvid}, timeout=15).json()
    if r.get("code") != 0 or not r.get("data"):
        raise BiliError(f"视频 {bvid} 的 cid 获取失败: {r.get('message')}")
    return r["data"][0]["cid"]


# ---------------- 文章内容 ----------------
def extract_caption(video_title: str) -> str:
    m = CAPTION_RE.search(video_title)
    if not m or not m.group(1).strip():
        raise ValueError(f"无法从标题截取文案: {video_title!r}")
    return m.group(1).strip()


def build_post(video: dict) -> dict:
    pub = dt.datetime.fromtimestamp(video["created"], CST)
    iso_year, iso_week, _ = pub.isocalendar()
    title = TITLE_TEMPLATE.format(year=iso_year, week=iso_week)
    caption = html.escape(extract_caption(video["title"]), quote=False)
    bvid, aid, cid = video["bvid"], video["aid"], video["cid"]
    url = f"https://www.bilibili.com/video/{bvid}"
    block1 = (f'<iframe src="//player.bilibili.com/player.html?aid={aid}&bvid={bvid}&cid={cid}&page=1" '
              f'scrolling="no" border="0" frameborder="no" framespacing="0" allowfullscreen="true" '
              f'width="800" height="600"> </iframe>')
    block2 = (f"<p></p><li>\n {caption} <p>\n原地址：\n"
              f'<a href="{url}">{url}</a>\n</p></li>')
    content = (f"<!-- wp:html -->\n{block1}\n<!-- /wp:html -->\n\n"
               f"<!-- wp:html -->\n{block2}\n<!-- /wp:html -->")
    return {"title": title, "content": content, "status": "publish",
            "categories": WP_CATEGORIES, "tags": WP_TAGS}


# ---------------- WordPress ----------------
class WP:
    def __init__(self):
        if not (WP_USER and WP_APP_PASSWORD):
            raise RuntimeError(".env 缺少 WP_USER / WP_APP_PASSWORD")
        self.s = requests.Session()
        self.s.trust_env = False
        self.s.auth = (WP_USER, WP_APP_PASSWORD)
        self.s.headers["User-Agent"] = "billboard-weekly/1.0"

    def _url(self, route: str) -> str:
        # 站点未启用 /wp-json/ 伪静态，统一走 ?rest_route=
        return f"{WP_BASE}/?rest_route={route}"

    def find_posts(self, search: str) -> list[dict]:
        r = self.s.get(self._url("/wp/v2/posts"), params={
            "search": search, "status": "publish,future,draft,pending,private",
            "per_page": 20, "context": "edit", "_fields": "id,title,status,link,content",
        }, timeout=30)
        r.raise_for_status()
        return r.json()

    def exists(self, bvid: str, title: str) -> dict | None:
        for p in self.find_posts(bvid):
            if bvid in p["content"]["raw"]:
                return p
        for p in self.find_posts(title):
            if p["title"]["raw"].strip() == title:
                return p
        return None

    def create(self, post: dict) -> dict:
        r = self.s.post(self._url("/wp/v2/posts"), json=post, timeout=60)
        if r.status_code >= 400:
            raise RuntimeError(f"WP 发布失败 HTTP {r.status_code}: {r.text[:300]}")
        return r.json()


# ---------------- MySQL 记录（可选） ----------------
def record_mysql(bvid: str, title: str) -> None:
    if not MYSQL_ENABLED:
        return
    try:
        import pymysql
        conn = pymysql.connect(**MYSQL, connect_timeout=5)
        try:
            with conn.cursor() as c:
                c.execute("SELECT 1 FROM web WHERE bvid=%s", (bvid,))
                if not c.fetchone():
                    c.execute("INSERT INTO web(bvid, title) VALUES (%s, %s)", (bvid, title))
            conn.commit()
        finally:
            conn.close()
        log.info(f"已写入本地 MySQL: {bvid}")
    except Exception as e:
        log.warning(f"写入本地 MySQL 失败（不影响发布）: {e}")


# ---------------- 主流程 ----------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只打印，不发布")
    ap.add_argument("--force-bvid", help="手动补发指定 BV 号（忽略关键字和时间筛选）")
    args = ap.parse_args()

    bili = bili_session()
    wp = WP()

    if args.force_bvid:
        candidates = [fetch_video(bili, args.force_bvid)]
    else:
        cutoff = time.time() - MAX_AGE_DAYS * 86400
        candidates = [
            {"bvid": v["bvid"], "aid": v["aid"], "title": v["title"], "created": v["created"]}
            for v in fetch_uploads(bili)
            if TITLE_KEYWORD in v["title"] and v["created"] >= cutoff
        ]
        candidates.sort(key=lambda v: v["created"])  # 旧的先发
        log.info(f"最近 {MAX_AGE_DAYS} 天内含「{TITLE_KEYWORD}」的视频: {len(candidates)} 个")

    published, errors = [], []
    for v in candidates:
        try:
            v.setdefault("cid", None)
            if not v["cid"]:
                v["cid"] = get_cid(bili, v["bvid"])
            post = build_post(v)
            existing = wp.exists(v["bvid"], post["title"])
            if existing:
                log.info(f"已存在，跳过: {v['bvid']} -> WP #{existing['id']} {existing['title']['raw']}")
                continue
            log.info(f"新视频: {v['bvid']} {v['title']}")
            if args.dry_run:
                if not sys.stdout:
                    continue
                print("=" * 60)
                print("标题:", post["title"])
                print("分类:", post["categories"], "标签:", post["tags"], "状态:", post["status"])
                print(post["content"])
                print("=" * 60)
                continue
            res = wp.create(post)
            link = res.get("link", f"{WP_BASE}/?p={res.get('id')}")
            log.info(f"发布成功: WP #{res.get('id')} {post['title']} {link}")
            published.append((post["title"], link))
            record_mysql(v["bvid"], v["title"])
        except Exception as e:
            log.exception(f"处理 {v.get('bvid')} 失败")
            errors.append(f"{v.get('bvid')}: {e}")

    if published:
        notify("Billboard 已发布", "\n".join(f"{t}\n{l}" for t, l in published))
    if errors:
        notify("Billboard 自动发布失败", "\n".join(errors)[:250])
        return 1
    if not published:
        log.info("没有需要发布的新视频")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log.exception("运行失败")
        notify("Billboard 自动发布失败", str(e)[:250])
        sys.exit(1)
