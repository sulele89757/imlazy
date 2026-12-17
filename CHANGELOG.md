# 变更记录

## [未发布]
### 新增
- 新增 `rainyun_sign.py`：雨云每日签到精简脚本。基于 LeapYa/Rainyun-Qiandao 验证过的思路重写为青龙单文件风格，改用 Cookie 驱动（不存账号密码）；只读查询任务状态，已签则跳过，未签才用 Selenium 干净浏览器领取 500 积分并完成 Cap 点击验证，完成后复查并通知；支持多账号、`--dry-run` 与幂等跳过。新增依赖 `selenium`，Linux 无桌面需 Xvfb，不涉及迁移。
- 新增 `pojie52_sign.py`：吾爱破解每日签到脚本。纯 Python 处理任务页的 WZWS WAF 动态挑战，校验首页登录态与 `qds.png`/`wbs.png` 签到状态，申请每日签到红包任务并在必要时补领奖励，最后复查首页；支持当天已签幂等跳过、多账号、`--dry-run`、有限网络重试与青龙 `notify` 推送。仅依赖 `requests`，不涉及配置迁移。

### 修复
- `rainyun_sign.py` 修复「假成功」：原判定扫整页 body，把绑定邮箱/手机等其它任务的「已完成」误当作签到成功；改为只认签到弹窗自己的状态区，且最终成功必须以 API 复查为准（status 变 2 或积分增加），页面文案仅作诊断。新增逐轮诊断日志（弹窗状态、任务行、Cap 组件数、疑似拦截词）和启动时的环境诊断（脚本绝对路径、工作目录、DISPLAY、参数），便于定位定时任务找不到脚本或 Cap 未通过的问题。无配置迁移。
- `rainyun_sign.py` 修复定时任务中 `session not created: Chrome instance exited`：青龙裸 `task xxx.py` 命令不会设置 DISPLAY，导致有头 Chrome 启动失败。新增 `ensure_display()`，在 Linux 无 DISPLAY 时自动拉起 Xvfb(:99) 并设置 DISPLAY，定时任务命令无需再写 `xvfb-run -a`；Xvfb 不可用时抛出明确兜底提示。Windows/已有 DISPLAY 时跳过。无配置迁移。
- `oil_price.py` 通知标题改用当前结论：公告当天显示当日官方结果，其余日期显示下一轮预估的方向与吨幅，无预估数据时显示「预估待定」；不再把上一次调价日的「不作调整」或涨跌结果用于后续日期的标题。不涉及配置迁移。
