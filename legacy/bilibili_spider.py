import os
from dotenv import load_dotenv

# 隐私信息（B 站 Cookie、MySQL 密码）从仓库根目录的 .env 读取，模板见 .env.example
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '.env'))
import requests
from bs4 import BeautifulSoup
import json
import re
import csv
import traceback
import  time
import pymysql
from functools import reduce
from hashlib import md5
import urllib.parse
import time

headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 Edg/132.0.0.0',
        'referer': 'https://message.bilibili.com/'
    }
proxies = {
    'https': '127.0.0.1:10809',
    'https':'127.0.0.1:7890'

}
cookies = {
        'Cookie': os.getenv('BILI_COOKIE', '')
}
headers['Cookie'] = cookies['Cookie'].strip()

results=[]
title_list=[]
bvid_list=[]
url_test2='https://api.bilibili.com/x/space/wbi/arc/search?mid=20927&order=pubdate&ps=25&pn=1&index=1&order_avoided=true&platform=web&web_location=333.1387&dm_img_list=[]&dm_img_str=V2ViR0wgMS4wIChPcGVuR0wgRVMgMi4wIENocm9taXVtKQ&dm_cover_img_str=QU5HTEUgKE5WSURJQSwgTlZJRElBIEdlRm9yY2UgUlRYIDQwNzAgKDB4MDAwMDI3ODYpIERpcmVjdDNEMTEgdnNfNV8wIHBzXzVfMCwgRDNEMTEpR29vZ2xlIEluYy4gKE5WSURJQS&dm_img_inter=%7B%22ds%22:[],%22wh%22:[6094,5718,12],%22of%22:[407,814,407]%7D&w_webid=&w_rid=cb2bf01ada6394f444ad8d3b76b08a83&wts=1737984412'

def start_run(url,headers,proxy):
    print(url)
    r = requests.get(url, headers=headers,proxies=proxy,timeout=50) #常规
    html = r.content.decode()#常规
    jsont=  r.json()#常规
    # print(jsont)
    results= jsont['data']['list']['vlist']
    for i in results:
        if bool(re.search("美国单曲周榜", i['title'])) == True:
            bvid_list.append(i['bvid'])
            title_list.append(i['title'])
    sql_list = list(zip(bvid_list,title_list))
    print(sql_list)
    return sql_list

mixinKeyEncTab = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52
]

def getMixinKey(orig: str):
    '对 imgKey 和 subKey 进行字符顺序打乱编码'
    return reduce(lambda s, i: s + orig[i], mixinKeyEncTab, '')[:32]

def encWbi(params: dict, img_key: str, sub_key: str):
    '为请求参数进行 wbi 签名'
    mixin_key = getMixinKey(img_key + sub_key)
    curr_time = round(time.time())
    params['wts'] = curr_time                                   # 添加 wts 字段
    params = dict(sorted(params.items()))                       # 按照 key 重排参数
    # 过滤 value 中的 "!'()*" 字符
    params = {
        k : ''.join(filter(lambda chr: chr not in "!'()*", str(v)))
        for k, v
        in params.items()
    }
    query = urllib.parse.urlencode(params)                      # 序列化参数
    wbi_sign = md5((query + mixin_key).encode()).hexdigest()    # 计算 w_rid
    params['w_rid'] = wbi_sign
    return params

def getWbiKeys():
    '获取最新的 img_key 和 sub_key'
    headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/113.0.0.0 Safari/537.36'
        }
    proxies = {
    'https': '127.0.0.1:10809',
    'https':'127.0.0.1:7890'
    }
    resp = requests.get('https://api.bilibili.com/x/web-interface/nav',headers=headers,proxies=proxies,timeout=50) #带有代理
    # resp = requests.get('https://api.bilibili.com/x/web-interface/nav',headers=headers,timeout=50)
    resp.raise_for_status()
    json_content = resp.json()
    img_url = json_content['data']['wbi_img']['img_url']
    sub_url = json_content['data']['wbi_img']['sub_url']
    img_key = img_url.rsplit('/', 1)[1].split('.')[0]
    sub_key = sub_url.rsplit('/', 1)[1].split('.')[0]
    return img_key, sub_key

img_key, sub_key = getWbiKeys()

signed_params = encWbi(
    params={
        'foo': '114',
        'bar': '514',
        'baz': 1919810
    },
    img_key=img_key,
    sub_key=sub_key
)
query = urllib.parse.urlencode(signed_params)
def get_conn():
    """
    :return: 连接，游标
    """
    # 创建连接
    conn = pymysql.connect(host="127.0.0.1",
                           user="root",
                           password=os.getenv('MYSQL_PASSWORD', ''),
                           db="bilibili",
                           charset="utf8")
    # 创建游标
    cursor = conn.cursor()  # 执行完毕返回的结果集默认以元组显示
    return conn, cursor


def close_conn(conn, cursor):
    if cursor:
        cursor.close()
    if conn:
        conn.close()

def insert_history():
    """
        插入历史数据
    :return:
    """
    cursor = None
    conn = None
    try:
        print(f"{time.asctime()}开始插入数据")
        conn, cursor = get_conn()
        sql = "insert into web(bvid,title) values (%s,%s)"
        for i in range(0,len(sql_list)):
            cursor.execute(sql,[sql_list[i][0],sql_list[i][1]])
            print(sql_list[i][0]," ",sql_list[i][1])
        conn.commit()
        print(f"{time.asctime()}插入完毕")
    except:
        traceback.print_exc()
    finally:
        close_conn(conn, cursor)
def update_details():
    """
    更新 表
    :return:
    """
    cursor = None
    conn = None
    try:
        conn, cursor = get_conn()
        # print(f"{time.asctime()}开始更新最新数据")
        sql = "insert into web(bvid,title) values (%s,%s)"
        sql_query = "select bvid,title from web"
        cursor.execute(sql_query)
        query = cursor.fetchall()
        # print(query[0][0])
        query_list1=[]
        query_list2=[]
        for i in query:
            query_list1.append(i[0])
            query_list2.append(i[1])
        # print(query_list)
        update_list1 = [x for x in (bvid_list + query_list1) if x not in query_list1]
        update_list2 = [x for x in (title_list + query_list2) if x not in query_list2]
        update_list = list(zip(update_list1,update_list2))
        # print(update_list)
        for i in range(0,len(update_list)):
            cursor.execute(sql,[update_list[i][0],update_list[i][1]])
        # for i in bvid_list:
        #     if i not in query_list:
        #         print(i)
        # for i in sql_list:
        #     if  not cursor.execute(sql_query):
        #         for i in range(0,len(sql_list)):
        #             cursor.execute(sql,[sql_list[i][0],sql_list[i][1]])
        conn.commit()  # 提交事务 update delete insert操作
        print(f"{time.asctime()}更新最新数据完毕")
    except:
        traceback.print_exc()
    finally:
        close_conn(conn, cursor)
    return update_list

def text_input(bv,aid,cid):
    default_setting=' width="800" height="600"'
    share_url = "https://www.bilibili.com/video/{}".format(bv)
    video_url = '<iframe src="//player.bilibili.com/player.html?aid={}&bvid={}&cid={}&page=1" scrolling="no" border="0" frameborder="no" framespacing="0" allowfullscreen="true"{}> </iframe>'  .format(aid,bv,cid,default_setting)
    return share_url,video_url

def get_cid(url):
    get_cid="https://api.bilibili.com/x/player/pagelist?bvid={}&jsonp=jsonp".format(url)
    proxies = {
    'https': '127.0.0.1:10809',
    'https':'127.0.0.1:7890'
    }
    r = requests.get(get_cid, headers=headers,proxies=proxies,timeout=50)
    jsont = r.json()
    cid = jsont['data'][0]['cid']
    return cid


def get_aid(url,headers,proxy):
    # get_aid="https://api.bilibili.com/x/web-interface/archive/stat?bvid={}".format(url)
    # r = requests.get(get_aid, headers=headers,proxies=proxies)
    # jsont = r.json()
    # aid = jsont['data']['aid']
    videoinfo = requests.get(url,headers=headers,proxies=proxy,timeout=50).json() #  获取当前页视频的信息
    videoinfo = videoinfo['data']['list']['vlist'][0]
    aid = videoinfo['aid']
    return aid

def get_bv_des(url):
    text="https://www.bilibili.com/video/{}".format(url)
    # r = requests.get(text, headers=headers,proxies=proxies)
    # html = r.content.decode()
    proxies = {
        'https': '127.0.0.1:10809',
        'https':'127.0.0.1:7890'

    }
    response = requests.get(text,headers=headers,proxies=proxies,timeout=50)
    html_content = response.text

    # 创建Beautiful Soup对象
    soup = BeautifulSoup(html_content, 'html.parser')

    # 使用CSS选择器定位元素
    elements = soup.select('#v_desc > div:nth-child(1) > span')

    # 提取文本内容
    for element in elements:
        text = element.get_text(strip=True)
    # soup = BeautifulSoup(html,'lxml')
    # # text = soup.find(name = 'div',attrs={'class':'desc-info desc-v2'}).get_text()
    # # text = soup.find('div', class_='desc-info desc-v2 open').get_text()
    # # text = soup.select('#v_desc > div.basic-desc-info > span')
    # xpath_expression = '//*[@id="v_desc"]/div[1]/span/text()'
    # elements = soup.select(xpath_expression)
    # for element in elements:
    #     text = element.strip()
    # print(text)

    return text
if __name__ == '__main__':
    img_key, sub_key = getWbiKeys()

    signed_params = encWbi(
        params={
            'foo': '114',
            'bar': '514',
            'baz': 1919810
        },
        img_key=img_key,
        sub_key=sub_key
    )
    query = urllib.parse.urlencode(signed_params)
    sql_list = start_run(url_test2,headers,proxies)
    # aid = get_aid(sql_list[0][0])
    aid = get_aid(url_test2,headers,proxies)
    des = get_bv_des(sql_list[0][0])
    cid = get_cid(sql_list[0][0])
    text = text_input(sql_list[0][0],aid,cid)
    # print("aid:",aid)
    # print("cid:",cid)
    insert_history()
    update_list = update_details()
    if len(update_list):
        print(f"{time.asctime()}开始更新最新数据")
        print(update_list)
        print("分享地址:\n",text[0])
        print("iframe:\n",text[1])
        print(des)
        print(f"{time.asctime()}更新最新数据完毕")
    else:
        print("no update")
