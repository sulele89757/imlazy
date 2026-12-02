# -*- coding: utf-8 -*-
"""
任务名称
name: 飞牛论坛天天打卡
功能：获取当日打卡令牌并完成签到，输出签到前后的打卡动态与本次奖励
食用方法：登录论坛后，浏览器 F12 打开抓包，复制任意 club.fnnas.com 请求的 Cookie 请求头完整内容
变量：FNNASCK='cookie'  多个账号用换行（或 @ &）分割，青龙面板「环境变量」里填该名称
注意：论坛公告明确「请勿使用插件打卡」，本脚本仍属自动打卡，存在被核实后扣除飞牛币的风险，请自行权衡
cron: 5 0 * * *
"""

import os
import re
import sys
import time

import requests

BASE = 'https://club.fnnas.com/'
SIGN_PAGE = BASE + 'plugin.php?id=zqlj_sign'

# 未登录与掉登录态时页面结构一致：discuz_uid 为 0、无「我的打卡动态」区块、
# 但打卡按钮与游客令牌照常输出，因此不能靠「您需要先登录」或按钮文案判断，只能看 discuz_uid
UID_RE = re.compile(r"discuz_uid = '(\d+)'")

# 打卡按钮：<a href="plugin.php?id=zqlj_sign&sign=令牌" class="btna">点击打卡</a>。
# 注意打卡后按钮仍保留 sign 令牌，文案变为「今日已打卡」且此时再访问令牌会返回错误页，
# 因此必须同时匹配 href 与按钮文案，只以 href 判断会重复提交
SIGN_TOKEN_RE = re.compile(r'plugin\.php\?id=zqlj_sign&(?:amp;)?sign=([0-9a-f]+)" class="btna">\s*点击打卡')

# 「我的打卡动态」区块里的统计行，形如 <li>累计打卡：227天</li>
STAT_RE = re.compile(r'<li>([^<>：]+)：\s*([^<>]*)</li>')


class CookieInvalid(Exception):
    """cookie 失效或页面结构无法识别时抛出，供上层输出明确失败原因。"""


SITE_NAME = '飞牛论坛天天打卡'
# 本次执行的状态汇总，收集阶段由 Log 填写，通知与日志共用同一份结论
RESULT = {'ok': None, 'line': ''}

send_msg = ''


def Log(cont='', ok=None, brief=None):
    """统一收集本次执行记录，main 结束时打印，便于青龙等平台留存日志。

    参数：
        cont：追加到通知正文的一行
        ok：True 记成功、False 记失败、None 表示该行只进日志不算结论
        brief：成功/失败结论里给用户看的一句摘要，缺省用 cont
    """
    global send_msg
    send_msg += cont + '\n'
    if ok is not None:
        RESULT['ok'] = ok
        RESULT['line'] = brief or cont


def notify_body():
    """按统一风格拼通知正文：首行状态徽标加站点名，随后是本次执行明细。"""
    mark = '✅' if RESULT['ok'] else '❌'
    return f"{mark} {SITE_NAME}\n{RESULT['line']}\n\n{send_msg.strip()}"


class FnSign:
    """飞牛论坛天天打卡：负责登录态校验、当日状态判断与打卡提交。"""

    def __init__(self, cookie):
        self.session = requests.Session()
        self.session.headers.update({
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Referer': BASE,
            'Upgrade-Insecure-Requests': '1',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36',
            # cookie 原样放进请求头：Discuz 的 auth/saltkey 等字段缺一不可，
            # 交给 requests 的 cookie 解析器反而可能丢键，因此不走 cookiejar
            'Cookie': cookie.strip(),
        })

    def get_checked(self, url):
        """GET 插件页并校验登录态。

        未登录时插件页与登录页结构几乎一致（同样有打卡按钮、同样返回 200），
        只有 discuz_uid 会变成 0 且页面没有「我的打卡动态」，因此以这两点作为掉登录判据。
        """
        resp = self.session.get(url, timeout=20)
        # 站点声明 utf-8，requests 偶发按 ISO-8859-1 猜测，这里强制指定
        resp.encoding = 'utf-8'
        html = resp.text
        uid = UID_RE.search(html)
        if not uid or uid.group(1) == '0' or '我的打卡动态' not in html:
            raise CookieInvalid('cookie 已失效（页面显示未登录），请重新抓取 FNNASCK')
        return html

    def username(self, html):
        """从页面头部「访问我的空间」头像链接之后读取当前账号昵称，用于多账号日志区分。"""
        match = re.search(r'id="umnav".*?</a>\s*([^\s<]+)', html, re.S)
        return match.group(1).strip() if match else '未知用户'

    def stats(self, html):
        """解析「我的打卡动态」，返回 {项目名: 值} 字典，如 {'累计打卡': '227天'}。"""
        return {k.strip(): v.strip() for k, v in STAT_RE.findall(html)}

    def sign(self, dry_run=False):
        """执行一次打卡。

        参数：
            dry_run：为 True 时只解析登录态与令牌，不访问 sign 链接提交打卡
        返回：
            打卡成功或今日已打卡返回 True；提交后数据未变化返回 False；dry_run 返回 None
        """
        html = self.get_checked(SIGN_PAGE)

        before = self.stats(html)
        for key in ('最近打卡', '连续打卡', '累计打卡', '最近奖励'):
            if key in before:
                Log(f'打卡前 {key}：{before[key]}')

        match = SIGN_TOKEN_RE.search(html)
        if not match:
            # 按钮文案为「今日已打卡」时说明当天已签过，此时再访问 sign 令牌会被服务端判定为重复打卡
            if '今日已打卡' in html:
                Log('今日已经打卡，无需重复打卡', ok=True)
                return True
            raise CookieInvalid('页面中既没有「点击打卡」按钮也没有「今日已打卡」提示，插件页面结构可能已变化')

        if dry_run:
            # 试运行不提交打卡，只用明细记录，不能打成功徽标推成「✅ 打卡成功」的通知
            Log(f'试运行：解析到打卡令牌 {match.group(1)}，未提交打卡')
            return None

        # 令牌是一次性的，且与 formhash 一同由服务端签发，直接带原 cookie 访问即可提交
        self.session.get(BASE + f'plugin.php?id=zqlj_sign&sign={match.group(1)}', timeout=20)
        # 提交后重新打开插件页读取最新「我的打卡动态」，以累计天数变化作为成功判据，
        # 不依赖打卡结果页的具体提示文案（文案随插件版本变化）
        after = self.stats(self.get_checked(SIGN_PAGE))
        Log(f'打卡后 最近打卡：{after.get("最近打卡", "未知")}，最近奖励：{after.get("最近奖励", "未知")}，'
            f'连续打卡：{after.get("连续打卡", "未知")}，累计打卡：{after.get("累计打卡", "未知")}')
        if before.get('累计打卡') == after.get('累计打卡'):
            Log('打卡结果异常：累计打卡天数未变化，请手动到网页确认', ok=False)
            return False
        # 成功结论里带上本次拿到的奖励，通知首行一眼能看出结果
        reward = after.get('最近奖励', '未知')
        Log('打卡成功', ok=True, brief=f'打卡成功，本次获得 {reward}')
        return True


def send_notification_message():
    """调用青龙自带的 notify 发送通知，本地运行（无 notify 模块）时静默跳过，不影响打卡结果。"""
    try:
        from notify import send
        send(SITE_NAME, notify_body())
    except Exception as e:
        print(f'发送通知消息失败：{e}')


def main():
    """读取 FNNASCK 环境变量，逐个账号执行打卡，单账号异常不影响后续账号。

    命令行附加 --dry-run 时只校验登录态与令牌解析，不实际提交打卡。
    """
    dry_run = '--dry-run' in sys.argv
    cookie_env = os.getenv('FNNASCK', '').strip()
    if not cookie_env:
        Log('未填入 FNNASCK 变量', ok=False)
        print(send_msg)
        # 配置缺失属于必须通知的失败，任何模式下都要推送
        send_notification_message()
        return

    cookies = [c.strip() for c in re.split(r'[\n@&]+', cookie_env) if c.strip()]
    print(f'共发现 {len(cookies)} 个账号')
    ok_count = 0
    fail_lines = []
    for index, cookie in enumerate(cookies, 1):
        Log(f'--- 第 {index} 个账号 ---')
        try:
            FnSign(cookie).sign(dry_run=dry_run)
            ok_count += 1
        except CookieInvalid as e:
            Log(f'第 {index} 个账号失败：{e}', ok=False)
            fail_lines.append(f'第 {index} 个账号：{e}')
        except Exception as e:
            Log(f'第 {index} 个账号执行异常：{e}', ok=False)
            fail_lines.append(f'第 {index} 个账号：{e}')
        if index < len(cookies):
            time.sleep(5)

    # 多账号时用汇总结论收尾，避免最终 ✅/❌ 取决于最后一个账号的运气
    if len(cookies) > 1:
        if fail_lines:
            Log('\n'.join(fail_lines), ok=False, brief=f'{ok_count} 个账号成功，{len(fail_lines)} 个账号失败')
        elif not dry_run:
            Log(f'{ok_count} 个账号全部完成', ok=True)

    print(send_msg)
    # 试运行只是本地校验，不推送通知
    if not dry_run:
        send_notification_message()


if __name__ == '__main__':
    main()
