# -*- coding: utf-8 -*-
"""豆包网页自动化的任务登记中心。

Flask 线程只负责登记任务、查询进度；真正的浏览器操作在桌面外壳（desktop.py）
的 Qt 主线程里完成。两边通过 set_login_dispatcher 注册的回调衔接。
"""
import os
import threading
import time
import uuid

from . import store
from . import browser_cdp

DOUBAO_URL = "https://www.doubao.com/chat/"

_LOCK = threading.Lock()
_JOBS = {}
# 豆包浏览器同一时间只能被一个任务操作，多个功能同时调用时排队执行
_BROWSER_LOCK = threading.Lock()


def _log_file(jid):
    d = os.path.join(store.DATA_DIR, "logs")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "doubao_%s.log" % jid)


def log(jid, msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    with _LOCK:
        job = _JOBS.get(jid)
        if job is not None:
            job["logs"].append(line)
    try:
        with open(_log_file(jid), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def set_progress(jid, value, stage=None):
    with _LOCK:
        job = _JOBS.get(jid)
        if job is None:
            return
        job["progress"] = max(0, min(100, int(value)))
        if stage:
            job["stage"] = stage


def _run_in_cdp(jid):
    """后台线程：通过独立 Edge 的 CDP 把提示词发给豆包，并把回答写回任务。"""
    with _LOCK:
        job = _JOBS.get(jid)
        prompt = job["prompt"] if job else ""
        meta = job.get("meta") or {}
        expect_keys = meta.get("expect_keys") or []
        upload_files = meta.get("upload_files") or []
    try:
        # 同一时间只允许一个任务操作豆包浏览器，其余任务排队等待
        with _BROWSER_LOCK:
            set_progress(jid, 2, "检查豆包登录状态")
            # 浏览器未运行时，离屏启动（不弹到屏幕前），登录态从 data\doubao_web 恢复
            wait = 0
            if not browser_cdp.is_running():
                profile = os.path.join(store.DATA_DIR, "doubao_web")
                browser_cdp.launch(profile, DOUBAO_URL, offscreen=True)
                log(jid, "已离屏启动独立浏览器，等待豆包页面加载")
                wait = 30  # 刚启动时页面尚未渲染，最多等 30 秒再判断
            ok, msg = browser_cdp.check_login(wait_seconds=wait)
            if not ok:
                # 登录已掉线：把浏览器移到屏幕前，等用户登录后继续执行
                log(jid, "豆包未登录，已弹出浏览器，请在窗口中登录（最多等待 5 分钟）")
                set_progress(jid, 3, "等待豆包登录")
                browser_cdp.set_window_visible(True)
                ok = False
                for _ in range(150):
                    time.sleep(2)
                    ok, msg = browser_cdp.check_login()
                    if ok:
                        break
                if not ok:
                    browser_cdp.set_window_visible(False)
                    log(jid, "豆包未登录：%s" % msg)
                    finish(jid, error="豆包未登录（%s）。请在弹出的浏览器中登录豆包后再试" % msg)
                    return
                store.set_doubao_authorized(True)
                log(jid, "豆包登录完成，继续执行")
            else:
                store.set_doubao_authorized(True)
            browser_cdp.set_window_visible(False)
            log(jid, "豆包已登录，开始执行")
            text = browser_cdp.run_prompt(
                prompt,
                log=lambda m: log(jid, m),
                progress=lambda v, s: set_progress(jid, v, s),
                expect_keys=expect_keys,
                upload_files=upload_files,
            )
        finish(jid, result=text)
    except Exception as e:
        finish(jid, error=str(e))


def create_job(kind, prompt, meta=None):
    """登记一个豆包任务并在后台线程执行，返回 job_id。"""
    jid = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[jid] = {
            "id": jid, "kind": kind, "prompt": prompt, "meta": meta or {},
            "status": "queued", "progress": 0, "stage": "排队中",
            "logs": [], "result": "", "error": "",
        }
    log(jid, "任务已创建：%s" % kind)
    threading.Thread(target=_run_in_cdp, args=(jid,), daemon=True).start()
    return jid


def get_job(jid):
    with _LOCK:
        job = _JOBS.get(jid)
        return dict(job, logs=list(job["logs"])) if job else None


def finish(jid, result="", error=""):
    with _LOCK:
        job = _JOBS.get(jid)
        if job is None:
            return
        job["result"] = result or job["result"]
        job["error"] = error
        job["status"] = "failed" if error else "done"
        job["progress"] = 100 if not error else job["progress"]
        job["stage"] = "失败" if error else "完成"
    if error:
        log(jid, "失败：%s" % error)
    else:
        log(jid, "完成")
        # 诊断：保存豆包原始回答，便于确认结构是否与解析逻辑匹配
        try:
            raw_path = os.path.join(store.DATA_DIR, "logs", "doubao_%s_raw.txt" % jid)
            with open(raw_path, "w", encoding="utf-8") as f:
                f.write(result or "")
            log(jid, "原始回答已保存：%s（%d 字）" % (raw_path, len(result or "")))
        except Exception as e:
            log(jid, "保存原始回答失败：%s" % e)


def job_prompt(jid):
    with _LOCK:
        job = _JOBS.get(jid)
        return job["prompt"] if job else ""


def attach_parsed(jid, obj):
    """把解析好的 JSON 结构挂到任务上，前端直接取用。"""
    with _LOCK:
        job = _JOBS.get(jid)
        if job is not None:
            job["parsed"] = obj


_LOGIN_DISPATCH = None


def set_login_dispatcher(fn):
    global _LOGIN_DISPATCH
    _LOGIN_DISPATCH = fn


def request_login():
    """请求桌面外壳打开豆包登录窗口。没有桌面外壳时返回 False。"""
    if _LOGIN_DISPATCH is None:
        return False
    _LOGIN_DISPATCH()
    return True
