# -*- coding: utf-8 -*-
"""通过 Chrome DevTools Protocol（CDP）控制本机 Edge，读取豆包登录状态。

流程：
1. 用独立的用户数据目录启动 Edge，并开启 --remote-debugging-port。
2. 在该 Edge 中打开豆包页面，用户在这个窗口里登录。
3. 检测时，通过 http://127.0.0.1:<端口>/json 找到豆包标签页，
   用 CDP 的 Runtime.evaluate 执行登录检测脚本，读取结果。

这样不依赖桌面内嵌的 WebEngine，也不影响用户日常使用的浏览器。
"""
import json
import os
import re
import socket
import subprocess
import time
import urllib.request

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
DEBUG_PORT = 9222
DOUBAO_HOST = "doubao.com"


def find_browser():
    for p in EDGE_CANDIDATES:
        if os.path.exists(p):
            return p
    return None


def _port_open(port):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


OFFSCREEN_POS = "--window-position=-32000,-32000"
ONSCREEN_POS = "--window-position=100,100"


def launch(profile_dir, url, offscreen=True):
    """启动独立的调试浏览器实例并打开 url。已在运行则直接复用。
    offscreen=True 时窗口放到屏幕外，不打扰办公；需要人工登录或验证时传 False。"""
    if _port_open(DEBUG_PORT):
        if _doubao_tab() is None:
            _open_tab(url)
        set_window_visible(not offscreen)
        return True, "已在运行"
    exe = find_browser()
    if not exe:
        return False, "未找到 Edge 或 Chrome，无法打开豆包"
    os.makedirs(profile_dir, exist_ok=True)
    subprocess.Popen([
        exe,
        "--remote-debugging-port=%d" % DEBUG_PORT,
        "--user-data-dir=%s" % profile_dir,
        "--no-first-run",
        OFFSCREEN_POS if offscreen else ONSCREEN_POS,
        url,
    ])
    for _ in range(30):
        if _port_open(DEBUG_PORT):
            return True, "已用独立浏览器打开豆包"
        time.sleep(0.3)
    return False, "浏览器未能开启调试端口"


def is_running():
    """独立浏览器的调试端口是否已开放。"""
    return _port_open(DEBUG_PORT)


def _browser_ws_url():
    """浏览器级 WebSocket 地址，用于窗口位置、关闭浏览器等整体操作。"""
    try:
        data = json.loads(urllib.request.urlopen(
            "http://127.0.0.1:%d/json/version" % DEBUG_PORT, timeout=3).read().decode("utf-8"))
        return data.get("webSocketDebuggerUrl")
    except Exception:
        return None


def set_window_visible(visible):
    """把独立浏览器窗口放回屏幕前（visible=True）或移到屏幕外（visible=False）。"""
    ws_url = _browser_ws_url()
    if not ws_url:
        _window_log("set_window_visible: 没有浏览器 ws 地址")
        return False
    target_id = _doubao_target_id()
    try:
        import websocket
        ws = websocket.create_connection(ws_url, timeout=8)
        params = {"targetId": target_id} if target_id else {}
        win = _cdp_call(ws, 1, "Browser.getWindowForTarget", params)
        win_id = win.get("windowId")
        if win_id is None:
            _window_log("set_window_visible: 未取到 windowId，返回=%s" % win)
            ws.close()
            return False
        left, top = (100, 100) if visible else (-32000, -32000)
        res = _cdp_call(ws, 2, "Browser.setWindowBounds", {
            "windowId": win_id,
            "bounds": {"left": left, "top": top, "windowState": "normal"},
        })
        ws.close()
        _window_log("set_window_visible(%s): windowId=%s 结果=%s" % (visible, win_id, res))
        return True
    except Exception as e:
        _window_log("set_window_visible(%s) 异常：%r" % (visible, e))
        return False


def _doubao_target_id():
    """豆包页面的 target id，用于定位它所在的窗口。"""
    try:
        data = json.loads(urllib.request.urlopen(
            "http://127.0.0.1:%d/json" % DEBUG_PORT, timeout=3).read().decode("utf-8"))
    except Exception:
        return None
    for t in data:
        if t.get("type") == "page" and DOUBAO_HOST in (t.get("url") or ""):
            return t.get("id")
    return None


def _window_log(msg):
    """窗口移动的诊断日志，写入 data\\logs\\window.log。"""
    try:
        from . import store
        d = os.path.join(store.DATA_DIR, "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "window.log"), "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


def close_browser():
    """关闭独立浏览器（登录态已保存在 profile 中，下次使用会自动恢复）。"""
    ws_url = _browser_ws_url()
    if not ws_url:
        return False
    try:
        import websocket
        ws = websocket.create_connection(ws_url, timeout=8)
        _cdp_call(ws, 1, "Browser.close", {})
        ws.close()
        return True
    except Exception:
        return False


def _open_tab(url):
    """在后台新开一个标签打开 url，不抢占当前窗口焦点。"""
    ws_url = _browser_ws_url()
    if not ws_url:
        return
    try:
        import websocket
        ws = websocket.create_connection(ws_url, timeout=8)
        _cdp_call(ws, 1, "Target.createTarget", {"url": url, "background": True})
        ws.close()
    except Exception:
        pass


def _doubao_tab():
    """在独立浏览器（DEBUG_PORT）中查找豆包标签页，返回其 WebSocket 地址。"""
    try:
        data = json.loads(urllib.request.urlopen(
            "http://127.0.0.1:%d/json" % DEBUG_PORT, timeout=3).read().decode("utf-8"))
    except Exception:
        return None
    for t in data:
        if t.get("type") == "page" and DOUBAO_HOST in (t.get("url") or ""):
            return t.get("webSocketDebuggerUrl")
    return None


LOGIN_CHECK_EXPR = """
(function(){
  var hasInput = !!document.querySelector('textarea, [contenteditable="true"]');
  var loginBtn = !!document.querySelector('[class*="login"], [class*="Login"]');
  return hasInput && !loginBtn;
})();
"""


def check_login(wait_seconds=0):
    """检测豆包是否已登录。wait_seconds>0 时轮询等待页面加载完成（离屏刚启动时使用）。返回 (ok, message)。"""
    deadline = time.time() + wait_seconds
    while True:
        ok, msg = _check_login_once()
        if ok or time.time() >= deadline:
            return ok, msg
        time.sleep(1)


def _check_login_once():
    ws_url = _doubao_tab()
    if not ws_url:
        return False, "没有找到豆包标签页，请先点「用浏览器打开豆包」"
    try:
        import websocket  # websocket-client
    except ImportError:
        return False, "缺少 websocket-client 库，无法读取浏览器状态"
    try:
        ws = websocket.create_connection(ws_url, timeout=8)
        ws.send(json.dumps({
            "id": 1, "method": "Runtime.evaluate",
            "params": {"expression": LOGIN_CHECK_EXPR, "returnByValue": True},
        }))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == 1:
                break
        ws.close()
    except Exception as e:
        return False, "读取浏览器页面失败：%s" % e
    value = msg.get("result", {}).get("result", {}).get("value")
    if value:
        return True, "已登录"
    return False, "尚未检测到豆包登录"


# ============================================================ 豆包任务执行
SEL_INPUT = 'textarea, [contenteditable="true"]'


def _cdp_call(ws, msg_id, method, params):
    """发送一条 CDP 命令，等待同 id 的响应，返回 result 字段。"""
    ws.send(json.dumps({"id": msg_id, "method": method, "params": params}))
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == msg_id:
            return msg.get("result", {})


def _cdp_eval(ws, msg_id, expr):
    """在豆包页面里执行一段 JS，返回其结果值。"""
    res = _cdp_call(ws, msg_id, "Runtime.evaluate",
                    {"expression": expr, "returnByValue": True, "awaitPromise": False})
    return res.get("result", {}).get("value")


def _press_enter(ws, msg_id):
    """用真实按键事件按回车，作为找不到发送按钮时的备用发送方式。"""
    for kind in ("keyDown", "keyUp"):
        params = {"type": kind, "key": "Enter", "code": "Enter",
                  "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13}
        if kind == "keyDown":
            params["text"] = "\r"
        _cdp_call(ws, msg_id, "Input.dispatchKeyEvent", params)
        msg_id += 1


def _mouse_click(ws, msg_id, x, y):
    """用真实鼠标事件点击坐标 (x, y)，等价于用户亲手点击。

    豆包是 React 应用，DOM 元素的 .click() 有时不会触发其合成事件；
    真实鼠标事件最贴近人工操作，成功率最高。
    """
    # React 合成事件要求 mouseMoved 悬停后再按下，且 pressed/released 之间要有间隔，
    # 否则豆包可能识别不到点击（表现为点「+」不弹上传菜单）。
    _cdp_call(ws, msg_id, "Input.dispatchMouseEvent",
              {"type": "mouseMoved", "x": x, "y": y, "button": "none", "clickCount": 0})
    msg_id += 1
    time.sleep(0.15)
    _cdp_call(ws, msg_id, "Input.dispatchMouseEvent",
              {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
    msg_id += 1
    time.sleep(0.1)
    _cdp_call(ws, msg_id, "Input.dispatchMouseEvent",
              {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})


def _upload_files_to_doubao(ws, seq, files, log):
    """在豆包对话中上传本地文件作为附件。

    豆包上传流程：点输入框工具栏「+」→ 弹菜单点「上传文件或图片」→
    动态创建 <input type=file> 并调用 .click() 弹出系统文件对话框。
    CDP 无法操作系统对话框，因此用两步法：
      1) 注入脚本 hook HTMLInputElement.prototype.click，拦截 file input 的点击
         （记录该 input、不弹系统对话框）；
      2) 走一遍菜单触发 file input 创建，再用 DOM.setFileInputFiles 直接赋本地路径，
         触发 change，豆包前端即可识别为已上传附件。
    files: 本地文件绝对路径列表。返回成功上传的文件名列表。
    """
    files = [f for f in (files or []) if f and os.path.exists(f)]
    if not files:
        return []
    # 离屏窗口不渲染上传菜单，上传期间临时移到屏幕前，完成后移回屏幕外
    set_window_visible(True)
    time.sleep(0.5)
    try:
        return _upload_files_visible(ws, seq, files, log)
    finally:
        set_window_visible(False)


def _upload_files_visible(ws, seq, files, log):
    uploaded = []

    def _press_esc():
        for _k in ("keyDown", "keyUp"):
            _cdp_call(ws, next(seq), "Input.dispatchKeyEvent",
                      {"type": _k, "key": "Escape", "code": "Escape",
                       "windowsVirtualKeyCode": 27, "nativeVirtualKeyCode": 27})

    # 0) 清理可能残留的弹窗/遮罩（历史操作会留下 fixed inset-0 z-50 bg-mask，
    #    挡住工具栏「+」导致真实鼠标全点在遮罩上，菜单永远弹不出来）。
    for _ in range(3):
        _press_esc()
        time.sleep(0.15)

    # 1) 安装 hook（幂等）
    hook_js = r"""
    (function(){
      if (window.__doubaoFileHook) { window.__doubaoFileInputs = []; return 'reused'; }
      window.__doubaoFileHook = true;
      window.__doubaoFileInputs = [];
      var orig = HTMLInputElement.prototype.click;
      HTMLInputElement.prototype.click = function(){
        if (this.type === 'file') {
          this.setAttribute('data-doubao-hook', '1');
          window.__doubaoFileInputs.push(this);
          return;  // 不弹系统对话框
        }
        return orig.apply(this, arguments);
      };
      return 'installed';
    })();
    """
    try:
        _cdp_eval(ws, next(seq), hook_js)
    except Exception as e:
        log("上传：安装 file input hook 失败：%s" % e)
        return []

    # 1.5) 等待输入框出现且位置稳定（新建工作任务后页面会重建 DOM，立即定位会拿到旧坐标，
    #       历史上曾因此点到窗口左上角 44,72 导致上传菜单根本没弹出）。最多等 12 秒。
    wait_js = r"""
    (function(){
      var el = document.querySelector('textarea, [contenteditable="true"]');
      if (!el) return '';
      var r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return '';
      // 输入框必须在页面可视区域内的合理位置（左上角 44,72 属于异常）
      if (r.left < 200 || r.top < 200 || r.left > window.innerWidth) return '';
      return JSON.stringify({x:Math.round(r.left), y:Math.round(r.top), w:Math.round(r.width)});
    })();
    """
    input_rect = ""
    for _ in range(12):
        input_rect = _cdp_eval(ws, next(seq), wait_js) or ""
        if input_rect:
            break
        time.sleep(1)
    if not input_rect:
        log("上传：等待输入框就绪超时，放弃上传（避免误点导致失败）")
        return []
    log("上传：输入框已就绪 %s" % input_rect)

    # 2) 逐个文件上传
    for path in files:
        try:
            # 定位输入框工具栏「+」按钮坐标。豆包是 React 应用，DOM.click() 不会展开菜单，
            # 必须用真实鼠标事件点击。关键：高 DPI 内嵌窗口里按钮可达 22~60px，且侧边栏也有
            # 同图标按钮，必须用「靠近输入框左下」的相对位置约束，不能只按尺寸/图标全局找。
            open_js = r"""
            (function(){
              var all = document.querySelectorAll('button, [role="button"]');
              var input = document.querySelector('textarea, [contenteditable="true"]');
              var ir = input ? input.getBoundingClientRect() : null;
              // 输入框底部 y（用于约束「+」必须在输入框一带的工具栏里）
              var ibottom = ir ? ir.bottom : (window.innerHeight - 100);
              var plus = null, ariaPlus = null;
              for (var i=0;i<all.length;i++){
                var b=all[i], r=b.getBoundingClientRect();
                if (r.width<14||r.width>70||r.height<14||r.height>70) continue;
                if (r.width<=0) continue;
                // 关键硬约束：坐标必须在页面可视区中下部，绝不能是左上角的侧栏按钮
                if (r.left < 200 || r.top < 200) continue;
                // 纵向须在输入框底边上下的工具栏带（±80px）
                if (r.top < ibottom - 20 || r.top > ibottom + 120) continue;
                var p=b.querySelector('svg path');
                var d=p?(p.getAttribute('d')||''):'';
                var aria=b.getAttribute('aria-label')||'';
                if (d.indexOf('M12.0005 2.25')===0) { plus=b; break; }  // 加号图标（最高优先，实测唯一）
                if (!ariaPlus && /上传|附件|添加|plus|add/i.test(aria)) ariaPlus=b;
              }
              if (!plus) plus = ariaPlus;
              // 兜底：仍找不到时，取输入框左下方最近的圆形按钮（同样排除左上角）
              if (!plus && ir){
                var best=null, bestD=1e9;
                for (var j=0;j<all.length;j++){
                  var bb=all[j], rr=bb.getBoundingClientRect();
                  if (rr.width<14||rr.width>70||rr.height<14||rr.height>70) continue;
                  if (rr.left < 200 || rr.top < 200) continue;
                  if (rr.top < ibottom - 20 || rr.top > ibottom + 120) continue;
                  if (rr.left > ir.left + 40) continue;   // 只能在输入框左侧附近
                  var dd=Math.abs(rr.left-ir.left)+Math.abs(rr.top-ibottom);
                  if (dd<bestD){ bestD=dd; best=bb; }
                }
                plus=best;
              }
              if (plus){ var pr=plus.getBoundingClientRect();
                var cx=Math.round(pr.left+pr.width/2), cy=Math.round(pr.top+pr.height/2);
                if (cx < 200 || cy < 200) return '';  // 最终再校验一次
                return JSON.stringify({x:cx, y:cy}); }
              return '';
            })();
            """
            coord_raw = _cdp_eval(ws, next(seq), open_js) or ""
            opened = 'notfound'
            if coord_raw:
                try:
                    c = json.loads(coord_raw)
                    _mouse_click(ws, next(seq), int(c["x"]), int(c["y"]))
                    opened = 'clicked@%s,%s' % (c["x"], c["y"])
                except Exception:
                    opened = 'badcoord'
            time.sleep(1.2)
            # 点击菜单里的「上传文件或图片」，同样用真实鼠标点其中心坐标。
            # 注意：豆包菜单项是一整行（宽可达 976px），中心点可能落在空白处不触发；
            # 取精确匹配文字的最小元素，并点其左侧文字区域（left + 一个安全偏移）。
            menu_js = r"""
            (function(){
              var els=document.querySelectorAll('div,span,li,[role="menuitem"],button');
              var target=null, bestW=1e9;
              var NAMES=['上传文件或图片','上传文件','上传图片','上传本地文件'];
              for(var i=0;i<els.length;i++){
                var e=els[i];
                var t=(e.textContent||'').replace(/[\s\u00a0]+/g,'');
                if(NAMES.indexOf(t)<0) continue;
                var r=e.getBoundingClientRect();
                if(r.width<=0||r.height<=0||e.offsetParent===null) continue;
                if(r.height>80) continue;  // 排除整页大容器
                if(r.width<bestW){ bestW=r.width; target=e; }
              }
              if(!target) return '';
              var rr=target.getBoundingClientRect();
              // 点在左侧文字区域：距左边缘约 60px（文字"上传文件或图片"所在），不超过半宽
              var dx=Math.min(60, Math.max(10, rr.width/6));
              return JSON.stringify({x:Math.round(rr.left+dx), y:Math.round(rr.top+rr.height/2)});
            })();
            """
            # 检测上传菜单是否出现（页面上可见「上传文件或图片」文字）
            menu_visible_js = r"""
            (function(){
              var els=document.querySelectorAll('div,span,li,[role="menuitem"],button');
              for(var i=0;i<els.length;i++){
                var t=(els[i].textContent||'').replace(/[\s\u00a0]+/g,'');
                if(t==='上传文件或图片'){
                  var r=els[i].getBoundingClientRect();
                  if(r.width>0&&r.height>0&&els[i].offsetParent!==null) return true;
                }
              }
              return false;
            })();
            """
            menu = 'notfound'
            hooked = 0
            # 最多重试 3 次：每次确认菜单弹出 → 点菜单项 → 确认 file input 已生成
            for attempt in range(3):
                # 若菜单没显示，重开一次
                if not _cdp_eval(ws, next(seq), menu_visible_js):
                    if coord_raw:
                        try:
                            c0 = json.loads(coord_raw)
                            _mouse_click(ws, next(seq), int(c0["x"]), int(c0["y"]))
                            time.sleep(1.0)
                        except Exception:
                            pass
                menu_raw = _cdp_eval(ws, next(seq), menu_js) or ""
                if not menu_raw:
                    time.sleep(0.8)
                    continue
                clicked_by = 'mouse'
                try:
                    m = json.loads(menu_raw)
                    _mouse_click(ws, next(seq), int(m["x"]), int(m["y"]))
                    menu = 'try%d@%s,%s' % (attempt + 1, m["x"], m["y"])
                except Exception:
                    menu = 'badcoord'
                time.sleep(1.0)
                # 检查 file input 是否已被 hook 拦截生成（hook 里维护了 window.__doubaoFileInputs 数组）
                try:
                    hooked_raw = _cdp_eval(ws, next(seq),
                        '(function(){return (window.__doubaoFileInputs||[]).length;})();')
                    hooked = int(hooked_raw or 0)
                except Exception:
                    hooked = 0
                if hooked == 0:
                    # 兜底：真实鼠标没触发时，用 DOM.click 点击菜单项文字元素（React 合成事件）
                    dom_click_js = r"""
                    (function(){
                      var NAMES=['上传文件或图片','上传文件','上传图片','上传本地文件'];
                      var els=document.querySelectorAll('span,div,li,[role="menuitem"],button');
                      for(var i=0;i<els.length;i++){
                        var t=(els[i].textContent||'').replace(/[\s\u00a0]+/g,'');
                        if(NAMES.indexOf(t)<0) continue;
                        var r=els[i].getBoundingClientRect();
                        if(r.width<=0||r.height<=0||els[i].offsetParent===null) continue;
                        els[i].click();
                        return 'dom-clicked';
                      }
                      return 'no-item';
                    })();
                    """
                    dc = _cdp_eval(ws, next(seq), dom_click_js)
                    clicked_by = 'dom:' + str(dc)
                    time.sleep(1.0)
                    try:
                        hooked_raw = _cdp_eval(ws, next(seq),
                            '(function(){return (window.__doubaoFileInputs||[]).length;})();')
                        hooked = int(hooked_raw or 0)
                    except Exception:
                        hooked = 0
                    log("上传：真实鼠标未触发，DOM 兜底 %s，hooked=%s" % (clicked_by, hooked))
                if hooked > 0:
                    break
            log("上传：点菜单 %s，hooked file input=%s" % (menu, hooked))
            # 轮询等待被 hook 拦截的 file input 出现（最多 8 秒）
            doc = _cdp_call(ws, next(seq), "DOM.getDocument", {"depth": -1})
            root = doc.get("root", {}).get("nodeId")
            node_id = None
            if root:
                for _w in range(8):
                    queried = _cdp_call(ws, next(seq), "DOM.querySelector",
                                        {"nodeId": root, "selector": "input[data-doubao-hook='1']"})
                    node_id = queried.get("nodeId")
                    if node_id:
                        break
                    time.sleep(1)
            if not node_id:
                # 终极兜底：豆包新版把 file input 常驻在 DOM（accept 含 .pptx/.jpg，
                # class=hidden，带 React onChange），无需走菜单即可直接 setFileInputFiles。
                log("上传：未找到被 hook 的 file input，尝试直接对常驻 file input 赋值")
                try:
                    for sel in ("input[type=file][accept*='pptx']", "input[type=file]"):
                        q = _cdp_call(ws, next(seq), "DOM.querySelectorAll",
                                      {"nodeId": root, "selector": sel})
                        ids = q.get("nodeIds") or []
                        if ids:
                            node_id = ids[0]
                            break
                except Exception as e:
                    log("上传：查找常驻 file input 失败：%s" % e)
            if not node_id:
                log("上传：无可用 file input（open=%s menu=%s），跳过 %s"
                    % (opened, menu, os.path.basename(path)))
                continue
            _cdp_call(ws, next(seq), "DOM.setFileInputFiles",
                      {"files": [path], "nodeId": node_id})
            time.sleep(1.5)
            uploaded.append(os.path.basename(path))
            log("上传成功：%s" % os.path.basename(path))
            # 验证气泡
            name_js = "(function(){return document.body.innerText.indexOf(%s)>=0;})();" % json.dumps(
                os.path.basename(path), ensure_ascii=False)
            try:
                if not _cdp_eval(ws, next(seq), name_js):
                    log("警告：未在页面看到 %s 的上传气泡，可能上传未生效" % os.path.basename(path))
            except Exception:
                pass
        except Exception as e:
            log("上传 %s 失败：%s" % (os.path.basename(path), e))
    return uploaded


NEW_TASK_TEXT = "新工作任务"  # 豆包左上角新建按钮的文字，按文字精确匹配


def _json_has_keys(json_str, keys):
    """判断 JSON 是否已完整：解析成功，且命中大部分顶层关键字段。

    豆包偶尔会漏掉个别字段（例如某次没有 viral_model），若要求「全部字段齐全」
    就会一直等到超时。这里允许缺失 1 个字段；而内层子对象（如 transferable、
    subject_direction）因不含顶层关键字段仍会被正确拒绝，不会提前返回。
    """
    if not json_str:
        return False
    try:
        obj = json.loads(json_str)
    except Exception:
        return False
    if not isinstance(obj, dict) or not obj:
        return False
    if not keys:
        return True
    hits = sum(1 for k in keys if k in obj)
    # 字段数 >=3 的（拆解任务）允许漏 1 个；字段数很少的（生成任务）要求命中至少 1 个
    need = len(keys) - 1 if len(keys) >= 3 else 1
    return hits >= need


def run_prompt(prompt, log, progress, timeout=600, expect_keys=None, upload_files=None):
    """按固定步骤执行豆包任务：新建工作任务 → 上传附件(可选) → 粘贴提示词 → 发送 → 等回答稳定后返回文本。

    log(msg) 写任务日志；progress(value, stage) 更新进度。失败时抛出 RuntimeError。
    expect_keys: 期望回答 JSON 必含的顶层字段列表，用于判定外层是否输出完整。
    upload_files: 本地文件绝对路径列表，在发送前上传到豆包对话（公司参考资料）。
    """
    ws_url = _doubao_tab()
    if not ws_url:
        raise RuntimeError("没有找到豆包标签页，请先点「打开豆包登录」并登录")
    import websocket
    ws = websocket.create_connection(ws_url, timeout=15)
    seq = iter(range(1, 100000))  # CDP 消息 id 自增，避免重复

    def ev(expr):
        return _cdp_eval(ws, next(seq), expr)

    try:
        progress(10, "新建工作任务")
        # 关键修复（第四轮）：不再依赖点击「新工作任务」按钮。实测豆包页面长时间运行后
        # 会 JS 卡死——点击按钮无任何响应、残留提示词清不掉、路由卡在首页 /chat，导致
        # 上传超时、提示词发不出去。最可靠的自愈方式：每个任务开始前刷新页面。刷新后
        # 豆包回到干净状态，输入框位于页面底部且空闲，发送后会自动进入 /chat/数字对话页。
        # 等待页面加载完成 + 输入框就绪（对话页输入框：DIV.tiptap.ProseMirror，位于页面底部）
        # 用与后续粘贴/发送完全相同的精确选择器，避免 querySelector 命中弹窗内隐藏的
        # contenteditable 造成误判。判定放宽为「可见即可」，不再强求 top>300 + 连续2次稳定
        # ——实测这些强条件会把已经就绪的页面误判为未就绪，导致白白失败（14:21 事故）。
        ready_js = r"""
        (function(){
          var el = document.querySelector('DIV.tiptap.ProseMirror, textarea, [contenteditable="true"]');
          if (!el) return '';
          var r = el.getBoundingClientRect();
          if (r.width < 200 || r.height <= 0) return '';
          return JSON.stringify({top:Math.round(r.top), h:Math.round(r.height), w:Math.round(r.width)});
        })();
        """
        # 第1步：点击左上角「新工作任务」开新对话（实测 1 秒内回到干净 /chat，旧回答消失）
        new_task_js = r"""
        (function(){
          var nodes = [].slice.call(document.querySelectorAll('div,span,button'));
          for (var i = 0; i < nodes.length; i++) {
            if ((nodes[i].textContent || '').trim() === '新工作任务' && nodes[i].getBoundingClientRect().width > 0) {
              nodes[i].click();
              return true;
            }
          }
          return false;
        })();
        """
        try:
            clicked_new = bool(ev(new_task_js))
        except Exception:
            clicked_new = False
        if clicked_new:
            log("已点击「新工作任务」，开启干净对话")
            time.sleep(1.5)
        else:
            log("未找到「新工作任务」按钮，刷新页面兜底")
            try:
                _cdp_call(ws, next(seq), "Page.reload", {"ignoreCache": False})
            except Exception as e:
                log("刷新页面指令异常：%s（继续尝试）" % e)
            time.sleep(2)
        ready = False
        for _ in range(50):  # 最多等约 50 秒（豆包刷新+登录态恢复有时很慢）
            if ready:
                break
            st = ev(ready_js) or ""
            raw_st = st
            try:
                st = json.loads(st)
            except Exception:
                st = {}
            if _ == 0 or _ % 10 == 0:
                log("就绪检测第%d次：原始值=%r" % (_ + 1, raw_st))
            if st.get("top", 0) and st.get("h", 0) and st.get("w", 0):
                log("对话页已就绪：%s" % st)
                ready = True
                break
            time.sleep(1)
        if not ready:
            # 诊断：记录页面上各类输入元素的数量与尺寸，便于判断输入框是否真的渲染出来
            try:
                diag = ev(r"""(function(){
                  var q=function(s){return [].slice.call(document.querySelectorAll(s)).map(function(e){
                    var r=e.getBoundingClientRect();return [Math.round(r.width),Math.round(r.height),Math.round(r.top)];});};
                  return JSON.stringify({url:location.pathname,
                    tiptap:q('DIV.tiptap.ProseMirror'), textarea:q('textarea'),
                    editable:q('[contenteditable="true"]')});
                })()""")
                log("就绪失败诊断：%s" % diag)
            except Exception as e:
                log("就绪失败诊断异常：%s" % e)
            # 布局宽度为 0 时，先触发一次 resize 让页面重算布局，再多等约 30 秒检测
            try:
                ev("window.dispatchEvent(new Event('resize'));")
            except Exception:
                pass
            for _w in range(30):
                st = ev(ready_js) or ""
                try:
                    st = json.loads(st)
                except Exception:
                    st = {}
                if st.get("top", 0) and st.get("h", 0) and st.get("w", 0):
                    log("触发 resize 后对话页已就绪：%s" % st)
                    ready = True
                    break
                time.sleep(1)
            # 超时兜底 1：尝试点一次「新工作任务」把页面拉回干净对话态，再等 15 秒
            log("刷新后输入框未就绪，尝试点「新工作任务」恢复")
            try:
                ev(r"""(function(){var b=[].slice.call(document.querySelectorAll('div,button,span'));
                  for(var i=0;i<b.length;i++){if((b[i].textContent||'').trim()==='新工作任务'
                  &&b[i].getBoundingClientRect().width>0){b[i].click();return true;}}return false;})()""")
            except Exception:
                pass
            for _ in range(15):
                st = ev(ready_js) or ""
                try:
                    st = json.loads(st)
                except Exception:
                    st = {}
                if st.get("top", 0) and st.get("h", 0) and st.get("w", 0):
                    log("点「新工作任务」后对话页已就绪：%s" % st)
                    ready = True
                    break
                time.sleep(1)
        if not ready:
            # 超时兜底 2：宽松检测——页面上只要有任何可见的编辑框就继续，把成败交给发送流程
            loose = ev(r"""(function(){var e=document.querySelector('[contenteditable="true"],textarea');
              if(!e)return false;var r=e.getBoundingClientRect();return r.width>100&&r.height>0;})()""")
            if loose:
                log("严格检测未通过但发现可见输入框，继续执行发送流程")
                ready = True
        if not ready:
            raise RuntimeError("刷新豆包页面后输入框仍未就绪，请检查豆包是否正常登录")

        # 上传公司参考资料到豆包对话（生成文案任务专用）
        if upload_files:
            progress(13, "上传公司资料")
            log("开始上传 %d 个公司资料文件到豆包对话" % len(upload_files))
            ok_files = _upload_files_to_doubao(ws, seq, upload_files, log)
            if len(ok_files) < len(upload_files):
                # 第二次尝试：等待页面稳定后重新上传剩余文件
                log("公司资料上传不完整（%d/%d），等待后重试一次" % (len(ok_files), len(upload_files)))
                time.sleep(2)
                remain = [f for f in upload_files if os.path.basename(f) not in ok_files]
                ok_files += _upload_files_to_doubao(ws, seq, remain, log)
            log("公司资料上传完成，成功 %d/%d 个" % (len(ok_files), len(upload_files)))
            if len(ok_files) < len(upload_files):
                # 没有参考资料就发送，豆包会凭空编造公司信息，直接中止任务
                raise RuntimeError("公司资料未能上传到豆包（成功 %d/%d），已中止发送，请重试" % (len(ok_files), len(upload_files)))

        progress(15, "粘贴提示词")
        # 先清空输入框，避免上一次失败残留的提示词被追加（实测残留会导致发送异常）
        clear_js = """
        (function(){
          var el = document.querySelector(%s);
          if (!el) return false;
          el.focus();
          try { document.execCommand('selectAll', false, null); document.execCommand('delete', false, null); } catch(e){}
          return true;
        })();
        """ % json.dumps(SEL_INPUT)
        ev(clear_js)
        time.sleep(0.3)
        focus_js = """
        (function(){
          var el = document.querySelector(%s);
          if (!el) return false;
          el.focus();
          return true;
        })();
        """ % json.dumps(SEL_INPUT)
        if not ev(focus_js):
            raise RuntimeError("未找到豆包输入框，页面结构可能已变化")
        # Input.insertText 与真实键盘输入等效，豆包前端能识别内容变化
        _cdp_call(ws, next(seq), "Input.insertText", {"text": prompt})
        log("粘贴提示词：完成（%d 字）" % len(prompt))
        time.sleep(0.8)

        progress(30, "发送提示词")
        # 豆包新版输入框是 Tiptap（DIV.tiptap.ProseMirror），发送按钮不在输入框的
        # closest('form,[class*=input]...') 容器里，而在其外层工具栏，导致旧逻辑
        # btnCount=0、永远找不到发送键。这里改为：从整个页面按「最靠右下、未被禁用、
        # 带 svg 图标的无文字圆形按钮」定位发送键，并用真实鼠标点击其中心。
        send_js = """
        (function(){
          var all = document.querySelectorAll('button, [role="button"]');
          var input = document.querySelector(%s);
          var ir = input ? input.getBoundingClientRect() : null;
          var best = null, bestX = -1, bestY = -1;
          for (var i = 0; i < all.length; i++) {
            var b = all[i];
            if (b.disabled || b.getAttribute('aria-disabled') === 'true') continue;
            var r = b.getBoundingClientRect();
            if (r.width < 20 || r.width > 60 || r.height < 20 || r.height > 60) continue;  // 圆形图标按钮
            if (r.bottom > window.innerHeight + 2 || r.right > window.innerWidth + 2) continue;
            if (ir && r.top < ir.top) continue;                 // 发送键在输入框下方
            if (ir && r.left < ir.left) continue;               // 且在输入框右侧区域
            var label = ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).trim();
            if (/语音|附件|上传|图片|表情|更多|取消|停止|搜索|设置|历史|折叠|展开|全屏/.test(label)) continue;
            var svg = b.querySelector('svg');
            var path = svg ? (svg.querySelector('path') ? svg.querySelector('path').getAttribute('d') : '') : '';
            // 豆包发送图标是向上箭头，常见路径以 M4.93934 / M12 / M4.03125 开头；
            // 用「x 最大者」兜底，通常就是最右下角的发送键。
            var score = r.left + (r.top > 0 ? 1000 : 0) + (label.indexOf('发送') >= 0 ? 100000 : 0);
            if (score > bestX) { bestX = score; best = b; bestY = r.top + r.height / 2; }
          }
          if (!best) return '';
          var br = best.getBoundingClientRect();
          best.click();
          return JSON.stringify({x: Math.round(br.left + br.width / 2),
                                 y: Math.round(br.top + br.height / 2),
                                 d: (best.querySelector('svg path') ? best.querySelector('svg path').getAttribute('d').slice(0, 24) : '')});
        })();
        """ % json.dumps(SEL_INPUT)
        verify_js = """
        (function(){
          var el = document.querySelector(%s);
          var empty = !el || !((el.innerText || el.value || '').trim());
          var userMsgs = document.querySelectorAll('[class*="send-msg-bubble"], [class*="user-message"]').length;
          return empty ? 'empty' : ('text|' + userMsgs);
        })();
        """ % json.dumps(SEL_INPUT)
        # 兜底点击坐标：即使 send_js 没匹配到按钮，也按输入框右下角算一个候选点
        fallback_js = r"""
        (function(){
          var el = document.querySelector('textarea, [contenteditable="true"]');
          if (!el) return '';
          var r = el.getBoundingClientRect();
          return JSON.stringify({x: Math.round(r.right - 30), y: Math.round(r.bottom + 34)});
        })();
        """
        # 发送前记录页面上已有的回答基线：读取阶段忽略与基线相同的旧内容，只认本次发送之后的新回答
        base_raw = ev(r"""(function(){
          var scope = document.querySelector('[class*="message-list"]') || document.body;
          var nodes = scope.querySelectorAll('[class]');
          var best = '', bestScore = -1;
          for (var i = 0; i < nodes.length; i++) {
            var c = String(nodes[i].className || '');
            if (/send-msg-bubble|cot-summary|thinking-box|message-node-hide|justify-end|input|composer|sidebar/i.test(c)) continue;
            var t = (nodes[i].innerText || '').trim();
            if (t.length < 60 || t.indexOf('{') < 0 || t.indexOf('}') < 0) continue;
            var score = t.length + (/text-s-color-text-secondary/.test(c) ? 100000 : 0);
            if (score > bestScore) { bestScore = score; best = t; }
          }
          return best;
        })();""") or ""
        log("发送前回答基线 %d 字" % len(base_raw))
        sent = False
        # 离屏时豆包不渲染输入区，点击与回车均无效；发送期间临时移到屏幕前，结束后移回
        set_window_visible(True)
        try:
            time.sleep(0.5)
            # 第 1 轮：定位并点击发送按钮（DOM click + 真实鼠标双管齐下）
            clicked = ev(send_js) or ""
            coord = None
            if clicked:
                try:
                    coord = json.loads(clicked)
                except Exception:
                    coord = None
                log("点击发送按钮：%s" % clicked)
            else:
                log("未匹配到发送按钮，使用输入框右下角作为候选发送位置")
                try:
                    coord = json.loads(ev(fallback_js) or "{}")
                except Exception:
                    coord = None
            time.sleep(1.2)
            # 校验是否已发出；没发出则按「真实鼠标坐标 → 回车」顺序重试
            for rnd in range(3):
                state = ev(verify_js) or ""
                if state == 'empty':
                    sent = True
                    if rnd == 0:
                        log("发送成功，输入框已清空")
                    else:
                        log("发送成功（第 %d 轮重试后）" % (rnd + 1))
                    break
                # 仍有内容：先真实鼠标点坐标，再回车
                if coord and coord.get('x'):
                    log("第 %d 轮：输入框仍有内容，真实鼠标点击 (%s,%s)" % (rnd + 1, coord.get('x'), coord.get('y')))
                    _mouse_click(ws, next(seq), int(coord['x']), int(coord['y']))
                    time.sleep(1.5)
                    if (ev(verify_js) or "") == 'empty':
                        sent = True
                        log("真实鼠标点击发送成功（第 %d 轮）" % (rnd + 1))
                        break
                log("第 %d 轮：改用回车发送" % (rnd + 1))
                _press_enter(ws, next(seq))
                time.sleep(1.5)
        finally:
            set_window_visible(False)
        if not sent:
            # 彻底失败：明确报错，避免静默卡死等到回答超时
            raise RuntimeError("提示词发送失败：多次点击/回车后输入框仍有内容，请检查豆包页面是否被其他窗口遮挡或页面结构变化")

        # 读取豆包最后一条 AI 回答。豆包真实 DOM：
        #   消息列表 class 含 message-list；用户消息用 send-msg-bubble；
        #   AI 回答正文在带 content- / text-s-color-text 的节点里。
        # 策略：在消息列表内，收集所有「看起来像回答正文」的节点文本，取最长的一条。
        read_js = """
        (function(){
          var scope = document.querySelector('[class*="message-list"]') || document.body;
          var nodes = scope.querySelectorAll('[class]');
          var best = '', bestScore = -1;
          // 提示词自身的特征文字（出现这些说明是用户发的提示词，不是回答）
          var TPL = /拆解要求|JSON 结构（严格遵守字段名）|只输出一个 JSON 对象|请联网打开下面这条|用户提供的口播稿|拆解要求（只输出/;
          for (var i = 0; i < nodes.length; i++) {
            var c = String(nodes[i].className || '');
            // 排除用户发送气泡、思考过程、工具状态、导航/输入区、右侧对齐的用户消息
            if (/send-msg-bubble|cot-summary|thinking-box|message-node-hide|justify-end|input|composer|sidebar/i.test(c)) continue;
            var t = (nodes[i].innerText || '').trim();
            if (t.length < 60 || t.indexOf('{') < 0 || t.indexOf('}') < 0) continue;
            if (TPL.test(t)) continue;               // 跳过提示词节点
            // 优先 AI 回答正文节点（豆包用 text-s-color-text-secondary 标记助手文字）
            var score = t.length + (/text-s-color-text-secondary/.test(c) ? 100000 : 0);
            if (score > bestScore) { bestScore = score; best = t; }
          }
          return best;
        })();
        """
        # 回答完成判断：必须解析出「含全部顶层关键字段」的完整 JSON，且连续 2 次一致。
        # 关键：豆包流式输出时内层子对象（如 subject_direction）会先完成，若不检查顶层
        # 字段，会把半成品当成完整回答提前返回，导致面板字段空白。
        last_json, stable, waited, last_raw_len = "", 0, 0, -1
        last_raw, raw_stable = "", 0
        template_hits, partial_hits = 0, 0
        while waited < timeout * 1000:
            time.sleep(2)
            waited += 2000
            raw = ev(read_js) or ""
            # 忽略发送前已存在的旧回答：只有内容与基线不同才视为本次新回答
            if base_raw and raw == base_raw:
                raw = ""
            # 完成判定分两步（关键修复）：
            #   1) read_js 取到的 innerText 常混入豆包 UI 文字（如"共用时 X 分 X 秒""已读取 xx.jpg"
            #      "免费""今天 HH:MM"），直接 json.loads(raw) 会因前后缀失败，导致 complete 永远
            #      False、兜底也不触发 → 死等超时（实测 2590 字完整回答因此超时 9 分钟）。
            #      先用 _extract_json_object 从带前后缀的文本里截取第一个 { 到最后一个 } 的 JSON 主体。
            #   2) 再用 _loads_doubao_json 拿【dict】判定（内含裸引号修复）。
            # 注意：判定用 dict，但函数最终一律返回【原始回答 raw】由 app.py 单一解析，
            # 不用 _extract_json_object 的改写文本（那会破坏内容引号）。
            json_body = _extract_json_object(raw) if raw else ""
            _fixed, _obj = _loads_doubao_json(json_body or raw)
            parsed = _fixed
            obj_dict = _obj if isinstance(_obj, dict) else {}
            if obj_dict and expect_keys:
                hits = sum(1 for k in expect_keys if k in obj_dict)
                need = len(expect_keys) - 1 if len(expect_keys) >= 3 else 1
                complete = hits >= need and not _is_template_json(obj_dict)
            else:
                complete = bool(obj_dict) and len(obj_dict) >= 3 and not _is_template_json(obj_dict)
            # 原始文本长度变化时记一条，便于观察豆包是否仍在输出
            if len(raw) != last_raw_len:
                log("读取到回答文本 %d 字" % len(raw))
                last_raw_len = len(raw)
            # 原始文本稳定计数：豆包停止输出后文本不再变化，这是回答完成的最可靠信号
            raw_stable = raw_stable + 1 if (raw and raw == last_raw) else 0
            last_raw = raw
            # 读到了内容但解析不出真实 JSON —— 很可能是提示词模板或还在生成
            if raw and not obj_dict:
                template_hits += 1
                if template_hits == 6:
                    log("警告：连续多次读到的都是模板/非结构化文本，若豆包已停止回答请检查提示词是否被原样返回")
            else:
                template_hits = 0
            if obj_dict:
                progress(min(92, 55 + len(raw) // 40), "豆包回答中")
            # 重要：函数最终一律返回【原始回答文本 raw】，由 app.py 单一负责解析。
            if complete:
                stable = stable + 1 if (parsed == last_json) else 0
                if stable >= 1:
                    log("豆包回答完成，解析出完整 JSON（%d 字段），返回原文 %d 字" % (len(obj_dict), len(raw)))
                    return raw
            else:
                stable = 0
                if obj_dict:
                    partial_hits += 1
                    if partial_hits in (1, 6, 15):
                        log("读到部分 JSON（%d 字段，尚无完整顶层字段），继续等待外层输出完成" % len(obj_dict))
            # 兜底：文本已停止变化（连续3次相同≈6秒）且解析出足够大的结构化 JSON，
            # 即使豆包漏掉个别字段、或字段名发生变化，也不再死等，直接返回原文回填。
            # 兜底只接受含预期顶层字段的 JSON，避免把拆解等中间结果误当成最终回答
            has_expected = bool(expect_keys) and any(k in obj_dict for k in expect_keys)
            if obj_dict and has_expected and not complete and raw_stable >= 3 and len(raw) >= 500:
                log("豆包回答完成（文本已稳定，字段兜底），返回原文共 %d 字" % len(raw))
                return raw
            last_json = parsed
        # 超时：记录页面疑似回答节点，便于进一步修正
        probe_js = """
        (function(){
          var out = [];
          var scope = document.querySelector('[class*="message-list"]') || document.body;
          var nodes = scope.querySelectorAll('[class]');
          for (var i = 0; i < nodes.length && out.length < 15; i++) {
            var c = String(nodes[i].className || '');
            var t = (nodes[i].innerText || '').trim();
            if (t.length > 60) out.push(c.slice(0, 70) + ' | ' + t.slice(0, 60));
          }
          return out.join('\\n') || '（没有找到疑似回答的节点）';
        })();
        """
        log("超时，页面疑似回答节点：\n" + (ev(probe_js) or "（无）"))
        raise RuntimeError("等待豆包回答超时，详见任务日志中的页面节点列表")
    finally:
        ws.close()


def _repair_json_quotes(body):
    """把 JSON 字符串值内部未转义的双引号换成中文引号，使 json.loads 可接受。

    豆包常在字符串值里用双引号强调词，例如：
        "content_summary": "视频先用"listing 要不要传视频"的疑问勾住卖家"
    这些裸引号会让解析器误判字符串提前结束。用状态机区分：
    引号后（跳过空白）是 , } ] : 的视为结构结束引号，其余视为内容引号。
    """
    out = []
    i, n = 0, len(body)
    in_string = False
    while i < n:
        ch = body[i]
        if not in_string:
            out.append(ch)
            if ch == '"':
                in_string = True
            i += 1
            continue
        if ch == "\\" and i + 1 < n:          # 保留合法转义序列
            out.append(ch)
            out.append(body[i + 1])
            i += 2
            continue
        if ch == '"':
            j = i + 1
            while j < n and body[j] in " \t\r\n":
                j += 1
            nxt = body[j] if j < n else ""
            if nxt in (",", "}", "]", ":"):
                out.append('"')               # 结构引号，保留
                in_string = False
            else:
                out.append("\u201c")          # 内容引号，换成中文引号
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _escape_raw_controls_in_strings(body):
    """把 JSON 字符串值内部的裸控制字符（豆包把文案换行写成真实换行符）转义为合法序列。

    json.loads 默认 strict=True，遇到字符串里的真实换行/Tab/回车会抛
    "Invalid control character"，导致整段回答解析失败、判定卡死。这里用状态机只在
    字符串内部把这些字符替换为 \\n / \\t / \\r，字符串外的换行（JSON 格式化用的）保留。
    """
    out = []
    in_str = False
    esc = False
    for ch in body:
        if in_str:
            if esc:
                out.append(ch)
                esc = False
                continue
            if ch == "\\":
                out.append(ch)
                esc = True
                continue
            if ch == '"':
                out.append(ch)
                in_str = False
                continue
            o = ord(ch)
            if ch == "\n":
                out.append("\\n")
            elif ch == "\r":
                out.append("\\r")
            elif ch == "\t":
                out.append("\\t")
            elif o < 0x20:
                out.append("\\u%04x" % o)
            else:
                out.append(ch)
        else:
            out.append(ch)
            if ch == '"':
                in_str = True
    return "".join(out)


def _loads_doubao_json(body):
    """尽力把豆包输出的一段文本解析为 dict，返回 (可解析文本, dict|None)。"""
    if not body:
        return body, None
    # 候选文本按「改动从小到大」排列；strict=False 让 json.loads 容忍字符串内裸控制字符
    candidates = [body]
    esc = _escape_raw_controls_in_strings(body)
    if esc not in candidates:
        candidates.append(esc)
    for cand in candidates:
        for strict in (False,):
            try:
                return cand, json.loads(cand, strict=strict)
            except Exception:
                pass
    fixed = (body.replace("\u201c", '"').replace("\u201d", '"')
                 .replace("\uff1a", ":"))
    fixed = re.sub(r",\s*([}\]])", r"\1", fixed)
    for cand in (fixed, _escape_raw_controls_in_strings(fixed)):
        try:
            return cand, json.loads(cand, strict=False)
        except Exception:
            pass
    repaired = _repair_json_quotes(body)
    if repaired != body:
        for cand in (repaired, _escape_raw_controls_in_strings(repaired)):
            try:
                return cand, json.loads(cand, strict=False)
            except Exception:
                pass
    return body, None


def _extract_json_object(text):
    """从夹杂说明文字的文本里提取最大的、非模板的、可解析的 JSON 对象字符串。

    关键：豆包在字符串值里使用未转义的双引号（如 "先用"xx"勾住"），会让括号配平
    的 in_str 状态错乱，导致只截取到内层小对象（如 transferable）。因此先尝试把
    「第一个 { 到最后一个 }」整段交给 _loads_doubao_json（内含裸引号修复）解析；
    成功且字段数达标、非模板时直接返回完整外层 JSON。失败才回退到逐起点配平。
    """
    if not text:
        return ""
    # 主路径：整段首尾大括号 —— 豆包回答只有一个外层 JSON，整段解析能拿到全部顶层字段
    first, last = text.find("{"), text.rfind("}")
    if first >= 0 and last > first:
        whole, whole_obj = _loads_doubao_json(text[first:last + 1])
        # 门槛放宽到 >=1：生成任务常只输出一个顶层字段 versions（含任意篇数），
        # 旧门槛 >=3 会误拒，导致走兜底括号配平时又被裸控制字符卡住、最终返回空。
        # 模板误判仍由 _is_template_json 精确拦截，不会因放宽而把提示词当回答。
        if (isinstance(whole_obj, dict) and len(whole_obj) >= 1
                and not _is_template_json(whole_obj)):
            return whole
    # 兜底：逐起点括号配平（应对文本里有多个独立 JSON 对象的情况）
    starts = [m.start() for m in re.finditer(r"\{", text)]
    parsed = []  # [(length, body, is_template)]
    for s in starts:
        depth, in_str, esc = 0, False, False
        for i in range(s, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    body, obj = _loads_doubao_json(text[s:i + 1])
                    if obj is not None:
                        parsed.append((len(body), body, _is_template_json(obj)))
                    break
    if not parsed:
        return ""
    real = [p for p in parsed if not p[2]]
    if real:
        real.sort(key=lambda x: x[0], reverse=True)
        return real[0][1]
    return ""  # 只有模板，说明还没拿到真实回答


_TEMPLATE_VALUES_CACHE = None


def _template_value_set():
    """从 ai_engine 的两套提示词模板中提取所有字符串值，作为「模板占位值」精确集合。

    用精确值匹配替代子串匹配：真实回答里可能偶然出现"可直接套用"这类词作为
    具体内容，子串匹配会把它误判成模板，导致整段真实回答被丢弃、面板空白。
    """
    global _TEMPLATE_VALUES_CACHE
    if _TEMPLATE_VALUES_CACHE is not None:
        return _TEMPLATE_VALUES_CACHE
    vals = set()
    try:
        from . import ai_engine
        for sys_text in (getattr(ai_engine, "ANALYZE_SYSTEM", ""),
                         getattr(ai_engine, "GEN_SYSTEM", ""),
                         getattr(ai_engine, "HOTSPOT_SYSTEM", ""),
                         getattr(ai_engine, "TOPIC_IDEA_SYSTEM", "")):
            if not sys_text:
                continue
            i, j = sys_text.find("{"), sys_text.rfind("}")
            if i < 0 or j <= i:
                continue
            seg = sys_text[i:j + 1]
            obj = None
            try:
                obj = json.loads(seg)
            except Exception:
                try:
                    obj = json.loads(seg.replace("\u201c", '"').replace("\u201d", '"'))
                except Exception:
                    obj = None
            if isinstance(obj, dict):
                def collect(o):
                    if isinstance(o, dict):
                        for v in o.values():
                            collect(v)
                    elif isinstance(o, list):
                        for v in o:
                            collect(v)
                    elif isinstance(o, str) and o.strip():
                        vals.add(o.strip())
                collect(obj)
    except Exception:
        pass
    _TEMPLATE_VALUES_CACHE = vals
    return vals


def _is_template_json(obj):
    """判断是否是提示词里的「JSON 结构模板」而非真实回答。

    模板的每个字段值都还是「填写说明」（如"这条视频讲了什么（1-2句）"、
    "人设与口吻（如：老板直给…）"、"具体话题标签1"），而真实回答里是具体结论。
    这里递归检查所有字符串值是否命中这些占位短语，任一命中即判为模板。
    """
    placeholders = (
        "这条视频讲了什么", "1-2句", "所属赛道", "主题方向", "目标人群画像",
        "打中的痛点", "提供的价值", "人设与口吻", "语言风格", "快剪/慢讲",
        "画面风格与拍摄", "字幕/花字", "辨识度的1-2个", "钩子类型（",
        "痛点提问/数字反差", "前3秒具体怎么开口", "前3秒怎么开口",
        "这一段讲什么", "作用（留人", "结尾怎么转化", "建议时长",
        "具体话题标签", "长尾词1", "主关键词", "标题公式（", "关键词埋词位置",
        "可直接套用", "带占位符", "可套用的开头句式", "可套用的CTA句式",
        "不要照抄的部分", "需要注意的点", "填写", "（如：", "(如:",
        "视频号标题", "抖音标题", "视频号开场", "完整口播稿", "视频号字幕要点",
        "视频号结尾动作", "#标签1", "标题（", "口播稿（",
        "1-2句话讲了什么", "概括可复用的爆款公式", "能够照着仿写",
        "所属赛道与主题方向", "具体画像", "具体痛点", "具体价值或结论",
        "人设口吻的具体判断", "语言风格的具体特征", "节奏特征",
        "拍摄手法的具体描述", "记忆点", "钩子类型的具体判断",
        "具体怎么开口", "这一段具体讲什么", "结尾具体的转化动作",
        "建议的时长区间", "具体的话题标签", "具体长尾词",
        "总结出的标题公式", "结构模板，用【", "可套用的开头句式1（",
        "可套用的结尾转化句式", "这条视频里不要照抄", "仿写这个方向",
        "不要写提示语", "不要照抄这里的说明",
    )

    tpl_values = _template_value_set()
    strings = []

    def collect(o):
        if isinstance(o, dict):
            for v in o.values():
                collect(v)
        elif isinstance(o, list):
            for v in o:
                collect(v)
        elif isinstance(o, str):
            strings.append(o.strip())

    collect(obj)
    if not strings or not tpl_values:
        return False
    # 统计有多少字符串值「精确等于」模板占位说明
    exact = sum(1 for s in strings if s in tpl_values)
    # 模板：绝大多数字符串值都是占位说明（>=60% 且至少 3 个）。
    # 真实回答即使偶然包含"可直接套用"等词，也不会整值相等，比例极低。
    if exact >= 3 and exact / len(strings) >= 0.6:
        return True
    # 补充：经典的短占位标签（形如"具体话题标签1""长尾词1"）整体相等也算
    short_markers = ("具体话题标签", "长尾词", "开头句式", "CTA句式",
                     "具体怎么开口", "建议时长", "主关键词", "1-2句")
    for s in strings:
        if len(s) <= 12 and any(mk in s for mk in short_markers):
            return True
    return False
