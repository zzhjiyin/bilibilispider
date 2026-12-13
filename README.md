# bilibilispider

抓取 B 站 UP 主「木JJ」的《美国单曲周榜》视频，自动转载到 WordPress 博客。

## 目录

| 文件 | 说明 |
| :--- | :--- |
| `billboard_weekly.py` | 主脚本：拉取投稿列表 → 筛选新视频 → 在 WordPress 去重 → 通过 REST API 发布 |
| `extract_bili_cookie.js` | 可选工具：从开启了远程调试的 Chrome 中读取 B 站 Cookie 并写入 `.env` |
| `.env.example` | 配置模板（隐私信息都放在 `.env`，不入库） |
| `legacy/` | 早期版本的爬虫脚本（2021–2025），仅作留档 |

## 功能

- 每次运行时动态计算 WBI 签名（`/x/space/wbi/arc/search`），不依赖写死的签名链接
- 只处理最近 `MAX_AGE_DAYS` 天内、标题含 `BILI_TITLE_KEYWORD` 的视频
- 以 WordPress 已有文章为准去重（按 BV 号和标题），重复运行不会发重复文章
- 文章标题按视频发布日期的 ISO 年/周生成：`转载：Billboard {年}第{周}周「木JJ出品」`
- 正文为两个「自定义 HTML」块：B 站播放器 iframe + 视频文案与原地址链接
- 文案取自视频标题中「第X周」之后、「「木JJ出品」」之前的部分
- 发布成功或失败时弹出 Windows 桌面通知，日志写入 `logs/`
- 可选：发布成功后写入本地 MySQL 记录

## 安装

```powershell
pip install -r requirements.txt
copy .env.example .env   # 然后编辑 .env
```

### `.env` 配置

| 变量 | 说明 |
| :--- | :--- |
| `BILI_COOKIE` | B 站登录 Cookie，至少包含 `SESSDATA`、`bili_jct`、`buvid3`。不带 Cookie 会被风控（`-352`） |
| `WP_BASE` | WordPress 站点地址 |
| `WP_USER` / `WP_APP_PASSWORD` | WordPress 用户名和**应用密码**（用户 → 个人资料 → 应用密码） |
| `WP_CATEGORIES` / `WP_TAGS` | 文章分类、标签 ID，逗号分隔 |
| `MYSQL_*` | 可选的本地 MySQL 记录；`MYSQL_ENABLED=0` 可关闭 |

### 获取 B 站 Cookie

1. 在已登录 B 站的浏览器中打开 https://www.bilibili.com ，按 F12 → Network，刷新页面
2. 点开 `nav` 请求 → Request Headers → 复制 `cookie` 的整段值
3. 写入 `.env`：`BILI_COOKIE=...`

## 使用

```powershell
python billboard_weekly.py                       # 正常运行
python billboard_weekly.py --dry-run             # 只打印将要发布的内容
python billboard_weekly.py --force-bvid BV1xxxx  # 手动补发指定视频
```

### Windows 定时任务（示例：每周二、周三 22:00，错过后开机补跑）

```powershell
$a = New-ScheduledTaskAction -Execute 'pythonw.exe' -Argument '"<路径>\billboard_weekly.py"' -WorkingDirectory '<路径>'
$t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Tuesday,Wednesday -At 22:00
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable
Register-ScheduledTask -TaskName BillboardWeekly -Action $a -Trigger $t -Settings $s
```

> 站点未启用 `/wp-json/` 伪静态时，脚本使用 `?rest_route=` 形式访问 REST API。
