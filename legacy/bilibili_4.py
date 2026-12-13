import os
from dotenv import load_dotenv

# 隐私信息（B 站 Cookie、MySQL 密码）从仓库根目录的 .env 读取，模板见 .env.example
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '.env'))
import requests
import pymysql
import logging
from bs4 import BeautifulSoup
import traceback

# 日志配置
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# 常量配置
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 Edg/132.0.0.0',
    'referer': 'https://message.bilibili.com/'
}
COOKIES = {
    'Cookie': os.getenv('BILI_COOKIE', '')
}
HEADERS['Cookie'] = COOKIES['Cookie'].strip()
PROXIES = {'https': '127.0.0.1:7890'}

# 数据库配置
DB_CONFIG = {
    'host': "127.0.0.1",
    'user': "root",
    'password': os.getenv('MYSQL_PASSWORD', ''),
    'db': "bilibili",
    'charset': "utf8mb4"
}

# 测试URL
url_test2 = 'https://api.bilibili.com/x/space/wbi/arc/search?mid=20927&order=pubdate&ps=25&pn=1&index=1&order_avoided=true&platform=web&web_location=333.1387&dm_img_list=[]&dm_img_str=V2ViR0wgMS4wIChPcGVuR0wgRVMgMi4wIENocm9taXVtKQ&dm_cover_img_str=QU5HTEUgKE5WSURJQSwgTlZJRElBIEdlRm9yY2UgUlRYIDQwNzAgKDB4MDAwMDI3ODYpIERpcmVjdDNEMTEgdnNfNV8wIHBzXzVfMCwgRDNEMTEpR29vZ2xlIEluYy4gKE5WSURJQS&dm_img_inter=%7B%22ds%22:[],%22wh%22:[6094,5718,12],%22of%22:[407,814,407]%7D&w_webid=&w_rid=cb2bf01ada6394f444ad8d3b76b08a83&wts=1737984412'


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


def get_existing_bvids():
    """查询数据库中已有的bvid和title"""
    sql = "SELECT bvid, title FROM web"
    try:
        results = execute_sql(sql, fetch=True)
        return {row[0]: row[1] for row in results}  # 返回 bvid: title 的字典
    except Exception as e:
        logging.error(f"查询bvid失败: {e}")
        return {}


def fetch_video_data(url, headers, cookies, proxies):
    """获取视频数据"""
    try:
        response = requests.get(url, headers=headers, cookies=cookies, proxies=proxies, timeout=50)
        response.raise_for_status()
        data = response.json()
        results = data['data']['list']['vlist']
        return [(item['bvid'], item['title'], item['aid']) for item in results if "美国单曲周榜" in item['title']]
    except Exception as e:
        logging.error(f"视频数据获取失败: {e}")
        return []


def get_cid(bvid):
    """
    获取 B 站视频的 CID（视频分 P 的唯一标识符）

    :param bvid: B 站视频的 BV 号
    :return: CID 或 None（如果获取失败）
    """
    api_url = f"https://api.bilibili.com/x/player/pagelist?bvid={bvid}&jsonp=jsonp"
    try:
        response = requests.get(api_url, headers=HEADERS, proxies=PROXIES, timeout=10)
        response.raise_for_status()  # 处理 HTTP 错误

        data = response.json()
        if 'data' in data and len(data['data']) > 0:
            return data['data'][0]['cid']
        else:
            logging.error(f"API 返回数据异常: {data}")
            return None

    except requests.exceptions.RequestException as e:
        logging.error(f"请求失败: {e}")
        return None
    except (KeyError, IndexError):
        logging.error("数据解析错误")
        return None


def update_video_data(video_data):
    """
    更新或插入视频数据到数据库
    :param video_data: 抓取到的bvid和title数据列表
    """
    existing_data = get_existing_bvids()  # 从数据库获取已有的 bvid 和 title
    to_insert = []  # 保存需要插入的新数据
    default_setting = ' width="800" height="600"'  # 嵌入式视频链接格式

    for bvid, title, aid in video_data:
        if bvid not in existing_data:
            to_insert.append((bvid, title))  # 如果 bvid 不存在，视为新数据
            cid = get_cid(bvid)
            if cid:
                logging.info(f"{title}\n分享地址:\nhttps://www.bilibili.com/video/{bvid}")
                logging.info(
                    f'\n<iframe src="//player.bilibili.com/player.html?aid={aid}&bvid={bvid}&cid={cid}&page=1" scrolling="no" border="0" frameborder="no" framespacing="0" allowfullscreen="true"{default_setting}> </iframe>')
            else:
                logging.error(f"无法获取视频 {bvid} 的 CID")
        else:
            break

    # 插入新数据
    if to_insert:
        sql = "INSERT INTO web(bvid, title) VALUES (%s, %s)"
        try:
            execute_sql(sql, to_insert)
            logging.info(f"成功插入 {len(to_insert)} 条新数据")
        except Exception as e:
            logging.error(f"插入数据失败: {e}")
    else:
        logging.info("没有新数据需要插入")


if __name__ == "__main__":
    # 获取视频数据
    video_data = fetch_video_data(url_test2, HEADERS, COOKIES, PROXIES)

    # 更新或插入视频数据到数据库
    update_video_data(video_data)