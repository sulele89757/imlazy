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
| `PJ52CK` | pojie52_sign.py | 52pojie.cn 任意请求的完整 Cookie 请求头（脚本只取 `htVC_2132_auth`、`htVC_2132_saltkey`，可选 `htVC_2132_sid`） | 换行或 `@`、`&` 分隔 |
| `RYCK` | rainyun_sign.py | 雨云 app.rainyun.com 任意请求的完整 Cookie 请求头（需含 `rain-session` 与 `X-CSRF-Token`） | 换行或 `@`、`&` 分隔 |

通知走青龙内置的 `notify.py`，推送渠道通过青龙面板的通知配置或 `BARK_PUSH`、`DD_BOT_TOKEN`、`FSKEY` 等环境变量启用，未配置则不推送。

## 通知

统一格式：标题为脚本名（`飞牛论坛天天打卡` / `3dmgame论坛签到` / `吾爱破解每日签到` / `雨云每日签到` / `国内油价速报`），正文首行是「✅ 或 ❌ + 脚本名」和一句结论，空一行后是该次运行的完整明细。

登录类脚本（fnnas_sign.py、3dmgame.py、pojie52_sign.py、rainyun_sign.py）用 `from notify import send` 推日志，这个模块**由青龙面板自带**，仓库里不放副本。若把项目的 notify.py 一起订阅进面板，虽然脚本能 `import` 到，但订阅清单会把每个 `.py` 文件都列成一次「添加成功」的任务项，多出一堆无意义任务；因此本仓库不含 notify.py。面板外本地运行时 import 失败，脚本打印 `发送通知消息失败：No module named 'notify'` 后继续执行，不影响签到结果。

oil_price.py 直接调青龙内置的 `QLAPI`，渠道由面板「通知设置」决定。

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
python pojie52_sign.py          # 吾爱破解正常签到
python pojie52_sign.py --dry-run # 只校验登录态、WAF 与任务入口，不提交签到
python rainyun_sign.py          # 雨云签到（需已装 selenium，且有图形环境）
python rainyun_sign.py --dry-run # 只查状态与积分，不启动浏览器、不提交签到
python 3dmgame.py
```

建议定时（青龙里填 cron 表达式）：

| 脚本 | cron | 说明 |
| --- | --- | --- |
| fnnas_sign.py | `5 0 * * *` | 脚本头部注释同值；不建议卡零点附近，论坛对异常打卡有风控 |
| 3dmgame.py | `0 9 */8 * * *` | 脚本头部注释同值 |
| pojie52_sign.py | `5 13 * * *` | 脚本头部注释同值；每天一次即可，首次运行后次日定时需与首次运行间隔满 24 小时 |
| rainyun_sign.py | `5 9 * * *` | 脚本头部注释同值；每天一次即可，需要图形环境（Linux 无桌面用 Xvfb） |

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

### pojie52_sign.py

吾爱破解论坛（52pojie.cn）每日「签到红包任务」。仅依赖 `requests`，不需要 Node.js 或浏览器。

- 首页 `img.qq_bind` 图标：`qds.png` 为今日未签到，`wbs.png` 为已签到；同时校验 `discuz_uid` 非 0 与退出链接，避免把掉登录误判为未签到。
- 未签到时申请 `home.php?mod=task&do=apply&id=2`；该任务申请即自动完成并发放奖励，只有申请页未给出完成提示时才补走 `do=draw&id=2`。
- 提交后重新打开首页复查，图标变为 `wbs.png` 才判成功，不以单独一句提示文案判成功。
- 任务页前置 WZWS WAF：脚本用纯 Python 完成 JS 挑战的动态参数、指纹校验与通行 Cookie 换发；若站点升级为需要人工完成的图形/滑块验证，或返回 403，会直接失败停止，不循环硬试。
- 重复运行是幂等的：当天已签到只读首页即返回「今日已签到」，不会再次申请或领奖。
- 支持 `--dry-run`：只读首页与任务页，验证登录态、WAF 与任务入口，不提交申请或领奖，也不推送通知。
- 仅对只读请求和领奖请求做有限次数网络抖动重试；申请请求不自动重放，避免提交后响应丢失时重复申请。

### rainyun_sign.py

雨云（app.rainyun.com）每日签到，领取 500 积分。基于 [LeapYa/Rainyun-Qiandao](https://github.com/LeapYa/Rainyun-Qiandao) 验证过的思路精简重写为青龙单文件脚本，改用 Cookie 驱动、不存账号密码；不含代理池、截图、多通知渠道等无关功能。

- 先用 `requests` 只读查询 `/user/reward/tasks`：当日已签到（`Status=2`）直接返回，不启动浏览器；未签到（`Status=1`）才进入浏览器流程。
- 浏览器用 Selenium 启动有头 Chrome：关闭 `AutomationControlled` 与 `enable-automation` 开关，不注入 stealth/指纹脚本，只清理 ChromeDriver 的 `cdc_` 标记——Cap 会把篡改浏览器特征判为自动化。
- 进入积分页后点「去签到」→ 选 `500 积分` → 点击 Cap 组件 shadowRoot 内的 `.captcha-trigger`（点击触发模式）→ 轮询状态区出现「已领取」或任务变「已完成」才算成功。
- 重复运行是幂等的：当天已签到只读查询即返回，不会再次领奖。
- 支持 `--dry-run`：只查询状态与积分，不启动浏览器、不提交签到、不推送通知。
- 依赖 `requests` 与 `selenium`；Linux 无桌面的青龙需要安装 Chrome/ChromeDriver 并用 Xvfb 提供 `DISPLAY`。若 Cap 仍判定为自动化浏览器，脚本会超时失败并通知，不会误报成功。

### oil_price.py

每日国内成品油调价速报：抓取国家发改委公告，生成本轮调价日历、幅度与每升折算，并预估下一轮方向。通知标题在公告当天取当日官方结果，其余日期取下一轮预估结论（方向与吨幅），无预估数据时显示「预估待定」。详见文件头注释。

## 已知问题与注意事项

- **飞牛论坛公告明确写着「请勿使用插件打卡，异常打卡经核实将会扣除飞牛币」**，`fnnas_sign.py` 本质仍是自动打卡，被核实后可能被扣币，风险自负。
- **吾爱破解任务页明确写着**：「禁止使用非人工签到，如浏览器脚本插件自动签到、服务器挂机签到、签到网站签到等，对于严重重复签到会对账号做禁言处理。」`pojie52_sign.py` 仍属自动化签到，每天只运行一次，风险自负。
- `pojie52_sign.py` 的 WAF 指纹与页面结构是 2026-12 实测值，站点升级后可能失效；失效时会明确报 WAF/页面结构错误，不会假报成功。Cookie 失效后重新抓取并更新 `PJ52CK` 即可。
- cookie 会过期（Discuz 侧一般一个月左右），失效后脚本会明确提示 `cookie 已失效（页面显示未登录），请重新抓取 FNNASCK`，重新抓取后更新环境变量即可。
- 站点模板或插件改版会导致页面特征失效，此时脚本会报「插件页面结构可能已变化」而不是静默成功。
- Windows 本地运行若中文日志乱码，执行前设置 `$env:PYTHONIOENCODING="utf-8"`。
