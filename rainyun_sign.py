# -*- coding: utf-8 -*-
"""
任务名称
name: 雨云每日签到
功能：检查雨云每日签到状态，未签时领取 500 积分，输出签到结果与当前积分
食用方法：登录 app.rainyun.com 后，浏览器 F12 → Network → 刷新 → 复制主请求 Request Headers 里的 Cookie 整行
变量：RYCK='cookie'（需含 rain-session 与 X-CSRF-Token）；多个账号用换行（或 @ &）分隔
依赖：requests、selenium；青龙面板需在有图形环境的机器运行（Linux 无桌面需 Xvfb + xvfb-run）
注意：Cap 人机验证需要真实浏览器；本脚本不注入 stealth/指纹脚本，不绕过风控，请自行权衡
cron: 5 9 * * *
"""

import random
import re
import sys
import time

import requests

BASE = 'https://app.rainyun.com/'
API = 'https://api.v2.rainyun.com'
TASKS_URL = API + '/user/reward/tasks'
USER_URL = API + '/user/?no_cache=true'
EARN_URL = BASE + 'account/reward/earn'
TASK_NAME = '每日签到'
SITE_NAME = '雨云每日签到'

# 结果汇总，供日志与通知共用
RESULT = {'ok': None, 'line': ''}
send_msg = ''


def Log(cont='', ok=None, brief=None):
    """收集本次执行记录。

    参数：
        cont：追加到通知正文的一行
        ok：True 记成功、False 记失败、None 表示仅进日志不算结论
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


def send_notification_message():
    """调用青龙自带的 notify 发送通知；本地无 notify 模块时只提示，不影响签到结果。"""
    try:
        from notify import send
        send(SITE_NAME, notify_body())
    except Exception as exc:
        print(f'发送通知消息失败：{exc}')


def parse_cookie(cookie):
    """把原始 Cookie 请求头解析为字典，并校验必需字段，返回 (字典, 错误信息)。"""
    pairs = {}
    raw = cookie.strip()
    if raw.lower().startswith('cookie:'):
        raw = raw.split(':', 1)[1].strip()
    for part in raw.split(';'):
        if '=' in part:
            key, value = part.split('=', 1)
            pairs[key.strip()] = value.strip().strip('"')
    missing = [k for k in ('rain-session', 'X-CSRF-Token') if not pairs.get(k)]
    if missing:
        return None, f"Cookie 缺少 {'、'.join(missing)}，请重新抓取 RYCK"
    return pairs, None


def api_headers(pairs):
    """拼只读 API 所需请求头；RYS 是前端每次请求带的秒级时间戳。"""
    return {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Origin': BASE.rstrip('/'),
        'Referer': BASE,
        'Cookie': '; '.join(f'{k}={v}' for k, v in pairs.items()),
        'X-CSRF-Token': pairs['X-CSRF-Token'],
        'RYS': str(time.time()),
    }


def query_status(pairs):
    """只读查询签到状态与积分，返回 (status, points, 错误)。status：1 未签、2 已签。"""
    headers = api_headers(pairs)
    try:
        s = requests.Session()
        r = s.get(TASKS_URL, headers=headers, timeout=25)
        r.raise_for_status()
        body = r.json()
        if body.get('code') != 200:
            return None, None, f'任务接口返回：{body}'
        task = next((t for t in body.get('data', []) if t.get('Name') == TASK_NAME), None)
        if not task:
            return None, None, '任务列表中没有「每日签到」'
        status = int(task.get('Status') or 0)
        # 积分读不到不影响签到判定，返回 0 由上层说明
        points = 0
        try:
            u = s.get(USER_URL, headers=headers, timeout=25)
            if u.json().get('code') == 200:
                points = int(u.json().get('data', {}).get('Points') or 0)
        except Exception:
            pass
        return status, points, None
    except Exception as exc:
        return None, None, f'查询状态失败：{exc}'


def selenium_modules():
    """按需导入 Selenium 并集中返回，缺依赖时给出明确安装提示。"""
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.chrome.service import Service
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.wait import WebDriverWait
        return {'webdriver': webdriver, 'Options': Options, 'Service': Service,
                'By': By, 'EC': EC, 'WebDriverWait': WebDriverWait}
    except ImportError as exc:
        raise RuntimeError(f'缺少 selenium，请安装：pip install selenium（{exc}）') from exc


CLEANUP_CDC_JS = """
(function () {
  function clean() {
    try {
      Object.keys(window).forEach(function (k) {
        if (k.indexOf('cdc_') === 0 || k.indexOf('$cdc_') === 0) {
          try { delete window[k]; } catch (e) {}
        }
      });
    } catch (e) {}
  }
  clean();
  setTimeout(clean, 0);
  setTimeout(clean, 100);
  setInterval(clean, 500);
})();
"""

CAP_CLICK_JS = """
const host = arguments[0];
const root = host.shadowRoot;
if (!root) return 'no-shadow-root';
const t = root.querySelector('.captcha-trigger');
if (!t) return 'no-trigger';
if (t.hasAttribute('disabled')) return 'disabled';
t.click();
return 'clicked';
"""


def build_driver(mods):
    """创建干净浏览器：关闭自动化开关，不注入 stealth/指纹，只清理 cdc_ 标记。"""
    Options, Service = mods['Options'], mods['Service']
    ops = Options()
    ops.add_argument('--disable-blink-features=AutomationControlled')
    ops.add_experimental_option('excludeSwitches', ['enable-automation'])
    ops.add_experimental_option('useAutomationExtension', False)
    ops.add_argument('--no-sandbox')
    ops.add_argument('--disable-dev-shm-usage')
    ops.add_argument('--disable-extensions')
    ops.add_argument('--window-size=1280,900')
    ops.page_load_strategy = 'eager'
    driver = mods['webdriver'].Chrome(service=Service(), options=ops)
    driver.set_page_load_timeout(40)
    try:
        driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {'source': CLEANUP_CDC_JS})
    except Exception as exc:
        Log(f'清理 cdc_ 标记未生效（可能影响 Cap 验证）：{exc}')
    return driver


def load_cookies(driver, pairs):
    """先用 requests 建立会话上下文加载 Cookie，再交给浏览器直接打开积分页。

    雨云把用户资料写进 localStorage，直接 goto 子页会渲染异常；先打开首页，
    注入 Cookie 后刷新，让前端自己完成资料初始化，再进入积分页。
    """
    driver.get(BASE)
    time.sleep(2)
    for name, value in pairs.items():
        try:
            driver.add_cookie({'name': name, 'value': value, 'domain': '.rainyun.com', 'path': '/'})
        except Exception:
            pass
    driver.refresh()
    time.sleep(3)
    driver.get(EARN_URL)
    time.sleep(3)


def click_cap_trigger(driver, mods, wait_seconds=15):
    """点击 Cap 自定义元素 shadowRoot 内的验证按钮；兼容隐形模式（找不到就返回 False）。"""
    By = mods['By']
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        for widget in driver.find_elements(By.CSS_SELECTOR, 'cap-widget'):
            try:
                state = driver.execute_script(CAP_CLICK_JS, widget)
            except Exception:
                state = None
            if state == 'clicked':
                return True
        time.sleep(0.5)
    return False


def ensure_display():
    """Linux 无 DISPLAY 时自动启动 Xvfb，免去定时任务命令必须写 xvfb-run。

    青龙任务命令是裸 `task xxx.py` 时不会设置 DISPLAY，有头 Chrome 会直接
    "session not created: Chrome instance exited"。这里按需拉起一个 Xvfb 并设 DISPLAY。
    Windows 本机已有桌面，直接返回；已有 DISPLAY 说明外部已用 xvfb-run 包好，也不重复启动。
    """
    import os as _os
    import subprocess as _sp

    if sys.platform != 'linux' or _os.getenv('DISPLAY'):
        return
    # Alpine/Debian 的 Xvfb 一般在 /usr/bin，先按 PATH 找，找不到再试绝对路径
    xvfb_bin = 'Xvfb'
    if not any(_os.path.exists(_os.path.join(p, 'Xvfb')) for p in _os.getenv('PATH', '').split(':')):
        if _os.path.exists('/usr/bin/Xvfb'):
            xvfb_bin = '/usr/bin/Xvfb'
    try:
        _sp.Popen([xvfb_bin, ':99', '-screen', '0', '1280x900x24'],
                  stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
    except Exception as exc:
        raise RuntimeError(f'无法自动启动 Xvfb（{xvfb_bin}）：{exc}；'
                           f'请在青龙定时任务命令里改用 xvfb-run -a task ...') from exc
    _os.environ['DISPLAY'] = ':99'
    time.sleep(2)
    Log('已自动启动 Xvfb（DISPLAY=:99），定时任务命令无需再写 xvfb-run')


def do_browser_sign(pairs):
    """用 Selenium 完成一次真实浏览器签到，返回 (是否成功, 说明)。"""
    ensure_display()
    mods = selenium_modules()
    driver = build_driver(mods)
    By, EC, WebDriverWait = mods['By'], mods['EC'], mods['WebDriverWait']
    try:
        load_cookies(driver, pairs)
        wait = WebDriverWait(driver, 25)
        # 每日签到入口：新版按钮文案含「去签到」，已完成则含「已完成」
        try:
            task = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, '[data-testid="daily-check-in"]')))
        except Exception:
            task = None
        if task is None:
            # 前端没有稳定的 data-testid，退回按文字定位「去签到 / 已完成」所在行
            task = None
            for el in driver.find_elements(By.CSS_SELECTOR, 'button, span, a'):
                txt = (el.text or '').strip()
                if TASK_NAME in txt or '去签到' in txt:
                    if '去签到' in txt:
                        task = el
                        break
            if task is None:
                body = driver.find_element(By.TAG_NAME, 'body').text
                if '已完成' in body and '每日签到' in body:
                    return True, '今日已签到（页面显示已完成）'
                return False, '未找到签到入口或已签状态，页面结构可能已变化'
        if '去签到' not in (task.text or ''):
            return True, '页面显示今日已签到（入口非「去签到」）'

        task.click()
        time.sleep(1.5)
        # 选择 500 积分奖励
        reward = None
        for btn in wait.until(EC.visibility_of_all_elements_located((By.CSS_SELECTOR, 'button.daily-check-in__reward'))):
            if '500' in (btn.text or '') and '积分' in (btn.text or ''):
                reward = btn
                break
        if reward is None:
            return False, '签到弹窗里没找到 500 积分奖励按钮'
        reward.click()
        clicked = click_cap_trigger(driver, mods)
        Log('已点击 Cap 验证按钮，等待计算' if clicked else '未出现 Cap 按钮（可能为隐形模式），等待前端自行完成')

        # 轮询确认：只认「每日签到」弹窗自己的状态区，绝不扫整个 body——
        # 页面上绑定邮箱/手机/QQ/微信等其它任务全是「已完成」，用 body 判断必然误报成功
        deadline = time.time() + 75
        last_status_text = ''
        last_task_text = ''
        last_verify_text = ''
        while time.time() < deadline:
            time.sleep(3)
            try:
                last_status_text = driver.find_element(By.CSS_SELECTOR, '.daily-check-in__status').text.strip()
            except Exception:
                pass
            # 每日签到任务行自己的文案（去签到 / 已完成），不是整页 body
            try:
                rows = driver.find_elements(By.CSS_SELECTOR, 'button, .bbda, .xs2')
                for row in rows:
                    txt = (row.text or '').strip()
                    if TASK_NAME in txt or '去签到' in txt:
                        last_task_text = txt.replace('\n', ' ')[:80]
                        break
            except Exception:
                pass
            # Cap 验证弹窗的错误/状态提示
            try:
                for sel in ('.daily-check-in__status', '.captcha-trigger', 'cap-widget'):
                    els = driver.find_elements(By.CSS_SELECTOR, sel)
                    if els:
                        last_verify_text = f'{sel}={len(els)}'
                        break
            except Exception:
                pass
            # 只认弹窗状态区明确出现已领取/明天再来，才算页面完成
            if any(k in last_status_text for k in ('已领取', '明天再来', '今日已签到')):
                return True, f'弹窗状态显示完成：{last_status_text}'
            Log(f'等待中：弹窗状态="{last_status_text}"｜任务行="{last_task_text}"｜{last_verify_text}')
        # 附诊断：Cap 组件数量、页面疑似拦截词，便于分析失败原因
        diag = [f'弹窗状态文本="{last_status_text}"', f'任务行="{last_task_text}"']
        try:
            diag.append(f'cap-widget 数量={len(driver.find_elements(By.CSS_SELECTOR, "cap-widget"))}')
            page = driver.find_element(By.TAG_NAME, 'body').text
            for kw in ('验证失败', 'automated', 'instr_blocked', '安全验证', '请重试'):
                if kw.lower() in page.lower():
                    diag.append(f'页面出现疑似拦截词：{kw}')
        except Exception:
            pass
        return False, '等待 75 秒弹窗未显示完成' + ('；' + '，'.join(diag) if diag else '')
    finally:
        try:
            driver.quit()
        except Exception:
            pass


def sign_one(cookie, dry_run=False):
    """处理单个账号：先只读查状态，未签且非 dry-run 才启动浏览器。"""
    pairs, err = parse_cookie(cookie)
    if err:
        raise ValueError(err)
    before_status, before_points, err = query_status(pairs)
    if err:
        raise RuntimeError(err)
    Log(f'签到前状态：{"未签到" if before_status == 1 else "已签到"}（status={before_status}），积分 {before_points}')
    if dry_run:
        Log(f'试运行：只读查询完成，status={before_status}，未启动浏览器、未提交签到')
        return None
    if before_status == 2:
        Log('今日已签到，无需重复操作', ok=True, brief='今日已签到，无需重复操作')
        return True
    if before_status != 1:
        raise RuntimeError(f'未识别的签到状态：{before_status}，请检查页面结构')

    page_ok, page_msg = do_browser_sign(pairs)
    Log(f'页面观察：{"完成" if page_ok else "未完成"}｜{page_msg}')

    # 关键：页面文案不作成功判据（其它任务的「已完成」会造成误报），
    # 必须复查 API：status=2 或积分增加才算真正领到奖励
    time.sleep(3)
    after_status, after_points, err = query_status(pairs)
    if err:
        Log(f'签到后复查 API 失败：{err}', ok=False, brief='签到后复查失败，结果未知')
        return False
    gained = (after_points - before_points) if (after_points and before_points) else None
    Log(f'签到后复查：status={after_status}（前 {before_status}），积分 {after_points}（前 {before_points}），'
        f'变化 {gained if gained is not None else "未知"}')
    if after_status == 2 or (gained is not None and gained > 0):
        Log('签到成功（API 复查确认）', ok=True,
            brief=f'签到成功，积分 {after_points}' + (f'（+{gained}）' if gained else ''))
        return True
    Log(f'签到未成功：API 仍 status={after_status}、积分未增加；页面观察：{page_msg}',
        ok=False, brief='签到未成功，详见日志')
    return False


def main():
    """读取 RYCK 环境变量并逐账号签到；--dry-run 只读查询不提交也不推送。"""
    # 环境诊断：定时任务报「找不到脚本」时，日志可直接看出脚本实际路径与执行环境
    import os as _os
    Log(f'[环境诊断] 脚本={__file__}｜工作目录={_os.getcwd()}｜DISPLAY={_os.getenv("DISPLAY", "未设置")}'
        f'｜参数={sys.argv[1:]}')
    dry_run = '--dry-run' in sys.argv
    raw = _os.getenv('RYCK', '').strip()
    if not raw:
        Log('未填入 RYCK 变量', ok=False)
        print(send_msg)
        send_notification_message()
        return

    cookies = [item.strip() for item in re.split(r'[\n@&]+', raw) if item.strip()]
    print(f'共发现 {len(cookies)} 个账号')
    ok_count, fail_lines = 0, []
    for index, cookie in enumerate(cookies, 1):
        Log(f'--- 第 {index} 个账号 ---')
        try:
            if sign_one(cookie, dry_run=dry_run) is False:
                fail_lines.append(f'第 {index} 个账号：签到未成功')
            else:
                ok_count += 1
        except Exception as exc:
            Log(f'第 {index} 个账号失败：{exc}', ok=False)
            fail_lines.append(f'第 {index} 个账号：{exc}')
        if index < len(cookies):
            time.sleep(random.uniform(5, 9))

    if len(cookies) > 1:
        if fail_lines:
            Log('\n'.join(fail_lines), ok=False, brief=f'{ok_count} 个账号成功，{len(fail_lines)} 个账号失败')
        elif not dry_run:
            Log(f'{ok_count} 个账号全部完成', ok=True)

    print(send_msg)
    if not dry_run:
        send_notification_message()


if __name__ == '__main__':
    main()
