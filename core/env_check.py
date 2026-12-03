# -*- coding: utf-8 -*-
"""首次运行环境自检：检测 Edge、WebView2、VC++ 运行库、本地端口，缺失则下载并静默安装。

只在 Windows 上生效。每项检测都是只读的；安装失败时返回明确的错误信息，不让程序带病启动。
"""
import os
import socket
import subprocess
import sys
import tempfile
import urllib.request

IS_WIN = sys.platform.startswith("win")

# 下载地址。上线前需要在目标网络环境中确认可访问。
DOWNLOADS = {
    "webview2": {
        "name": "WebView2 运行时",
        "url": "https://go.microsoft.com/fwlink/p/?LinkId=2124703",
        "file": "MicrosoftEdgeWebview2Setup.exe",
        "args": ["/silent", "/install"],
    },
    "vcredist": {
        "name": "Visual C++ 运行库",
        "url": "https://aka.ms/vs/17/release/vc_redist.x64.exe",
        "file": "vc_redist.x64.exe",
        "args": ["/install", "/quiet", "/norestart"],
    },
}

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
WEBVIEW2_KEY = r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
VCREDIST_KEY = r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"
DEBUG_PORT = 9222
APP_PORT = 8788


def _reg_value(key, name):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def has_edge():
    return any(os.path.exists(p) for p in EDGE_PATHS)


def has_webview2():
    return bool(_reg_value(WEBVIEW2_KEY, "pv"))


def has_vcredist():
    return _reg_value(VCREDIST_KEY, "Installed") == 1


def port_free(port):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _download(url, dest):
    urllib.request.urlretrieve(url, dest)


def _install(item_key):
    """下载并静默安装一个组件。返回 (成功与否, 说明)。"""
    item = DOWNLOADS[item_key]
    tmp = os.path.join(tempfile.gettempdir(), item["file"])
    try:
        _download(item["url"], tmp)
    except Exception as e:
        return False, "下载%s失败：%s" % (item["name"], e)
    try:
        code = subprocess.call([tmp] + item["args"], timeout=900)
    except Exception as e:
        return False, "安装%s失败：%s" % (item["name"], e)
    if code not in (0, 3010):  # 3010 表示需要重启，但已安装成功
        return False, "安装%s返回错误码 %s" % (item["name"], code)
    return True, "已安装%s" % item["name"]


def run():
    """执行全部检测。返回 (是否通过, 需要告诉用户的说明列表)。"""
    if not IS_WIN:
        return True, []
    notes = []
    problems = []

    if not has_webview2():
        ok, msg = _install("webview2")
        notes.append(msg)
        if not ok or not has_webview2():
            problems.append(msg if not ok else "WebView2 运行时安装后仍未检测到")

    if not has_vcredist():
        ok, msg = _install("vcredist")
        notes.append(msg)
        if not ok or not has_vcredist():
            problems.append(msg if not ok else "VC++ 运行库安装后仍未检测到")

    if not has_edge():
        # Edge 通常随 Windows 已安装。缺失时无法静默安装，只提示用户。
        problems.append("未找到 Microsoft Edge，豆包自动化需要它。请先安装 Edge 后再启动软件")

    if not port_free(DEBUG_PORT):
        notes.append("端口 %d 已被占用：豆包浏览器可能已在运行，将直接复用" % DEBUG_PORT)

    if not port_free(APP_PORT):
        notes.append("端口 %d 被占用，程序会自动改用其他端口" % APP_PORT)

    return (not problems), problems + notes
