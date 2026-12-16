# -*- coding: utf-8 -*-
"""
任务名称
name: 吾爱破解每日签到
功能：领取每日签到红包任务并自动领奖，输出签到前后的首页状态与任务提示
食用方法：登录 52pojie.cn 后，浏览器 F12 → Network → 刷新 → 复制主请求 Request Headers 里的 Cookie 整行
变量：PJ52CK='cookie'  多个账号用换行（或 @ &）分割，青龙面板「环境变量」里填该名称
依赖：仅 requests，无需 Node.js 或浏览器
定时规则：每天一次即可；首次手动运行后，次日定时需与首次运行间隔满 24 小时
注意：站方任务说明明确禁止非人工签到，包括脚本、挂机、代签网站；严重重复签到可能被禁言，请自行权衡
cron: 5 13 * * *
"""

import html as html_lib
import json
import os
import random
import re
import sys
import time
from urllib.parse import urljoin

import requests


SITE_NAME = '吾爱破解每日签到'
BASE = 'https://www.52pojie.cn/'
TASK_PAGE = BASE + 'home.php?mod=task'
# 首页「领取今日签到奖励」的实际入口；固定任务 id=2，公告只在任务页出现
APPLY_URL = BASE + 'home.php?mod=task&do=apply&id=2&referer=%2F'
DRAW_URL = BASE + 'home.php?mod=task&do=draw&id=2'
WAF_VERIFY_PATH = '/waf_zw_verify'
TASK_NAME = '每日签到红包任务'

# 只取登录必需的三个字段：多余字段可能含浏览器本地状态或过期的 wzws_sid，
# 后者由站点动态换发，原样带入反而可能干扰验证。Cookie 值不会写入日志。
AUTH_COOKIE = 'htVC_2132_auth'
SALT_COOKIE = 'htVC_2132_saltkey'
SID_COOKIE = 'htVC_2132_sid'

UID_RE = re.compile(r"discuz_uid\s*=\s*['\"]?(\d+)")
MSG_BOX_RE = re.compile(r'<div[^>]*\bid=["\']messagetext["\'][^>]*>(.*?)</div>', re.S | re.I)

# 2026-12 实测：任务页对普通 requests 返回 WAF JS 挑战，需完成动态验证后才返回真实任务页。
# 请求头与下方指纹保持一致，不随本机浏览器版本变化，避免特征自相矛盾。
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,'
              'image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    'sec-ch-ua': '"Chromium";v="128", "Not;A=Brand";v="24", "Google Chrome";v="128"',
    'sec-ch-ua-mobile': '?0',
    'sec-ch-ua-platform': '"Windows"',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Sec-Fetch-User': '?1',
    'Upgrade-Insecure-Requests': '1',
    # 显式关闭连接，避免长连接被 WAF/CDN 重置后卡住后续请求
    'Connection': 'close',
}


class CookieInvalid(Exception):
    """Cookie 失效或登录态无法确认，需要重新抓取 PJ52CK。"""


class SiteBlocked(Exception):
    """WAF 验证失败、触发人工验证码或页面结构异常。"""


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


# ---------------------------------------------------------------------------
# WZWS WAF 动态挑战
# ---------------------------------------------------------------------------

# 挑战页是浏览器 JS 生成的动态参数，不是固定令牌。当前页面形如：
#   wzwsquestion='21535', wzwsfactor='54515', base64_chars='动态 64 位码表',
#   dynamicapi='/waf_zw_verify', dynamicurl='/home.php?mod=task'
# wzwsquestion 可能是算术题编码，按下文 calc_answer 的滚动公式生成 answer；
# 设备指纹各段的 verify 由段落内容按 timestamp 末位加权得到，再用动态码表做 base64。
WAF_FIELD_RES = {
    'question': re.compile(r"wzwsquestion\s*=\s*'([^']+)'"),
    'factor': re.compile(r"wzwsfactor\s*=\s*'([^']+)'"),
    'alphabet': re.compile(r"base64_chars\s*=\s*'([^']+)'"),
    'api': re.compile(r"dynamicapi\s*=\s*'([^']+)'"),
}
WAF_VERIFY_RE = re.compile(r'waf_zw_verify')
# 通过第一层 JS 挑战后仍可能被要求人工完成图形或滑块验证，脚本到此为止，不识别也不重试
WAF_HUMAN_RE = re.compile(r'waf_text_verify|waf_slider_verify|请完成安全验证|验证码访问')


def _is_waf_challenge(text):
    """判断是否为待求解的 WAF JS 挑战页，而不是需要人工验证的验证码页。"""
    return 'wzwsquestion' in text and 'waf_zw_verify' in text


def _calc_waf_answer(question, factor):
    """按挑战页 JS 的滚动公式，由 wzwsquestion 与 wzwsfactor 生成 answer 标签。"""
    value, weight = 0, 1
    for pos, char in enumerate(question):
        value = 2 * (value + ord(char))
        weight = 2 * (weight + pos + 1)
    return 'WZWS_CONFIRM_PREFIX_LABEL%d' % (value * int(factor) + weight)


def _encode_dynamic_base64(data, alphabet):
    """用挑战页下发的自定义 64 位码表做 Base64 编码；与标准库的码表顺序不同。"""
    out = []
    length = len(data)
    pos = 0
    while pos < length:
        first = data[pos]
        pos += 1
        if pos == length:
            out.append(alphabet[first >> 2])
            out.append(alphabet[(first & 3) << 4])
            out.append('==')
            break
        second = data[pos]
        pos += 1
        if pos == length:
            out.append(alphabet[first >> 2])
            out.append(alphabet[((first & 3) << 4) | ((second & 0xf0) >> 4)])
            out.append(alphabet[(second & 0xf) << 2])
            out.append('=')
            break
        third = data[pos]
        pos += 1
        out.append(alphabet[first >> 2])
        out.append(alphabet[((first & 3) << 4) | ((second & 0xf0) >> 4)])
        out.append(alphabet[((second & 0xf) << 2) | ((third & 0xc0) >> 6)])
        out.append(alphabet[third & 0x3f])
    return ''.join(out)


def _waf_fingerprint(timestamp, answer, user_agent):
    """构造 WAF 需要的设备指纹载荷；静态字段与 HEADERS 的浏览器版本配套。

    参数：
        timestamp：当前毫秒时间戳，verify 权重取它对 10 取模（0 按 10）
        answer：_calc_waf_answer 生成的挑战答案
        user_agent：当前会话的 User-Agent，需与请求头一致
    返回：
        可直接 JSON 序列化的字典；各设备段落在本函数内补齐 verify 字段。
    """
    weight = (timestamp % 10) or 10
    plugins_details = [
        {'name': 'PDF Viewer', 'description': 'Portable Document Format', 'filename': 'internal-pdf-viewer',
         'mimetypes': [{'type': 'application/pdf', 'suffixes': 'pdf'}, {'type': 'text/pdf', 'suffixes': 'pdf'}]},
        {'name': 'Chrome PDF Viewer', 'description': 'Portable Document Format', 'filename': 'internal-pdf-viewer',
         'mimetypes': [{'type': 'application/pdf', 'suffixes': 'pdf'}, {'type': 'text/pdf', 'suffixes': 'pdf'}]},
        {'name': 'Chromium PDF Viewer', 'description': 'Portable Document Format', 'filename': 'internal-pdf-viewer',
         'mimetypes': [{'type': 'application/pdf', 'suffixes': 'pdf'}, {'type': 'text/pdf', 'suffixes': 'pdf'}]},
        {'name': 'Microsoft Edge PDF Viewer', 'description': 'Portable Document Format', 'filename': 'internal-pdf-viewer',
         'mimetypes': [{'type': 'application/pdf', 'suffixes': 'pdf'}, {'type': 'text/pdf', 'suffixes': 'pdf'}]},
        {'name': 'WebKit built-in PDF', 'description': 'Portable Document Format', 'filename': 'internal-pdf-viewer',
         'mimetypes': [{'type': 'application/pdf', 'suffixes': 'pdf'}, {'type': 'text/pdf', 'suffixes': 'pdf'}]},
    ]
    plugin_names = [item['name'] for item in plugins_details]

    fp_infos = {
        'errors': {},
        'plugins': {
            'details': plugins_details,
            'names': plugin_names,
            'fp': '9772d5556d57fcc8177f76029bfd92ef',
        },
        'fonts': {
            'names': ['Arial', 'Arial Black', 'Calibri', 'Comic Sans MS', 'Courier New', 'Georgia',
                      'Helvetica', 'Impact', 'Segoe UI', 'Tahoma', 'Times New Roman', 'Verdana'],
            'fp': '1b16b21419cf4eed8bdae341d01ae629',
        },
        'screenObject': {
            'screenResolution': [1920, 1080],
            'availableScreenResolution': [1920, 1040],
            'colorDepth': 24,
            'availTop': 0,
            'availLeft': 0,
            'isExtended': False,
            'pixelDepth': 24,
            'orientation': {'angle': 0, 'type': 'landscape-primary'},
        },
        'intlObject': {
            'locale': 'zh-CN',
            'calendar': 'gregory',
            'numberingSystem': 'latn',
            'timeZone': 'Asia/Shanghai',
            'year': 'numeric',
            'month': 'numeric',
            'day': 'numeric',
            'timezoneOffset': -480,
        },
        'touchSupport': [0, False, False],
        'audio': '124.04347527516074',
        'webdriver': False,
        'webGL': {
            'webgl_version': 'WebGL 1.0 (OpenGL ES 2.0 Chromium)',
            'webgl_vendor_and_renderer': 'Google Inc. (NVIDIA)~ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Laptop GPU Direct3D11 vs_5_0 ps_5_0, D3D11)',
            'webgl_unmasked_renderer': 'ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Laptop GPU Direct3D11 vs_5_0 ps_5_0, D3D11)',
            'webgl_unmasked_vendor': 'Google Inc. (NVIDIA)',
            'webgl_aliased_point_size_range': [1, 1024],
            'webgl_fragment_shader_medium_int_precision_rangeMax': 30,
            'webgl_fragment_shader_medium_int_precision_rangeMin': 31,
            'fp': 'ba6faa254e58a06a3de7ed87b7f1f4e5',
        },
        'canvas': {
            'canvas_winding': True,
            'fp': '5f1789b44d2008b266b283ffa91bb040',
        },
        'deviceInfos': {
            'deviceMemory': 8,
            'hardwareConcurrency': 16,
        },
        'storageObject': {
            'localStorage': True,
            'openDatabase': False,
            'indexedDb': True,
            'sessionStorage': True,
            'addBehavior': False,
        },
        'navigatorObject': {
            'userAgent': user_agent,
            'platform': 'Win32',
            'vendor': 'Google Inc.',
            'language': 'zh-CN',
            'languages': ['zh-CN', 'zh', 'en'],
            'productSub': '20030107',
        },
        'functions': {
            'eval_tostring_length': 33,
        },
        'dateTime': {
            'timestamp': timestamp,
        },
        'fp': '11f1f389f6f17388040dfca306404b31',
        'protocol': 'https',
    }

    # verify = 段落内各标量权重之和 × 时间权重：数字按数值、字符串按长度、其余按时间权重计
    for section in fp_infos.values():
        if not isinstance(section, dict):
            continue
        checksum = 0
        for value in section.values():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                checksum += int(value)
            elif isinstance(value, str):
                checksum += len(value)
            else:
                checksum += weight
        if checksum:
            section['verify'] = checksum * weight

    return {
        'fp_infos': fp_infos,
        'answer': answer,
        'hostname': 'www.52pojie.cn',
        'scheme': 'https',
    }


def _solve_waf(session, url, challenge_html):
    """完成当前响应触发的 WAF 动态验证；成功返回 True，失败返回 False。

    只负责换发通行 Cookie（wzws_sid），不在此处重放原请求；调用方拿到 True 后重新访问目标地址。
    """
    fields = {name: pattern.search(challenge_html) for name, pattern in WAF_FIELD_RES.items()}
    if not all(fields.values()) or not fields['factor'].group(1).isdigit():
        raise SiteBlocked('WAF 挑战页结构异常，未解析到动态参数')
    question = fields['question'].group(1)
    factor = fields['factor'].group(1)
    alphabet = fields['alphabet'].group(1)
    api = fields['api'].group(1) or WAF_VERIFY_PATH

    timestamp = int(time.time() * 1000)
    payload = _waf_fingerprint(timestamp, _calc_waf_answer(question, factor),
                               session.headers.get('User-Agent', HEADERS['User-Agent']))
    encoded = _encode_dynamic_base64(
        json.dumps(payload, separators=(',', ':')).encode('utf-8'), alphabet)

    headers = session.headers.copy()
    headers.update({
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
        'Referer': url,
        'Origin': BASE.rstrip('/'),
        'Sec-Fetch-Dest': 'empty',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'same-origin',
        'X-Requested-With': 'XMLHttpRequest',
    })
    verify_url = urljoin(BASE, api)
    try:
        response = session.post(verify_url, data=encoded, headers=headers, timeout=25)
    except requests.RequestException as exc:
        raise SiteBlocked(f'WAF 验证请求失败：{exc}') from exc
    # 返回 200 "ok" 只代表放行并换发 wzws_sid，还需带新 Cookie 重放业务地址
    if response.status_code != 200 or response.text.strip().lower() != 'ok':
        raise SiteBlocked(f'WAF 验证未通过：HTTP {response.status_code}')
    return True


def _request(session, url, referer=None, network_attempts=3):
    """带 WAF 处理的 GET：首次被挑战则动态验证后重放一次，返回 (响应, GB18030 解码文本)。

    仅对无状态页面做重放；若验证后仍被拦或升级到人工图形/滑块验证，直接抛出 SiteBlocked，
    绝不循环硬试，避免把风控升级成账号风险。
    network_attempts 只控制连接被重置、5xx 等网络抖动的有限退避重试；
    申请入口会传 1，避免响应丢失时自动重放有副作用的请求。
    """
    headers = {'Referer': referer, 'Sec-Fetch-Site': 'same-origin'} if referer else None
    failures = 0
    waf_solved = False
    while True:
        try:
            response = session.get(url, headers=headers, timeout=25)
        except requests.RequestException as exc:
            failures += 1
            if failures >= network_attempts:
                raise SiteBlocked(f'请求失败（已尝试 {failures} 次）：{exc}') from exc
            time.sleep(1.5 * failures)
            continue
        if response.status_code == 403:
            raise SiteBlocked('站点返回 403（可能触发频控或 WAF 阻断），本次停止')
        if response.status_code in (500, 502, 503, 504):
            failures += 1
            if failures >= network_attempts:
                raise SiteBlocked(f'站点返回 HTTP {response.status_code}，本次停止')
            time.sleep(1.5 * failures)
            continue
        try:
            response.raise_for_status()
        except requests.RequestException as exc:
            raise SiteBlocked(f'站点返回 HTTP {response.status_code}，本次停止') from exc
        # 站点是 GBK，requests 的自动编码判断不稳定，统一按超集 GB18030 解码
        text = response.content.decode('gb18030', errors='replace')
        if _is_waf_challenge(text):
            if not waf_solved:
                waf_solved = True
                Log('触发 WAF 动态挑战，正在验证…')
                _solve_waf(session, url, text)
                Log('WAF 动态验证通过，重新访问目标页')
                time.sleep(1.0)
                continue
            raise SiteBlocked('WAF 验证后仍被拦截，本次停止')
        if WAF_HUMAN_RE.search(text) or WAF_HUMAN_RE.search(response.url):
            raise SiteBlocked('站点要求人工完成图形或滑块验证，本次停止，请稍后手动签到')
        return response, text


def _task_message(html):
    """从 Discuz 提示框 id=messagetext 提取一行可读文本，没有提示框时返回空串。"""
    match = MSG_BOX_RE.search(html)
    if not match:
        return ''
    # 提示框里常内嵌自动跳转脚本，先剔除 script/style，避免把 JS 原文写进通知
    snippet = re.sub(r'<script\b.*?</script>|<style\b.*?</style>', ' ', match.group(1), flags=re.S | re.I)
    text = html_lib.unescape(re.sub(r'<[^>]+>', ' ', snippet))
    return ' '.join(text.split())[:160]


class PojieSign:
    """吾爱破解每日签到：校验登录态、申请每日红包任务、领取奖励并复查首页状态。"""

    def __init__(self, cookie):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        pairs = {}
        raw = cookie.strip()
        if raw.lower().startswith('cookie:'):
            raw = raw.split(':', 1)[1].strip()
        for part in raw.split(';'):
            if '=' in part:
                key, value = part.split('=', 1)
                pairs[key.strip()] = value.strip().strip('"')
        missing = [name for name in (AUTH_COOKIE, SALT_COOKIE) if not pairs.get(name)]
        if missing:
            raise CookieInvalid(f"Cookie 缺少 {'、'.join(missing)}，请重新抓取完整 Cookie")
        for name in (AUTH_COOKIE, SALT_COOKIE, SID_COOKIE):
            if pairs.get(name):
                self.session.cookies.set(name, pairs[name], domain='www.52pojie.cn', path='/')

    def home_status(self):
        """访问首页并确认登录态，返回 (状态, 首页 HTML)，状态为 unsigned 或 signed。

        签到图标：img.qq_bind 的 src 以 qds.png 表示今日未签到，wbs.png 表示已签到。
        未登录时 discuz_uid 为 0 且无退出链接，必须据此判失效，不能把游客页当未签到去提交。
        """
        _, html = _request(self.session, BASE)
        uid = UID_RE.search(html)
        if not uid or uid.group(1) == '0' or 'action=logout' not in html:
            raise CookieInvalid('Cookie 已失效或未登录，请重新抓取 PJ52CK')
        for tag in re.findall(r'<img\b[^>]*>', html, re.I):
            if 'qq_bind' not in tag:
                continue
            if 'wbs.png' in tag:
                return 'signed', html
            if 'qds.png' in tag:
                return 'unsigned', html
        raise SiteBlocked('首页未找到 qds.png / wbs.png 签到图标，页面结构可能已变化')

    def sign(self, dry_run=False):
        """执行一次签到。

        参数：
            dry_run：为 True 时只验证登录态、WAF 与任务入口，不提交申请或领奖
        返回：
            今日已签到或本次成功返回 True；提交后复查仍未签到返回 False；dry_run 返回 None
        """
        state, _ = self.home_status()
        if state == 'signed':
            Log('首页状态：今日已签到（wbs.png），无需重复操作', ok=True, brief='今日已签到，无需重复操作')
            return True
        Log('首页状态：今日未签到（qds.png）')

        if dry_run:
            # 只读任务页：会用真实 WAF 求解验证通行性，但不访问 apply/draw 任何提交入口
            _, task_html = _request(self.session, TASK_PAGE, referer=BASE)
            entry = re.search(r'href="[^"]*do=(apply|draw)(?:&amp;|&)id=2[^"]*"', task_html)
            if TASK_NAME not in task_html or not entry:
                raise SiteBlocked('任务页未找到「每日签到红包任务」的申请/领奖入口，页面结构可能已变化')
            action = '申请' if entry.group(1) == 'apply' else '领奖'
            Log(f'试运行：登录态有效，已通过 WAF 并解析到「{TASK_NAME}」{action}入口，未提交')
            return None

        # 正常节奏下先停留片刻再点申请；与后续领奖之间也留间隔，避免连续瞬时请求
        time.sleep(random.uniform(2.5, 4.0))
        _, apply_html = _request(self.session, APPLY_URL, referer=BASE, network_attempts=1)
        apply_msg = _task_message(apply_html)
        if apply_msg:
            Log(f'任务申请响应：{apply_msg}')
        if any(key in apply_html for key in ('您需要先登录', '您还没有登录', '尚未登录')):
            raise CookieInvalid('提交任务时提示未登录，Cookie 可能已失效')

        draw_msg = ''
        # 每日签到红包任务在申请时即自动完成并发放奖励，此时页面会明确提示「任务已完成」，
        # 再请求 draw 只会得到「不是进行中的任务」，因此完成态直接进入首页复查；
        # 仅当申请页没有给出完成提示时，才补走一次领奖入口。
        if not any(key in apply_msg for key in ('恭喜您，任务已完成', '任务已成功完成', '任务已完成')):
            time.sleep(random.uniform(3.0, 5.0))
            _, draw_html = _request(self.session, DRAW_URL, referer=APPLY_URL)
            draw_msg = _task_message(draw_html)
            if draw_msg:
                Log(f'领取奖励响应：{draw_msg}')
        else:
            Log('任务已完成，奖励随任务自动发放，无需额外领奖')

        time.sleep(1.5)
        after, _ = self.home_status()
        if after == 'signed':
            Log('复查首页：今日已签到（wbs.png）')
            Log('签到成功，今日红包奖励已领取', ok=True, brief='签到成功，今日红包奖励已领取')
            return True

        detail = draw_msg or apply_msg or '任务页未返回提示'
        Log(f'复查首页仍为未签到（qds.png），请手动确认；最后响应：{detail}',
            ok=False, brief='签到结果异常，请手动到网页确认')
        return False


def send_notification_message():
    """调用青龙自带的 notify 发送通知；本地运行（无 notify 模块）时只提示失败，不影响签到结果。"""
    try:
        from notify import send
        send(SITE_NAME, notify_body())
    except Exception as exc:
        print(f'发送通知消息失败：{exc}')


def main():
    """读取 PJ52CK 环境变量并逐账号签到，单账号失败不影响后续账号。

    命令行附加 --dry-run 时只校验登录态、WAF 与任务入口，不提交签到也不推送通知。
    """
    dry_run = '--dry-run' in sys.argv
    cookie_env = os.getenv('PJ52CK', '').strip()
    if not cookie_env:
        Log('未填入 PJ52CK 变量', ok=False)
        print(send_msg)
        # 配置缺失属于必须通知的失败，任何模式下都推送
        send_notification_message()
        return

    cookies = [item.strip() for item in re.split(r'[\n@&]+', cookie_env) if item.strip()]
    print(f'共发现 {len(cookies)} 个账号')
    ok_count = 0
    fail_lines = []
    for index, cookie in enumerate(cookies, 1):
        Log(f'--- 第 {index} 个账号 ---')
        try:
            outcome = PojieSign(cookie).sign(dry_run=dry_run)
            if outcome is False:
                fail_lines.append(f'第 {index} 个账号：签到后复查未通过')
            else:
                ok_count += 1
        except (CookieInvalid, SiteBlocked) as exc:
            Log(f'第 {index} 个账号失败：{exc}', ok=False)
            fail_lines.append(f'第 {index} 个账号：{exc}')
        except Exception as exc:
            # 未预期异常同样记入日志与通知，避免静默失败被当成已签
            Log(f'第 {index} 个账号执行异常：{exc}', ok=False)
            fail_lines.append(f'第 {index} 个账号：{exc}')
        if index < len(cookies):
            time.sleep(random.uniform(5.0, 9.0))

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
