import os
from dotenv import load_dotenv

# 隐私信息（B 站 Cookie、MySQL 密码）从仓库根目录的 .env 读取，模板见 .env.example
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '.env'))
import requests
from hashlib import md5
import pymysql
import urllib.parse
import logging
import time
from functools import reduce

# 日志配置
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# 常量配置
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 Edg/132.0.0.0',
    'referer': 'https://message.bilibili.com/'
}
COOKIES = {
    # 添加您的详细Cookie信息
    'Cookie': os.getenv('BILI_COOKIE', '')
    # 继续添加
}
PROXIES = {'https': '127.0.0.1:7890'}

# 数据库配置
DB_CONFIG = {
    'host': "127.0.0.1",
    'user': "root",
    'password': os.getenv('MYSQL_PASSWORD', ''),
    'db': "bilibili",
    'charset': "utf8"
}

# 测试URL
url_test2='https://api.bilibili.com/x/space/wbi/arc/search?mid=20927&order=pubdate&ps=25&pn=1&index=1&order_avoided=true&platform=web&web_location=333.1387&dm_img_list=[]&dm_img_str=V2ViR0wgMS4wIChPcGVuR0wgRVMgMi4wIENocm9taXVtKQ&dm_cover_img_str=QU5HTEUgKE5WSURJQSwgTlZJRElBIEdlRm9yY2UgUlRYIDQwNzAgKDB4MDAwMDI3ODYpIERpcmVjdDNEMTEgdnNfNV8wIHBzXzVfMCwgRDNEMTEpR29vZ2xlIEluYy4gKE5WSURJQS&dm_img_inter=%7B%22ds%22:[],%22wh%22:[6094,5718,12],%22of%22:[407,814,407]%7D&w_webid=&w_rid=cb2bf01ada6394f444ad8d3b76b08a83&wts=1737984412'



def get_conn():
    """创建数据库连接和游标"""
    conn = pymysql.connect(**DB_CONFIG)
    cursor = conn.cursor()
    return conn, cursor


def close_conn(conn, cursor):
    """关闭数据库连接和游标"""
    if cursor:
        cursor.close()
    if conn:
        conn.close()


def execute_sql(sql, data=None, fetch=False):
    """
    执行SQL语句
    :param sql: SQL语句
    :param data: 参数列表（可选）
    :param fetch: 是否返回查询结果（默认False）
    """
    conn, cursor = None, None
    try:
        conn, cursor = get_conn()
        if data:
            cursor.executemany(sql, data) if isinstance(data, list) else cursor.execute(sql, data)
        else:
            cursor.execute(sql)
        if fetch:
            return cursor.fetchall()
        conn.commit()
    except Exception as e:
        logging.error(f"SQL执行失败: {e}")
    finally:
        close_conn(conn, cursor)


def getWbiKeys():
    """获取最新的img_key和sub_key"""
    url = 'https://api.bilibili.com/x/web-interface/nav'
    try:
        resp = requests.get(url, headers=HEADERS, cookies=COOKIES, proxies=PROXIES, timeout=50)
        resp.raise_for_status()
        json_content = resp.json()
        img_url = json_content['data']['wbi_img']['img_url']
        sub_url = json_content['data']['wbi_img']['sub_url']
        img_key = img_url.rsplit('/', 1)[1].split('.')[0]
        sub_key = sub_url.rsplit('/', 1)[1].split('.')[0]
        return img_key, sub_key
    except Exception as e:
        logging.error(f"获取WbiKeys失败: {e}")
        return None, None


def getMixinKey(orig: str):
    """对imgKey和subKey进行字符顺序打乱编码"""
    mixinKeyEncTab = [
        46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
        33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
        61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
        36, 20, 34, 44, 52
    ]
    return reduce(lambda s, i: s + orig[i], mixinKeyEncTab, '')[:32]


def encWbi(params: dict, img_key: str, sub_key: str):
    """为请求参数进行WBI签名"""
    mixin_key = getMixinKey(img_key + sub_key)
    curr_time = round(time.time())
    params['wts'] = curr_time
    params = dict(sorted(params.items()))
    query = urllib.parse.urlencode(params)
    wbi_sign = md5((query + mixin_key).encode()).hexdigest()
    params['w_rid'] = wbi_sign
    return params


def fetch_video_data(url, headers, cookies, proxies):
    """获取视频数据"""
    try:
        response = requests.get(url, headers=headers, cookies=cookies, proxies=proxies, timeout=50)
        response.raise_for_status()
        data = response.json()
        results = data['data']['list']['vlist']
        return [(item['bvid'], item['title']) for item in results if "美国单曲周榜" in item['title']]
    except Exception as e:
        logging.error(f"视频数据获取失败: {e}")
        return []


def insert_video_data(data):
    """插入视频数据到数据库"""
    sql = "INSERT INTO web (bvid, title) VALUES (%s, %s)"
    execute_sql(sql, data)


if __name__ == "__main__":
    video_data = fetch_video_data(url_test2, HEADERS, COOKIES, PROXIES)
    insert_video_data(video_data)
    logging.info("数据插入完成")