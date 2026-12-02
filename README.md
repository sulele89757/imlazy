# imlazy

青龙面板（或任意服务器）上跑的 Discuz 论坛 / 插件自动化脚本集合，另含一个油价速报脚本。每个脚本独立运行，通过环境变量读取 cookie，结果输出到日志并通过青龙通知推送。

当前状态：可用。各脚本均已在本地实测跑通，尚未在青龙面板上验证。

## 技术栈

| 项目 | 说明 |
| --- | --- |
| 语言 | Python 3（本机开发验证版本 3.12.10） |
| 依赖 | `requests`（必需）；`lxml`（仅 3dmgame.py 需要） |
| 通知 | 走青龙面板内置能力，仓库**不内置** notify.py，见下方「通知」一节 |

## 环境要求

- Python 3.8 及以上
- 能访问对应站点（脚本直连目标站，不经过本地代理）
- 需要的环境变量见下表

## 安装与配置

```bash
pip install requests
# 仅运行 3dmgame.py 时需要
pip install lxml
```

cookie 获取方式：浏览器登录站点后按 F12 打开开发者工具，在 Network 里找到目标请求，复制请求头中 `Cookie` 的完整内容（一整行，含所有键值对）。

在青龙面板「环境变量」中按脚本要求添加变量：

| 变量名 | 适用脚本 | 内容 | 多账号 |
| --- | --- | --- | --- |
| `FNNASCK` | fnnas_sign.py | 飞牛论坛任意请求的完整 Cookie 请求头 | 换行或 `@`、`&` 分隔 |
| `BBS3DMCK` | 3dmgame.py | 3DM 论坛任意请求的完整 Cookie 请求头 | 换行或 `@`、`&` 分隔 |
| `MOTOLA_COOKIE` / `MOTOLA_USER` / `MOTOLA_PASS` | motola_checkin.py | 摩托啦站点 Cookie 与重登账号密码 | 不支持多账号 |

通知走青龙内置的 `notify.py`，推送渠道通过青龙面板的通知配置或 `BARK_PUSH`、`DD_BOT_TOKEN`、`FSKEY` 等环境变量启用，未配置则不推送。

## 通知

统一格式：标题为脚本名（`飞牛论坛天天打卡` / `3dmgame论坛签到` / `Motola`），正文首行是「✅ 或 ❌ + 脚本名」和一句结论，空一行后是该次运行的完整明细。

登录类脚本（fnnas_sign.py、3dmgame.py）用 `from notify import send` 推日志，这个模块**由青龙面板自带**，仓库里不放副本。若把项目的 notify.py 一起订阅进面板，虽然脚本能 `import` 到，但订阅清单会把每个 `.py` 文件都列成一次「添加成功」的任务项，多出一堆无意义任务；因此本仓库不含 notify.py。面板外本地运行时 import 失败，脚本打印 `发送通知消息失败：No module named 'notify'` 后继续执行，不影响签到结果。

oil_price.py 与 motola_checkin.py 直接调青龙内置的 `QLAPI`（motola 在 `QLAPI` 不可用时退回 `notify` 模块），渠道由面板「通知设置」决定。

## 青龙任务名

青龙订阅拉取脚本时，**任务名取自脚本首行注释块里的 `name:` 字段**（同 `cron:` 字段），不是文件名。没有该字段就只能拿到 `xxx.py -> 添加成功` 这类以文件名为准的任务名。

各脚本首行注释块已按此格式写好：

```python
"""
飞牛论坛天天打卡
功能：...
cron: 5 0 * * *
"""
```

即第一行直接写中文任务名，`cron:` 单独一行。旧写法（`作者/日期/网站` 打头）会让面板把 `作者：...` 当成任务名，已一并改掉。

## 启动/运行

```bash
python fnnas_sign.py            # 正常打卡
python fnnas_sign.py --dry-run  # 只校验登录态与令牌，不提交打卡
python 3dmgame.py
python motola_checkin.py        # 摩托啦签到
```

建议定时（青龙里填 cron 表达式）：

| 脚本 | cron | 说明 |
| --- | --- | --- |
| fnnas_sign.py | `5 0 * * *` | 脚本头部注释同值；不建议卡零点附近，论坛对异常打卡有风控 |
| 3dmgame.py | `0 9 */8 * * *` | 脚本头部注释同值 |
| motola_checkin.py | `15 8 * * *` | 脚本头部注释同值 |

## 脚本说明

### fnnas_sign.py

飞牛私有云论坛（club.fnnas.com）「天天打卡」插件签到。

- 打开插件页 → 校验登录态 → 解析打卡按钮里的 `sign` 令牌 → 访问该令牌完成打卡 → 重开插件页对比「累计打卡」天数确认结果。
- 登录态判断只看页面 JS 变量 `discuz_uid`：cookie 失效时该页**仍返回 200，也仍有打卡按钮和游客令牌**，靠提示文案判断会误判成功。
- 已打卡判断同时匹配按钮 `href` 与「点击打卡」文案：打卡后按钮仍保留 `sign` 令牌，只认 `href` 会重复提交。
- 重复运行是幂等的，当天已打卡会直接提示「今日已经打卡，无需重复打卡」。
- 支持 `--dry-run` 试运行。

### 3dmgame.py

3DM 论坛签到、抽奖与论坛任务（原作 https://github.com/lksky8/sign-ql/ ，有改动）。含 3DM 的 `yxd_token` 风控引导页识别。

### oil_price.py

每日国内成品油调价速报：抓取国家发改委公告，生成本轮调价日历、幅度与每升折算，并预估下一轮方向。详见文件头注释。

### motola_checkin.py

「摩托啦」（www.motola.cn）每日签到，单站点，直接运行不需要额外参数。

- 流程：首页取 `ajax_nonce` → POST `action=zb_user_qiandao` → 解析 `status`（1 成功、0 今日已签）→ 拉 `/user/coin/` 读积分余额。
- Cookie 失效时自动重登：取验证码图交给自建的 ddddocr 服务识别 → POST `action=zb_user_login`，最多重试 10 次验证码，成功后用 QLAPI 把新 Cookie 写回环境变量。
- 依赖自建 OCR 服务（`ddddocr-fastapi`，默认 `http://ddddocr-fastapi:8000/ocr`），服务不可达时只剩「已登录且未过期」这一条路径可用。

## 已知问题与注意事项

- **飞牛论坛公告明确写着「请勿使用插件打卡，异常打卡经核实将会扣除飞牛币」**，`fnnas_sign.py` 本质仍是自动打卡，被核实后可能被扣币，风险自负。
- cookie 会过期（Discuz 侧一般一个月左右），失效后脚本会明确提示 `cookie 已失效（页面显示未登录），请重新抓取 FNNASCK`，重新抓取后更新环境变量即可。
- 站点模板或插件改版会导致页面特征失效，此时脚本会报「插件页面结构可能已变化」而不是静默成功。
- Windows 本地运行若中文日志乱码，执行前设置 `$env:PYTHONIOENCODING="utf-8"`。
