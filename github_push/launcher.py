# -*- coding: utf-8 -*-
"""打包版入口（PyInstaller entry）。

关键设计：业务代码（app.py / core / templates / static / desktop.py）
**不进 PYZ 归档**，而是以真实文件形式放在 _internal/app/ 目录下，
运行时从磁盘加载。

原因：PyInstaller 把 .py 收进 PYZ 后，在线更新包覆盖磁盘上的 .py 不会生效
（Python 已经在内存里跑的是归档里的旧代码）。要让「立即更新」真正可用，
业务代码必须始终以磁盘文件形态存在，更新时直接覆盖这些文件、重启即生效。

本文件故意 **不静态 import** app / core —— PyInstaller 只扫描静态导入，
不静态 import 就不会把业务代码打进归档，也就不存在「双份模块」问题。
"""
import os
import sys
import importlib
import importlib.abc
import importlib.util
import traceback


def _base_dir():
    """_MEIPASS（打包）或脚本所在目录（源码模式）。"""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def code_dir():
    """业务代码所在目录。

    打包态：_internal/app/
    源码态：项目根目录
    """
    base = _base_dir()
    for cand in (os.path.join(base, "app"), base):
        if os.path.isdir(os.path.join(cand, "core")):
            return cand
    return base


class DiskFinder(importlib.abc.MetaPathFinder):
    """从磁盘目录加载业务模块。

    为什么必须自己实现：
    PyInstaller 在 frozen 模式会**禁用基于路径的 import**（PathFinder 被移除），
    只认打进 PYZ 归档的模块。所以光把目录塞进 sys.path 没用，
    必须挂一个自定义 MetaPathFinder，直接从磁盘 .py 文件加载。

    这样一来，在线更新只要覆盖磁盘上的 .py，重启后跑的就是新代码。
    """

    def __init__(self, root):
        self.root = root

    def find_spec(self, fullname, path=None, target=None):
        if fullname == "core":
            pkg_init = os.path.join(self.root, "core", "__init__.py")
            if os.path.isfile(pkg_init):
                return importlib.util.spec_from_file_location(
                    fullname, pkg_init,
                    submodule_search_locations=[os.path.join(self.root, "core")])
            return None
        if fullname.startswith("core."):
            rel = fullname[len("core."):].replace(".", os.sep)
            p = os.path.join(self.root, "core", rel + ".py")
            if os.path.isfile(p):
                return importlib.util.spec_from_file_location(fullname, p)
            return None
        if fullname in ("app", "desktop", "launcher"):
            p = os.path.join(self.root, fullname + ".py")
            if os.path.isfile(p):
                return importlib.util.spec_from_file_location(fullname, p)
        return None


def _log(text):
    try:
        # 打包态要写到 exe 同级（_MEIPASS 是解压目录，日志写那儿会丢）
        if getattr(sys, "frozen", False):
            d = os.path.dirname(sys.executable)
        else:
            d = _base_dir()
        p = os.path.join(d, "启动错误.log")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass


# 源码运行时需要的第三方包：导入名 -> pip 包名
REQUIRED_PACKAGES = {
    "flask": "flask",
    "PySide6": "PySide6",
    "bs4": "beautifulsoup4",
    "websocket": "websocket-client",
    "requests": "requests",
    "PIL": "pillow",
}


def ensure_dependencies():
    """检测依赖，缺失则用 pip 自动安装到当前 Python 环境。

    仅在源码模式（非 exe）执行。打包后的 exe 已内置全部依赖，直接跳过。
    返回 (成功与否, 说明文字)。
    """
    if getattr(sys, "frozen", False):
        return True, ""
    import importlib.util
    import subprocess
    missing = [pip for mod, pip in REQUIRED_PACKAGES.items()
               if importlib.util.find_spec(mod) is None]
    if not missing:
        return True, ""
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q"] + missing)
    except Exception as e:
        return False, "自动安装依赖失败：%s\n缺少：%s" % (e, ", ".join(missing))
    still = [pip for mod, pip in REQUIRED_PACKAGES.items()
             if importlib.util.find_spec(mod) is None]
    if still:
        return False, "依赖仍不完整，缺少：%s" % ", ".join(still)
    return True, "已自动安装依赖：%s" % ", ".join(missing)


def main():
    ok, msg = ensure_dependencies()
    if not ok:
        _log(msg)
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            qa = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, "抖音文案工作台", msg + "\n\n请检查网络后重试。")
        except Exception:
            pass
        return 1

    # 首次运行环境自检：检测并静默安装 WebView2、VC++ 运行库，检查 Edge 与端口
    try:
        from core import env_check
    except Exception:
        env_check = None
    if env_check is not None:
        passed, notes = env_check.run()
        if not passed:
            _log("\n".join(notes))
            try:
                from PySide6.QtWidgets import QApplication, QMessageBox
                qa = QApplication.instance() or QApplication(sys.argv)
                QMessageBox.critical(None, "抖音文案工作台",
                                      "环境检查未通过，软件无法正常运行：\n\n" + "\n".join(notes))
            except Exception:
                pass
            return 1

    cd = code_dir()
    os.environ["DYCS_CODE_DIR"] = cd

    # 挂上磁盘加载器（源码模式下普通 import 就够了，不挂也无妨）
    # 注意：不依赖 sys.frozen 判断 —— 打包后 PyInstaller 会把 PathFinder 移除，
    # 只认归档里的模块，所以必须挂自己的 Finder 从磁盘加载。
    sys.meta_path.insert(0, DiskFinder(cd))
    if cd not in sys.path:
        sys.path.insert(0, cd)

    try:
        desktop = importlib.import_module("desktop")
        return desktop.main()
    except SystemExit:
        raise
    except Exception:
        tb = traceback.format_exc()
        tb += ("\n\n--- 诊断 ---\n"
               "frozen=%s\n"
               "code_dir=%s\n"
               "desktop.py 存在=%s\n"
               "meta_path=%s\n" % (
                   getattr(sys, "frozen", False),
                   cd,
                   os.path.isfile(os.path.join(cd, "desktop.py")),
                   [type(f).__name__ for f in sys.meta_path]))
        _log(tb)
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            qa = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, "抖音文案工作台",
                                  "软件启动失败。\n\n错误信息已保存到：启动错误.log\n\n%s"
                                  % tb[-400:])
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
