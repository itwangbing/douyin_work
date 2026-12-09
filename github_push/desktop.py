# -*- coding: utf-8 -*-
"""桌面窗口外壳（PySide6 + QWebEngine）。

布局：左侧为功能导航，点击切换右侧展示区的页面。
功能页面是本地 Flask 界面；「豆包」页面内嵌豆包网页，链接拆解的自动化在这里执行。
"""
import json
import os
import socket
import sys
import threading
import time
import urllib.request

# 依赖检测必须在导入 PySide6 / flask 之前完成，所以放在顶部且只用标准库。
# 仅源码模式执行；打包 exe 已内置依赖，launcher 内会直接跳过。
if __name__ == "__main__" or not getattr(sys, "frozen", False):
    _here = os.path.dirname(os.path.abspath(__file__))
    if _here not in sys.path:
        sys.path.insert(0, _here)
    try:
        import launcher as _launcher
        _dep_ok, _dep_msg = _launcher.ensure_dependencies()
    except Exception:
        _dep_ok, _dep_msg = True, ""
    if not _dep_ok:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0, _dep_msg + "\n\n请检查网络后重试。", "抖音文案工作台", 0x10)
        except Exception:
            pass
        sys.exit(1)


def _base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def data_dir():
    """数据目录：跟随程序所在目录（exe 同级 data/）。

    以前写死 G 盘路径，换电脑后既找不到数据也无法更新版本标记。
    现在打包态按 exe 所在目录、源码态按项目目录自动定位，换电脑即用。
    """
    d = os.path.join(_base_dir(), "data")
    os.makedirs(os.path.join(d, "uploads"), exist_ok=True)
    return d


# 必须在导入 app 之前设置，后端据此定位数据目录
os.environ["DOUYIN_APP_DATA"] = data_dir()
os.environ["DYCS_APP_ROOT"] = _base_dir()
# WebEngine 需在导入 QtWebEngine 前设置；禁用 GPU 合成以避免部分机器上页面加载失败
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

# app 必须静态导入：PyInstaller 只扫描静态导入
from app import create_app
from core import browser_cdp, doubao_web, store

from PySide6.QtCore import Qt, QUrl, QTimer, Signal, QObject
from PySide6.QtGui import QFont, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QMessageBox, QStackedWidget, QDialog)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage

APP_NAME = "抖音文案工作台"
ORG = "晟诺科讯达"
DOUBAO_URL = "https://www.doubao.com/chat/"
DOUBAO_PROFILE = "doubao_profile"


def asset_path(name):
    """图标等资源路径：打包态在 _MEIPASS（即 _internal）下，源码态在项目根目录。"""
    base = getattr(sys, "_MEIPASS", None) if getattr(sys, "frozen", False) else None
    base = base or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "assets", name)


def free_port(preferred=8788):
    """找一个空闲端口。默认从 8788 起，避开 8777/8778 等常用端口。"""
    for p in range(preferred, preferred + 30):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    return preferred


def wait_server(port, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/api/config" % port, timeout=2).read()
            return True
        except Exception:
            time.sleep(0.4)
    return False


# ============================================================ 豆包网页
def make_doubao_profile(parent=None):
    """豆包用独立的持久化 profile，登录状态（Cookie）保存在数据目录里，下次免登录。"""
    prof = QWebEngineProfile(DOUBAO_PROFILE, parent)
    prof.setPersistentStoragePath(os.path.join(data_dir(), "doubao_web"))
    prof.setCachePath(os.path.join(data_dir(), "doubao_web", "cache"))
    prof.setPersistentCookiesPolicy(QWebEngineProfile.ForcePersistentCookies)
    return prof


# 豆包页面选择器（真实页面结构可能不同，每一步的匹配结果都会写入任务日志，便于对照修改）
SEL_NEW_TASK = 'button[class*="new-chat"], [data-testid="new-chat"], a[href="/chat/"]'
SEL_INPUT = 'textarea, [contenteditable="true"]'

# 判断豆包是否已登录：页面有输入框，且没有登录入口按钮
LOGIN_CHECK_JS = """
(function(){
  var hasInput = !!document.querySelector('%s');
  var loginBtn = !!document.querySelector('[class*="login"], [class*="Login"]');
  return hasInput && !loginBtn;
})();
""" % SEL_INPUT


def _js_str(s):
    """把 Python 字符串安全地嵌入 JS 字面量。"""
    return json.dumps(s or "", ensure_ascii=False)


def ui_debug(msg):
    """界面诊断日志：写入 data/logs/ui_debug.log，便于定位空白页面。"""
    try:
        d = os.path.join(data_dir(), "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "ui_debug.log"), "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


class DebugPage(QWebEnginePage):
    """记录页面控制台报错、证书错误与渲染进程异常。"""

    def javaScriptConsoleMessage(self, level, message, line, source):
        ui_debug("console level=%s line=%s src=%s msg=%s" % (level, line, source, message))

    def certificateError(self, error):
        ui_debug("certificateError %s" % error.description())
        return False

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        ui_debug("navigate main=%s url=%s type=%s" % (is_main_frame, url.toString(), nav_type))
        return True


class DoubaoBridge(QObject):
    """把 Flask 线程发起的登录窗口请求，投递到 Qt 主线程执行。"""
    open_login = Signal()


NAV_ITEMS = [
    ("auth", "🔐 基础授权"),
    ("materials", "公司资料"),
    ("prompts", "文案提示词"),
    ("hotspots", "热点与选题创作"),
    ("library", "选题清单"),
    ("generate", "抖音文案生成"),
    ("cover", "AI封面生成"),
    ("drafts", "文案库整理"),
    ("viral", "爆款内容库"),
    ("files", "文件管理"),
]


class MainWindow(QMainWindow):
    def __init__(self, port):
        super().__init__()
        self.port = port
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(asset_path("app.ico")))
        self.resize(1480, 920)
        self.setMinimumSize(1200, 760)
        self.setStyleSheet("""
            QMainWindow { background: #fdf5f2; }
            QPushButton#nav { text-align:left; padding:12px 16px; border:none; border-radius:10px;
                              background:transparent; color:#6f5a58; font-size:11pt; }
            QPushButton#nav:hover { background:#fff0f3; color:#ff7a92; }
            QPushButton#nav:checked { background:#ff7a92; color:#ffffff; font-weight:700; }
            QWidget#sidebar { background:#ffffff; border-right:1px solid #f2e2dd; }
        """)

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 桥接：Flask 线程 → Qt 主线程
        self.bridge = DoubaoBridge()
        self.bridge.open_login.connect(self.open_login)
        doubao_web.set_login_dispatcher(lambda: self.bridge.open_login.emit())

        # 左侧：功能导航
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(210)
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(14, 22, 14, 18)
        side_lay.setSpacing(6)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 0, 4, 12)
        brand_row.setSpacing(10)
        logo = QLabel()
        logo_pix = QPixmap(asset_path("app.png"))
        if not logo_pix.isNull():
            logo.setPixmap(logo_pix.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setFixedSize(40, 40)
        brand_row.addWidget(logo)
        brand = QLabel(APP_NAME)
        brand.setWordWrap(True)
        brand.setStyleSheet("font-weight:700;font-size:13pt;color:#43302f;")
        brand_row.addWidget(brand, 1)
        side_lay.addLayout(brand_row)

        self.nav_group = []
        self.pages = QStackedWidget()
        self.page_index = {}
        for key, label in NAV_ITEMS:
            btn = QPushButton(label)
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self.switch(k))
            side_lay.addWidget(btn)
            self.nav_group.append((key, btn))

        side_lay.addStretch(1)
        self.btn_update = QPushButton("🔄 刷新软件")
        self.btn_update.setObjectName("nav")
        self.btn_update.clicked.connect(self.refresh_software)
        side_lay.addWidget(self.btn_update)

        root.addWidget(side)
        root.addWidget(self.pages, 1)

        # 右侧：占位说明页（功能页在系统浏览器打开），豆包页单独一个 WebView
        self.port = port
        self.app_view = QWebEngineView()
        self.app_view.setPage(DebugPage(self.app_view))
        self.app_view.load(QUrl("http://127.0.0.1:%d/" % self.port))
        self.pages.addWidget(self.app_view)
        self.page_index["app"] = 0

        # 授权页：只有点击这里的按钮才会打开豆包登录窗口
        self.auth_page = QWidget()
        auth_lay = QVBoxLayout(self.auth_page)
        auth_lay.setAlignment(Qt.AlignCenter)
        auth_tip = QLabel("点击下方按钮，用本机浏览器打开豆包并登录。\n登录完成后回到软件，在网页授权页点「我已在浏览器登录」。")
        auth_tip.setAlignment(Qt.AlignCenter)
        auth_tip.setStyleSheet("font-size:13pt;color:#6f5a58;background:#fdf5f2;")
        auth_lay.addWidget(auth_tip)
        btn_login = QPushButton("用浏览器打开豆包")
        btn_login.setFixedSize(220, 48)
        btn_login.setStyleSheet("QPushButton{background:#ff7a92;color:#fff;border:none;border-radius:10px;font-size:12pt;}"
                                "QPushButton:hover{background:#ff6482;}")
        btn_login.clicked.connect(self.open_login_in_browser)
        auth_lay.addWidget(btn_login, 0, Qt.AlignCenter)
        self.auth_status = QLabel("")
        self.auth_status.setAlignment(Qt.AlignCenter)
        self.auth_status.setStyleSheet("font-size:11pt;color:#6f5a58;")
        auth_lay.addWidget(self.auth_status)
        self.pages.addWidget(self.auth_page)
        self.page_index["auth"] = 1

        self.switch("auth")

    def switch(self, key):
        for k, btn in self.nav_group:
            btn.setChecked(k == key)
        # 功能页（含「基础授权」）都内嵌在右侧 Web 页面。
        # 页面只加载一次，之后切换只改 hash，前端 hashchange 监听负责切换界面。
        self.pages.setCurrentIndex(self.page_index["app"])
        target = "#%s" % key
        if self.app_view.url().toString().split("#")[0] != self._app_base_url():
            self.app_view.load(QUrl(self._app_base_url() + target))
        else:
            self.app_view.page().runJavaScript("location.hash = %s;" % json.dumps(target))

    def _app_base_url(self):
        return "http://127.0.0.1:%d/" % self.port

    def refresh_software(self):
        """刷新软件：重新加载右侧功能页面（数据从本地服务重新读取），保持当前所在页签。"""
        current = None
        for k, btn in self.nav_group:
            if btn.isChecked():
                current = k
        self.app_view.reload()
        if current:
            self.switch(current)

    def show_update_info(self):
        """检查更新：暂时在右侧打开功能主页，不触发登录。"""
        for k, btn in self.nav_group:
            btn.setChecked(False)
        self.pages.setCurrentIndex(self.page_index["app"])
        self.app_view.load(QUrl(self._app_base_url()))

    def open_login_in_browser(self):
        """点击「用浏览器打开豆包」：启动独立 Edge，登录状态保存在 data\\doubao_web。"""
        ok, msg = browser_cdp.launch(os.path.join(data_dir(), "doubao_web"), DOUBAO_URL)
        self.auth_status.setText(("✅ " if ok else "⚠️ ") + msg + "。请在浏览器中登录豆包，登录后回到软件执行任务。")

    def open_login(self):
        """供 Flask 线程通过桥接调用：同样打开独立浏览器。"""
        self.open_login_in_browser()

def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG)
    app.setFont(QFont("Microsoft YaHei UI", 10))

    port = free_port()

    def run_server():
        try:
            try:
                from core import store as _store
                _store.get_removed_industries()  # 启动时清理超过 30 天的已删除行业热点
            except Exception:
                pass
            srv = create_app(port)
            ui_debug("server starting port=%s" % port)
            srv.run(host="127.0.0.1", port=port, threaded=True, debug=False, use_reloader=False)
            ui_debug("server.run returned normally")
        except BaseException:
            import traceback
            ui_debug("server crashed:\n" + traceback.format_exc())
            raise

    threading.Thread(target=run_server, daemon=True).start()

    if not wait_server(port, 30):
        QMessageBox.critical(None, APP_NAME, "本地服务启动失败，请检查安装是否完整。")
        return 1

    w = MainWindow(port)
    w.showMaximized()
    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        try:
            with open(os.path.join(_base_dir(), "启动错误.log"), "w", encoding="utf-8") as f:
                f.write(traceback.format_exc())
        except Exception:
            pass
        try:
            QMessageBox.critical(None, APP_NAME, "软件启动失败，详情见：\n启动错误.log")
        except Exception:
            pass
        sys.exit(1)
