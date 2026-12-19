# -*- coding: UTF-8 -*-
import sys as _sys
try:
    if hasattr(_sys.stdout,"reconfigure"): _sys.stdout.reconfigure(encoding="utf-8",errors="replace")
    if hasattr(_sys.stderr,"reconfigure"): _sys.stderr.reconfigure(encoding="utf-8",errors="replace")
except Exception:
    pass

import serial#引入串口库（需要额外安装）
import serial.tools.list_ports
import time#引入延时库
import threading#引入定时回调库
import psutil #引入psutil获取设备信息（需要额外安装）
import os#用于读取文件
import pyautogui#用于截图(需要额外安装pillow)
from datetime import datetime#用于获取当前时间
import tkinter as tk
from tkinter import *#引入UI库
import tkinter.filedialog#用于获取文件路径
import tkinter.colorchooser  # [v2.6.6] 歌词颜色选择
from PIL import Image#引入PIL库进行图像处理
try:
    from PIL import ImageTk as _ImageTk  # [v2.6.7] 背景预览
except Exception:
    _ImageTk = None
import sys#用于关闭程序

# ============================================================
# [v2.0] 基础设施：日志中枢 / 配置 / 系统托盘 / 单实例保护
# ============================================================
import json as _json
import collections as _collections
import tkinter.ttk as _ttk
from tkinter import messagebox as _mb
from tkinter.scrolledtext import ScrolledText as _ScrolledText
try:
    import pystray as _pystray
except Exception as _e:
    _pystray = None
# [v2.5 修复] ImageDraw/ImageFont 独立导入,不再依赖 pystray 是否可用,
# 否则某些环境托盘库缺失会导致音乐页无法绘制文字。
try:
    from PIL import ImageDraw as _ImageDraw
except Exception:
    _ImageDraw = None
try:
    import winreg as _winreg
except Exception:
    _winreg = None

# ============================================================
# [v2.1 新增] SMTC 音乐信息读取（Windows 系统媒体传输控制）
# 读取网易云音乐 / QQ音乐 / 浏览器等播放器的当前曲目：
# 歌名 / 歌手 / 专辑 / 专辑封面 / 播放进度 / 播放状态。
# 注意：SMTC 协议本身不含歌词，本版只做歌曲信息 + 封面。
# 读取逻辑放在独立守护线程，任何异常都被隔离，绝不影响主程序与串口。
# ============================================================
import io as _io
try:
    from PIL import ImageFont as _ImageFont
except Exception:
    _ImageFont = None
try:
    from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as _SMTCMgr
    _SMTC_AVAILABLE = True
except Exception as _e:
    _SMTCMgr = None
    _SMTC_AVAILABLE = False

# 最新的媒体快照（由读取线程更新，其它线程只读）
SMTC_STATE = {
    "title": "", "artist": "", "album": "", "status": "",
    "position": 0.0, "duration": 0.0, "cover": None, "updated": 0.0,
    "pos_t": 0.0,  # [v2.8.0] position 采样时刻(monotonic)，用于补偿采样滞后
    "sessions": 0, "diag": "", "chosen": "",
    "lyric_prev": "", "lyric_cur": "", "lyric_next": "",  # [v2.5] 本地歌词滚动
}
SMTC_DIAG = [""]  # 最近一次诊断文本（设置页/日志可查）
_smtc_lock = threading.Lock()
SMTC_ENABLED = [True]  # 可在设置页关闭

# [v2.8.0] 桌面歌词窗口 OCR 校准状态
OCR_STATE = {
    "available": False,     # 本机是否支持系统 OCR（winsdk + 中文语言包）
    "enabled": True,        # 设置开关（运行时同步自 SETTINGS）
    "window_found": False,  # 是否找到网易云桌面歌词窗口
    "last_text": "",        # 最近一次识别到的歌词文本
    "last_sec": -1.0,       # 最近一次匹配到的歌词行时间轴
    "match_count": 0,       # 成功校准次数
    "fail_reason": "",      # 最近失败原因（诊断用）
    "diag": "",             # 最近一次诊断摘要
}
_ocr_lock = threading.Lock()
_ocr_engine = [None]        # OcrEngine 单例（创建开销大，只建一次）
_ocr_init_done = [False]
_OCR_LOG_GAP = [0.0]        # 日志限流：距上次打印的时间
_last_smtc_title = [""]  # [v2.6.1] 上次SMTC标题，用于封面诊断只在换歌时打印
_smtc_cover_try = [0]    # [v2.6.2] 当前歌曲已尝试读取SMTC封面的次数（限流，避免日志刷爆）

# ============================================================
# [v2.6 新增] 音乐播放器状态：三子页 / 自动轮播 / 唱片旋转 / 切页动画 / 歌词校准
#  子页 0=唱片页(大黑胶+封面+歌名歌手) 1=播放页(仿网易云截图:黑胶+歌词+进度)
#       2=沉浸歌词页(顶部歌名歌手+中间大歌词滚动)
# ============================================================
PLAYER_STATE = {
    "page": 1,             # 当前子页 0/1/2
    "auto": True,          # 自动轮播开关（设置页可关）
    "cycle_sec": 8.0,      # 轮播间隔（秒）
    "last_switch": 0.0,    # 上次切页时间
    "spin": 0.0,           # 唱片累计旋转角度（度）
    "last_t": 0.0,         # 上一帧时间（算旋转 dt）
    "anim_from": None,     # 切页动画源页（None 表示不在动画中）
    "anim_t0": 0.0,        # 动画开始时间
    "anim_dur": 0.40,      # 动画时长（秒）
    "src": "smtc",         # 歌名来源：smtc / window
    "title": "",           # 当前曲名（用于检测换歌）
    "win_start": 0.0,      # 窗口兜底时的本地进度起点
    # [v2.6.2] 歌词进度估算：网易云 SMTC 常不给 position，本地累加让歌词滚动
    "pos_title": "",       # 当前进度对应的曲名（换歌重置）
    "pos_base": 0.0,       # 进度基准秒
    "pos_base_t": 0.0,     # 设定基准的时刻
    "pos_wrapped": False,  # [v2.6.6] 旧版回绕标记（v2.7.2 起不再依赖，兼容保留）
    "last_real_sp": 0.0,   # [v2.7.2] 上一次 SMTC 真实进度，用于检测循环回绕
    "paused": False,       # [v2.6.8] 是否处于暂停（进度冻结中）
    "paused_pos": 0.0,     # [v2.6.8] 暂停时冻结的进度秒数
    "arm_lift": 0.0,       # [v2.7.0] 唱臂抬起进度 0=搭在唱片上 1=抬到外侧托架
    "manual_pos_t": 0.0,   # [v2.7.0] 手动对齐进度的时间戳（临时覆盖本地估算）
    "manual_pos_base": 0.0,  # [v2.7.0] 手动对齐的进度基准秒数
    # [v2.8.0] 桌面歌词 OCR 校准：识别到当前歌词行 -> 反查时间轴作为权威进度
    "ocr_pos_base": 0.0,     # OCR 校准到的歌词行时间轴秒数
    "ocr_pos_t": 0.0,        # 校准时刻（monotonic）
    "ocr_title": "",         # 校准对应的曲名（换歌失效）
    "lyric_color": (255, 235, 120),  # [v2.6.6] 歌词高亮色 RGB（设置页可选）
}
_player_lock = threading.Lock()
LYRIC_OFFSET = [0.0]               # 当前生效的歌词时间偏移（秒，+ 表示歌词延后）
LYRIC_OFFSETS = {}                 # (title|artist) -> 秒，按歌曲记忆
API_FETCHED = {}                   # key -> True(已成功) 或 时间戳(失败冷却中)，避免每帧重复请求
_api_lock = threading.Lock()
COVER_MEM = {}                     # key -> PIL.Image，封面内存缓存


def _await_winrt(op, timeout=5.0):
    """[v2.4.1] 兼容不同 winsdk/winrt 版本的异步操作等待。

    - 老版 winsdk: IAsyncOperation 被扩展了 .get()，同步阻塞返回。
    - 新版 winrt/winsdk: IAsyncOperation 实现 __await__，没有 .get()，
      必须在 asyncio 事件循环里 await（用户截图报的正是这个错）。
    两种都试，任一成功即返回结果；全部失败返回 None。
    """
    if op is None:
        return None
    # 方式1: 老版 .get()
    try:
        getter = getattr(op, "get", None)
        if callable(getter):
            return getter()
    except Exception:
        pass
    # 方式2: 新版 __await__ —— 用独立事件循环
    try:
        import asyncio
        async def _wrap():
            return await op
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop = None
        except Exception:
            loop = None
        own = False
        if loop is None or loop.is_closed():
            loop = asyncio.new_event_loop()
            own = True
        try:
            return loop.run_until_complete(asyncio.wait_for(_wrap(), timeout))
        finally:
            if own:
                loop.close()
    except Exception:
        return None


def _sattr(obj, name, default=""):
    """[v2.4.2] 安全读取 winsdk 对象属性。

    不同 winsdk/winrt 版本的媒体属性对象字段不一致（例如新版没有 album），
    直接 obj.album 会抛 AttributeError 让整个读取线程中断。这里统一兜底。
    """
    try:
        v = getattr(obj, name, default)
        return default if v is None else v
    except Exception:
        return default


def _is_playing(status):
    """[v2.6.3] 兼容新老 winsdk 的播放状态判断。
    新版 winsdk 的 playback_status 是数字枚举（GlobalSystemMediaTransportControls
    SessionPlaybackStatus: Closed=0 Opened=1 Changing=2 Stopped=3 Playing=4 Paused=5），
    str() 后是 '4'；老版返回枚举对象，str() 含 'Playing'。两种都要认。"""
    s = str(status or "").strip()
    if not s:
        return False
    if s == "4" or s.endswith(".Playing"):
        return True
    if "PLAYING" in s.upper() and "PAUSED" not in s.upper():
        return True
    return False


def _status_label(status):
    """把播放状态翻译成可读文字，便于诊断日志排查。"""
    s = str(status or "").strip()
    mp = {"0": "关闭", "1": "打开", "2": "切换中", "3": "停止", "4": "播放中", "5": "已暂停"}
    if s in mp:
        return mp[s]
    return s.replace("GlobalSystemMediaTransportControlsSessionPlaybackStatus.", "") or "无"


def _stable_title(title):
    """[v2.6.3] 归一化 SMTC 标题，去掉易变的后缀，得到稳定歌名。
    网易云标题常是「歌名 - 歌手 - 专辑」拼接且会逐步展开，直接当 key 会
    因标题细微变化反复换歌、歌词命中失败。这里取主体用于匹配与换歌检测。"""
    t = str(title or "").strip()
    if not t:
        return ""
    for sep in (" - ", " – ", " — ", " / ", " ~ "):
        if sep in t:
            t = t.split(sep)[0].strip()
            break
    for op in ("（", "(", "【", "["):
        i = t.find(op)
        if i > 0:
            t = t[:i].strip()
    # 网易云常把副标题/歌手/版本用空格拼在主歌名后，取第一段作为稳定 key。
    # 这样标题从「この世界を愛したい」展开成「...しみこわないライストライ」也不会误判换歌。
    parts = t.split()
    if len(parts) > 1 and len(parts[0]) >= 2:
        t = parts[0].strip()
    if len(t) > 24:
        t = t[:24].strip()
    return t


def _smtc_stream_to_image(thumbref, verbose=True):
    """把 SMTC 的封面流引用转成 PIL Image。失败返回 None。
       [v2.6.2] 修复 read_bytes 在新版 winsdk 需 bytearray 输出缓冲的问题；
       verbose=False 时限流日志（同一首歌失败只打一次，避免刷爆日志页）。"""
    try:
        stream = _await_winrt(thumbref.open_read_async())
        if stream is None:
            if verbose: print("[SMTC封面] open_read_async 返回空")
            return None
        sz = int(stream.size)
        if sz <= 0 or sz > 8 * 1024 * 1024:
            if verbose: print("[SMTC封面] 流大小异常: %d" % sz)
            return None
        from winsdk.windows.storage.streams import DataReader
        reader = DataReader(stream)
        _await_winrt(reader.load_async(sz))
        # [v2.6.2 修复] 新版 winsdk 的 read_bytes(length) 返回 int(读取字节数),
        # 数据需经 bytearray 输出缓冲; 老版则直接返回 bytes。两种都兼容。
        try:
            buf = bytearray(sz)
            reader.read_bytes(buf)          # 新版：填充 buf
            data = bytes(buf)
        except TypeError:
            data = bytes(reader.read_bytes(sz))  # 老版：直接返回 bytes
        if not data:
            if verbose: print("[SMTC封面] 读到空数据")
            return None
        im = Image.open(_io.BytesIO(data)).convert("RGB")
        if verbose: print("[SMTC封面] 读取成功 %dx%d" % im.size)
        return im
    except Exception as _e:
        if verbose: print("[SMTC封面] 读取失败: %s" % _e)
        return None


def _smtc_poll_loop():
    """守护线程：每 1.5 秒轮询系统媒体会话。

    [v2.3 修复] 不再只取 get_current_session()——Windows 上若同时存在多个
    媒体源(浏览器/系统音/网易云),current 往往不是网易云,导致一直读到空。
    改为遍历 get_sessions() 全部会话,评分挑出"正在播放且信息最全"的那个,
    并把每个会话写进诊断文本,便于排查(设置页可复制)。
    """
    mgr = None
    last_diag = ""
    while True:
        try:
            if not SMTC_ENABLED[0]:
                time.sleep(1.5)
                continue
            if mgr is None:
                mgr = _await_winrt(_SMTCMgr.request_async())
            if mgr is None:
                time.sleep(1.5)
                continue

            # 收集所有会话
            try:
                sessions = list(mgr.get_sessions())
            except Exception:
                sessions = []
            try:
                cur = mgr.get_current_session()
            except Exception:
                cur = None

            best = None
            best_score = -1
            diag_lines = ["媒体会话数: %d" % len(sessions)]
            for s in sessions:
                try:
                    p = _await_winrt(s.try_get_media_properties_async())
                except Exception:
                    continue
                t = str(_sattr(p, "title", "")).strip()
                a = str(_sattr(p, "artist", "")).strip()
                src = str(_sattr(s, "source_app_user_model_id", ""))
                st = ""
                try:
                    st = str(_sattr(s.get_playback_info(), "playback_status", ""))
                except Exception:
                    pass
                # 评分：正在播放 +3,有标题 +2,有歌手 +1,是 current +1
                score = 0
                if _is_playing(st):
                    score += 3
                if t:
                    score += 2
                if a:
                    score += 1
                try:
                    if cur is not None and s == cur:
                        score += 1
                except Exception:
                    pass
                short_src = src.split("!")[-1][:28]
                # [v2.6.3] 状态翻译成可读文字（新版 winsdk 返回数字4=播放中，原先显示成"4"难排查）
                diag_lines.append("  - %s | %s | %s" % (short_src, _status_label(st), (_stable_title(t)[:18] or "<无标题>")))
                if score > best_score:
                    best_score = score
                    best = (s, p)

            diag = "\n".join(diag_lines)
            if diag != last_diag:
                last_diag = diag
                try:
                    print("[SMTC诊断] " + diag.replace("\n", " / "))
                except Exception:
                    pass

            if best is None or best_score <= 0:
                # [v2.6] SMTC 没读到有效会话 -> 窗口标题兜底
                wt, wa = _window_title_fallback()
                with _smtc_lock:
                    # [v2.6.8] 沿用上次已知播放状态：暂停时 SMTC 会话若短暂丢失，
                    # 不能硬写 PLAYING，否则唱片会继续转、进度会重新累加
                    prev_status = SMTC_STATE.get("status", "")
                    SMTC_STATE["title"] = wt or ""
                    SMTC_STATE["artist"] = wa or ""
                    SMTC_STATE["album"] = ""
                    SMTC_STATE["status"] = (prev_status or "PLAYING") if wt else ""
                    SMTC_STATE["cover"] = None
                    SMTC_STATE["position"] = 0.0
                    SMTC_STATE["duration"] = 0.0
                    SMTC_STATE["pos_t"] = 0.0
                    SMTC_STATE["sessions"] = len(sessions)
                    SMTC_STATE["diag"] = " | ".join(diag_lines) + ("  [窗口兜底]" if wt else "")
                    SMTC_STATE["chosen"] = "window-title" if wt else ""
                    SMTC_STATE["updated"] = time.time()
                time.sleep(1.5)
                continue

            sess, props = best
            title = str(_sattr(props, "title", ""))
            artist = str(_sattr(props, "artist", ""))
            # [v2.4.2] 新版 winsdk 的媒体属性对象可能没有 album 字段,
            # 用 _sattr 兜底,避免 AttributeError 中断整个读取(诊断里曾报此错)
            album = str(_sattr(props, "album", "")).strip()
            status = ""
            position = duration = 0.0
            try:
                status = str(_sattr(sess.get_playback_info(), "playback_status", ""))
            except Exception:
                pass
            try:
                tl = sess.get_timeline_properties()
                if tl is not None:
                    _p = getattr(tl, "position", None)
                    _e = getattr(tl, "end_time", None)
                    # [v2.7.0] 兼容 timedelta / 原生 TimeSpan(duration 100ns) / 纯数字
                    position = _timespan_seconds(_p)
                    duration = _timespan_seconds(_e)
            except Exception:
                pass
            cover = None
            # [v2.6.2] 换歌重置封面尝试计数；同一首歌最多读 SMTC 封面 3 次，
            # 且只在第 1 次打印日志——避免失败时每 1.5 秒刷一行把日志页刷爆。
            if title != _last_smtc_title[0]:
                _smtc_cover_try[0] = 0
            try:
                thumb = _sattr(props, "thumbnail", None)
                if thumb is not None:
                    if _smtc_cover_try[0] < 3:
                        _smtc_cover_try[0] += 1
                        cover = _smtc_stream_to_image(thumb, verbose=(_smtc_cover_try[0] == 1))
                    # 超过 3 次不再读 SMTC 封面，cover 留空，由 show_PC_Music 走缓存/API 兜底
                elif _smtc_cover_try[0] == 0:
                    print("[SMTC封面] 该会话未提供 thumbnail（网易云新版常见，将走API缓存兜底）")
                    _smtc_cover_try[0] = 3
            except Exception as _e:
                if _smtc_cover_try[0] <= 1:
                    print("[SMTC封面] 取 thumbnail 异常: %s" % _e)
                    _smtc_cover_try[0] = 1
            _last_smtc_title[0] = title
            chosen = str(_sattr(sess, "source_app_user_model_id", ""))
            with _smtc_lock:
                SMTC_STATE.update(title=title, artist=artist, album=album,
                                  status=status, position=position,
                                  duration=duration, cover=cover,
                                  sessions=len(sessions), chosen=chosen,
                                  diag=" | ".join(diag_lines),
                                  pos_t=time.monotonic(),  # [v2.8.0] 采样时刻，渲染时补偿滞后
                                  updated=time.time())
        except Exception as _e:
            with _smtc_lock:
                SMTC_STATE["updated"] = time.time()
                SMTC_STATE["diag"] = "读取异常: %s" % _e
        time.sleep(1.5)


def _window_title_fallback():
    """[v2.6] 当 SMTC 读不到时，读取网易云窗口标题兜底（后台窗口也可读）。
    返回 (title, artist) 或 (None, None)。纯 ctypes，不依赖 pywin32。
    """
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        found = []

        def _cb(hwnd, lparam):
            try:
                n = u32.GetWindowTextLengthW(hwnd)
                if n <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(n + 1)
                u32.GetWindowTextW(hwnd, buf, n + 1)
                t = buf.value.strip()
                if not t:
                    return True
                pid = wintypes.DWORD()
                u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                proc = ""
                try:
                    proc = (psutil.Process(pid.value).name() or "").lower()
                except Exception:
                    pass
                # 只要网易云进程，且标题不是纯"网易云音乐"
                if "cloudmusic" in proc and "网易云" not in t[:6]:
                    found.append(t)
            except Exception:
                pass
            return True

        u32.EnumWindows(EnumWindowsProc(_cb), 0)
        if not found:
            return None, None
        title = found[0]
        artist = ""
        # 常见格式：歌名 - 歌手 - 网易云音乐 / 歌名 - 歌手 / 歌名-歌手
        parts = [p.strip() for p in title.replace("－", "-").split(" - ") if p.strip()]
        if len(parts) >= 2:
            title = parts[0]
            artist = parts[1]
        elif len(parts) == 1:
            title = parts[0]
        return (title or None), (artist or None)
    except Exception as _e:
        return None, None


# ============================================================
# [v2.8.0 新增] 桌面歌词窗口 OCR 校准
# 思路：网易云「桌面歌词」窗口显示的就是网易云自己判定"当前正在唱"的那一行，
# 它和声音是严格同步的。用系统自带 OCR(Windows.Media.Ocr，零体积) 读出这一行，
# 在本地歌词时间轴里模糊匹配到对应行，把进度校准到该行时间——彻底消除
# "程序计时器 vs 网易云计时器"的累计误差（比猜 SMTC position 更准）。
# 任何异常都吞掉并自动降级到 SMTC/本地计时，绝不影响投屏与串口。
# ============================================================
def _ocr_init_engine():
    """惰性初始化系统 OCR 引擎。中文系统自带 zh-CN 识别器；否则用用户配置语言。
    返回 True/False。只尝试一次，失败后不再重试（避免每轮刷日志）。"""
    if _ocr_init_done[0]:
        return _ocr_engine[0] is not None
    _ocr_init_done[0] = True
    try:
        from winsdk.windows.media.ocr import OcrEngine
        from winsdk.windows.globalization import Language
        eng = None
        try:
            eng = OcrEngine.try_create_from_language(Language("zh-CN"))
        except Exception:
            pass
        if eng is None:
            try:
                eng = OcrEngine.try_create_from_user_profile_languages()
            except Exception:
                pass
        _ocr_engine[0] = eng
    except Exception as _e:
        _ocr_engine[0] = None
    ok = _ocr_engine[0] is not None
    with _ocr_lock:
        OCR_STATE["available"] = ok
        if not ok:
            OCR_STATE["fail_reason"] = "系统 OCR 不可用（缺 winsdk 或中文语言包）"
    print("[歌词OCR] 引擎初始化:", "可用(系统自带,零体积)" if ok else "不可用，将降级到SMTC/本地计时")
    return ok


def _find_netease_lyric_windows():
    """枚举网易云进程(cloudmusic.exe)的所有可见顶层窗口，返回 [(hwnd,l,t,r,b),...]。
    桌面歌词窗口通常是无边框置顶的一条，但也可能和用户主窗口混淆，这里先全部返回，
    由截图 OCR 阶段按"识别出的文字是否像歌词"来判定哪个是歌词窗口。纯 ctypes。"""
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        found = []

        def _cb(hwnd, lparam):
            try:
                if not u32.IsWindowVisible(hwnd):
                    return True
                pid = wintypes.DWORD()
                u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                proc = ""
                try:
                    proc = (psutil.Process(pid.value).name() or "").lower()
                except Exception:
                    pass
                if "cloudmusic" not in proc:
                    return True
                r = wintypes.RECT()
                u32.GetWindowRect(hwnd, ctypes.byref(r))
                w, h = r.right - r.left, r.bottom - r.top
                if w < 80 or h < 20:  # 太小，不是歌词窗口
                    return True
                found.append((hwnd, r.left, r.top, r.right, r.bottom))
            except Exception:
                pass
            return True

        u32.EnumWindows(EnumWindowsProc(_cb), 0)
        return found
    except Exception:
        return []


def _grab_window_pil(l, t, r, b):
    """截取屏幕矩形为 PIL 图像。优先 pyautogui.screenshot(region)。
    返回 PIL.Image 或 None。"""
    try:
        w, h = r - l, b - t
        if w <= 0 or h <= 0 or w > 4000 or h > 2000:
            return None
        try:
            im = pyautogui.screenshot(region=(l, t, w, h))
            return im.convert("RGB")
        except Exception:
            pass
        # 兜底：ImageGrab 全屏裁剪
        try:
            from PIL import ImageGrab
            im = ImageGrab.grab(bbox=(l, t, r, b))
            return im.convert("RGB")
        except Exception:
            return None
    except Exception:
        return None


def _ocr_pil_to_text(im):
    """PIL 图像 -> 系统 OCR -> 文本。内部把 PNG 字节写进 WinRT 内存流。"""
    eng = _ocr_engine[0]
    if eng is None or im is None:
        return ""
    try:
        from winsdk.windows.media.ocr import OcrEngine
        from winsdk.windows.graphics.imaging import BitmapDecoder
        from winsdk.windows.storage.streams import InMemoryRandomAccessStream, DataWriter
        # 放大 2 倍提升小字识别率
        try:
            w, h = im.size
            im = im.resize((w * 2, h * 2))
        except Exception:
            pass
        buf = _io.BytesIO()
        im.save(buf, format="PNG")
        data = buf.getvalue()
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(data)
        try:
            _await_winrt(writer.store_async(), timeout=3.0)
        except Exception:
            pass
        try:
            stream.seek(0)
        except Exception:
            pass
        decoder = _await_winrt(BitmapDecoder.create_async(stream), timeout=5.0)
        if decoder is None:
            return ""
        bmp = _await_winrt(decoder.get_software_bitmap_async(), timeout=5.0)
        if bmp is None:
            return ""
        result = _await_winrt(eng.recognize_async(bmp), timeout=8.0)
        if result is None:
            return ""
        parts = []
        try:
            for line in result.lines:
                parts.append(str(line.text))
        except Exception:
            pass
        return "\n".join(parts).strip()
    except Exception:
        return ""


def _norm_lyric_text(s):
    """歌词文本归一化：去空白/标点/常见前缀，用于模糊匹配。"""
    import re
    s = str(s or "")
    # 去掉时间戳、·、♪、空格、常见标点
    s = re.sub(r"\[\d+:\d+(?:\.\d+)?\]", "", s)
    s = re.sub(r"[\s·•♪♫~～\-—_,.，。!！?？:：'\"“”‘’()（）\[\]【】/\\]+", "", s)
    return s.lower()


def _match_lyric_line(text, rows):
    """把 OCR 文本与歌词行时间轴模糊匹配，返回匹配到的秒数；匹配不上返回 None。
    rows: [(sec, lyric_text), ...]。用字符集合重合度 + 相似度，容忍 OCR 个别错字。"""
    import difflib
    q = _norm_lyric_text(text)
    if not q or not rows:
        return None
    best = None
    best_score = 0.0
    for sec, line in rows:
        cand = _norm_lyric_text(line)
        if not cand:
            continue
        # 完全包含：高分
        if q == cand:
            score = 1.0
        elif q in cand or cand in q:
            score = 0.92
        else:
            score = difflib.SequenceMatcher(None, q, cand).ratio()
        # 短文本(如"后期:xxx")误判风险高，要求更高阈值
        thr = 0.55 if len(q) >= 6 else 0.72
        if score > best_score:
            best_score, best = score, sec
    # 太短的文本即使匹配分高也要求更严，避免把"♪"" Love "这种匹配到歌词
    if best is None or best_score < 0.55:
        return None
    return best if len(q) >= 4 else None


def _ocr_log(msg, force=False):
    """限流日志：默认每 10 秒最多一条，避免刷屏。"""
    now = time.monotonic()
    if force or now - _OCR_LOG_GAP[0] >= 10.0:
        print("[歌词OCR] " + msg)
        _OCR_LOG_GAP[0] = now


def _lyric_ocr_poll_loop():
    """后台轮询：定期截取网易云窗口 → OCR → 匹配歌词行 → 校准进度。
    只在播放中、有歌词、开关打开时工作；失败静默降级。"""
    while True:
        try:
            time.sleep(1.0)
            if not SETTINGS.get("lyric_ocr_enabled", True):
                with _ocr_lock:
                    OCR_STATE["enabled"] = False
                continue
            with _ocr_lock:
                OCR_STATE["enabled"] = True
            # 引擎只初始化一次
            if not _ocr_init_engine():
                continue
            snap = get_smtc_snapshot()
            if not _is_playing(snap.get("status", "")):
                continue  # 暂停/停止时不校准，避免冻结进度被改动
            title = snap.get("title", "") or ""
            artist = snap.get("artist", "") or ""
            if not title:
                continue
            rows = _load_lyric_for(title, artist)
            if not rows:
                continue  # 没有本地歌词，无法反查时间轴
            # 找网易云窗口并逐个截图 OCR（歌词窗口通常是其中一条）
            wins = _find_netease_lyric_windows()
            with _ocr_lock:
                OCR_STATE["window_found"] = bool(wins)
            if not wins:
                _ocr_log("未找到网易云窗口（需播放并开启桌面歌词）")
                continue
            matched = None
            best_text = ""
            # 优先截图较小的窗口（桌面歌词条通常扁而宽），最多试 6 个，控制耗时
            wins_sorted = sorted(wins, key=lambda x: (x[4] - x[2]) * (x[3] - x[1]))
            for hwnd, l, t, r, b in wins_sorted[:6]:
                im = _grab_window_pil(l, t, r, b)
                if im is None:
                    continue
                text = _ocr_pil_to_text(im)
                if not text:
                    continue
                best_text = text
                sec = _match_lyric_line(text, rows)
                if sec is not None:
                    matched = sec
                    break
            if matched is None:
                if best_text:
                    _ocr_log("识别到文字但未匹配歌词行: %s" % best_text[:24].replace("\n", " "))
                continue
            # [v2.8.2] 校准节流：同一行歌词不重复校准/刷屏。
            # 原来每轮(约3秒)匹配成功就无条件刷新基准 + force 强制打印，
            # 导致日志每3秒一条刷屏；桌面歌词一行停留数秒，同一行被反复识别，
            # 且每次把进度基准拉回行首 → 推算进度反复回跳。
            # 现在：识别到同一行(matched 未变)只刷新时间戳并保持推算进度连续，
            #       不打日志；识别到新行才写行首锚点并打印(走10秒限流)。
            now = time.monotonic()
            with _player_lock:
                prev_base = float(PLAYER_STATE.get("ocr_pos_base", 0.0))
                prev_t = float(PLAYER_STATE.get("ocr_pos_t", 0.0))
                same_line = (abs(float(matched) - prev_base) < 0.5 and prev_t > 0.0)
                if same_line:
                    # 保持推算进度连续：以当前推算值作新基准，只刷新时间戳，避免回跳
                    PLAYER_STATE["ocr_pos_base"] = prev_base + (now - prev_t)
                else:
                    PLAYER_STATE["ocr_pos_base"] = float(matched)
                PLAYER_STATE["ocr_pos_t"] = now
                PLAYER_STATE["ocr_title"] = _stable_title(title) or title
            with _ocr_lock:
                OCR_STATE["last_text"] = best_text[:60]
                OCR_STATE["last_sec"] = float(matched)
                OCR_STATE["match_count"] += 1
                OCR_STATE["fail_reason"] = ""
                OCR_STATE["diag"] = "已校准到 %d:%02d「%s」" % (
                    int(matched) // 60, int(matched) % 60, best_text[:18].replace("\n", " "))
            if not same_line:
                _ocr_log("校准到 %d:%02d「%s」" % (int(matched) // 60, int(matched) % 60,
                                                best_text[:18].replace("\n", " ")))
            time.sleep(max(0.5, float(SETTINGS.get("lyric_ocr_interval", 2.0))))
        except Exception as _e:
            _ocr_log("轮询异常(已忽略): %s" % _e)
            time.sleep(2.0)


def start_lyric_ocr():
    """[v2.8.0] 启动桌面歌词 OCR 校准线程（失败不影响主程序）。"""
    try:
        t = threading.Thread(target=_lyric_ocr_poll_loop, daemon=True, name="LyricOCR")
        t.start()
        return t
    except Exception as _e:
        print("[歌词OCR] 启动失败:", _e)
        return None


def start_smtc_reader():
    if not _SMTC_AVAILABLE:
        print("[SMTC] 未安装 winsdk 库,音乐信息功能不可用(不影响其它功能)")
        return None
    try:
        t = threading.Thread(target=_smtc_poll_loop, daemon=True, name="SMTCReader")
        t.start()
        print("[SMTC] 音乐信息读取线程已启动(系统媒体会话)")
        return t
    except Exception as _e:
        print("[SMTC] 启动失败:", _e)
        return None


# ============================================================
# [v2.5 新增] 本地歌词滚动
# SMTC 协议本身不含歌词，因此改为读取本地歌词文件：
#   1) 程序目录 lyrics\ 下与歌名匹配的 .lrc / .txt（最可靠，推荐）
#   2) 网易云缓存 %LOCALAPPDATA%\Netease\CloudMusic\webdata\lyric\
#      （文件名是数字 songid，按内容/时间就近猜测困难，仅作 secondary）
# 解析 LRC 时间轴 [mm:ss.xx]，按 SMTC 的 position 同步滚动显示。
# ============================================================
LYRIC_CACHE = {}          # key: (title,artist) -> [(sec, text), ...]
LYRIC_MISS = set()        # 已确认无歌词的 key，避免每帧反复扫磁盘
_lyric_lock = threading.Lock()
LYRIC_DIR = None          # 延迟初始化（PROGRAM_DIR 此时还未定义）


def _lyric_dirs():
    """返回要搜索歌词文件的目录列表（按优先级）：
       1) lyrics        用户手动放置（最高优先，永远不被覆盖）
       2) lyrics_cache  程序从官方接口下载的缓存
       3) 程序目录 / 网易云本地缓存（secondary）
    """
    dirs = []
    try:
        base = globals().get("PROGRAM_DIR") or os.getcwd()
    except Exception:
        base = os.getcwd()
    dirs.append(os.path.join(base, "lyrics"))
    dirs.append(os.path.join(base, "lyrics_cache"))
    dirs.append(base)
    # 网易云 PC 端歌词缓存目录（不同版本位置略有差异，都试一遍）
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        for sub in ("Netease\\CloudMusic\\webdata\\lyric",
                    "Netease\\CloudMusic\\Cache\\lyric",
                    "Netease\\CloudMusic\\Temp"):
            dirs.append(os.path.join(local, sub))
    return dirs


def _cache_dirs():
    """返回 (歌词缓存目录, 封面缓存目录)，不存在时自动创建。"""
    try:
        base = globals().get("PROGRAM_DIR") or os.getcwd()
    except Exception:
        base = os.getcwd()
    ld = os.path.join(base, "lyrics_cache")
    cd = os.path.join(base, "covers_cache")
    for d in (ld, cd):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
    return ld, cd


def _sanitize_filename(s):
    bad = '\\/:*?"<>|'
    out = ""
    for ch in (s or ""):
        out += "_" if ch in bad else ch
    return out.strip()


def _parse_lrc_text(text):
    """解析 LRC 文本 -> [(秒, 歌词), ...]，按时间排序。兼容纯文本(无时间轴)。"""
    import re
    pat = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
    rows = []
    plain = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        times = pat.findall(line)
        if not times:
            # 去掉可能的前导元数据 [ar:][ti:][by:]
            if not re.match(r"^\[(ar|ti|al|by|offset|length)\s*:", line, re.I):
                plain.append(line.strip())
            continue
        # 一行可能有多个时间标签（翻译/重复），取每个
        lyric = pat.sub("", line).strip()
        for m, s, frac in times:
            try:
                sec = int(m) * 60 + int(s) + (int((frac or "0").ljust(2, "0")[:3]) / (1000.0 if len(frac or "") >= 3 else 100.0))
            except Exception:
                continue
            if lyric:
                rows.append((sec, lyric))
    if rows:
        rows.sort(key=lambda x: x[0])
        return rows
    if plain:
        return [(0.0, ln) for ln in plain[:40]]
    return []


def _decode_text(path):
    """多编码尝试读取歌词文件。"""
    data = None
    try:
        with open(path, "rb") as f:
            data = f.read()
    except Exception:
        return None
    if data is None:
        return None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "utf-16"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return None


def _load_lyric_for(title, artist):
    """按歌名/歌手查找并解析歌词，返回 [(sec,text),...] 或 []。结果缓存。
    [v2.6.3] 用归一化标题做 key 与搜索变体：网易云标题会逐步展开
    (「この世界を愛したい」→「... しみこわないライストライ - Cover Ver...」)，
    原先把完整长标题当 key 导致缓存命中失败、显示"暂无歌词"。"""
    stable = _stable_title(title)
    key = (_sanitize_filename(stable or title).lower(), _sanitize_filename(artist).lower())
    if not title:
        return []
    with _lyric_lock:
        if key in LYRIC_CACHE:
            return LYRIC_CACHE[key]
        if key in LYRIC_MISS:
            return []
    found_rows = []
    name_variants = set()
    t = _sanitize_filename(title)
    st = _sanitize_filename(stable)
    a = _sanitize_filename(artist)
    name_variants.add(t)
    if st and st != t:
        name_variants.add(st)  # 归一化短标题（缓存文件常用这个名字）
    if a:
        name_variants.add(a + " - " + t)
        name_variants.add(t + " - " + a)
        if st:
            name_variants.add(a + " - " + st)
            name_variants.add(st + " - " + a)
    dirs = _lyric_dirs()
    # 第一轮：用户放置的命名歌词文件（精确匹配，最可靠）
    for d in dirs[:2]:
        for nm in name_variants:
            for ext in (".lrc", ".txt"):
                p = os.path.join(d, nm + ext)
                txt = _decode_text(p)
                if txt:
                    rows = _parse_lrc_text(txt)
                    if rows:
                        found_rows = rows
                        break
            if found_rows:
                break
        if found_rows:
            break
    # 第1.5轮 [v2.6.3]：缓存目录里按"文件名包含归一化标题"模糊匹配，
    # 兼容之前用长标题命名过的旧缓存文件（标题展开也能命中）
    if not found_rows:
        needle = stable.lower()
        for d in dirs[:2]:
            try:
                if not os.path.isdir(d):
                    continue
                for fn in os.listdir(d):
                    if not fn.lower().endswith((".lrc", ".txt")):
                        continue
                    if needle and needle in fn.lower():
                        txt = _decode_text(os.path.join(d, fn))
                        if txt:
                            rows = _parse_lrc_text(txt)
                            if rows:
                                found_rows = rows
                                break
            except Exception:
                pass
            if found_rows:
                break
    # 第二轮：网易云数字缓存目录，读最近的若干个文件，找内容含标题的
    if not found_rows:
        for d in dirs[2:]:
            try:
                if not os.path.isdir(d):
                    continue
                files = [os.path.join(d, f) for f in os.listdir(d)]
                files.sort(key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0, reverse=True)
                for p in files[:60]:
                    txt = _decode_text(p)
                    if not txt:
                        continue
                    # 网易云歌词首行常含歌名或标题标记，宽松匹配
                    head = txt[:200]
                    if title[:3] in head or artist and artist[:3] in head:
                        rows = _parse_lrc_text(txt)
                        if rows:
                            found_rows = rows
                            break
            except Exception:
                continue
            if found_rows:
                break
    with _lyric_lock:
        LYRIC_CACHE[key] = found_rows
        if not found_rows:
            LYRIC_MISS.add(key)
    if found_rows:
        print("[歌词] 已加载《%s》歌词 %d 行" % (title, len(found_rows)))
    return found_rows


def _timespan_seconds(v):
    """[v2.7.0] 兼容各版 winsdk 的 TimeSpan -> 秒。
    新版 winsdk/winrt 的 TimelineProperties.position 可能是 datetime.timedelta
    (有 total_seconds)，也可能是原生 TimeSpan(只有 duration，单位 100ns)。
    旧代码只认 total_seconds，导致新版进度恒为 0，歌词与歌曲严重错位。"""
    if v is None:
        return 0.0
    try:
        if hasattr(v, "total_seconds"):
            return float(v.total_seconds())
    except Exception:
        pass
    try:
        if hasattr(v, "duration"):
            return float(v.duration) / 10000000.0  # 100ns 纳秒 -> 秒
    except Exception:
        pass
    try:
        return float(v)
    except Exception:
        return 0.0


def _effective_position(title, status, smtc_pos, duration, pos_t=0.0):
    """[v2.8.0] 估算真实播放进度（秒）：
       - SMTC 给了有效 position(>0) 就用，并补偿采样滞后（position 是 pos_t 时刻采的，
         渲染时已经过去 now-pos_t 秒，不补会稳定慢 0~1.5 秒 → 歌词和声音对不上）；
       - SMTC 不给(position<=0) 时本地按播放状态累加：播放走、暂停停、换歌归零。
       - 全程用 time.monotonic() 单调时钟，不受系统时间被手动调整/NTP 校时影响。"""
    now = time.monotonic()
    playing = _is_playing(status)
    stable = _stable_title(title) or title
    dur = float(duration or 0.0)
    with _player_lock:
        # [v2.6.8 关键修复] 暂停时冻结进度：
        # 网易云暂停后 SMTC 的 timeline position 常归 0，标题也可能抖动/在
        # SMTC 与窗口标题兜底之间切换。旧逻辑把“标题变化 + position=0”当换歌，
        # 直接把进度重置为 0，歌词就回到第一行了。
        # 暂停期间直接返回冻结值，不做换歌重置；恢复播放时从冻结值继续。
        if not playing:
            if not PLAYER_STATE.get("paused"):
                PLAYER_STATE["paused"] = True
                sp0 = float(smtc_pos or 0.0)
                if sp0 > 0.0:
                    frozen = sp0
                else:
                    frozen = float(PLAYER_STATE.get("pos_base", 0.0))
                    bt = float(PLAYER_STATE.get("pos_base_t", now))
                    if frozen > 0.0 and now > bt:
                        frozen += (now - bt)  # 补上暂停前最后一段播放时间
                PLAYER_STATE["paused_pos"] = max(0.0, frozen)
                print("[进度] 已暂停，冻结在 %.1fs" % PLAYER_STATE["paused_pos"])
            return float(PLAYER_STATE.get("paused_pos", 0.0))
        if PLAYER_STATE.get("paused"):
            PLAYER_STATE["paused"] = False
            sp0 = float(smtc_pos or 0.0)
            base = sp0 if sp0 > 0.0 else float(PLAYER_STATE.get("paused_pos", 0.0))
            PLAYER_STATE["pos_base"] = base
            PLAYER_STATE["pos_base_t"] = now
            PLAYER_STATE["pos_wrapped"] = False
            PLAYER_STATE["last_real_sp"] = 0.0  # [v2.7.2] 恢复播放重置回绕基准
            PLAYER_STATE["ocr_pos_t"] = 0.0  # [v2.8.0] 暂停后OCR校准失效，等重新识别
            print("[进度] 恢复播放，从 %.1fs 继续" % base)
            # 继续下面的换歌/回绕/校准逻辑；pos_title 未动，真换歌仍会归零

        # 换歌（归一化标题）：进度归零，重新起算
        if stable != PLAYER_STATE.get("pos_title"):
            PLAYER_STATE["pos_title"] = stable
            PLAYER_STATE["pos_base"] = float(smtc_pos or 0.0)
            PLAYER_STATE["pos_base_t"] = now
            PLAYER_STATE["pos_wrapped"] = False
            PLAYER_STATE["last_real_sp"] = 0.0  # [v2.7.2] 换歌重置回绕基准
            PLAYER_STATE["manual_pos_t"] = 0.0  # [v2.7.0] 换歌清除手动对齐
            PLAYER_STATE["ocr_pos_t"] = 0.0  # [v2.8.0] 换歌清除OCR校准
            return PLAYER_STATE["pos_base"]

        sp = float(smtc_pos or 0.0)
        base = float(PLAYER_STATE.get("pos_base", 0.0))
        bt = float(PLAYER_STATE.get("pos_base_t", now))

        # [v2.7.2 关键重写] 单曲循环回绕检测
        # 旧版用 pos_wrapped 一次性标记：循环一次后置 True，解除条件却要求 sp>0，
        # 而 SMTC 无进度的本地累加模式下 sp 恒为 0 -> 标记永不解除 -> 之后每轮都不再重置，
        # 歌词就停在最后一行不滚。新版彻底不依赖这个标记，改为每轮都做：
        #   情况A: SMTC 有真实进度 -> 检测"进度大幅回退"(从末尾掉回开头)即重置；
        #   情况B: 本地累加/手动对齐 -> 用取模(local % dur)，每轮自动回到开头。
        # 这样无论网易云给不给进度、是否手动对齐，每轮循环歌词都会重新滚。

        # [v2.7.0] 手动对齐优先：SMTC 无真实进度时，若用户刚手动对齐过，
        # 用「手动基准 + 从对齐时刻起的累加」作为进度，避免歌词与歌曲差很多。
        manual_t = float(PLAYER_STATE.get("manual_pos_t", 0.0))
        manual_active = sp <= 0.0 and manual_t > 0.0 and now - manual_t < 3600.0

        # ---- [v2.8.0] 桌面歌词 OCR 校准（融合，最高优先级）----
        # OCR 读到的是网易云"正在显示"的歌词行，与声音严格同步。用它周期性纠正
        # 本地计时/SMTC 的累计误差。为避免行级精度造成歌词回跳，只在偏差>2.5s时才
        # 纠正；偏差小则不打断，继续走 SMTC/本地逻辑保持平滑。
        # 单曲循环也走这里：OCR识别到第一行(≈0)，而本地进度接近dur → 被拉回开头→歌词重滚。
        ocr_t = float(PLAYER_STATE.get("ocr_pos_t", 0.0))
        ocr_title = PLAYER_STATE.get("ocr_title", "")
        if ocr_t > 0.0 and ocr_title == stable and (now - ocr_t) < 8.0:
            obase = float(PLAYER_STATE.get("ocr_pos_base", 0.0))
            ocr_proj = obase + (now - ocr_t)
            ref = sp if sp > 0.0 else (base + (now - bt))
            if abs(ref - ocr_proj) > 2.5:
                PLAYER_STATE["pos_base"], PLAYER_STATE["pos_base_t"] = ocr_proj, now
                PLAYER_STATE["manual_pos_t"] = 0.0
                PLAYER_STATE["last_real_sp"] = ocr_proj
                return ocr_proj
            # 偏差小：不打断，继续下面的 SMTC/本地逻辑保持平滑

        # ---- 情况A：SMTC 有真实进度 ----
        if sp > 0.0:
            # [v2.8.0 关键修复] 补偿采样滞后：SMTC 线程每 1.5s 采一次 position，
            # 渲染时直接返回这个旧值会让歌词稳定慢 0~1.5s。按采样时刻补上时间差。
            age = (now - pos_t) if pos_t > 0.0 else 0.0
            if age < 0.0 or age > 5.0:  # 采样时刻缺失/异常则不补，避免跳变
                age = 0.0
            sp_real = sp + age
            # 记录上一次真实进度，用于检测回绕（末尾 -> 开头）
            prev_sp = float(PLAYER_STATE.get("last_real_sp", 0.0))
            if dur > 0 and prev_sp > dur * 0.6 and sp_real < prev_sp - dur * 0.35:
                # 进度大回退 = 循环回到开头，重置歌词
                print("[进度] 检测到循环回绕(%.1f->%.1fs)，歌词重新滚动" % (prev_sp, sp_real))
                PLAYER_STATE["manual_pos_t"] = 0.0  # 循环后清掉手动对齐
            PLAYER_STATE["last_real_sp"] = sp_real
            PLAYER_STATE["pos_base"], PLAYER_STATE["pos_base_t"] = sp_real, now
            PLAYER_STATE["manual_pos_t"] = 0.0  # 有真实进度，手动对齐自动失效
            return sp_real

        # ---- 情况B：SMTC 无进度，本地累加（含手动对齐）----
        if manual_active:
            mbase = float(PLAYER_STATE.get("manual_pos_base", 0.0))
            local = mbase + (now - manual_t)
        else:
            local = base + (now - bt)

        if dur > 0 and local >= dur:
            # 本地进度超过总时长 -> 循环，取模回到开头，歌词重新滚
            wrapped_local = local % dur
            print("[进度] 本地循环(%.1f -> %.1fs)，歌词重新滚动" % (local, wrapped_local))
            # 同步回基准，保证下一轮继续正确累加；手动对齐也一起归位
            PLAYER_STATE["pos_base"] = wrapped_local
            PLAYER_STATE["pos_base_t"] = now
            if manual_active:
                PLAYER_STATE["manual_pos_base"] = wrapped_local
                PLAYER_STATE["manual_pos_t"] = now
            return wrapped_local

        return local


def _current_lyric(title, artist, position):
    """返回 (上一行, 当前行, 下一行)；无歌词返回 (None, 提示, None)。"""
    rows = _load_lyric_for(title, artist)
    if not rows:
        return None, "♪ 暂无歌词 ♪", None
    idx = 0
    # 二分找 position 所在行
    lo, hi = 0, len(rows) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if rows[mid][0] <= position:
            idx = mid
            lo = mid + 1
        else:
            hi = mid - 1
    prev = rows[idx - 1][1] if idx > 0 else ""
    cur = rows[idx][1]
    nxt = rows[idx + 1][1] if idx + 1 < len(rows) else ""
    return prev, cur, nxt


# ------------------------------------------------------------
# [v2.6 新增] 官方接口兜底：搜索歌曲ID -> 歌词 / 封面，写入本地缓存
# 仅在本地 lyrics / lyrics_cache / covers_cache 都没有时，后台线程下载一次。
# 任何网络/解析异常都被吞掉，绝不影响投屏与串口。
# ------------------------------------------------------------
def _net_search_id(title, artist):
    """用 歌名+歌手 搜索网易云，返回最匹配的 song id（int）或 None。"""
    import urllib.request as _ur, urllib.parse as _up
    kw = ("%s %s" % (title, artist)).strip()
    # [v2.6.1 修复] 必须用 /web 路径：/api/search/get 已被网易云风控拦截(返回 -462 验证码)，
    # 而 /api/search/get/web 仍正常返回歌曲列表（桌宠 music_watcher.py 也用这个）。
    url = "https://music.163.com/api/search/get/web?" + _up.urlencode(
        {"s": kw, "type": 1, "offset": 0, "limit": 5})
    req = _ur.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": "https://music.163.com/",
    })
    try:
        with _ur.urlopen(req, timeout=8) as resp:
            data = _json.loads(resp.read().decode("utf-8", "replace"))
        songs = (data.get("result") or {}).get("songs") or []
        if not songs:
            return None
        # 优先选歌名完全相等的
        want = _sanitize_filename(title).lower()
        for s in songs:
            if _sanitize_filename(str(s.get("name", ""))).lower() == want:
                return int(s.get("id"))
        return int(songs[0].get("id"))
    except Exception as _e:
        print("[歌词API] 搜索失败: %s" % _e)
        return None


def _net_fetch_lyric(song_id):
    """按 song id 拉取 LRC 文本，失败返回 None。"""
    import urllib.request as _ur, urllib.parse as _up
    url = "https://music.163.com/api/song/lyric?" + _up.urlencode(
        {"id": song_id, "lv": -1, "kv": -1, "tv": -1})
    req = _ur.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": "https://music.163.com/",
    })
    try:
        with _ur.urlopen(req, timeout=8) as resp:
            data = _json.loads(resp.read().decode("utf-8", "replace"))
        return ((data.get("lrc") or {}).get("lyric")) or None
    except Exception as _e:
        print("[歌词API] 下载失败: %s" % _e)
        return None


def _net_fetch_cover(song_id):
    """按 song id 拉取专辑封面 PIL.Image，失败返回 None。"""
    import urllib.request as _ur, urllib.parse as _up
    url = "https://music.163.com/api/song/detail?" + _up.urlencode({"ids": "[%d]" % song_id})
    req = _ur.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": "https://music.163.com/",
    })
    try:
        with _ur.urlopen(req, timeout=8) as resp:
            data = _json.loads(resp.read().decode("utf-8", "replace"))
        songs = data.get("songs") or []
        pic = ((songs[0].get("album") or {}).get("picUrl")) if songs else None
        if not pic:
            return None
        req2 = _ur.Request(pic, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://music.163.com/"})
        with _ur.urlopen(req2, timeout=10) as resp:
            raw = resp.read()
        im = Image.open(_io.BytesIO(raw)).convert("RGB")
        # 缓存前先缩放到合理尺寸，避免缓存膨胀
        if im.width > 320 or im.height > 320:
            im.thumbnail((320, 320))
        return im
    except Exception as _e:
        print("[封面API] 下载失败: %s" % _e)
        return None


def _api_fetch_async(title, artist):
    """后台线程：搜索一次ID，同时补歌词与封面缓存。
    [v2.6.1] 去重改为带失败重试：成功才永久标记；失败30秒后可重试，避免一次性失败永不恢复。"""
    if not title:
        return
    # [v2.6.3] 统一用归一化标题做 key/文件名/搜索词：
    # 避免超长标题搜索命中差，也保证标题展开后仍能命中同一份缓存
    stable = _stable_title(title) or title
    key = (_sanitize_filename(stable).lower(), _sanitize_filename(artist).lower())
    with _api_lock:
        stamp = API_FETCHED.get(key)
        if stamp is True:
            return  # 已成功缓存
        if isinstance(stamp, (int, float)) and time.time() - stamp < 30:
            return  # 失败后 30 秒冷却
        API_FETCHED[key] = time.time()  # 标记为进行中/最近尝试
    ld, cd = _cache_dirs()
    nm = _sanitize_filename((artist + " - " + stable) if artist else stable)

    def _work():
        try:
            sid = _net_search_id(stable, artist)
            if sid is None:
                # 搜索失败：保留为时间戳（30秒后重试），不设 True
                print("[API] 《%s》搜索失败,30秒后重试" % title)
                return
            # 歌词：写 lyrics_cache，清掉 MISS 让下次能加载
            lrc = _net_fetch_lyric(sid)
            if lrc:
                rows = _parse_lrc_text(lrc)
                if rows:
                    p = os.path.join(ld, nm + ".lrc")
                    try:
                        with open(p, "w", encoding="utf-8") as f:
                            f.write(lrc)
                        print("[歌词API] 已缓存《%s》%d 行" % (title, len(rows)))
                    except Exception:
                        pass
                    with _lyric_lock:
                        LYRIC_CACHE[key] = rows
                        LYRIC_MISS.discard(key)
            # 封面：写 covers_cache + 内存缓存
            cov = _net_fetch_cover(sid)
            if cov is not None:
                p = os.path.join(cd, nm + ".jpg")
                try:
                    cov.save(p, "JPEG", quality=88)
                except Exception:
                    pass
                with _player_lock:
                    COVER_MEM[key] = cov
                print("[封面API] 已缓存《%s》封面" % title)
            # 拿到 ID 即视为成功（歌词/封面个别失败不影响整体），永久标记避免重复搜索
            if sid is not None:
                with _api_lock:
                    API_FETCHED[key] = True
        except Exception as _e:
            print("[API] 后台下载异常: %s" % _e)
            with _api_lock:
                API_FETCHED[key] = time.time()  # 异常也算失败,冷却后重试

    try:
        threading.Thread(target=_work, daemon=True, name="LyricCoverAPI").start()
    except Exception:
        pass


def _cover_from_cache(title, artist):
    """从内存/ covers_cache 读取封面 PIL.Image，没有返回 None。
    [v2.6.3] 用归一化标题做 key/文件名，与 _api_fetch_async 写入侧一致。"""
    stable = _stable_title(title) or title
    key = (_sanitize_filename(stable).lower(), _sanitize_filename(artist).lower())
    with _player_lock:
        if key in COVER_MEM:
            return COVER_MEM[key]
    _, cd = _cache_dirs()
    nm = _sanitize_filename((artist + " - " + stable) if artist else stable)
    for ext in (".jpg", ".png", ".jpeg"):
        p = os.path.join(cd, nm + ext)
        if os.path.exists(p):
            try:
                im = Image.open(p).convert("RGB")
                with _player_lock:
                    COVER_MEM[key] = im
                return im
            except Exception:
                pass
    return None


def get_smtc_snapshot():
    with _smtc_lock:
        return dict(SMTC_STATE)


def _smtc_font(size):
    """优先用 Windows 自带微软雅黑,避免打包大字体文件。"""
    if _ImageFont is not None:
        for p in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
                  "C:/Windows/Fonts/simhei.ttf"):
            try:
                return _ImageFont.truetype(p, size)
            except Exception:
                continue
        try:
            return _ImageFont.load_default()
        except Exception:
            pass
    return None


def _rgb565_to_lcd_cmds(hex_16RGB, W=160, H=80):
    """把 W*H 个 RGB565 值转成设备投屏指令(不依赖全局截图尺寸变量)。"""
    hex_use = bytearray()
    remain = list(hex_16RGB)
    for _j in range(0, W * H // 128):
        data_w = remain[:128]
        remain = remain[128:]
        cmp_use = []
        for i in range(0, 64):
            cmp_use.append(data_w[i * 2 + 0] * 65536 + data_w[i * 2 + 1])
        result = max(set(cmp_use), key=cmp_use.count)
        hex_use.append(2)
        hex_use.append(4)
        color_ram = result
        hex_use.append(color_ram >> 24)
        color_ram = color_ram % 16777216
        hex_use.append(color_ram >> 16)
        color_ram = color_ram % 65536
        hex_use.append(color_ram >> 8)
        hex_use.append(color_ram % 256)
        for i in range(0, 64):
            v = data_w[i * 2 + 0] * 65536 + data_w[i * 2 + 1]
            if v != result:
                hex_use.append(4)
                hex_use.append(i)
                hex_use.append(data_w[i * 2 + 0] >> 8)
                hex_use.append(data_w[i * 2 + 0] % 256)
                hex_use.append(data_w[i * 2 + 1] >> 8)
                hex_use.append(data_w[i * 2 + 1] % 256)
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(1)
        hex_use.append(0)
        hex_use.append(0)
    return hex_use


def _rgb565_to_rgb(v):
    """RGB565 整数 -> (r,g,b) 0~255，用于把调色模块的主题色带到 PIL 渲染。"""
    try:
        v = int(v) & 0xFFFF
        r = ((v >> 11) & 0x1F) * 255 // 31
        g = ((v >> 5) & 0x3F) * 255 // 63
        b = (v & 0x1F) * 255 // 31
        return (r, g, b)
    except Exception:
        return (255, 64, 64)


def _fit_text(draw, text, font, max_w, fallback):
    """按像素宽度裁剪文本，保证不越界。"""
    text = str(text or "")
    if font is None:
        return text[:int(fallback)]
    try:
        bb = draw.textbbox((0, 0), text, font=font)
        if bb[2] - bb[0] <= max_w:
            return text
        while text and (draw.textbbox((0, 0), text, font=font)[2] - draw.textbbox((0, 0), text, font=font)[0]) > max_w:
            text = text[:-1]
        return text
    except Exception:
        return text[:int(fallback)]


def _scroll_text(draw, text, font, max_w, speed=2.0):
    """超长文本横向滚动。"""
    text = str(text or "")
    if font is None:
        return text[:12]
    try:
        tw = draw.textbbox((0, 0), text, font=font)[2] - draw.textbbox((0, 0), text, font=font)[0]
        if tw <= max_w:
            return text
        avg = tw / max(1, len(text))
        room = max(1, int((tw - max_w) / avg) + 2)
        off = int(time.time() * speed) % room
        return text[off:]
    except Exception:
        return text[:12]


def _marquee_text(draw, text, font, max_w, phase, speed=1.6, hold=1.2):
    """[v2.7.2] 长歌词左右滚动（往复走马灯）：
       - 文字宽度 <= max_w：原样返回（短句不滚）
       - 超宽：按 phase（秒，用播放进度）平滑左右往复滚动，到两端各停顿 hold 秒
       - 暂停时 phase 冻结，滚动自然停住。返回可直接 draw.text 的字符串。"""
    text = str(text or "")
    if font is None or not text:
        return text
    try:
        bb0 = draw.textbbox((0, 0), text, font=font)
        tw = bb0[2] - bb0[0]
        if tw <= max_w:
            return text
        room = tw - max_w                      # 可滚动的像素距离
        travel = max(0.4, room / 12.0)         # 单程滚动时间（秒），长句慢一点
        cycle = 2 * travel + 2 * hold          # 一个来回+两端停顿
        u = (float(phase or 0.0) % cycle)
        if u < hold:
            off = 0.0                          # 左端停顿
        elif u < hold + travel:
            off = (u - hold) / travel          # 向左滚 0->1
        elif u < hold + travel + hold:
            off = 1.0                          # 右端停顿
        else:
            off = 1.0 - (u - hold - travel - hold) / travel  # 向右滚 1->0
        off = max(0.0, min(1.0, off))
        px = int(room * off)
        # 按像素偏移裁出可见字串：从头累加字符宽度，跳过被滚出的部分
        out = ""
        consumed = 0
        for ch in text:
            cw = draw.textbbox((0, 0), ch, font=font)[2] - draw.textbbox((0, 0), ch, font=font)[0]
            if consumed + cw <= px:
                consumed += cw
                continue
            out += ch
            if draw.textbbox((0, 0), out, font=font)[2] - draw.textbbox((0, 0), out, font=font)[0] >= max_w:
                break
        return out or text[:1]
    except Exception:
        return text[:12]


def _draw_scroll_line(im, draw, text, x, y, font, max_w, fill, phase,
                      speed=9.0, hold=1.6, center_if_fit=False):
    """[v2.7.3] 像素级平滑横向滚动（慢慢划过去，不再逐字跳变）：
       - 文本 <= max_w：原样绘制（需要时居中），不滚动。
       - 超宽：把整句画到临时图，按 phase 平滑向左划动，到末尾停留后从头再来；
         phase 用播放进度，暂停即冻结；播放开始（phase≈0）时从最前方行首起步。
       直接在图像上绘制，返回 True 表示已处理。"""
    text = str(text or "")
    if not text or font is None or draw is None:
        return False
    try:
        bb = draw.textbbox((0, 0), text, font=font)
        tw = bb[2] - bb[0]
        th = max(bb[3] - bb[1], font.size + 2)
        if tw <= max_w:
            dx = (max_w - tw) // 2 if center_if_fit else 0
            draw.text((x + dx, y), text, font=font, fill=fill)
            return True
        # 超宽：画到临时 RGBA 图（略留左右余量），按像素偏移裁切贴回
        pad = 2
        tmp = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
        td = _ImageDraw.Draw(tmp)
        td.text((pad - bb[0], pad - bb[1]), text, font=font, fill=tuple(fill) + (255,))
        room = tw - max_w
        travel = room / float(speed)              # 单程滚动时长（秒），像素级平滑
        cycle = travel + hold
        u = (float(phase or 0.0) % cycle)
        if u < hold:
            off = 0.0                              # 起步：停在最前方（行首）
        else:
            off = (u - hold) / travel              # 0->1 平滑向左划
        px = int(room * off)
        seg = tmp.crop((px, 0, px + max_w, th + pad * 2))
        im.paste(seg, (x, y - pad), seg)           # 用 alpha 贴回，保留背景渐变
        return True
    except Exception:
        try:
            draw.text((x, y), text[:max(1, int(max_w // 8))], font=font, fill=fill)
        except Exception:
            pass
        return True


def _theme_rgb():
    """主题色：来自调色模块，太暗则提亮。"""
    try:
        theme = _rgb565_to_rgb(globals().get("color_use", 0xF800))
    except Exception:
        theme = (230, 70, 70)
    if sum(theme) < 150:
        theme = tuple(max(120, c) for c in theme)
    return theme


def _lyric_rgb():
    """[v2.6.6] 当前歌词高亮色（设置页可选，持久化）。"""
    try:
        return PLAYER_STATE.get("lyric_color", (255, 235, 120))
    except Exception:
        return (255, 235, 120)


def _gradient_bg(theme, w=160, h=80, strength=0.55):
    """[v2.7.3] 主题色渐变背景：加大主题色混合比例，背景色更明显；顶部亮、向下渐暗，仍留暗色调保证文字可读。"""
    bg = Image.new("RGB", (w, h), (8, 8, 14))
    px = bg.load()
    tr, tg, tb = theme
    for y in range(h):
        # 顶部亮、底部暗；t 从 1 到 0，用较缓的衰减让上半部都带主题色
        t = 1.0 - (y / float(max(1, h - 1)))
        t = (t ** 1.25) * strength
        r = min(255, int(8 + tr * t * 1.25))
        g = min(255, int(8 + tg * t * 1.25))
        b = min(255, int(14 + tb * t * 1.25))
        for x in range(w):
            px[x, y] = (r, g, b)
    return bg


# [v2.6.7] 背景图缓存：每帧都要新建背景，缓存解码后的底图，返回副本避免被绘制污染
_BG_CACHE = {"key": None, "img": None}


def _bg_cache_clear():
    _BG_CACHE["key"] = None
    _BG_CACHE["img"] = None


def _cover_fit(im, w, h):
    """等比缩放到覆盖 w×h，再中心裁剪，保证任意分辨率不拉伸、不溢出。"""
    iw, ih = im.size
    if iw <= 0 or ih <= 0:
        return Image.new("RGB", (w, h), (8, 8, 14))
    scale = max(w / float(iw), h / float(ih))
    nw, nh = max(1, int(iw * scale + 0.5)), max(1, int(ih * scale + 0.5))
    try:
        resample = getattr(Image, "LANCZOS", getattr(Image, "BICUBIC", 3))
    except Exception:
        resample = 3
    im = im.resize((nw, nh), resample)
    left, top = (nw - w) // 2, (nh - h) // 2
    return im.crop((left, top, left + w, top + h))


def _apply_dim(im, dim):
    """叠黑色遮罩，让背景图上的文字保持可读。"""
    try:
        d = max(0, min(85, int(dim)))
    except Exception:
        d = 40
    if d <= 0:
        return im
    return Image.blend(im, Image.new("RGB", im.size, (0, 0, 0)), d / 100.0)


def _custom_gradient_bg(top_hex, bottom_hex, w=160, h=80):
    """[v2.6.7] 自定义起止色线性渐变（顶部 -> 底部），颜色所见即所得。"""
    top = _hex_to_rgb(top_hex, (36, 16, 24))
    bot = _hex_to_rgb(bottom_hex, (5, 5, 10))
    im = Image.new("RGB", (w, h))
    px = im.load()
    for y in range(h):
        t = y / float(max(1, h - 1))
        t = t ** 0.85  # 顶部亮部多留一点，底部快速压暗
        c = (int(top[0] * (1 - t) + bot[0] * t),
             int(top[1] * (1 - t) + bot[1] * t),
             int(top[2] * (1 - t) + bot[2] * t))
        for x in range(w):
            px[x, y] = c
    return im


def _image_bg():
    """[v2.6.7] 读取用户背景图，等比覆盖裁剪 + 暗化；失败返回 None 回退主题渐变。"""
    path = SETTINGS.get("music_bg_image", "")
    if not path or not os.path.isfile(path):
        return None
    try:
        st = os.stat(path)
        # [v2.7.1] 暗化统一在 _new_bg 里做，这里只缓存裁剪后的原图，避免重复暗化
        key = (path, getattr(st, "st_mtime_ns", st.st_mtime), st.st_size)
    except Exception:
        return None
    if _BG_CACHE.get("key") != key:
        try:
            src = Image.open(path).convert("RGB")
            im = _cover_fit(src, 160, 80)
            _BG_CACHE["key"] = key
            _BG_CACHE["img"] = im
        except Exception as e:
            print("[音乐页] 背景图读取失败，回退主题渐变: %s" % e)
            return None
    return _BG_CACHE["img"].copy()


def _new_bg(theme):
    """统一的背景创建入口：主题色渐变 / 自定义渐变 / 背景图片 / 纯色深色。
    [v2.7.1] 暗化对四种模式统一生效（原来只有背景图模式吃暗化，拖滑块没反应）。"""
    mode = SETTINGS.get("music_bg_mode", "theme")
    if mode == "image":
        im = _image_bg()
        if im is None:
            im = _gradient_bg(theme) if SETTINGS.get("music_gradient_bg", True) \
                else Image.new("RGB", (160, 80), (12, 12, 20))
    elif mode == "custom":
        im = _custom_gradient_bg(SETTINGS.get("music_bg_top", "#241018"),
                                 SETTINGS.get("music_bg_bottom", "#05050A"))
    elif mode == "solid":
        im = Image.new("RGB", (160, 80), (12, 12, 20))
    elif SETTINGS.get("music_gradient_bg", True):
        im = _gradient_bg(theme)
    else:
        im = Image.new("RGB", (160, 80), (12, 12, 20))
    return _apply_dim(im, SETTINGS.get("music_bg_dim", 40))


def _draw_vinyl(im, draw, snap, angle, playing, cx, cy, R, theme):
    """[v2.6.6] 美化黑胶：金属外环 + 细密纹路 + 高光 + 主题色标签 + 旋转封面 + 仿网易云唱臂。"""
    # 外层金属圈（先画大一圈的暗边，再画盘体，制造立体感）
    draw.ellipse([cx - R - 1, cy - R - 1, cx + R + 1, cy + R + 1], fill=(45, 45, 52))
    draw.ellipse([cx - R, cy - R, cx + R, cy + R], fill=(10, 10, 14), outline=(70, 70, 78), width=1)
    # 细密同心纹路（2px 间距，明暗交替，更像真唱片）
    rr = R - 3
    while rr > int(R * 0.45):
        shade = 22 + ((R - rr) % 4) * 5
        draw.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(shade, shade, shade + 3))
        rr -= 2
    # 高光：左上一道弧形反光（用几条半透明灰线模拟）
    for k in range(3):
        hr = R - 4 - k * 2
        draw.arc([cx - hr, cy - hr, cx + hr, cy + hr], 200, 250, fill=(70, 70, 82))
    # 中心标签 + 封面（封面占比大、黑胶环窄）
    LR = max(15, int(R * 0.60))
    draw.ellipse([cx - LR, cy - LR, cx + LR, cy + LR], fill=theme, outline=(255, 255, 255), width=1)
    cover = snap.get("cover")
    cs = max(26, int(LR * 1.95))
    if cover is not None:
        try:
            c = cover.copy().convert("RGBA").resize((cs, cs))
            c = c.rotate(-angle, resample=Image.BICUBIC)  # 随唱片转，暂停时 angle 不变即停止
            mask = Image.new("L", (cs, cs), 0)
            if _ImageDraw:
                _ImageDraw.Draw(mask).ellipse([0, 0, cs - 1, cs - 1], fill=255)
            im.paste(c.convert("RGB"), (cx - cs // 2, cy - cs // 2), mask)
        except Exception:
            pass
    else:
        # 无封面时，中心标签画几条主题色纹路点缀
        for rr2 in range(6, LR - 3, 4):
            draw.ellipse([cx - rr2, cy - rr2, cx + rr2, cy + rr2], outline=tuple(min(255, c + 30) for c in theme))
    # 中心孔
    draw.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=(12, 12, 20))
    # [v2.7.0] 唱臂：播放时唱头落在纹路上；暂停时抬起、摆到唱片外侧托架（像真唱机）
    # 支点固定在右上角，唱头位置随 arm_lift 在「播放位」和「停放位」之间插值
    pivot_x, pivot_y = cx + R - 3, cy - R + 4
    lift = PLAYER_STATE.get("arm_lift", 0.0)
    try:
        lift = max(0.0, min(1.0, float(lift)))
    except Exception:
        lift = 0.0
    # 播放位：唱头搭在唱片上（内圈右上方）
    phx, phy = cx + int(R * 0.30), cy - int(R * 0.28)
    pmx, pmy = cx + int(R * 0.72), cy - int(R * 0.82)
    # 停放位：唱臂抬起，唱头摆到唱片右侧外面（离开盘面）
    shx, shy = cx + R + 8, cy - int(R * 0.15)
    smx, smy = cx + R + 2, cy - R + 4
    head_x = int(phx + (shx - phx) * lift)
    head_y = int(phy + (shy - phy) * lift)
    mid_x = int(pmx + (smx - pmx) * lift)
    mid_y = int(pmy + (smy - pmy) * lift)
    # 唱头托架（停放位的小支架，仅在抬起时画）
    if lift > 0.3:
        draw.line([(shx - 2, shy + 5), (shx + 3, shy + 5)], fill=(150, 150, 160), width=2)
    # 支点底座
    draw.ellipse([pivot_x - 4, pivot_y - 4, pivot_x + 4, pivot_y + 4], fill=(200, 200, 210), outline=(120, 120, 130))
    # 唱臂主体（两段折线，白色带阴影）
    draw.line([(pivot_x, pivot_y), (mid_x, mid_y)], fill=(90, 90, 100), width=4)
    draw.line([(mid_x, mid_y), (head_x, head_y)], fill=(90, 90, 100), width=4)
    draw.line([(pivot_x, pivot_y), (mid_x, mid_y)], fill=(225, 225, 235), width=2)
    draw.line([(mid_x, mid_y), (head_x, head_y)], fill=(225, 225, 235), width=2)
    # 唱头（落在纹路上的小方块；抬起时略偏灰表示离盘）
    hc = (235, 235, 245) if lift < 0.5 else (170, 170, 185)
    draw.ellipse([head_x - 3, head_y - 3, head_x + 3, head_y + 3], fill=hc, outline=(120, 120, 130))


def _page_vinyl(snap, angle, playing, theme):
    """子页0：大黑胶居中 + 底部歌名/歌手 + 播放指示。无歌词。"""
    im = _new_bg(theme)  # [v2.6.6] 主题色渐变背景
    draw = _ImageDraw.Draw(im) if _ImageDraw else None
    _draw_vinyl(im, draw, snap, angle, playing, 80, 38, 36, theme)
    title = snap.get("title") or ""
    artist = snap.get("artist") or ""
    f_s = _smtc_font(10)
    f_t = _smtc_font(11)
    if title:
        t = _fit_text(draw, title, f_s, 150, 12)
        tw = draw.textbbox((0, 0), t, font=f_s)[2] if f_s else len(t) * 5
        draw.text((80 - tw // 2, 66), t, font=f_s, fill=(255, 255, 255))
    else:
        draw.text((52, 66), "未检测到播放", font=f_s, fill=(150, 150, 165))
    # 左上角播放/暂停小标
    draw.text((3, 3), ("▶" if playing else "❚❚"), font=f_s, fill=theme)
    return im


def _page_player(snap, angle, playing, theme):
    """子页1：仿网易云截图——左黑胶 + 右侧歌名/歌手/歌词 + 底部进度条。"""
    im = _new_bg(theme)  # [v2.6.6] 主题色渐变背景
    draw = _ImageDraw.Draw(im) if _ImageDraw else None
    title = snap.get("title") or ""
    artist = snap.get("artist") or ""
    album = snap.get("album") or ""
    position = snap.get("position") or 0.0
    duration = snap.get("duration") or 0.0
    lp, lc, ln = (snap.get("lyric_prev") or "", snap.get("lyric_cur") or "", snap.get("lyric_next") or "")

    _draw_vinyl(im, draw, snap, angle, playing, 40, 40, 37, theme)

    x0 = 82
    avail = 160 - x0 - 3
    f_title = _smtc_font(12)
    f_small = _smtc_font(9)
    f_lyric = _smtc_font(11)
    if not title:
        draw.text((x0, 14), "未检测到播放", font=f_title, fill=(150, 150, 165))
        draw.text((x0, 32), "请打开网易云", font=f_small, fill=theme)
        draw.text((x0, 46), "并播放歌曲", font=f_small, fill=theme)
    else:
        t_disp = _fit_text(draw, _scroll_text(draw, title, f_title, avail, 2.0), f_title, avail, 7)
        draw.text((x0, 1), t_disp, font=f_title, fill=(255, 255, 255))
        a_disp = _fit_text(draw, ("♪ " + artist) if artist else "♪ 未知歌手", f_small, avail, 9)
        draw.text((x0, 15), a_disp, font=f_small, fill=theme)
        # [v2.7.3] 三行歌词超宽都做像素级平滑滚动（播放时从行首开始，暂停即停）
        if lp:
            _draw_scroll_line(im, draw, lp, x0, 27, f_small, avail, (105, 105, 118), position + 0.5)
        _draw_scroll_line(im, draw, lc, x0, 37, f_lyric, avail, _lyric_rgb(), position)
        if ln:
            _draw_scroll_line(im, draw, ln, x0, 49, f_small, avail, (105, 105, 118), position + 1.0)
        # 状态 + 时间合并成一行（y=61），进度条移到最底（y=72）
        status_time = ("▶ " if playing else "❚❚ ")
        if duration > 0:
            status_time += "%d:%02d/%d:%02d" % (int(position) // 60, int(position) % 60,
                                                  int(duration) // 60, int(duration) % 60)
        draw.text((x0, 61), _fit_text(draw, status_time, f_small, avail, 8), font=f_small, fill=theme)
        bx0, bx1 = x0, 158
        draw.rectangle([bx0, 73, bx1, 77], outline=(80, 80, 92))
        pct = min(1.0, position / duration) if duration > 0 else 0.0
        if pct > 0:
            draw.rectangle([bx0, 73, bx0 + int((bx1 - bx0) * pct), 77], fill=theme)
    return im


def _page_lyric(snap, playing, theme):
    """子页2：顶部歌名歌手 + 中间大歌词滚动（当前行高亮），无黑胶。"""
    im = _new_bg(theme)  # [v2.6.6] 主题色渐变背景
    draw = _ImageDraw.Draw(im) if _ImageDraw else None
    title = snap.get("title") or ""
    artist = snap.get("artist") or ""
    lp, lc, ln = (snap.get("lyric_prev") or "", snap.get("lyric_cur") or "", snap.get("lyric_next") or "")
    position = snap.get("position") or 0.0  # [v2.7.2] 长歌词滚动相位
    f_t = _smtc_font(10)
    f_p = _smtc_font(12)
    f_c = _smtc_font(15)
    # 顶部装饰条
    draw.rectangle([0, 0, 159, 2], fill=theme)
    # 顶部歌名/歌手
    if title:
        head = _fit_text(draw, _scroll_text(draw, title + ("  - " + artist if artist else ""), f_t, 156, 2.0),
                         f_t, 156, 18)
        draw.text((3, 5), head, font=f_t, fill=(190, 190, 200))
    else:
        draw.text((3, 5), "未检测到播放 · 请打开网易云", font=f_t, fill=(150, 150, 165))
    # [v2.7.3] 三行歌词超宽都做像素级平滑滚动，短句仍居中/原样
    if lc or lp or ln:
        _draw_scroll_line(im, draw, lp, 6, 22, f_p, 148, (95, 95, 108), position + 0.5)
        _draw_scroll_line(im, draw, lc, 6, 37, f_c, 148, _lyric_rgb(), position, center_if_fit=True)
        _draw_scroll_line(im, draw, ln, 6, 60, f_p, 148, (95, 95, 108), position + 1.0)
    else:
        draw.text((30, 40), "♪ 暂无歌词 ♪", font=f_p, fill=(120, 120, 135))
    if playing:
        draw.text((150, 5), "▶", font=f_t, fill=theme)
    return im


def _img_to_rgb565(im):
    px = im.load()
    out = []
    for y in range(80):
        row = out.append
        for x in range(160):
            r, g, b = px[x, y]
            row(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3))
    return out


def _render_music_image(snap):
    """[v2.6] 三子页渲染总入口：旋转角度 + 切页动画 + 分发到具体页面。返回 RGB565 列表。"""
    status = snap.get("status") or ""
    playing = _is_playing(status)
    theme = _theme_rgb()

    # ---- 唱片旋转角度：播放时按时间累加，暂停时保持不变（唱片停止）----
    now = time.time()
    last = PLAYER_STATE.get("last_t") or now
    dt = now - last
    PLAYER_STATE["last_t"] = now
    with _player_lock:
        if playing and 0 < dt < 1.0:
            # [v2.6.3] 转速加快：20°/s → 42°/s（一圈约 8.5 秒），暂停时 angle 不变即停止
            PLAYER_STATE["spin"] = (PLAYER_STATE["spin"] + dt * 42.0) % 360.0
        angle = PLAYER_STATE["spin"]
        # [v2.7.0] 唱臂抬升：播放时落回唱片(0)，暂停时抬到外侧托架(1)，约 0.5 秒过渡
        target_lift = 0.0 if playing else 1.0
        cur_lift = float(PLAYER_STATE.get("arm_lift", 0.0))
        step = (dt / 0.5) if 0 < dt < 1.0 else 1.0
        if cur_lift < target_lift:
            cur_lift = min(target_lift, cur_lift + step)
        elif cur_lift > target_lift:
            cur_lift = max(target_lift, cur_lift - step)
        PLAYER_STATE["arm_lift"] = cur_lift

    # ---- 自动轮播：定时切到下一子页（手动切页会重置计时）----
    with _player_lock:
        if PLAYER_STATE.get("auto") and PLAYER_STATE.get("anim_from") is None:
            if now - PLAYER_STATE.get("last_switch", 0) >= PLAYER_STATE.get("cycle_sec", 8.0):
                PLAYER_STATE["anim_from"] = PLAYER_STATE["page"]
                PLAYER_STATE["page"] = (PLAYER_STATE["page"] + 1) % 3
                PLAYER_STATE["anim_t0"] = now
                PLAYER_STATE["last_switch"] = now
        page = PLAYER_STATE["page"]
        anim_from = PLAYER_STATE.get("anim_from")
        anim_t0 = PLAYER_STATE.get("anim_t0", 0)
        anim_dur = PLAYER_STATE.get("anim_dur", 0.40)

    def _render_page(idx):
        if idx == 0:
            return _page_vinyl(snap, angle, playing, theme)
        if idx == 2:
            return _page_lyric(snap, playing, theme)
        return _page_player(snap, angle, playing, theme)

    cur = _render_page(page)

    # ---- 切页动画：横向滑动 + 淡入淡出 ----
    if anim_from is not None:
        prog = (now - anim_t0) / anim_dur
        if prog >= 1.0:
            with _player_lock:
                PLAYER_STATE["anim_from"] = None
        else:
            prog = max(0.0, min(1.0, prog))
            # smoothstep
            p = prog * prog * (3 - 2 * prog)
            old = _render_page(anim_from)
            shift = int(160 * p)
            # 旧页左移滑出，新页从右滑入，当前页淡入
            canvas = _new_bg(theme)  # [v2.6.6] 动画底色也用渐变，切页不闪纯色
            canvas.paste(old, (-shift, 0))
            canvas.paste(cur, (160 - shift, 0))
            if prog > 0.5:
                cur = canvas
    return _img_to_rgb565(cur)


def show_PC_Music():
    """[v2.6] 音乐信息页(第7页)：SMTC/窗口兜底 → 歌词(缓存+API) → 封面(缓存+API)
       → 三子页渲染(旋转/动画) → 投屏。"""
    global State_change
    snap = get_smtc_snapshot()
    title = snap.get("title", "") or ""
    artist = snap.get("artist", "") or ""

    # 换歌检测 [v2.6.3]：用归一化标题判断，避免标题展开导致误判换歌/进度归零
    stable_title = _stable_title(title) or title
    if stable_title != PLAYER_STATE.get("title"):
        PLAYER_STATE["title"] = stable_title
        PLAYER_STATE["win_start"] = time.time()
        if stable_title:
            _api_fetch_async(stable_title, artist)

    # [v2.6.2] 估算真实进度：SMTC 有真实 position 就用，没有就本地累加（网易云常不给）
    eff_pos = _effective_position(title, snap.get("status", ""),
                                  snap.get("position", 0.0), snap.get("duration", 0.0),
                                  snap.get("pos_t", 0.0))
    snap["position"] = eff_pos  # 进度条也用估算值，随播放推进
    # 本地歌词同步：应用当前歌曲的时间偏移（+ 表示歌词延后）
    try:
        off = LYRIC_OFFSETS.get(_sanitize_filename(title).lower() + "|" +
                                _sanitize_filename(artist).lower(), 0.0)
        LYRIC_OFFSET[0] = off
        _p, _c, _n = _current_lyric(title, artist, max(0.0, eff_pos - off))
        snap["lyric_prev"], snap["lyric_cur"], snap["lyric_next"] = _p or "", _c or "", _n or ""
    except Exception:
        pass

    # 封面兜底：SMTC 没给封面时，从缓存读取；仍无则后台 API 下载
    if snap.get("cover") is None and title:
        cov = _cover_from_cache(title, artist)
        if cov is not None:
            snap["cover"] = cov
        else:
            _api_fetch_async(title, artist)  # 内部带去重，不会每帧请求

    rgb = _render_music_image(snap)
    cmds = _rgb565_to_lcd_cmds(rgb, 160, 80)
    if State_change == 1:
        State_change = 0
        try:
            LCD_ADD(0, 0, 160, 80)
        except Exception:
            pass
    SER_Write(cmds)
    time.sleep(0.02)  # [v2.6] 提高帧率让旋转/动画更流畅（原来 0.08）


def _program_dir():
    try:
        if getattr(sys, "frozen", False):
            return os.path.dirname(os.path.abspath(sys.executable))
        return os.path.dirname(os.path.abspath(__file__))
    except Exception:
        return os.getcwd()


PROGRAM_DIR = _program_dir()
CONFIG_PATH = os.path.join(PROGRAM_DIR, "msu2_settings.json")
DEFAULT_SETTINGS = {
    "close_action": "ask",   # ask | taskbar | tray | quit
    "autostart": False,
    "log_to_file": True,
    "auto_scroll_log": True,
    # [v2.5] 相册/时钟背景地址互换。官方 demo 注释写 3826=时钟、3926=相册，
    # 但部分实机固件恰好相反（用户实测：烧到"相册"的图离线可见=相册位，
    # "时钟"的图离线不可见）。默认 True 按实测互换；若你的设备相反，去设置页取消勾选。
    "swap_photo_clock": True,
    # [v2.6] 音乐播放器：三子页 / 自动轮播 / 歌词校准记忆
    "music_auto_cycle": True,
    "music_cycle_sec": 8.0,
    "music_page": 1,
    "lyric_offsets": {},     # "歌名|歌手" -> 秒
    # [v2.6.6] 音乐页外观：歌词高亮色(#RRGGBB)、背景渐变开关
    "lyric_color": "#FFEB78",        # 默认暖黄，和之前的 (255,235,120) 一致
    "music_gradient_bg": True,       # 旧版主题色渐变开关（兼容保留）
    # [v2.6.7] 音乐页背景：主题色渐变 / 自定义渐变 / 背景图片 / 纯色
    "music_bg_mode": "theme",        # theme | custom | image | solid
    "music_bg_top": "#241018",       # 自定义渐变顶部色
    "music_bg_bottom": "#05050A",    # 自定义渐变底部色
    "music_bg_image": "",            # 背景图路径（导入后统一存到程序目录 music_bg_user.png）
    "music_bg_dim": 40,              # 背景图暗化程度 0~85，保证文字可读
    # [v2.8.0] 桌面歌词窗口 OCR 校准：捕捉网易云桌面歌词窗口，识别当前歌词行反查时间轴，
    # 彻底消除"程序计时器 vs 网易云计时器"的误差。失败自动降级到 SMTC/本地计时。
    "lyric_ocr_enabled": True,       # 是否开启歌词窗口 OCR 校准
    "lyric_ocr_interval": 2.0,       # OCR 间隔秒（太小耗 CPU，太大会漏行）
}


def _addr_photo():
    """相册页读取/烧录的 Flash 页地址。"""
    return 3826 if SETTINGS.get("swap_photo_clock", True) else 3926


def _addr_clock():
    """时钟页背景读取/烧录的 Flash 页地址。"""
    return 3926 if SETTINGS.get("swap_photo_clock", True) else 3826
SETTINGS = dict(DEFAULT_SETTINGS)

# [v2.4 修复] 全局退出标志：用于停止 Timer 链与截图线程，确保进程能干净退出
_APP_EXITING = [False]


def load_settings():
    global SETTINGS
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = _json.load(f)
            if isinstance(data, dict):
                for k in DEFAULT_SETTINGS:
                    if k in data:
                        SETTINGS[k] = data[k]
                # [v2.6.7] 旧配置迁移：v2.6.6 只有“主题色渐变”开关
                if "music_bg_mode" not in data and data.get("music_gradient_bg") is False:
                    SETTINGS["music_bg_mode"] = "solid"
    except Exception:
        pass
    # [v2.6] 同步播放器配置到运行时状态
    try:
        _sync_player_from_settings()
    except Exception:
        pass
    return SETTINGS


def _sync_player_from_settings():
    """把持久化的播放器设置同步到运行时状态。"""
    with _player_lock:
        PLAYER_STATE["auto"] = bool(SETTINGS.get("music_auto_cycle", True))
        try:
            PLAYER_STATE["cycle_sec"] = float(SETTINGS.get("music_cycle_sec", 8.0))
        except Exception:
            PLAYER_STATE["cycle_sec"] = 8.0
        pg = SETTINGS.get("music_page", 1)
        PLAYER_STATE["page"] = pg if isinstance(pg, int) and 0 <= pg <= 2 else 1
    offs = SETTINGS.get("lyric_offsets") or {}
    if isinstance(offs, dict):
        LYRIC_OFFSETS.clear()
        for k, v in offs.items():
            try:
                LYRIC_OFFSETS[k] = float(v)
            except Exception:
                pass
    # [v2.6.6] 歌词高亮色：#RRGGBB -> RGB
    PLAYER_STATE["lyric_color"] = _hex_to_rgb(SETTINGS.get("lyric_color", "#FFEB78"), (255, 235, 120))


def _hex_to_rgb(s, default=(255, 235, 120)):
    """#RRGGBB 字符串 -> (r,g,b)，非法返回 default。"""
    try:
        s = str(s).lstrip("#")
        if len(s) != 6:
            return default
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except Exception:
        return default


def _save_player_to_settings():
    with _player_lock:
        SETTINGS["music_auto_cycle"] = bool(PLAYER_STATE["auto"])
        SETTINGS["music_page"] = PLAYER_STATE["page"]
    SETTINGS["lyric_offsets"] = dict(LYRIC_OFFSETS)
    save_settings()


def save_settings():
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            _json.dump(SETTINGS, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


load_settings()


# ------------------------------------------------------------
# [v2.6] 音乐播放器控制（UI 按钮调用）
# ------------------------------------------------------------
def music_goto(page):
    """手动切到指定子页 0/1/2，带动画并重置轮播计时。"""
    if not isinstance(page, int) or page < 0 or page > 2:
        return
    with _player_lock:
        cur = PLAYER_STATE["page"]
        if page == cur and PLAYER_STATE.get("anim_from") is None:
            return
        PLAYER_STATE["anim_from"] = cur
        PLAYER_STATE["page"] = page
        PLAYER_STATE["anim_t0"] = time.time()
        PLAYER_STATE["last_switch"] = time.time()
    _save_player_to_settings()
    print("[音乐页] 切到子页 %d" % (page + 1))


def music_cycle_next():
    """手动切到下一个子页（带动画）。"""
    with _player_lock:
        nxt = (PLAYER_STATE["page"] + 1) % 3
    music_goto(nxt)


def music_toggle_auto():
    with _player_lock:
        PLAYER_STATE["auto"] = not PLAYER_STATE["auto"]
        val = PLAYER_STATE["auto"]
        PLAYER_STATE["last_switch"] = time.time()
    _save_player_to_settings()
    print("[音乐页] 自动轮播:", "开启" if val else "关闭")
    return val


def music_set_cycle(sec):
    try:
        sec = float(sec)
    except Exception:
        return
    if sec < 2.0:
        sec = 2.0
    if sec > 60.0:
        sec = 60.0
    SETTINGS["music_cycle_sec"] = sec
    with _player_lock:
        PLAYER_STATE["cycle_sec"] = sec
        PLAYER_STATE["last_switch"] = time.time()
    save_settings()
    print("[音乐页] 轮播间隔: %.0f 秒" % sec)


def _lyric_key():
    snap = get_smtc_snapshot()
    return (_sanitize_filename(snap.get("title", "")).lower() + "|" +
            _sanitize_filename(snap.get("artist", "")).lower())


def lyric_adjust(delta):
    """歌词时间校准：delta 秒（+ 表示歌词延后显示）。按当前歌曲记忆。"""
    key = _lyric_key()
    if not key.strip("|"):
        print("[歌词校准] 未检测到播放歌曲，无法校准")
        return
    cur = LYRIC_OFFSETS.get(key, 0.0)
    new = round(cur + float(delta), 1)
    new = max(-10.0, min(10.0, new))
    LYRIC_OFFSETS[key] = new
    _save_player_to_settings()
    print("[歌词校准] 《%s》偏移 %+.1f 秒 (%s)" % (
        get_smtc_snapshot().get("title", ""), new, "歌词延后" if new > 0 else ("歌词提前" if new < 0 else "复位")))


def lyric_offset_reset():
    key = _lyric_key()
    LYRIC_OFFSETS.pop(key, None)
    _save_player_to_settings()
    print("[歌词校准] 当前歌曲偏移已重置为 0")


def music_align_position(seconds):
    """[v2.7.0] 手动把播放进度对齐到指定秒数（SMTC 无进度时用）。
    例如听网易云看到进度条在 1:20，就输入 80，歌词立刻跳到对应位置，
    之后随播放继续走。换歌后自动失效。"""
    try:
        sec = float(seconds)
    except Exception:
        return
    sec = max(0.0, min(sec, 24 * 3600.0))
    now = time.monotonic()  # [v2.8.0] 与进度计算统一用单调时钟
    with _player_lock:
        PLAYER_STATE["manual_pos_base"] = sec
        PLAYER_STATE["manual_pos_t"] = now
        PLAYER_STATE["pos_base"] = sec
        PLAYER_STATE["pos_base_t"] = now
        PLAYER_STATE["paused_pos"] = sec
        PLAYER_STATE["pos_wrapped"] = False
    print("[进度] 已手动对齐到 %d:%02d，歌词从此处滚动" % (int(sec) // 60, int(sec) % 60))


def music_align_nudge(delta):
    """[v2.7.0] 在当前进度基础上快进/快退 delta 秒。"""
    snap = get_smtc_snapshot()
    eff = _effective_position(snap.get("title", ""), snap.get("status", ""),
                              snap.get("position", 0.0), snap.get("duration", 0.0),
                              snap.get("pos_t", 0.0))
    music_align_position(eff + float(delta))


def music_set_lyric_color(hex_color):
    """[v2.6.6] 设置歌词高亮色（#RRGGBB），立即生效并持久化。"""
    rgb = _hex_to_rgb(hex_color, None)
    if rgb is None:
        return
    SETTINGS["lyric_color"] = "#%02X%02X%02X" % rgb
    with _player_lock:
        PLAYER_STATE["lyric_color"] = rgb
    save_settings()
    print("[音乐页] 歌词颜色已设为 #%02X%02X%02X" % rgb)


def music_toggle_gradient():
    """[v2.6.6 兼容] 切换主题色渐变背景，返回当前是否开启。"""
    val = SETTINGS.get("music_bg_mode", "theme") != "theme"
    music_set_bg_mode("theme" if val else "solid")
    return val


_BG_MODE_NAMES = {
    "theme": "主题色渐变", "custom": "自定义渐变色",
    "image": "背景图片", "solid": "纯色深色",
}
_BG_MODE_KEYS = {v: k for k, v in _BG_MODE_NAMES.items()}


def music_set_bg_mode(value):
    """[v2.6.7] 设置背景模式，接受中文标签或英文 key。"""
    key = _BG_MODE_KEYS.get(value, value)
    if key not in _BG_MODE_NAMES:
        return None
    if key == "image" and not (SETTINGS.get("music_bg_image") and
                               os.path.isfile(SETTINGS.get("music_bg_image", ""))):
        print("[音乐页] 还没有背景图，请先点“选择背景图”")
        return None
    SETTINGS["music_bg_mode"] = key
    SETTINGS["music_gradient_bg"] = (key == "theme")
    _bg_cache_clear()
    save_settings()
    print("[音乐页] 背景模式:", _BG_MODE_NAMES[key])
    return key


def music_set_bg_color(which, hex_color):
    """[v2.6.7] 设置自定义渐变顶色/底色（top|bottom），自动切到自定义渐变模式。"""
    rgb = _hex_to_rgb(hex_color, None)
    if rgb is None:
        return
    is_top = (which == "top")
    key = "music_bg_top" if is_top else "music_bg_bottom"
    SETTINGS[key] = "#%02X%02X%02X" % rgb
    if SETTINGS.get("music_bg_mode") != "custom":
        SETTINGS["music_bg_mode"] = "custom"
        SETTINGS["music_gradient_bg"] = False
    save_settings()
    print("[音乐页] 渐变%s色: #%02X%02X%02X" % (
        ("顶" if is_top else "底"), rgb[0], rgb[1], rgb[2]))


def music_set_bg_image(path):
    """[v2.6.7] 导入背景图：统一缩小并转存到程序目录，避免原图被删后失效。"""
    if not path:
        return False
    try:
        src = Image.open(path).convert("RGB")
        src.thumbnail((1600, 1000))
        target = os.path.join(PROGRAM_DIR, "music_bg_user.png")
        src.save(target, "PNG")
    except Exception as e:
        print("[音乐页] 背景图导入失败: %s" % e)
        return False
    SETTINGS["music_bg_image"] = target
    SETTINGS["music_bg_mode"] = "image"
    SETTINGS["music_gradient_bg"] = False
    _bg_cache_clear()
    save_settings()
    print("[音乐页] 背景图已导入:", target)
    return True


def music_clear_bg_image():
    """[v2.6.7] 移除背景图，回到主题色渐变。"""
    SETTINGS["music_bg_image"] = ""
    SETTINGS["music_bg_mode"] = "theme"
    SETTINGS["music_gradient_bg"] = True
    _bg_cache_clear()
    save_settings()
    print("[音乐页] 背景图已移除，恢复主题色渐变")


def music_set_bg_dim(value):
    """[v2.6.7] 背景图暗化百分比（0~85）。"""
    try:
        v = max(0, min(85, int(value)))
    except Exception:
        return
    SETTINGS["music_bg_dim"] = v
    _bg_cache_clear()
    save_settings()


def music_open_cache_dir():
    """打开缓存目录（歌词缓存 + 封面缓存）。"""
    ld, cd = _cache_dirs()
    try:
        os.startfile(cd)
    except Exception:
        _mb.showinfo("缓存目录", "歌词缓存：%s\n封面缓存：%s" % (ld, cd))
    print("[缓存] 歌词缓存:", ld)
    print("[缓存] 封面缓存:", cd)


def music_open_lyric_cache_dir():
    """[v2.8.0] 直接打开「歌词缓存」文件夹（lyrics_cache）。
    用户要手动放/检查歌词时最常用；与「打开缓存目录」(封面) 分开。"""
    ld, _cd = _cache_dirs()
    try:
        os.startfile(ld)
    except Exception:
        _mb.showinfo("歌词缓存目录", ld)
    print("[缓存] 打开歌词缓存:", ld)


class _LogHub:
    """所有 print 的中转站：内存环形缓冲 + 磁盘日志文件（带轮转）。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.records = _collections.deque(maxlen=4000)
        self._pending = {"out": "", "err": ""}
        self.seq = 0
        self.file = None
        self.file_path = os.path.join(PROGRAM_DIR, "msu2.log")
        self._open_log()

    def _open_log(self):
        if not SETTINGS.get("log_to_file", True):
            return
        try:
            if os.path.exists(self.file_path) and os.path.getsize(self.file_path) > 2 * 1024 * 1024:
                bak = self.file_path + ".1"
                try:
                    if os.path.exists(bak):
                        os.remove(bak)
                except Exception:
                    pass
                os.replace(self.file_path, bak)
            self.file = open(self.file_path, "a", encoding="utf-8", buffering=1)
        except Exception:
            self.file = None

    def feed(self, kind, s):
        if not s:
            return
        with self.lock:
            self._pending[kind] += s
            while "\n" in self._pending[kind]:
                line, self._pending[kind] = self._pending[kind].split("\n", 1)
                self._emit(kind, line)

    def _emit(self, kind, line):
        self.seq += 1
        ts = datetime.now().strftime("%H:%M:%S")
        self.records.append((self.seq, ts, kind, line))
        if self.file:
            try:
                self.file.write("[%s][%s] %s\n" % (ts, "ERR" if kind == "err" else "LOG", line))
            except Exception:
                pass

    def since(self, last_seq):
        with self.lock:
            return [r for r in self.records if r[0] > last_seq]


LOG_HUB = _LogHub()


class _StreamProxy:
    """替换 sys.stdout/stderr：一行不落地转发给日志中枢，同时保留原控制台。"""

    def __init__(self, kind, original):
        self.kind = kind
        self.original = original

    def write(self, s):
        LOG_HUB.feed(self.kind, s)
        if self.original:
            try:
                self.original.write(s)
            except Exception:
                pass

    def flush(self):
        if self.original:
            try:
                self.original.flush()
            except Exception:
                pass

    def isatty(self):
        return False


sys.stdout = _StreamProxy("out", getattr(sys, "__stdout__", None))
sys.stderr = _StreamProxy("err", getattr(sys, "__stderr__", None))


# ---------------- 单实例保护：防止多开抢占串口 ----------------
LOCK_FILE = os.path.join(PROGRAM_DIR, ".msu2_single_instance.lock")


def _acquire_single_instance():
    try:
        if os.path.exists(LOCK_FILE):
            try:
                with open(LOCK_FILE, "r", encoding="utf-8") as f:
                    old_pid = int(f.read().strip())
                if old_pid != os.getpid() and psutil.pid_exists(old_pid):
                    return False
            except Exception:
                pass
        with open(LOCK_FILE, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return True
    except Exception:
        return True


def _release_single_instance():
    try:
        if os.path.exists(LOCK_FILE):
            with open(LOCK_FILE, "r", encoding="utf-8") as f:
                if int(f.read().strip()) == os.getpid():
                    os.remove(LOCK_FILE)
    except Exception:
        pass


# ---------------- 系统托盘 ----------------
_tray_icon = None
_tray_state = None


def _make_tray_image(connected):
    img = Image.new("RGB", (64, 64), (26, 26, 30))
    if _ImageDraw:
        d = _ImageDraw.Draw(img)
        color = (46, 204, 92) if connected else (231, 76, 60)
        d.rectangle([6, 14, 58, 48], outline=color, width=4)
        d.rectangle([11, 19, 53, 43], fill=(18, 18, 22))
        d.ellipse([26, 26, 38, 38], fill=color)
    return img


def _restore_window(icon=None, item=None):
    try:
        root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        root.after(600, lambda: root.attributes("-topmost", False))
    except Exception:
        pass


def _tray_open_log(icon=None, item=None):
    path = LOG_HUB.file_path
    try:
        if os.path.exists(path):
            os.startfile(path)
        else:
            os.startfile(PROGRAM_DIR)
    except Exception:
        pass


def _do_quit():
    # [v2.4 修复] 进程残留：设置退出标志→停Timer链→停托盘→销毁窗口→强制退出。
    _APP_EXITING[0] = True
    try:
        timer1.cancel()
    except Exception:
        pass
    try:
        if _tray_icon:
            _tray_icon.stop()
    except Exception:
        pass
    try:
        _release_single_instance()
    except Exception:
        pass
    try:
        root.destroy()
    except Exception:
        pass
    # 兜底：0.3秒后无论如何强制结束整个进程(含所有残留线程)。
    # Windows 下 sys.exit 只结束主线程,非daemon线程会拖住进程;os._exit 直接终止进程。
    def _force_exit():
        try:
            os._exit(0)
        except Exception:
            pass
    try:
        threading.Timer(0.3, _force_exit).start()
    except Exception:
        _force_exit()


def _tray_quit(icon=None, item=None):
    try:
        root.after(0, _do_quit)
    except Exception:
        _do_quit()


def _sync_tray_state():
    global _tray_state, _tray_icon
    st = 1 if Device_State == 1 else 0
    if st != _tray_state:
        _tray_state = st
        if _tray_icon:
            try:
                _tray_icon.icon = _make_tray_image(st == 1)
                _tray_icon.title = "USB屏幕助手 - " + ("已连接" if st == 1 else "未连接")
            except Exception:
                pass


def _start_tray():
    global _tray_icon
    if not _pystray:
        print("[提示] 系统托盘组件不可用，窗口仍可正常使用")
        return
    try:
        menu = _pystray.Menu(
            _pystray.MenuItem("显示主窗口", _restore_window, default=True),
            _pystray.MenuItem("打开日志文件", _tray_open_log),
            _pystray.Menu.SEPARATOR,
            _pystray.MenuItem("退出程序", _tray_quit),
        )
        _tray_icon = _pystray.Icon("MSU2Assistant", _make_tray_image(False), "USB屏幕助手", menu=menu)
        try:
            _tray_icon.run_detached()
        except Exception:
            threading.Thread(target=_tray_icon.run, daemon=True).start()
        print("[v2.0] 系统托盘已启动")
    except Exception as exc:
        print("[提示] 系统托盘启动失败:", exc)


def _set_autostart(enable):
    if not _winreg:
        return False
    try:
        key = _winreg.OpenKey(
            _winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0, _winreg.KEY_WRITE,
        )
        if enable:
            _winreg.SetValueEx(key, "MSU2Assistant", 0, _winreg.REG_SZ, '"%s"' % sys.executable)
        else:
            try:
                _winreg.DeleteValue(key, "MSU2Assistant")
            except Exception:
                pass
        _winreg.CloseKey(key)
        return True
    except Exception:
        return False

#import numpy as np#使用numpy加速数据处理

class MSN_Device:#定义一个结构体
    def __init__(self,com,version):
        self.com=com #登记串口位置
        self.version=version#登记MSN版本
        self.name='MSN'  #登记设备名称
        self.baud_rate=19200  #登记波特率
My_MSN_Device=[]#创建一个空的结构体数组

class MSN_Data:#定义一个结构体
    def __init__(self,name,unit,family,data):
        self.name=name 
        self.unit=unit
        self.family=family 
        self.data=data  

My_MSN_Data=[]#创建一个空的结构体数组

#颜色对应的RGB565编码
RED=0xf800
GREEN=0x07e0
BLUE=0x001f
WHITE=0xffff
BLACK=0x0000
YELLOW=0xFFE0
GRAY0=0xEF7D
GRAY1=0x8410
GRAY2=0x4208

hex_code=b''

G_screnn0=bytearray()#空数组
G_screnn1=bytearray()#空数组
Img_data_use=bytearray()#空数组
G_screnn0_OK=0
G_screnn1_OK=0
size_USE_X1=0
size_USE_Y1=0


#参数定义
Show_W = 500#显示宽度
Show_H = 350#画布高度

# [v2.2 新增] 七个页面的名称与快捷键变量（0~6）
PAGE_NAMES = ["动图", "PC状态", "自定义色", "相册", "时钟", "投屏", "音乐"]
PAGE_BTNS = []            # 按钮引用，用于高亮当前页
PAGE_STATUS_VAR = None    # Tk StringVar，显示"当前页"

#按键功能定义
def Get_Photo_Path1():#获取文件路径
    global photo_path1,Label3
    photo_path1=tk.filedialog.askopenfilename(title="选择文件",filetypes=[('Image file','*.jpg'),('Image file','*.jpeg'),('Image file','*.png'),('Image file','*.bmp')])
    Label3.config(text=photo_path1[-20:])
    
    #photo_path1=photo_path1[:-4]
    #print(photo_path1)
    
    
def Get_Photo_Path2():#获取文件路径
    global photo_path2,Label4
    photo_path2=tk.filedialog.askopenfilename(title="选择文件",filetypes=[('Bin file','*.bin')])
    Label4.config(text=photo_path2[-20:] if photo_path2 else '')
    if photo_path2:
        photo_path2=photo_path2[:-4]  # [修复]取消选择时不切片
    #print(photo_path2)
    
def Get_Photo_Path3():#获取文件路径
    global photo_path3,Label5#支持JPG、PNG、BMP图像格式
    photo_path3=tk.filedialog.askopenfilename(title="选择文件",filetypes=[('Image file','*.jpg'),('Image file','*.jpeg'),('Image file','*.png'),('Image file','*.bmp')])
    Label5.config(text=photo_path3[-20:])
    
    #photo_path3=photo_path3[:-4]
    #print(photo_path3)
    
def Get_Photo_Path4():#获取文件路径
    global photo_path4,Label6
    photo_path4=tk.filedialog.askopenfilename(title="选择文件",filetypes=[('Image file','*.jpg'),('Image file','*.jpeg'),('Image file','*.png'),('Image file','*.bmp')])
    Label6.config(text=photo_path4[-20:])
    
    
    #photo_path4=photo_path4[:-4]
    #print(photo_path4)
    
    
def Writet_Photo_Path1():#写入文件
    global photo_path1,write_path1,Text1,Img_data_use
    if write_path1==0:#确保上次执行写入完毕
        Text1.delete(1.0,END)#清除文本框
        Text1.insert(END,'图像格式转换...\n')#在文本框开始位置插入“内容一”
        if not photo_path1 or not os.path.exists(photo_path1):  # [修复]未选文件
            Text1.insert(END,'错误:请先选择背景图像文件!\n')
            return
        try:
            im1=Image.open(photo_path1)
        except Exception as _e:
            Text1.insert(END,'错误:无法打开图像 '+str(_e)+'\n')
            return
        if im1.width>=(im1.height*2):#图片长宽比例超过2:1
            im2=im1.resize((int(80*im1.width/im1.height),80))
            Img_m=int(im2.width/2)
            box=((Img_m-80,0,Img_m+80,80))#定义需要裁剪的空间
            im2=im2.crop(box)
        else:
            im2=im1.resize((160,int(160*im1.height/im1.width)))
            Img_m=int(im2.height/2)
            box=((0,Img_m-40,160,Img_m+40))#定义需要裁剪的空间
            im2=im2.crop(box)
        im2=im2.convert('RGB')#转换为RGB格式
        Img_data_use=bytearray()#空数组
        for y in range(0,80):#逐字解析编码
            for x in range(0,160):#逐字解析编码
                r,g,b=im2.getpixel((x,y))
                Img_data_use.append(((r>>3)<<3)|(g>>5))
                Img_data_use.append((((g%32)>>2)<<5)|(b>>3))
        write_path1=1
        
        
    
def Writet_Photo_Path2():#写入文件
    global photo_path2,write_path2,Text1
    if write_path2==0:#确保上次执行写入完毕
        write_path2=1
        Text1.delete(1.0,END)#清除文本框
        Text1.insert(END,'准备烧写Flash固件...\n')#在文本框开始位置插入“内容一”
        
        
def Writet_Photo_Path3():#写入文件
    global photo_path3,write_path3,Text1,Img_data_use
    if write_path3==0:#确保上次执行写入完毕
        Text1.delete(1.0,END)#清除文本框
        Text1.insert(END,'图像格式转换...\n')#在文本框开始位置插入“内容一”
        if not photo_path3 or not os.path.exists(photo_path3):  # [修复]未选文件
            Text1.insert(END,'错误:请先选择相册图像文件!\n')
            return
        try:
            im1=Image.open(photo_path3)
        except Exception as _e:
            Text1.insert(END,'错误:无法打开图像 '+str(_e)+'\n')
            return  
        if im1.width>=(im1.height*2):#图片长宽比例超过2:1
            im2=im1.resize((int(80*im1.width/im1.height),80))
            Img_m=int(im2.width/2)
            box=((Img_m-80,0,Img_m+80,80))#定义需要裁剪的空间
            im2=im2.crop(box)
        else:
            im2=im1.resize((160,int(160*im1.height/im1.width)))
            Img_m=int(im2.height/2)
            box=((0,Img_m-40,160,Img_m+40))#定义需要裁剪的空间
            im2=im2.crop(box)
        im2=im2.convert('RGB')#转换为RGB格式
        Img_data_use=bytearray()#空数组
        for y in range(0,80):#逐字解析编码
            for x in range(0,160):#逐字解析编码
                r,g,b=im2.getpixel((x,y))
                Img_data_use.append(((r>>3)<<3)|(g>>5))
                Img_data_use.append((((g%32)>>2)<<5)|(b>>3))
        write_path3=1
        
        
        
        
        
        
        
        
        
        
        
        
        
        
        
        
        #print(img_use)
        
        #im2.show()
        #Text1.insert(END,'准备烧写背景图像...\n')#在文本框开始位置插入“内容一”

        
        
        
    
def Writet_Photo_Path4():#写入文件
    global photo_path4,write_path4,Text1,Img_data_use
    if write_path4==0:#确保上次执行写入完毕
        Text1.delete(1.0,END)#清除文本框
        Text1.insert(END,'动图格式转换中...\n')#在文本框开始位置插入“内容一”
        time.sleep(0.1)
        if not photo_path4:  # [修复]未选动图文件
            Text1.insert(END,'错误:请先选择动图文件(A0~A35)!\n')
            return
        Path_use=photo_path4
        _ext=''
        if len(Path_use)>=5 and Path_use[-5]=='.':
            _ext=Path_use[-5:]
            Path_use=Path_use[:-5]
        elif len(Path_use)>=4 and Path_use[-4]=='.':
            _ext=Path_use[-4:]
            Path_use=Path_use[:-4]
        else:
            Text1.insert(END,'动图名称不符合要求！\n')
            return
        # [v2.0.1 修复] 去掉扩展名后还要剥掉末尾的帧号数字。
        # 官方约定：选择序列第 0 帧(如 A0.jpg)，程序去掉"0"得到前缀"A"，
        # 再拼 A0.jpg~A35.jpg。之前版本只去扩展名保留了"0"，导致拼成 A00.jpg 全部找不到。
        _base=Path_use.rstrip('0123456789')
        if _base!=Path_use:
            Path_use=_base  # 末尾数字是帧号，剥掉
        # 若用户选的是不带帧号的名字(如 A.jpg 或 A0 之前无数字)，Path_use 保持不变
        Img_data_use=bytearray()
        _found=0
        # [v2.6.4 关键修复] 缺帧不再 continue 跳过，而是填充"黑色占位帧"：
        #   1) 保证 36 帧槽位全部被写入，擦除/写入覆盖完整 3600 页，
        #      否则只写 29 帧时后 7 帧残留旧动图，播放时混入旧画面；
        #   2) 缺中间帧时后续帧不会前移错位（每帧固定占 160*80*2=25600B=100页）。
        _blank_frame = bytes(160 * 80 * 2)   # RGB565 全 0 = 黑屏
        _missed = []
        _sizes = set()   # [v2.6.5] 收集各帧原始分辨率，用于提示"已统一尺寸"
        u_time=time.time()
        for i in range(0,36):#依次转换36张图片
            _fp=Path_use+str(i)+_ext
            if not os.path.exists(_fp):  # 缺图：填黑帧占位，覆盖该帧槽位的旧数据
                Text1.insert(END,'警告:缺少 '+str(i)+' 号帧,该帧填黑(覆盖旧帧)\n')
                Img_data_use.extend(_blank_frame)
                _missed.append(i)
                continue
            _found+=1
            _frame_start = len(Img_data_use)  # [v2.6.5] 本帧数据起点，异常时精确回滚
            try:
                im1=Image.open(_fp)
            except Exception as _e:
                Text1.insert(END,'警告:帧 '+str(i)+' 读取失败,该帧填黑(覆盖旧帧)\n')
                Img_data_use.extend(_blank_frame)
                _missed.append(i)
                continue
            # [v2.6.5 关键修复] 无条件归一化到精确 160×80：
            #   旧版按宽高比分两种裁剪，int() 取整后裁出的尺寸偶尔不是 160×80，
            #   getpixel 越界/数据对不上 -> 转换炸、写入越过动图区溢出。
            #   现在统一：等比缩放覆盖 160×80 后中心裁剪，尺寸恒定、不变形、不溢出。
            try:
                im1 = im1.convert('RGB')
                _sizes.add((im1.width, im1.height))
                iw, ih = im1.width, im1.height
                # 等比缩放到"至少覆盖"160×80（取较大缩放比），再中心裁剪
                scale = max(160.0 / iw, 80.0 / ih)
                nw, nh = max(160, int(iw * scale + 0.5)), max(80, int(ih * scale + 0.5))
                im2 = im1.resize((nw, nh), Image.LANCZOS if hasattr(Image, 'LANCZOS') else Image.BICUBIC)
                left, top = (nw - 160) // 2, (nh - 80) // 2
                im2 = im2.crop((left, top, left + 160, top + 80))  # 精确 160×80
                for y in range(0, 80):#逐字解析编码
                    for x in range(0, 160):#逐字解析编码
                        r,g,b=im2.getpixel((x,y))
                        Img_data_use.append(((r>>3)<<3)|(g>>5))
                        Img_data_use.append((((g%32)>>2)<<5)|(b>>3))
            except Exception as _e:
                # [v2.6.5] 单帧缩放/编码异常：回滚本帧已写入的字节，填黑帧占位，
                # 绝不让数据尺寸漂移导致写入越过动图区溢出。
                if len(Img_data_use) > _frame_start:
                    del Img_data_use[_frame_start:]
                Text1.insert(END,'警告:帧 '+str(i)+' 缩放失败('+str(_e)+'),该帧填黑\n')
                Img_data_use.extend(_blank_frame)
                _missed.append(i)
                continue
        u_time=time.time()-u_time
        u_time=int(u_time*1000)
        if _found==0:
            Text1.insert(END,'错误:未找到任何帧('+Path_use+'0'+_ext+' ~ '+Path_use+'35'+_ext+')\n')
            Text1.insert(END,'请选择序列的第0帧,例如 A0.jpg,且36张图片(A0~A35)必须在同一文件夹\n')
            return
        Text1.insert(END,'转换完成,耗时'+str(u_time)+'ms,共'+str(_found)+'帧\n')#在文本框开始位置插入“内容一”
        # [v2.6.5] 若各帧分辨率不一致，明确提示已自动统一（这正是以前"分辨率差一点就炸"的场景）
        if len(_sizes)>1:
            _sl=sorted(_sizes)
            Text1.insert(END,'提示:检测到 '+str(len(_sl))+' 种分辨率(如 '+str(_sl[0][0])+'x'+str(_sl[0][1])+
                         '),已全部统一为160x80;建议裁成统一尺寸以免画面被拉伸\n')
        # [v2.6.5 硬校验] 动图区容量固定 36帧×25600B=921600B=3600页。
        # 数据必须精确等于这个值，多一个字节都不烧——防止写入越过动图区溢出、覆盖其他页。
        _expect=36*160*80*2
        _actual=len(Img_data_use)
        if _actual!=_expect:
            Text1.insert(END,'错误:数据量异常 '+str(_actual)+'B(应为'+str(_expect)+'B),已取消烧录!\n')
            Text1.insert(END,'请检查帧文件是否完整(A0~A35),且单帧能被正常读取\n')
            Img_data_use=bytearray()
            return
        if _found<36:
            # [v2.6.4] 缺帧已填黑覆盖旧数据，不再残留旧动图
            Text1.insert(END,'注意:缺 '+str(len(_missed))+' 帧,已填黑覆盖(不再残留旧动图);这些帧会显示黑屏,补齐A0~A35即可\n')
        Text1.insert(END,'数据校验通过:921600B=3600页,将擦除并写满完整动图区,旧动图会被清除\n')
        Text1.insert(END,'烧录完成后如仍是旧动图,请拔插USB重新上电一次\n')
        write_path4=1
        
        
        
        
def _sync_page_ui():# [v2.2 新增] 高亮当前页按钮 + 更新状态文字（线程安全容错）
    try:
        idx = machine_model
        for i,b in enumerate(PAGE_BTNS):
            try:
                b.config(relief=("sunken" if i==idx else "raised"),
                         bg=("#c0392b" if i==idx else "SystemButtonFace"))
            except Exception:
                pass
        if PAGE_STATUS_VAR is not None:
            PAGE_STATUS_VAR.set("当前页: "+str(idx+1)+"/7  "+PAGE_NAMES[idx])
    except Exception:
        pass


def set_page(idx):# [v2.2 新增] 直接跳到指定页面(0~6)
    global machine_model,State_change
    if not isinstance(idx,int):
        return
    if idx<0: idx=0
    if idx>6: idx=6
    if idx!=machine_model:
        machine_model=idx
        State_change=1
        _sync_page_ui()


def Page_UP():#上一页
    global State_change,machine_model
    machine_model=machine_model+1
    State_change=1
    if machine_model>6:  # [v2.1.1 修复] 同步状态机翻页上限,使按钮也能翻到音乐页(第6页)
        machine_model=0
    _sync_page_ui()


def Page_Down():#下一页
    global State_change,machine_model
    machine_model=machine_model-1
    State_change=1
    if machine_model<0:
        machine_model=6  # [v2.1.1 修复] 同上,回绕到音乐页(第6页)
    _sync_page_ui()
        
def LCD_Change():#切换显示方向
    global LCD_Change_use
    LCD_Change_use=LCD_Change_use+1
    if LCD_Change_use>1:#限制切换模式
        LCD_Change_use=0

def SER_Write(Data_U0):
    global Device_State
    #print('发送数据ing');
    try:#尝试发出指令,有两种无法正确发送命令的情况：1.设备被移除,发送出错；2.设备处于MSN连接状态，对于电脑发送的指令响应迟缓
        #进行超时检测
        #u_time=time.time()
        if(False == ser.is_open):
            Device_State=0#恢复到未连接状态
        ser.write(Data_U0)
        #print(Data_U0)
        #u_time=time.time()-u_time
        #if u_time>2:
            #print('发送超时');
            #Device_State=0#恢复到未连接状态
            #ser.close()#将串口关闭，防止下次无法打开
        #else:
            #print('发送完成');
    except:#出现异常
        #print('发送异常');
        Device_State=0
        ser.close()#将串口关闭，防止下次无法打开
        
def SER_Read():
    global Device_State
    #print('接收数据ing');
    try:#尝试获取数据
        Data_U1=ser.read(ser.in_waiting)
        return Data_U1
    except:#出现异常
        #print('接收异常');
        Device_State=0
        ser.close()#将串口关闭，防止下次无法打开
        return 0


# [v2.1 修复] 带 sleep 轮询与总超时保护的 ACK 等待，替代裸 while(1) 空转。
# 官方原版用 while(1): ser.read(ser.in_waiting)，当设备尚未响应时 in_waiting=0，
# read(0) 立即返回空串，循环体不做任何等待 → CPU 100% 空转（烧录 900KB 时尤其明显），
# 且一旦设备始终不回就永久假死。这里改为短 sleep 轮询 + 超时返回，既不空转也不会卡死。
def _SER_Wait_ACK(timeout=5.0):
    global Device_State
    # [v2.4.2 关键修复] 严格对齐官方的 ser.read(ser.in_waiting) 语义：
    # 官方每写一页后 while 等 in_waiting>0，然后一次性 read(in_waiting) 读走
    # 全部响应字节。之前版本用 read(max(1,in_waiting))：in_waiting=0 时 read(1)
    # 会在 timeout=2 下阻塞 2 秒，且只读 1 字节——残留字节被下一页误当 ACK，
    # 造成逐页 ACK 错位、设备未处理完就写下一页 → 烧录数据错位 → 动图还是旧图、
    # 背景页数据错乱。这里改为只在 in_waiting>0 时 read(in_waiting) 一次读净，
    # 既保留官方时序，又用 sleep 防 CPU 空转、用总超时防假死。
    t0 = time.time()
    while True:
        try:
            n = ser.in_waiting
            if n > 0:
                recv = ser.read(n)  # 与官方一致：一次读走全部待读字节
                if recv:
                    return True
        except Exception:
            Device_State = 0
            try: ser.close()
            except Exception: pass
            return False
        if time.time() - t0 > timeout:
            print('[警告] 等待设备响应超时(%.1fs),请检查连接或设备是否繁忙' % timeout)
            return False
        time.sleep(0.002)




def Read_M_u8(add):#读取主机u8寄存器（MSC设备编码，Add）
    hex_use=bytearray()#空数组
    hex_use.append(0)#发给主机
    hex_use.append(48)#识别为SFR指令
    hex_use.append(0*32)#识别为8bit SFR读
    hex_use.append(add//256)#高地址
    hex_use.append(add%256)#低地址
    hex_use.append(0)#数值
    SER_Write(hex_use)#发出指令
    
    #等待收回信息
    while(1):
        recv = SER_Read()#.decode("byte")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            return recv[5]

def Read_M_u16(add):#读取主机u8寄存器（MSC设备编码，Add）
    hex_use=bytearray()#空数组
    hex_use.append(0)#发给主机
    hex_use.append(48)#识别为SFR指令
    hex_use.append(1*32)#识别为16bit SFR读
    hex_use.append(add%256)#地址
    hex_use.append(0)#高位数值
    hex_use.append(0)#低位数值
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        recv = SER_Read()#.decode("gbk")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            return recv[4]*256+recv[5]

def Write_M_u8(add,data_w):#读取主机u8寄存器（MSC设备编码，Add）
    hex_use=bytearray()#空数组
    hex_use.append(0)#发给主机
    hex_use.append(48)#识别为SFR指令
    hex_use.append(4*32)#识别为16bit SFR写
    hex_use.append(add//256)#高地址
    hex_use.append(add%256)#低地址
    hex_use.append(data_w%256)#数值
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            break
            #return recv[5]

def Write_M_u16(add,data_w):#读取主机u8寄存器（MSC设备编码，Add）
    hex_use=bytearray()#空数组
    hex_use.append(0)#发给主机
    hex_use.append(48)#识别为SFR指令
    hex_use.append(1*32)#识别为16bit SFR写
    hex_use.append(add%256)#地址
    hex_use.append(data_w//256)#高位数值
    hex_use.append(data_w%256)#低位数值
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        recv = SER_Read()#.decode("gbk")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            break

def Read_ADC_CH(ch):#读取主机ADC寄存器数值（ADC通道）
    hex_use=bytearray()#空数组
    hex_use.append(8)#读取ADC
    hex_use.append(ch)#通道
    hex_use.append(0)
    hex_use.append(0)
    hex_use.append(0)
    hex_use.append(0)
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        recv = SER_Read()#.decode("gbk")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            return recv[4]*256+recv[5]
            
def Read_M_SFR_Data(add):#从u8区域获取SFR描述
    SFR_data=bytearray()#空数组
    for i in range(0,256):#以128字节为单位进行解析编码
        SFR_data.append(Read_M_u8(add+i))#读取编码数据
    data_type=0#根据是否为0进行类型循环统计
    data_num=0
    data_len=0
    data_use=bytearray()#空数组
    data_name=b''
    data_unit=b''
    data_family=b''
    data_data=b''
    for i in range(0,256):#以128字节为单位进行解析编码
        if(SFR_data[i]!=0 and data_type<3):
            data_use.append(SFR_data[i])#将非0数据合并到一块
        elif(data_type<3):#检测到0且未超纲
            if(len(data_use)==0):#没有接收到数据时就接收到00
                break#检测到0后收集的数据为空，判断为结束
            if(data_type==0):
                data_name=data_use#名称
                data_type=1
            elif(data_type==1):
                data_unit=data_use#单位
                data_type=2
            elif(data_type==2):
                data_family=data_use#类型
                data_type=3
                if(int(ord(data_use)//32)==0):#u8 data 2B add
                    data_len=2
                elif(int(ord(data_use)//32)==1):#u16 data 1B add
                    data_len=1
                elif(int(ord(data_use)//32)==2):#u32 data 2B add
                    data_len=2
                elif(int(ord(data_use)//32)==3):#u8 Text XB data
                    data_len=data_family[0]%32#计算数据长度
            data_use=bytearray()#空数组
            continue #进行下一次循环
        if(data_len>0  and data_type==3):#正式的有效数据
            data_use.append(SFR_data[i])#将非0数据合并到一块
            data_len=data_len-1
        if(data_len==0 and data_type==3):#将后续数据收集完整
            data_data=data_use
            data_type=0#重置类型
            My_MSN_Data.append(MSN_Data(data_name,data_unit,data_family,data_data))#对数据进行登记
            data_use=bytearray()#空数组

def Print_MSN_Data():
    num=len(My_MSN_Data)
    data_str=''
    print('MSN数据总数为：'+str(num))
    #进行数据解析
    for i in range(0,num):#将数据全部打印出来
        data_str=data_str+'序号：'+str(i)+'    名称：'+str(My_MSN_Data[i].name)+'    单位:'+str(My_MSN_Data[i].unit)
        if(ord(My_MSN_Data[i].family)//32==0):#数据类型为u8地址(16bit)
            data_str=data_str+'    类型：u8_SFR地址,长度'+str(ord(My_MSN_Data[i].family)%32)
            data_str=data_str+'    地址：'+str(int(My_MSN_Data[i].data[0])*256+int(My_MSN_Data[i].data[1]))
        elif(ord(My_MSN_Data[i].family)//32==1):#数据类型为u16地址(8bit)
            data_str=data_str+'    类型：u16_SFR地址,长度'+str(ord(My_MSN_Data[i].family)%32)
            data_str=data_str+'    地址：'+str(int(My_MSN_Data[i].data[0]))
        elif(ord(My_MSN_Data[i].family)//32==2):#数据类型为u32地址(16bit)
            data_str=data_str+'    类型：u32_SFR地址,长度：'+str(ord(My_MSN_Data[i].family)%32)
            data_str=data_str+'    地址：'+ str(int(My_MSN_Data[i].data[0])*256+int(My_MSN_Data[i].data[1]))
        elif(ord(My_MSN_Data[i].family)//32==3):#数据类型为u8字符串
            data_str=data_str+'    类型：字符串,长度'+str(ord(My_MSN_Data[i].family)%32)
            data_str=data_str+'    数据：'+str(My_MSN_Data[i].data)
        elif(ord(My_MSN_Data[i].family)//32==4):#数据类型为u8数组
            data_str=data_str+'    类型：u8数组数据,长度'+str(int(My_MSN_Data[i].family)%32)
            data_str=data_str+'    数据：'+str(My_MSN_Data[i].data)
        print(data_str)
        data_str=''

def Read_MSN_Data(name_use):#读取MSN_data中的数据
    num=len(My_MSN_Data)
    use_data=[]#创建一个空列表
    for i in range(0,num):#将数据查找一遍
        if(My_MSN_Data[i].name == name_use):
            if(ord(My_MSN_Data[i].family)//32==0):#数据类型为u8地址(16bit)
                sfr_add=int(My_MSN_Data[i].data[0])*256+int(My_MSN_Data[i].data[1])
                for n in range(0,ord(My_MSN_Data[i].family)%32):
                    use_data.append(Read_M_u8(sfr_add+n))
            elif(ord(My_MSN_Data[i].family)//32==1): #数据类型为u16地址(8bit)
                use_data=Read_M_u16(int(My_MSN_Data[i].data[0]))
            elif(ord(My_MSN_Data[i].family)//32==3): #数据类型为u8字符串
                use_data=My_MSN_Data[i].data
            elif(ord(My_MSN_Data[i].family)//32==4):#数据类型为u8数组
                use_data=My_MSN_Data[i].data
            print(str(My_MSN_Data[i].name)+'='+str(use_data))
            return use_data
    if name_use!=0:
        print('"'+str(name_use)+'"'+'不存在,请检查名称是否正确')
    return 0

def Write_MSN_Data(name_use,data_w):#在MSN_data写入数据
    num=len(My_MSN_Data)
    for i in range(0,num):#将数据查找一遍
        if(My_MSN_Data[i].name == name_use):
            if(int(My_MSN_Data[i].family)//32==0):#数据类型为u8地址(16bit)
                Write_M_u8(int(My_MSN_Data[i].data[0])*256+int(My_MSN_Data[i].data[1]),data_w)
                print('"'+str(name_use)+'"'+'写入'+str(data_w)+'完成')
                return 0
            elif(int(My_MSN_Data[i].family)//32==1): #数据类型为u16地址(8bit)
                Write_M_u16(int(My_MSN_Data[i].data[0]),data_w)
                print('"'+str(name_use)+'"'+'写入'+str(data_w)+'完成')
                return 0
    print('"'+str(name_use)+'"'+'不存在,请检查名称是否正确')

def Write_Flash_Page(Page_add,data_w,Page_num):#往Flash指定页写入256B数据
    #先把数据传输完成
    hex_use=bytearray()#空数组
    for i in range(0,64):#256字节数据分为64个指令
        hex_use.append(4)#多次写入Flash
        hex_use.append(i)#低位地址
        hex_use.append(data_w[i*4+0])#Data0
        hex_use.append(data_w[i*4+1])#Data1
        hex_use.append(data_w[i*4+2])#Data2
        hex_use.append(data_w[i*4+3])#Data3
        SER_Write(hex_use)#发出指令
    hex_use=bytearray()#空数组
    hex_use.append(3)#对Flash操作
    hex_use.append(1)#写Flash
    hex_use.append(Page_add//(65536))#Data0
    hex_use.append((Page_add%65536)//256)#Data1
    hex_use.append((Page_add%65536)%256)#Data2
    hex_use.append(Page_num%256)#Data3
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            break

def Write_Flash_Page_fast(Page_add,data_w,Page_num):#未经过擦除，直接往Flash指定页写入256B数据
    #先把数据传输完成
    hex_use=b''
    for i in range(0,64):#256字节数据分为64个指令
        hex_use=hex_use+int(4).to_bytes(1,byteorder="little")#多次写入Flash
        hex_use=hex_use+int(i).to_bytes(1,byteorder="little")#低位地址
        hex_use=hex_use+data_w[i*4+0].to_bytes(1,byteorder="little")#Data0
        hex_use=hex_use+data_w[i*4+1].to_bytes(1,byteorder="little")#Data1
        hex_use=hex_use+data_w[i*4+2].to_bytes(1,byteorder="little")#Data2
        hex_use=hex_use+data_w[i*4+3].to_bytes(1,byteorder="little")#Data3
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#对Flash操作
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#经过擦除，写Flash
    hex_use=hex_use+int(Page_add//(256*256)).to_bytes(1,byteorder="little")#Data0
    hex_use=hex_use+int((Page_add%65536)//256).to_bytes(1,byteorder="little")#Data1
    hex_use=hex_use+int((Page_add%65536)%256).to_bytes(1,byteorder="little")#Data2
    hex_use=hex_use+int(Page_num).to_bytes(1,byteorder="little")#Data3
    SER_Write(hex_use)#发出指令
    #等待收回信息 [v2.1 修复]带超时保护的等待,避免空转假死
    _SER_Wait_ACK(5.0)

def Erase_Flash_page(add,size):#清空指定区域的内存
    hex_use=bytearray()#空数组
    hex_use.append(3)#对Flash操作
    hex_use.append(2)#清空指定区域的内存
    hex_use.append((add%65536)//256)#Data1
    hex_use.append((add%65536)%256)#Data2
    hex_use.append((size%65536)//256)#Data1
    hex_use.append((size%65536)%256)#Data2
    SER_Write(hex_use)#发出指令
    # [v2.4.2 关键修复] 擦除 3600 页(900KB)耗时较长,官方源码在此处 while(1)
    # 一直等到设备回响应为止——绝不能超时后继续执行！否则擦除未完成就写入,
    # Flash 未擦除区域只能 1->0 无法覆盖旧数据 → 烧完仍是旧动图、断电也不更新。
    # 这里给 60 秒充足超时,并明确记录;超时则停止本页写入,避免写入无效数据。
    _ok = _SER_Wait_ACK(60.0)
    if not _ok:
        print('[警告] 擦除响应超时! Flash 可能未擦净,继续写入可能失败。建议重试烧录。')
    return _ok

def Read_Flash_byte(add):#读取指定地址的数值
    hex_use=bytearray()#空数组
    hex_use.append(3)#对Flash操作
    hex_use.append(0)#读Flash
    hex_use.append(add//(256*256))#Data0
    hex_use.append((add%65536)//256)#Data1
    hex_use.append((add%65536)%256)#Data2
    hex_use.append(0)#Data3
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            print(recv[5])
            return recv[5]
    
def Write_Flash_Photo_fast(Page_add,Photo_name):#往Flash里面写入Bin格式的照片
    global Text1
    filepath=Photo_name+'.bin'#合成文件名称
    try:#尝试打开bin文件
        binfile=open(filepath,'rb')#以只读方式打开
    except:#出现异常
        print('找不到“'+filepath+'”文件,请检查其位置是否位于当前目录下');
        #Text1.delete(1.0,END)#清除文本框
        Text1.insert(END,'文件路径或格式出错!\n')#在文本框开始位置插入“内容一”
        return 0
    Fsize=os.path.getsize(filepath)
    print('找到“'+filepath+'”文件,大小：'+str(Fsize)+' B');
    Text1.insert(END,'大小'+str(Fsize)+'B,烧录中...\n')#在文本框开始位置插入“内容一”
    # [v2.1 新增] 烧录进度提示：19200 波特率下每写入一页需等待设备应答,
    # 900KB 约需十几分钟,属正常现象。定期打印进度,避免误以为卡死。
    _total_pages=Fsize//256+(1 if Fsize%256 else 0)
    _est=int(_total_pages*0.18)  # 粗略预估秒数(约180ms/页)
    print('[烧录] 共 %d 页,预计约 %d 秒~%d 分钟(19200波特率较慢,请耐心等待)' % (
        _total_pages, _est, max(1,_est//60)))
    u_time=time.time()
    #进行擦除
    if(Fsize%256 !=0):
        Erase_Flash_page(Page_add,Fsize//256+1)#清空指定区域的内存
    else:
        Erase_Flash_page(Page_add,Fsize//256)#清空指定区域的内存
    print('[烧录] 擦除完成,开始写入数据...')

    for i in range(0,Fsize//256):#每次写入一个Page
        Fdata=binfile.read(256)
        Write_Flash_Page_fast(Page_add+i,Fdata,1)#(page,数据，大小)
        if (i+1)%64==0 or (i+1)==Fsize//256:  # 每64页(约16KB)报一次进度
            print('[烧录] 进度 %d/%d 页 (%d%%)' % (i+1,_total_pages,(i+1)*100//_total_pages))
    if(Fsize%256 !=0):#还存在没写完的数据
        Fdata=binfile.read(Fsize%256)#将剩下的数据读完
        for i in range(Fsize%256,256):
            Fdata=Fdata+int(255).to_bytes(1,byteorder="little")#不足位置补充0xFF
        Write_Flash_Page_fast(Page_add+Fsize//256,Fdata,1)#(page,数据，大小)
    u_time=time.time()-u_time
    print(filepath+' 烧写完成,耗时'+str(u_time)+'秒')
    Text1.insert(END,'烧写完成,耗时'+str(int(u_time*1000))+'ms\n')#在文本框开始位置插入“内容一”
    
    
    
def Write_Flash_hex_fast(Page_add,img_use,force_pages=0):#往Flash里面写入hex数据
    # [v2.6.4] force_pages>0 时强制擦除指定页数（动图区用 3600 页），
    # 保证整个动图区旧数据被清空，避免只写部分帧时残留旧动图。
    Fsize=len(img_use)
    Text1.insert(END,'大小'+str(Fsize)+'B,烧录中...\n')#在文本框开始位置插入“内容一”
    # [v2.1 新增] 烧录进度提示(19200波特率较慢,900KB约十几分钟属正常)
    _total_pages=Fsize//256+(1 if Fsize%256 else 0)
    _est=int(_total_pages*0.18)
    print('[烧录] 共 %d 页,预计约 %d 秒~%d 分钟(19200波特率较慢,请耐心等待)' % (
        _total_pages, _est, max(1,_est//60)))
    u_time=time.time()
    #进行擦除
    _erase_n = force_pages if force_pages>0 else (Fsize//256+(1 if Fsize%256 else 0))
    if force_pages>0:
        print('[烧录] 强制擦除 %d 页(清空整块动图区,防止旧帧残留)...' % force_pages)
    Erase_Flash_page(Page_add,_erase_n)#清空指定区域的内存
    print('[烧录] 擦除完成,开始写入数据...')
    for i in range(0,Fsize//256):#每次写入一个Page
        Fdata=img_use[:256]#取前256字节
        img_use=img_use[256:]#取剩余字节
        Write_Flash_Page_fast(Page_add+i,Fdata,1)#(page,数据，大小)
        if (i+1)%64==0 or (i+1)==Fsize//256:  # 每64页报一次进度
            print('[烧录] 进度 %d/%d 页 (%d%%)' % (i+1,_total_pages,(i+1)*100//_total_pages))
    if(Fsize%256 !=0):#还存在没写完的数据
        Fdata=img_use#将剩下的数据读完
        for i in range(Fsize%256,256):
            Fdata=Fdata+int(255).to_bytes(1,byteorder="little")#不足位置补充0xFF
        Write_Flash_Page_fast(Page_add+Fsize//256,Fdata,1)#(page,数据，大小)
    u_time=time.time()-u_time
    Text1.insert(END,'烧写完成,耗时'+str(int(u_time*1000))+'ms\n')#在文本框开始位置插入“内容一”
    
    
    
    
def Write_Flash_ZK(Page_add,ZK_name):#往Flash里面写入Bin格式的字库
    filepath=ZK_name+'.bin'#合成文件名称
    try:#尝试打开bin文件
        binfile=open(filepath,'rb')#以只读方式打开
    except:#出现异常
        print('找不到“'+filepath+'”文件,请检查其位置是否位于当前目录下');
        return 0
    Fsize=os.path.getsize(filepath)-6#字库文件的最后六个字节不是点阵信息
    print('找到“'+filepath+'”文件,大小：'+str(Fsize)+' B');
    for i in range(0,Fsize//256):#每次写入一个Page
        Fdata=binfile.read(256)
        Write_Flash_Page(Page_add+i,Fdata,1)#(page,数据，大小)
    if(Fsize%256 !=0):#还存在没写完的数据
        Fdata=binfile.read(Fsize%256)#将剩下的数据读完
        for i in range(Fsize%256,256):
            Fdata=Fdata+int(255).to_bytes(1,byteorder="little")#不足位置补充0xFF
        Write_Flash_Page(Page_add+Fsize//256,Fdata,1)#(page,数据，大小)
    print(filepath+' 烧写完成')

def LCD_Set_XY(LCD_D0,LCD_D1):#设置起始位置
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")#设置起始位置
    hex_use=hex_use+int(LCD_D0//256).to_bytes(1,byteorder="little")#Data0
    hex_use=hex_use+int(LCD_D0%256).to_bytes(1,byteorder="little")#Data1
    hex_use=hex_use+int(LCD_D1//256).to_bytes(1,byteorder="little")#Data2
    hex_use=hex_use+int(LCD_D1%256).to_bytes(1,byteorder="little")#Data3
    SER_Write(hex_use)#发出指令

def LCD_Set_Size(LCD_D0,LCD_D1):#设置大小
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(1).to_bytes(1,byteorder="little")#设置大小
    hex_use=hex_use+int(LCD_D0//256).to_bytes(1,byteorder="little")#Data0
    hex_use=hex_use+int(LCD_D0%256).to_bytes(1,byteorder="little")#Data1
    hex_use=hex_use+int(LCD_D1//256).to_bytes(1,byteorder="little")#Data2
    hex_use=hex_use+int(LCD_D1%256).to_bytes(1,byteorder="little")#Data3
    SER_Write(hex_use)#发出指令
    
def LCD_Set_Color(LCD_D0,LCD_D1):#设置颜色（FC,BC）
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(2).to_bytes(1,byteorder="little")#设置颜色
    hex_use=hex_use+int(LCD_D0//256).to_bytes(1,byteorder="little")#Data0
    hex_use=hex_use+int(LCD_D0%256).to_bytes(1,byteorder="little")#Data1
    hex_use=hex_use+int(LCD_D1//256).to_bytes(1,byteorder="little")#Data2
    hex_use=hex_use+int(LCD_D1%256).to_bytes(1,byteorder="little")#Data3
    SER_Write(hex_use)#发出指令
    
def LCD_Photo(LCD_X,LCD_Y,LCD_X_Size,LCD_Y_Size,Page_Add):#
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Size(LCD_X_Size,LCD_Y_Size)
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")#显示彩色图片
    hex_use=hex_use+int(Page_Add//256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Page_Add%256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.001)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break

def LCD_ADD(LCD_X,LCD_Y,LCD_X_Size,LCD_Y_Size):#
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Size(LCD_X_Size,LCD_Y_Size)
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(7).to_bytes(1,byteorder="little")#载入地址
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.001)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break

def LCD_State(LCD_S):#
    global Device_State
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(10).to_bytes(1,byteorder="little")#载入地址
    hex_use=hex_use+int(LCD_S).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.001)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break
            
            
            
def LCD_DATA(data_w,size):#往LCD写入指定大小的数据
    #先把数据传输完成
    hex_use=b''
    for i in range(0,64):#256字节数据分为64个指令
        hex_use=hex_use+int(4).to_bytes(1,byteorder="little")#多次写入Flash
        hex_use=hex_use+int(i).to_bytes(1,byteorder="little")#低位地址
        hex_use=hex_use+data_w[i*4+0].to_bytes(1,byteorder="little")#Data0
        hex_use=hex_use+data_w[i*4+1].to_bytes(1,byteorder="little")#Data1
        hex_use=hex_use+data_w[i*4+2].to_bytes(1,byteorder="little")#Data2
        hex_use=hex_use+data_w[i*4+3].to_bytes(1,byteorder="little")#Data3
    hex_use=hex_use+int(2).to_bytes(1,byteorder="little")#对Flash操作
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#经过擦除，写Flash
    hex_use=hex_use+int(8).to_bytes(1,byteorder="little")#Data0
    hex_use=hex_use+int(size//256).to_bytes(1,byteorder="little")#Data1
    hex_use=hex_use+int(size%256).to_bytes(1,byteorder="little")#Data2
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")#Data3
    SER_Write(hex_use)#发出指令
   
def Write_LCD_Photo_fast(x_star,y_star,x_size,y_size,Photo_name):#往Flash里面写入Bin格式的照片
    filepath=Photo_name+'.bin'#合成文件名称
    try:#尝试打开bin文件
        binfile=open(filepath,'rb')#以只读方式打开
    except:#出现异常
        print('找不到“'+filepath+'”文件,请检查其位置是否位于当前目录下');
        return 0
    Fsize=os.path.getsize(filepath)
    print('找到“'+filepath+'”文件,大小：'+str(Fsize)+' B');
    u_time=time.time()
    #进行地址写入
    LCD_ADD(x_star,y_star,x_size,y_size)
    for i in range(0,Fsize//256):#每次写入一个Page
        Fdata=binfile.read(256)
        LCD_DATA(Fdata,256)#(page,数据，大小)
    if(Fsize%256 !=0):#还存在没写完的数据
        Fdata=binfile.read(Fsize%256)#将剩下的数据读完
        for i in range(Fsize%256,256):
            Fdata=Fdata+int(255).to_bytes(1,byteorder="little")#不足位置补充0xFF
        LCD_DATA(Fdata,Fsize%256)#(page,数据，大小)
    u_time=time.time()-u_time
    print(filepath+' 显示完成,耗时'+str(u_time)+'秒')

def Write_LCD_Photo_fast1(x_star,y_star,x_size,y_size,Photo_name):#往Flash里面写入Bin格式的照片
    filepath=Photo_name+'.bin'#合成文件名称
    try:#尝试打开bin文件
        binfile=open(filepath,'rb')#以只读方式打开
    except:#出现异常
        print('找不到“'+filepath+'”文件,请检查其位置是否位于当前目录下');
        return 0
    Fsize=os.path.getsize(filepath)
    print('找到“'+filepath+'”文件,大小：'+str(Fsize)+' B');
    u_time=time.time()
    #进行地址写入
    LCD_ADD(x_star,y_star,x_size,y_size)
    hex_use=bytearray()#空数组
    for j in range(0,Fsize//256):#每次写入一个Page
        data_w=binfile.read(256)
        #先把数据格式转换好
        for i in range(0,64):#256字节数据分为64个指令
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i*4+0])
            hex_use.append(data_w[i*4+1])
            hex_use.append(data_w[i*4+2])
            hex_use.append(data_w[i*4+3])
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(1)
        hex_use.append(0)
        hex_use.append(0)
    if(Fsize%256 !=0):#还存在没写完的数据
        data_w=binfile.read(Fsize%256)#将剩下的数据读完
        for i in range(Fsize%256,256):
            data_w=data_w+int(255).to_bytes(1,byteorder="little")#不足位置补充0xFF
        for i in range(0,64):#256字节数据分为64个指令
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i*4+0])
            hex_use.append(data_w[i*4+1])
            hex_use.append(data_w[i*4+2])
            hex_use.append(data_w[i*4+3])
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(0)
        hex_use.append(Fsize%256)
        hex_use.append(0)  
    hex_use.append(2)
    hex_use.append(3)
    hex_use.append(9)
    hex_use.append(0)
    hex_use.append(0)
    hex_use.append(0)
    SER_Write(hex_use)#发出指令
    u_time=time.time()-u_time
    print(filepath+' 显示完成,耗时'+str(u_time)+'秒')
    

def Write_LCD_Screen_fast(x_star,y_star,x_size,y_size,Photo_data):#往Flash里面写入Bin格式的照片
    LCD_ADD(x_star,y_star,x_size,y_size)
    Photo_data_use=Photo_data
    hex_use=bytearray()#空数组
    for j in range(0,x_size*y_size*2//256):#每次写入一个Page
        data_w=Photo_data_use[:256]
        Photo_data_use=Photo_data_use[256:]
        cmp_use=[]#空数组,
        for i in range(0,64):#256字节数据分为64个指令
            cmp_use.append(data_w[i*4+0]*256*256*256+data_w[i*4+1]*256*256+data_w[i*4+2]*256+data_w[i*4+3])
        result=max(set(cmp_use),key=cmp_use.count)#统计出现最多的数据
        hex_use.append(2)
        hex_use.append(4)
        color_ram=result
        hex_use.append(color_ram//(256*256*256))
        color_ram=color_ram%(256*256*256)
        hex_use.append(color_ram//(256*256))
        color_ram=color_ram%(256*256)
        hex_use.append(color_ram//256)
        hex_use.append(color_ram%256)
        #先把数据格式转换好
        for i in range(0,64):#256字节数据分为64个指令
            if((data_w[i*4+0]*256*256*256+data_w[i*4+1]*256*256+data_w[i*4+2]*256+data_w[i*4+3])!=result):#
                hex_use.append(4)
                hex_use.append(i)
                hex_use.append(data_w[i*4+0])
                hex_use.append(data_w[i*4+1])
                hex_use.append(data_w[i*4+2])
                hex_use.append(data_w[i*4+3])
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(1)
        hex_use.append(0)
        hex_use.append(0)
    if(x_size*y_size*2%256 !=0):#还存在没写完的数据
        data_w=Photo_data_use#将剩下的数据读完
        for i in range(x_size*y_size*2%256,256):
            data_w.append(0xff)#不足位置补充0xFF
        for i in range(0,64):#256字节数据分为64个指令
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i*4+0])
            hex_use.append(data_w[i*4+1])
            hex_use.append(data_w[i*4+2])
            hex_use.append(data_w[i*4+3])
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(0)
        hex_use.append(x_size*y_size*2%256)
        hex_use.append(0)
    SER_Write(hex_use)#发出指令
    
#对发送的数据进行编码分析,缩短数据指令
def Write_LCD_Screen_fast1(x_star,y_star,x_size,y_size,Photo_data):#往Flash里面写入Bin格式的照片
    LCD_ADD(x_star,y_star,x_size,y_size)
    Photo_data_use=Photo_data
    hex_use=bytearray()#空数组
    for j in range(0,x_size*y_size*2//256):#每次写入一个Page
        data_w=Photo_data_use[:256]
        Photo_data_use=Photo_data_use[256:]
        #先把数据格式转换好
        for i in range(0,64):#256字节数据分为64个指令
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i*4+0])
            hex_use.append(data_w[i*4+1])
            hex_use.append(data_w[i*4+2])
            hex_use.append(data_w[i*4+3])
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(1)
        hex_use.append(0)
        hex_use.append(0)
    if(x_size*y_size*2%256 !=0):#还存在没写完的数据
        data_w=Photo_data_use#将剩下的数据读完
        for i in range(x_size*y_size*2%256,256):
            data_w.append(0xff)#不足位置补充0xFF
        for i in range(0,64):#256字节数据分为64个指令
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i*4+0])
            hex_use.append(data_w[i*4+1])
            hex_use.append(data_w[i*4+2])
            hex_use.append(data_w[i*4+3])
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(0)
        hex_use.append(x_size*y_size*2%256)
        hex_use.append(0)
    #等待传输完成
    hex_use.append(2)
    hex_use.append(3)
    hex_use.append(9)
    hex_use.append(0)
    hex_use.append(0)
    hex_use.append(0)
    SER_Write(hex_use)#发出指令
    
def LCD_Photo_wb(LCD_X,LCD_Y,LCD_X_Size,LCD_Y_Size,Page_Add,LCD_FC,LCD_BC):#
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Size(LCD_X_Size,LCD_Y_Size)
    LCD_Set_Color(LCD_FC,LCD_BC)
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(1).to_bytes(1,byteorder="little")#显示单色图片
    hex_use=hex_use+int(Page_Add//256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Page_Add%256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.001)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):#对于回传的数据需要进行校验，确保设备状态能够被准确识别到
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break

def LCD_ASCII_32X64(LCD_X,LCD_Y,Txt,LCD_FC,LCD_BC,Num_Page):#
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Color(LCD_FC,LCD_BC)
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(2).to_bytes(1,byteorder="little")#显示ASCII
    hex_use=hex_use+int(ord(Txt)).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Num_Page//256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Num_Page%256).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.001)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break
            
            

def LCD_GB2312_16X16(LCD_X,LCD_Y,Txt,LCD_FC,LCD_BC):#
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Color(LCD_FC,LCD_BC)
    Txt_Data=Txt.encode('gb2312')
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#显示彩色图片
    hex_use=hex_use+int(Txt_Data[0]).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Txt_Data[1]).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.001)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break

def LCD_Photo_wb_MIX(LCD_X,LCD_Y,LCD_X_Size,LCD_Y_Size,Page_Add,LCD_FC,BG_Page):#
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Size(LCD_X_Size,LCD_Y_Size)
    LCD_Set_Color(LCD_FC,BG_Page)
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(4).to_bytes(1,byteorder="little")#显示单色图片
    hex_use=hex_use+int(Page_Add//256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Page_Add%256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.001)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break

def LCD_ASCII_32X64_MIX(LCD_X,LCD_Y,Txt,LCD_FC,BG_Page,Num_Page):#
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Color(LCD_FC,BG_Page)
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(5).to_bytes(1,byteorder="little")#显示ASCII
    hex_use=hex_use+int(ord(Txt)).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Num_Page//256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Num_Page%256).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        #time.sleep(0.5)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break

def LCD_GB2312_16X16_MIX(LCD_X,LCD_Y,Txt,LCD_FC,BG_Page):#
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Color(LCD_FC,BG_Page)
    Txt_Data=Txt.encode('gb2312')
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(6).to_bytes(1,byteorder="little")#显示彩色图片
    hex_use=hex_use+int(Txt_Data[0]).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(Txt_Data[1]).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.2)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break

def LCD_Color_set(LCD_X,LCD_Y,LCD_X_Size,LCD_Y_Size,F_Color):#对指定区域进行颜色填充
    global Device_State
    LCD_Set_XY(LCD_X,LCD_Y)
    LCD_Set_Size(LCD_X_Size,LCD_Y_Size)
    hex_use=int(2).to_bytes(1,byteorder="little")#对LCD多次写入
    hex_use=hex_use+int(3).to_bytes(1,byteorder="little")#设置指令
    hex_use=hex_use+int(11).to_bytes(1,byteorder="little")#显示彩色图片
    hex_use=hex_use+int(F_Color//256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(F_Color%256).to_bytes(1,byteorder="little")
    hex_use=hex_use+int(0).to_bytes(1,byteorder="little")
    SER_Write(hex_use)#发出指令
    #等待收回信息
    while(1):
        time.sleep(0.001)
        recv = SER_Read()#.decode("UTF-8")#获取串口数据
        if(recv==0):
            return 0
        elif(len(recv)!=0):
            if((recv[0]!=hex_use[0]) or (recv[1]!=hex_use[1])):
                Device_State=0#接收出错
            break
def TIM1():#接收数据
    global timer1,time_out
    if _APP_EXITING[0]:  # [v2.4] 退出时不再续接Timer，切断定时器链
        return
    time_out=1
    timer1=threading.Timer(0.2,TIM1)#创建定时器,延时为1秒
    timer1.daemon=True  # [v2.4] 守护定时器，不阻塞进程退出
    timer1.start()












def show_gif():#显示GIF动图
    global State_change,gif_num
    if(State_change==1):
        State_change=0
        gif_num=0
    if(State_change==0):
        LCD_Photo(0,0,160,80,gif_num*100)
        gif_num=gif_num+1
        if(gif_num>35):
            gif_num=0
    
    time.sleep(0.05)
    #LCD_Color_set(40,0,80,80,RED)

def show_PC_state(FC,BC):#显示PC状态
    global State_change
    photo_add=4038
    num_add=4026
    if(State_change==1):
        State_change=0
        LCD_Photo_wb(0,0,160,80,photo_add,FC,BC)#放置背景
    if(State_change==0):
        CPU=int(psutil.cpu_percent(interval=0.5))
        mem=psutil.virtual_memory()
        RAM=int(mem.percent)
        
        battery = psutil.sensors_battery()
        if battery!=None :
            BAT=int(battery.percent)
        else:
            BAT=100
        FRQ=int(psutil.disk_usage('/').used*100/psutil.disk_usage('/').total)
        if(CPU>=100):
            LCD_Photo_wb(24,0,8,33,10+num_add,FC,BC)
            CPU=CPU%100
        else:
            LCD_Photo_wb(24,0,8,33,11+num_add,FC,BC)
        LCD_Photo_wb(32,0,24,33,(CPU//10)+num_add,FC,BC)
        LCD_Photo_wb(56,0,24,33,(CPU%10)+num_add,FC,BC)
        if(RAM>=100):
            LCD_Photo_wb(104,0,8,33,10+num_add,FC,BC)
            RAM=RAM%100
        else:
            LCD_Photo_wb(104,0,8,33,11+num_add,FC,BC)
        LCD_Photo_wb(112,0,24,33,(RAM//10)+num_add,FC,BC)
        LCD_Photo_wb(136,0,24,33,(RAM%10)+num_add,FC,BC)
        if(BAT>=100):
            LCD_Photo_wb(104,47,8,33,10+num_add,FC,BC)
            BAT=BAT%100
        else:
            LCD_Photo_wb(104,47,8,33,11+num_add,FC,BC)
        LCD_Photo_wb(112,47,24,33,(BAT//10)+num_add,FC,BC)
        LCD_Photo_wb(136,47,24,33,(BAT%10)+num_add,FC,BC)
        
        if(FRQ>=100):
            LCD_Photo_wb(24,47,8,33,10+num_add,FC,BC)
            FRQ=FRQ%100
        else:
            LCD_Photo_wb(24,47,8,33,11+num_add,FC,BC)
        LCD_Photo_wb(32,47,24,33,(FRQ//10)+num_add,FC,BC)
        LCD_Photo_wb(56,47,24,33,(FRQ%10)+num_add,FC,BC)
    
def show_Photo1():#显示照片
    global State_change
    FC=BLUE
    BC=BLACK
    if(State_change==1):
        State_change=0
        LCD_Photo(0,0,160,80,_addr_photo())#放置背景 [v2.5]相册页地址(可互换)
    if(State_change==0):
        time.sleep(0.2)
    
def show_PC_time():
    global State_change
    FC=YELLOW
    photo_add=_addr_clock()  # [v2.5]时钟页背景地址(可互换)
    num_add=3651
    if(State_change==1):
        State_change=0
        LCD_Photo(0,0,160,80,photo_add)#放置背景
        #while(1):
        #    time.sleep(1)
        LCD_ASCII_32X64_MIX(56+8,8,':',FC,photo_add,num_add)
        #LCD_ASCII_32X64_MIX(136+8,32,':',FC,photo_add,num_add)
    if(State_change==0):
        time_h=int(datetime.now().hour)
        time_m=int(datetime.now().minute)
        time_S=int(datetime.now().second)
        LCD_ASCII_32X64_MIX(0+8,8,chr((time_h//10)+48),FC,photo_add,num_add)
        LCD_ASCII_32X64_MIX(32+8,8,chr((time_h%10)+48),FC,photo_add,num_add)
        LCD_ASCII_32X64_MIX(80+8,8,chr((time_m//10)+48),FC,photo_add,num_add)
        LCD_ASCII_32X64_MIX(112+8,8,chr((time_m%10)+48),FC,photo_add,num_add)
        #LCD_ASCII_32X64_MIX(160+8,8,chr((time_S//10)+48),FC,photo_add,num_add)
        #LCD_ASCII_32X64_MIX(192+8,8,chr((time_S%10)+48),FC,photo_add,num_add)
        time.sleep(0.2)
        
def Screen_Date_Process(Photo_data):#对数据进行转换处理
    Photo_data_use=Photo_data
    hex_use=bytearray()#空数组
    for j in range(0,size_USE_X1*size_USE_Y1//128):#每次写入一个Page
        data_w=Photo_data_use[:128]
        Photo_data_use=Photo_data_use[128:]
        cmp_use=[]#空数组,
        for i in range(0,64):#256字节数据分为64个指令
            cmp_use.append(data_w[i*2+0]*65536+data_w[i*2+1])
        result=max(set(cmp_use),key=cmp_use.count)#统计出现最多的数据
        hex_use.append(2)
        hex_use.append(4)
        color_ram=result
        hex_use.append(color_ram>>24)
        color_ram=color_ram%16777216
        hex_use.append(color_ram>>16)
        color_ram=color_ram%65536
        hex_use.append(color_ram>>8)
        hex_use.append(color_ram%256)
        #先把数据格式转换好
        for i in range(0,64):#256字节数据分为64个指令
            if((data_w[i*2+0]*65536+data_w[i*2+1])!=result):
                hex_use.append(4)
                hex_use.append(i)
                hex_use.append(data_w[i*2+0]>>8)
                hex_use.append(data_w[i*2+0]%256)
                hex_use.append(data_w[i*2+1]>>8)
                hex_use.append(data_w[i*2+1]%256)
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(1)
        hex_use.append(0)
        hex_use.append(0)
    if(size_USE_X1*size_USE_Y1*2%256 !=0):#还存在没写完的数据
        data_w=Photo_data_use#将剩下的数据读完
        for i in range(size_USE_X1*size_USE_Y1*2%256,256):
            data_w.append(0xffff)#不足位置补充0xFFFF
        for i in range(0,64):#256字节数据分为64个指令
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i*2+0]>>8)
            hex_use.append(data_w[i*2+0]%256)
            hex_use.append(data_w[i*2+1]>>8)
            hex_use.append(data_w[i*2+1]%256)
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(0)
        hex_use.append(size_USE_X1*size_USE_Y1*2%256)
        hex_use.append(0)
    return hex_use

#创建两个数据缓存区，防止冲突
def Screen_Date_get():#创建专门的函数来获取屏幕图像和处理转换数据
    global G_screnn0_OK,G_screnn1_OK,G_screnn0,G_screnn1,size_USE_X1,size_USE_Y1
    print("截图线程创建成功")
    size_PC=pyautogui.size()
    size_mode=0
    if(size_mode==0):#横向充满
        if(size_PC.width>=size_PC.height*2):#极宽屏
            size_USE_X1=160
            size_USE_Y1=160*size_PC.height//size_PC.width
        else:
            size_USE_X1=160
            size_USE_Y1=80
    elif(size_mode==1):#纵向充满
        if(size_PC.height*2>=size_PC.width):
            size_USE_X1=80*size_PC.width//size_PC.height
            size_USE_Y1=80
        else:
            size_USE_X1=160
            size_USE_Y1=80
    elif(size_mode==2):#拉伸充满
        size_USE_X1=160
        size_USE_Y1=80
    while(1):
        if(G_screnn0_OK==0 or G_screnn1_OK==0):
            u_time1=time.time()
            hex_16RGB=[]#bytearray()
            im=pyautogui.screenshot()#截屏需要110ms太慢了#截屏约45ms，裁剪约18ms，格式转换24ms，
            if(size_mode==0):#横向充满
                if(size_PC.width>=size_PC.height*2):
                    im1=im.resize((size_USE_X1,size_USE_Y1))#进行缩放
                else:
                    im1=im.resize((160,160*size_PC.height//size_PC.width))#进行缩放                
                    im1=im1.crop((0,(160*size_PC.height//size_PC.width-80)//2,160,(160*size_PC.height//size_PC.width-80)//2+80))#进行中心裁剪#进行中心裁剪
            elif(size_mode==1):#纵向充满
                if(size_PC.height*2>=size_PC.width):
                    im1=im.resize((size_USE_X1,size_USE_Y1))#进行缩放
                else:
                    im1=im.resize((80*size_PC.width//size_PC.height,80))#进行缩放      
                    im1=im1.crop(((80*size_PC.width//size_PC.height-160)//2,0,(80*size_PC.width//size_PC.height-160)//2+160,80))#进行中心裁剪
            elif(size_mode==2):#拉伸充满
                im1=im.resize((size_USE_X1,size_USE_Y1))#进行缩放
            im2=im1.load()#直接将内存的数组加载出来处理
            
            
            
            
            for y in range(0,size_USE_Y1):
                for x in range(0,size_USE_X1):
                    hex_16RGB.append(((im2[x,y][0]>>3)<<11)|((im2[x,y][1]>>2)<<5)|(im2[x,y][2]>>3))#先直接添加16bit数组
                    #hex_16RGB.append(Color_16bit>>8)
                    #hex_16RGB.append(Color_16bit%256)
                    #hex_16RGB.append((im2[x,y][0]>>3)*8+im2[x,y][1]//32)
                    #hex_16RGB.append(((im2[x,y][1]%32)//4)*32+im2[x,y][2]//8)
            
            if(G_screnn0_OK==0):
                G_screnn0=Screen_Date_Process(hex_16RGB)
                G_screnn0_OK=1
            elif(G_screnn1_OK==0):
                G_screnn1=Screen_Date_Process(hex_16RGB)
                G_screnn1_OK=1
            u_time1=time.time()-u_time1
            print("截屏耗时"+str(u_time1))
        time.sleep(0.001)

def show_PC_Screen():#显示照片
    global State_change,Screen_Error,Device_State,Thread1
    global G_screnn0_OK,G_screnn1_OK,G_screnn0,G_screnn1,size_USE_X1,size_USE_Y1
    if(State_change==1):
        State_change=0
        Screen_Error=0
        LCD_ADD((160-size_USE_X1)//2,(80-size_USE_Y1)//2,size_USE_X1,size_USE_Y1)
    if(State_change==0):
        
        if(G_screnn0_OK==1 or G_screnn1_OK==1):
            #print("传输画面ing")
            u_time=time.time()
            if(G_screnn0_OK==1):
                #LCD_ADD((240-size_USE_X1)//2,(240-size_USE_Y1)//2,size_USE_X1,size_USE_Y1)
                SER_Write(G_screnn0)
                G_screnn0_OK=0
            elif(G_screnn1_OK==1):
                #LCD_ADD((240-size_USE_X1)//2,(240-size_USE_Y1)//2,size_USE_X1,size_USE_Y1)
                SER_Write(G_screnn1)
                G_screnn1_OK=0
            u_time=time.time()-u_time
            #print("传输耗时"+str(u_time))
            Screen_Error=0
        else:
            Screen_Error=Screen_Error+1
            if Screen_Error>1000 :
                Device_State=0
                try:#尝试建立屏幕截屏线程
                    Thread1.stop()
                except:
                    print("警告,无法关闭截图线程")
                try:#尝试建立屏幕截屏线程
                    Thread1.start()
                except:
                    print("警告,无法创建截图线程")
            #print("无传输画面")
        time.sleep(0.001)

APP_ROOT = None  # 主窗口全局引用，供托盘回调使用
LOG_LAST_SEQ = [0]  # 日志页已显示到的序号


def _ask_close_action():
    """首次关闭时询问：最小化到任务栏 / 隐藏到托盘 / 退出。返回选择值。"""
    choice = [None]
    dlg = tk.Toplevel(APP_ROOT)
    dlg.title("关闭方式")
    dlg.resizable(False, False)
    dlg.transient(APP_ROOT)
    try:
        dlg.grab_set()
    except Exception:
        pass
    tk.Label(dlg, text="关闭主窗口时要怎么做？", font=("Microsoft YaHei", 11)).pack(padx=20, pady=(18, 6))
    tk.Label(dlg, text="（你的选择会被记住，之后直接照做；可在「设置」页更改）",
             font=("Microsoft YaHei", 8), fg="gray").pack(padx=20, pady=(0, 12))

    def pick(value):
        choice[0] = value
        dlg.destroy()

    tk.Button(dlg, text="最小化到任务栏", width=20,
              command=lambda: pick("taskbar")).pack(padx=20, pady=4)
    tk.Button(dlg, text="隐藏到系统托盘（后台继续运行）", width=28,
              command=lambda: pick("tray")).pack(padx=20, pady=4)
    tk.Button(dlg, text="直接退出程序", width=20,
              command=lambda: pick("quit")).pack(padx=20, pady=4)
    dlg.protocol("WM_DELETE_WINDOW", lambda: pick("tray"))
    try:
        dlg.wait_window()
    except Exception:
        pass
    return choice[0]


def _on_window_close():
    """窗口关闭协议：按配置决定最小化 / 隐藏托盘 / 退出；首次询问并记住。"""
    global SETTINGS
    action = SETTINGS.get("close_action", "ask")
    if action == "ask":
        answer = _ask_close_action()
        if answer is None:
            return
        action = answer
        SETTINGS["close_action"] = "taskbar" if action == "taskbar" else action
        save_settings()
        print("[设置] 关闭方式已记住:", action)
    if action == "quit":
        _do_quit()
    elif action == "tray":
        APP_ROOT.withdraw()
        print("[提示] 已隐藏到系统托盘，双击托盘图标可恢复窗口")
    else:  # taskbar / 默认最小化
        APP_ROOT.iconify()


def _pull_log_to_ui():
    """从日志中枢拉取新行，追加到日志标签页（在主线程经 after 调用，线程安全）。"""
    try:
        recs = LOG_HUB.since(LOG_LAST_SEQ[0])
        if recs:
            LOG_LAST_SEQ[0] = recs[-1][0]
            log_widget = globals().get("LOG_TEXT")
            if log_widget is not None:
                log_widget.configure(state="normal")
                for seq, ts, kind, line in recs:
                    tag = "err" if kind == "err" else "info"
                    log_widget.insert(END, "[%s] %s\n" % (ts, line), tag)
                # 限制日志页行数，防止无限增长（磁盘日志不受影响）
                if int(log_widget.index("end-1c").split(".")[0]) > 3000:
                    log_widget.delete("1.0", "1000.0")
                if SETTINGS.get("auto_scroll_log", True):
                    log_widget.see(END)
                log_widget.configure(state="disabled")
    except Exception:
        pass
    try:
        APP_ROOT.after(200, _pull_log_to_ui)
    except Exception:
        pass


def _mk_scroll(parent, notebook, tab_index):
    """[v2.7.0] 给标签页加垂直滚动容器，返回用于放置控件的内层 frame。
    鼠标滚轮在任一页都能滚动当前选中的页；内层宽度跟随容器，控件可 fill=x。"""
    cv = tk.Canvas(parent, highlightthickness=0, bd=0)
    sb = _ttk.Scrollbar(parent, orient="vertical", command=cv.yview)
    inner = tk.Frame(cv)
    _win = cv.create_window((0, 0), window=inner, anchor="nw")
    inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
    cv.bind("<Configure>", lambda e: cv.itemconfig(_win, width=e.width))
    cv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    cv.pack(side="left", fill="both", expand=True)

    def _wheel(e):
        try:
            if notebook.index("current") != tab_index:
                return
        except Exception:
            pass
        try:
            if getattr(e, "delta", 0):
                cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
            else:
                cv.yview_scroll(-1 if getattr(e, "num", 4) == 4 else 1, "units")
        except Exception:
            pass
    cv.bind_all("<MouseWheel>", _wheel, add="+")
    cv.bind_all("<Button-4>", _wheel, add="+")
    cv.bind_all("<Button-5>", _wheel, add="+")
    return inner


def UI_Page():#进行图像界面显示
    global Label1,root,s1,s2,s3,Label2,Label3,Label4,Label5,Label6,Text1,APP_ROOT,LOG_TEXT
    #创建主窗口
    root = tk.Tk() # 实例化主窗口
    APP_ROOT = root
    root.title("USB屏幕助手 v2.8.2")#设置标题
    size_show=pyautogui.size()
    # [v2.7.0] 音乐控制区拆到独立「音乐」标签页 + 各页可滚动，窗口恢复正常高度
    win_h = min(size_show.height - 60, Show_H + 260)
    Show_X=int(size_show.width/2)-int(Show_W/2)
    Show_Y=int(size_show.height/2)-int(win_h/2)
    root.geometry(str(Show_W)+"x"+str(win_h)+"+"+str(Show_X)+"+"+str(Show_Y))#主窗口的大小以及在显示器上的位置
    root.protocol("WM_DELETE_WINDOW", _on_window_close)

    # ===== 标签页容器 =====
    notebook = _ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=4, pady=4)
    tab_main = tk.Frame(notebook)
    tab_log = tk.Frame(notebook)
    tab_set = tk.Frame(notebook)
    tab_music = tk.Frame(notebook)  # [v2.7.0] 独立音乐设置页
    notebook.add(tab_main, text="主控")
    notebook.add(tab_log, text="日志")
    notebook.add(tab_set, text="设置")
    notebook.add(tab_music, text="音乐")
    # [v2.7.0] 设置页与音乐页内容可滚动，控件全部放内层 frame
    set_body = _mk_scroll(tab_set, notebook, 2)
    music_body = _mk_scroll(tab_music, notebook, 3)

    # ---------------- 主控页（沿用原布局，父容器改为 tab_main）----------------
    btn1=tk.Button(tab_main,text="上翻页",height=1,width=8)
    btn1.place(x=400,y=275,anchor="w")
    btn1.config(command=Page_UP)

    btn2=tk.Button(tab_main,text="下翻页",height=1,width=8)
    btn2.place(x=400,y=325,anchor="w")
    btn2.config(command=Page_Down)

    btn3=tk.Button(tab_main,text="选择时钟背景图",height=1,width=14)
    btn3.place(x=250,y=75,anchor="w")
    btn3.config(command=Get_Photo_Path1)

    btn4=tk.Button(tab_main,text="选择闪存固件",height=1,width=12)
    btn4.place(x=250,y=125,anchor="w")
    btn4.config(command=Get_Photo_Path2)

    btn5=tk.Button(tab_main,text="烧写",height=1,width=8)
    btn5.place(x=400,y=75,anchor="w")
    btn5.config(command=Writet_Photo_Path1)

    btn6=tk.Button(tab_main,text="烧写",height=1,width=8)
    btn6.place(x=400,y=125,anchor="w")
    btn6.config(command=Writet_Photo_Path2)

    btn7=tk.Button(tab_main,text="切换显示方向",height=1,width=12)
    btn7.place(x=250,y=325,anchor="w")
    btn7.config(command=LCD_Change)

    btn8=tk.Button(tab_main,text="烧写",height=1,width=8)
    btn8.place(x=400,y=175,anchor="w")
    btn8.config(command=Writet_Photo_Path3)

    btn9=tk.Button(tab_main,text="烧写",height=1,width=8)
    btn9.place(x=400,y=225,anchor="w")
    btn9.config(command=Writet_Photo_Path4)

    btn10=tk.Button(tab_main,text="选择相册图像",height=1,width=14)
    btn10.place(x=250,y=175,anchor="w")
    btn10.config(command=Get_Photo_Path3)

    btn11=tk.Button(tab_main,text="选择动图文件",height=1,width=12)
    btn11.place(x=250,y=225,anchor="w")
    btn11.config(command=Get_Photo_Path4)

    s1=Scale(tab_main, from_=0, to=31,resolution=1,troughcolor='Red',orient=HORIZONTAL)
    s1.place(x=150,y=25,anchor="w")
    s1.set(31)
    s2=Scale(tab_main, from_=0, to=63,resolution=1,troughcolor='Green',orient=HORIZONTAL)
    s2.place(x=250,y=25,anchor="w")
    s2.set(0)
    s3=Scale(tab_main, from_=0, to=31,resolution=1,troughcolor='Blue',orient=HORIZONTAL)
    s3.place(x=350,y=25,anchor="w")
    s3.set(0)

    Label1=tk.Label(tab_main,text="设备未连接",bg="Red")
    Label1.place(x=25,y=25,anchor="w")
    Label2=tk.Label(tab_main,bg="Red",width=2)
    Label2.place(x=460,y=25,anchor="w")
    Label3=tk.Label(tab_main,bg="white",width=21)
    Label3.place(x=5,y=75,anchor="w")
    Label4=tk.Label(tab_main,bg="white",width=21)
    Label4.place(x=5,y=125,anchor="w")
    Label5=tk.Label(tab_main,bg="white",width=21)
    Label5.place(x=5,y=175,anchor="w")
    Label6=tk.Label(tab_main,bg="white",width=21)
    Label6.place(x=5,y=225,anchor="w")

    Text1=tk.Text(tab_main,width=23,height=4)
    Text1.place(x=5,y=300,anchor="w")
    Text1.delete(1.0,END)

    # [v2.2 新增] 底部"直接选择页面"：7 个按钮一键跳转，当前页高亮
    global PAGE_BTNS,PAGE_STATUS_VAR
    page_frame=tk.LabelFrame(tab_main,text="直接选择页面",font=("Microsoft YaHei",8))
    page_frame.place(x=5,y=385,anchor="w",width=488,height=92)
    PAGE_BTNS=[]
    for i,nm in enumerate(PAGE_NAMES):
        col=i%4; row=i//4
        b=tk.Button(page_frame,text=str(i+1)+". "+nm,width=10,height=1,
                    command=lambda k=i:set_page(k))
        b.grid(row=row,column=col,padx=3,pady=3,sticky="w")
        PAGE_BTNS.append(b)
    PAGE_STATUS_VAR=tk.StringVar(value="当前页: "+str(machine_model+1)+"/7  "+PAGE_NAMES[machine_model])
    tk.Label(page_frame,textvariable=PAGE_STATUS_VAR,font=("Microsoft YaHei",9,"bold"),
             fg="#c0392b").grid(row=2,column=0,columnspan=4,sticky="w",padx=3)
    _sync_page_ui()

    # ---------------- 日志页 ----------------
    log_bar = tk.Frame(tab_log)
    log_bar.pack(fill="x", padx=4, pady=4)
    tk.Label(log_bar, text="运行日志（同时保存到 msu2.log）", font=("Microsoft YaHei", 9, "bold")).pack(side="left")
    tk.Button(log_bar, text="清空显示", command=lambda: (_clear_log_view())).pack(side="right", padx=2)
    tk.Button(log_bar, text="打开日志文件", command=lambda: _tray_open_log()).pack(side="right", padx=2)
    auto_var = tk.IntVar(value=1 if SETTINGS.get("auto_scroll_log", True) else 0)

    def _toggle_auto():
        SETTINGS["auto_scroll_log"] = bool(auto_var.get())
        save_settings()
    tk.Checkbutton(log_bar, text="自动滚动", variable=auto_var, command=_toggle_auto).pack(side="right", padx=6)

    LOG_TEXT = _ScrolledText(tab_log, wrap="word", height=20)
    LOG_TEXT.pack(fill="both", expand=True, padx=4, pady=4)
    LOG_TEXT.tag_config("err", foreground="#c0392b")
    LOG_TEXT.tag_config("info", foreground="#2c3e50")
    LOG_TEXT.configure(state="disabled")
    # 把开机以来已产生的日志一次性灌入
    try:
        for seq, ts, kind, line in LOG_HUB.since(0):
            LOG_TEXT.configure(state="normal")
            LOG_TEXT.insert(END, "[%s] %s\n" % (ts, line), "err" if kind == "err" else "info")
            LOG_TEXT.configure(state="disabled")
        LOG_LAST_SEQ[0] = LOG_HUB.seq
    except Exception:
        pass

    # ---------------- 设置页 ----------------
    tk.Label(set_body, text="设置", font=("Microsoft YaHei", 13, "bold")).pack(anchor="w", padx=12, pady=(14, 8))

    tk.Label(set_body, text="关闭主窗口时：", font=("Microsoft YaHei", 10)).pack(anchor="w", padx=12)
    close_var = tk.StringVar(value=SETTINGS.get("close_action", "ask"))

    def _on_close_setting():
        SETTINGS["close_action"] = close_var.get()
        save_settings()
        print("[设置] 关闭方式设为:", close_var.get())

    for txt, val in [
        ("每次询问我（首次使用推荐）", "ask"),
        ("最小化到任务栏", "taskbar"),
        ("隐藏到系统托盘（后台继续运行）", "tray"),
        ("直接退出程序", "quit"),
    ]:
        tk.Radiobutton(set_body, text=txt, variable=close_var, value=val,
                       command=_on_close_setting, anchor="w", justify="left").pack(fill="x", padx=26, pady=1)

    tk.Label(set_body, text="其他：", font=("Microsoft YaHei", 10)).pack(anchor="w", padx=12, pady=(12, 2))
    auto_start_var = tk.IntVar(value=1 if SETTINGS.get("autostart", False) else 0)

    def _on_autostart():
        ok = _set_autostart(bool(auto_start_var.get()))
        SETTINGS["autostart"] = bool(auto_start_var.get()) if ok else False
        if not ok:
            auto_start_var.set(0)
        save_settings()
        print("[设置] 开机自启:", "开启" if SETTINGS["autostart"] else "关闭")

    tk.Checkbutton(set_body, text="开机自动启动（写入当前用户启动项）",
                   variable=auto_start_var, command=_on_autostart, anchor="w", justify="left").pack(fill="x", padx=26, pady=2)

    def _on_logfile_toggle():
        SETTINGS["log_to_file"] = bool(logfile_var.get())
        save_settings()
        LOG_HUB.file = None
        if SETTINGS["log_to_file"]:
            LOG_HUB._open_log()
        print("[设置] 日志文件:", "开启" if SETTINGS["log_to_file"] else "关闭")

    logfile_var = tk.IntVar(value=1 if SETTINGS.get("log_to_file", True) else 0)
    tk.Checkbutton(set_body, text="日志写入文件（msu2.log，超过2MB自动轮转）",
                   variable=logfile_var, command=_on_logfile_toggle, anchor="w", justify="left").pack(fill="x", padx=26, pady=2)

    def _on_smtc_toggle():
        SMTC_ENABLED[0] = bool(smtc_var.get())
        print("[设置] 音乐信息读取:", "开启" if SMTC_ENABLED[0] else "关闭")

    smtc_var = tk.IntVar(value=1 if SMTC_ENABLED[0] else 0)
    tk.Checkbutton(set_body, text="读取音乐播放信息(系统媒体/SMTC,用于音乐页)",
                   variable=smtc_var, command=_on_smtc_toggle, anchor="w", justify="left").pack(fill="x", padx=26, pady=2)

    # [v2.8.0] 桌面歌词窗口 OCR 校准开关
    def _on_ocr_toggle():
        SETTINGS["lyric_ocr_enabled"] = bool(ocr_var.get())
        save_settings()
        print("[设置] 桌面歌词OCR校准:", "开启" if SETTINGS["lyric_ocr_enabled"] else "关闭")

    ocr_var = tk.IntVar(value=1 if SETTINGS.get("lyric_ocr_enabled", True) else 0)
    tk.Checkbutton(set_body, text="歌词窗口OCR校准(读网易云桌面歌词对齐进度,更准)",
                   variable=ocr_var, command=_on_ocr_toggle, anchor="w", justify="left").pack(fill="x", padx=26, pady=2)

    # [v2.5] 歌词：打开歌词目录（把 lrc/txt 按歌名放进去即可滚动显示）
    def _open_lyric_dir():
        d = os.path.join(PROGRAM_DIR, "lyrics")
        try:
            if not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
            os.startfile(d)  # Windows 打开文件夹
        except Exception:
            _mb.showinfo("歌词目录", "请在此目录放入歌词文件：\n" + d)
        print("[歌词] 目录:", d)

    # [v2.5] 相册/时钟背景地址互换开关（解决部分固件地址相反的问题）
    swap_var = tk.IntVar(value=1 if SETTINGS.get("swap_photo_clock", True) else 0)

    def _on_swap_toggle():
        SETTINGS["swap_photo_clock"] = bool(swap_var.get())
        save_settings()
        print("[设置] 相册/时钟背景地址互换:", "开启" if SETTINGS["swap_photo_clock"] else "关闭")
        print("[设置] 相册页Flash页=%d, 时钟页Flash页=%d" % (_addr_photo(), _addr_clock()))

    tk.Checkbutton(set_body, text="相册/时钟背景地址互换（烧的图跑到另一页就切换这个）",
                   variable=swap_var, command=_on_swap_toggle, anchor="w", justify="left").pack(fill="x", padx=26, pady=2)
    tk.Button(set_body, text="打开歌词目录（放入 歌名.lrc 即可滚动歌词）",
              command=_open_lyric_dir).pack(anchor="w", padx=26, pady=4)

    def _show_smtc_diag():
        snap = get_smtc_snapshot()
        msg = "当前识别到的媒体会话：\n\n"
        msg += snap.get("diag") or "（暂无，请播放网易云几秒后再点）"
        msg += "\n\n选中来源: " + (snap.get("chosen") or "<无>")
        msg += "\n选中标题: " + (snap.get("title") or "<无>")
        msg += "\nSMTC进度: %.1fs / %.1fs" % (snap.get("position") or 0.0, snap.get("duration") or 0.0)
        msg += "\n播放状态: %s" % _status_label(snap.get("status", ""))
        # [v2.8.0] OCR 校准诊断
        with _ocr_lock:
            _os = dict(OCR_STATE)
        msg += "\n\n—— 桌面歌词 OCR 校准 ——\n"
        msg += "引擎: %s | 开关: %s | 找到网易云窗口: %s\n" % (
            "可用" if _os.get("available") else "不可用",
            "开" if _os.get("enabled") else "关",
            "是" if _os.get("window_found") else "否")
        msg += "成功校准次数: %d | 最近: %s\n" % (
            _os.get("match_count", 0), _os.get("diag") or "（暂无，请播放并开启桌面歌词）")
        if _os.get("fail_reason"):
            msg += "失败原因: %s\n" % _os["fail_reason"]
        msg += "提示: 需在网易云开启「桌面歌词」并让其显示在屏幕上; OCR 读当前歌词行对齐进度。\n"
        msg += "\n—— 若列表为空或没有网易云 ——\n"
        msg += "1) 网易云音乐需开启「设置 → 允许操作系统媒体控制/桌面歌词」\n"
        msg += "2) 先播放一首歌,等几秒再点本按钮\n"
        msg += "3) 确认网易云版本较新(旧版不注册 SMTC)\n"
        try:
            _mb.showinfo("SMTC 诊断", msg)
        except Exception:
            print("[SMTC诊断]", msg)
        print("[SMTC诊断] 用户手动触发:\n" + msg)

    tk.Button(set_body, text="SMTC 诊断（查为什么读不到网易云）",
              command=_show_smtc_diag).pack(anchor="w", padx=26, pady=4)

    # [v2.7.0] 音乐独立页标题
    tk.Label(music_body, text="音乐播放器", font=("Microsoft YaHei", 13, "bold")).pack(anchor="w", padx=12, pady=(14, 2))
    tk.Label(music_body, text="唱片 / 播放 / 歌词三页 · 背景 · 歌词校准都在这里",
             font=("Microsoft YaHei", 9), fg="gray").pack(anchor="w", padx=12, pady=(0, 4))

    # [v2.6] 音乐播放器控制区：三子页 / 轮播 / 歌词校准
    mbox = tk.LabelFrame(music_body, text="音乐播放器（唱片 / 歌词页）", font=("Microsoft YaHei", 9, "bold"))
    mbox.pack(fill="x", padx=12, pady=(12, 2), ipady=4)

    page_names_sub = ["① 唱片页", "② 播放页", "③ 歌词页"]
    row1 = tk.Frame(mbox); row1.pack(anchor="w", padx=8, pady=(6, 2))
    tk.Label(row1, text="页面:", font=("Microsoft YaHei", 9)).pack(side="left")
    for i, nm in enumerate(page_names_sub):
        tk.Button(row1, text=nm, width=9, command=lambda k=i: music_goto(k)).pack(side="left", padx=3)
    tk.Button(row1, text="下一个 ▶", width=9, command=music_cycle_next).pack(side="left", padx=3)

    row2 = tk.Frame(mbox); row2.pack(anchor="w", padx=8, pady=2)
    auto_var_m = tk.IntVar(value=1 if PLAYER_STATE.get("auto") else 0)

    def _on_auto_m():
        music_toggle_auto()

    tk.Checkbutton(row2, text="自动轮播三个页面", variable=auto_var_m,
                   command=_on_auto_m, anchor="w").pack(side="left")
    tk.Label(row2, text="间隔(秒):", font=("Microsoft YaHei", 9)).pack(side="left", padx=(8, 0))
    cyc_var = tk.DoubleVar(value=float(PLAYER_STATE.get("cycle_sec", 8.0)))
    tk.Spinbox(row2, from_=2, to=60, increment=1, width=5, textvariable=cyc_var,
               command=lambda: music_set_cycle(cyc_var.get())).pack(side="left", padx=3)
    tk.Button(row2, text="应用", width=6,
              command=lambda: music_set_cycle(cyc_var.get())).pack(side="left", padx=2)

    row3 = tk.Frame(mbox); row3.pack(anchor="w", padx=8, pady=2)
    tk.Label(row3, text="歌词校准:", font=("Microsoft YaHei", 9)).pack(side="left")
    tk.Button(row3, text="歌词提前 0.5s", width=13,
              command=lambda: lyric_adjust(-0.5)).pack(side="left", padx=3)
    tk.Button(row3, text="歌词延后 0.5s", width=13,
              command=lambda: lyric_adjust(0.5)).pack(side="left", padx=3)
    tk.Button(row3, text="重置", width=6,
              command=lyric_offset_reset).pack(side="left", padx=3)

    # [v2.7.0] 进度对齐：SMTC 无进度/差很多时，直接把歌词定位到歌曲当前时间
    row_align = tk.Frame(mbox); row_align.pack(anchor="w", padx=8, pady=2)
    tk.Label(row_align, text="进度对齐:", font=("Microsoft YaHei", 9)).pack(side="left")
    _align_var = tk.StringVar(value="0")
    tk.Entry(row_align, textvariable=_align_var, width=6).pack(side="left", padx=(2, 0))
    tk.Label(row_align, text="秒", font=("Microsoft YaHei", 8)).pack(side="left")
    tk.Button(row_align, text="定位", width=6,
              command=lambda: music_align_position(_align_var.get())).pack(side="left", padx=3)
    tk.Button(row_align, text="退10s", width=6,
              command=lambda: music_align_nudge(-10)).pack(side="left", padx=2)
    tk.Button(row_align, text="进10s", width=6,
              command=lambda: music_align_nudge(10)).pack(side="left", padx=2)
    # [v2.7.1] 提示单独一行，避免和按钮挤在一起被窗口边缘裁掉
    row_align_tip = tk.Frame(mbox); row_align_tip.pack(anchor="w", padx=8, pady=(0, 2))
    tk.Label(row_align_tip, text="提示：看网易云进度条填秒数（1分20秒填 80）；退/进10s 可微调",
             font=("Microsoft YaHei", 8), fg="gray").pack(side="left")

    # [v2.6.7] 外观：歌词颜色 + 背景（模式/自定义渐变/背景图/暗化/实时预览）
    row_look = tk.Frame(mbox); row_look.pack(anchor="w", padx=8, pady=2)
    tk.Label(row_look, text="歌词颜色:", font=("Microsoft YaHei", 9)).pack(side="left")

    def _pick_lyric_color():
        try:
            cur = "#%02X%02X%02X" % PLAYER_STATE.get("lyric_color", (255, 235, 120))
            chosen = tk.colorchooser.askcolor(color=cur, title="选择歌词高亮色")
            if chosen and chosen[1]:
                music_set_lyric_color(chosen[1])
                _lc_swatch.config(bg=chosen[1])
        except Exception:
            pass

    _lc_btn = tk.Button(row_look, text="选择颜色", width=10, command=_pick_lyric_color)
    _lc_btn.pack(side="left", padx=3)
    _lc_swatch = tk.Label(row_look, text="    ", width=3,
                          bg=SETTINGS.get("lyric_color", "#FFEB78"))
    _lc_swatch.pack(side="left", padx=2)

    # [v2.6.9] 背景面板放到音乐播放器分区最前面，避免窗口高度不够被裁掉看不到
    bg_box = tk.LabelFrame(mbox, text=" 音乐页背景（主题渐变/自定义渐变/背景图/纯色） ",
                           font=("Microsoft YaHei", 9))
    bg_box.pack(anchor="w", padx=8, pady=(6, 2), fill="x", before=row1)

    _bg_mode_var = tk.StringVar(
        value=_BG_MODE_NAMES.get(SETTINGS.get("music_bg_mode", "theme"), "主题色渐变"))

    def _bg_refresh_preview():
        if _ImageTk is None:
            return
        try:
            _bg_prev  # 预览标签尚未创建时（初始化滑块）跳过
            im = _new_bg(_theme_rgb()).resize((160, 80), Image.NEAREST)  # [v2.6.9] 预览缩小，省出窗口高度
            ph = _ImageTk.PhotoImage(im)
            _bg_prev._photo = ph
            _bg_prev.config(image=ph, text="")
        except Exception:
            pass

    def _on_bg_mode(_e=None):
        music_set_bg_mode(_bg_mode_var.get())
        _bg_refresh_preview()

    row_bg1 = tk.Frame(bg_box); row_bg1.pack(anchor="w", padx=6, pady=2)
    tk.Label(row_bg1, text="模式:", font=("Microsoft YaHei", 9)).pack(side="left")
    _bg_combo = _ttk.Combobox(row_bg1, textvariable=_bg_mode_var,
                              values=tuple(_BG_MODE_NAMES.values()), state="readonly", width=14)
    _bg_combo.pack(side="left", padx=3)
    _bg_combo.bind("<<ComboboxSelected>>", _on_bg_mode)
    tk.Label(row_bg1, text="三个音乐页共用", font=("Microsoft YaHei", 8), fg="gray").pack(side="left", padx=4)

    row_bg2 = tk.Frame(bg_box); row_bg2.pack(anchor="w", padx=6, pady=2)
    tk.Label(row_bg2, text="自定义渐变:", font=("Microsoft YaHei", 9)).pack(side="left")

    def _pick_bg(which, swatch):
        is_top = (which == "top")
        key = "music_bg_top" if is_top else "music_bg_bottom"
        cur = SETTINGS.get(key, "#241018" if is_top else "#05050A")
        chosen = tk.colorchooser.askcolor(color=cur,
                                          title="选择渐变" + ("顶" if is_top else "底") + "色")
        if chosen and chosen[1]:
            music_set_bg_color(which, chosen[1])
            swatch.config(bg=chosen[1])
            _bg_mode_var.set("自定义渐变色")
            _bg_refresh_preview()

    _top_sw = tk.Label(row_bg2, text="    ", width=4, relief="ridge",
                       bg=SETTINGS.get("music_bg_top", "#241018"))
    _bot_sw = tk.Label(row_bg2, text="    ", width=4, relief="ridge",
                       bg=SETTINGS.get("music_bg_bottom", "#05050A"))
    tk.Button(row_bg2, text="顶色", width=6,
              command=lambda: _pick_bg("top", _top_sw)).pack(side="left", padx=(4, 2))
    _top_sw.pack(side="left")
    tk.Button(row_bg2, text="底色", width=6,
              command=lambda: _pick_bg("bottom", _bot_sw)).pack(side="left", padx=(8, 2))
    _bot_sw.pack(side="left")

    row_bg3 = tk.Frame(bg_box); row_bg3.pack(anchor="w", padx=6, pady=2)
    tk.Label(row_bg3, text="背景图:", font=("Microsoft YaHei", 9)).pack(side="left")
    _bg_path_var = tk.StringVar(value=os.path.basename(SETTINGS.get("music_bg_image", "")) or "未选择")

    def _pick_bg_image():
        p = tkinter.filedialog.askopenfilename(
            title="选择音乐页背景图",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp *.gif"), ("所有文件", "*.*")])
        if p and music_set_bg_image(p):
            _bg_path_var.set(os.path.basename(SETTINGS.get("music_bg_image", "")))
            _bg_mode_var.set("背景图片")
            _bg_refresh_preview()

    def _clear_bg_image():
        music_clear_bg_image()
        _bg_path_var.set("未选择")
        _bg_mode_var.set("主题色渐变")
        _bg_refresh_preview()

    tk.Button(row_bg3, text="选择图片", width=9, command=_pick_bg_image).pack(side="left", padx=(4, 2))
    tk.Button(row_bg3, text="移除", width=6, command=_clear_bg_image).pack(side="left", padx=2)
    tk.Label(row_bg3, textvariable=_bg_path_var, font=("Microsoft YaHei", 8), fg="gray",
             width=22, anchor="w").pack(side="left", padx=3)

    # [v2.7.3] 暗化单独一行：原来和背景图挤在一行，窗口宽度不够导致滑块被压扁、拖不动
    row_dim = tk.Frame(bg_box); row_dim.pack(anchor="w", padx=6, pady=(2, 2), fill="x")
    tk.Label(row_dim, text="暗化:", font=("Microsoft YaHei", 9)).pack(side="left")
    _dim_scale = tk.Scale(row_dim, from_=0, to=80, orient="horizontal", length=230,
                          showvalue=True, resolution=1,
                          command=lambda v: (music_set_bg_dim(v), _bg_refresh_preview()))
    _dim_scale.set(SETTINGS.get("music_bg_dim", 40))
    _dim_scale.pack(side="left", padx=4)
    tk.Label(row_dim, text="0=亮 80=暗 · 拖动即时预览", font=("Microsoft YaHei", 8), fg="gray").pack(side="left")

    row_bg4 = tk.Frame(bg_box); row_bg4.pack(anchor="w", padx=6, pady=(2, 4))
    _bg_prev = tk.Label(row_bg4, text="背景预览（点模式/颜色/图片实时更新）",
                        font=("Microsoft YaHei", 8), fg="gray", relief="ridge", bd=1)
    _bg_prev.pack(side="left")
    _bg_refresh_preview()

    # [v2.8.1 修复] 提示文字与两个缓存按钮分行排布：
    # 原来三者挤在一行，总宽超过窗口(500px)，最右侧「封面缓存」被挤出可视区，
    # 而滚动容器只有垂直滚动条，横向溢出永远看不到 -> 表现为「按钮又不见了」。
    row4_tip = tk.Frame(mbox); row4_tip.pack(anchor="w", padx=8, pady=(2, 0), fill="x")
    tk.Label(row4_tip, text="歌词/封面优先用本地缓存，缺了自动从官方接口下载并缓存。",
             font=("Microsoft YaHei", 8), fg="gray", wraplength=450,
             justify="left").pack(side="left")
    row4 = tk.Frame(mbox); row4.pack(anchor="w", padx=8, pady=(3, 6))
    # 缓存按钮分两个：歌词缓存(常用) + 封面缓存，单独一行确保都能看到
    tk.Button(row4, text="歌词缓存文件夹", width=16,
              command=music_open_lyric_cache_dir).pack(side="left", padx=(0, 6))
    tk.Button(row4, text="封面缓存文件夹", width=16,
              command=music_open_cache_dir).pack(side="left", padx=2)

    tk.Button(set_body, text="打开日志文件", command=lambda: _tray_open_log()).pack(anchor="w", padx=26, pady=6)
    tk.Label(set_body, text="配置文件：" + CONFIG_PATH, font=("Microsoft YaHei", 8), fg="gray",
             wraplength=460, justify="left").pack(anchor="w", padx=26, pady=2)
    tk.Label(set_body, text="日志文件：" + LOG_HUB.file_path, font=("Microsoft YaHei", 8), fg="gray",
             wraplength=460, justify="left").pack(anchor="w", padx=26, pady=2)
    tk.Label(set_body, text="MSU2 USB 屏幕助手 v2.8.2 · 三页音乐播放器版（音乐设置请到「音乐」标签页）", font=("Microsoft YaHei", 8),
             fg="gray").pack(anchor="w", padx=12, pady=(20, 4))

    # 启动日志拉取与系统托盘
    APP_ROOT.after(200, _pull_log_to_ui)
    _start_tray()

    #进入消息循环
    root.mainloop()


def _clear_log_view():
    log_widget = globals().get("LOG_TEXT")
    if log_widget is not None:
        log_widget.configure(state="normal")
        log_widget.delete("1.0", END)
        log_widget.configure(state="disabled")



def Get_MSN_Device():#尝试获取MSN设备
    global Device_State,ADC_det,Thread1,ser,State_change,machine_model,My_MSN_Device,My_MSN_Data,Screen_Error,Label1,LCD_Change_now,Text1
    # [v1.0.3 修复] 每次检测前先关闭上一轮遗留的串口句柄，防止端口被自身占死
    _prev = globals().get('ser')
    try:
        if _prev is not None and getattr(_prev, 'is_open', False):
            _prev.close()
    except Exception:
        pass
    port_list = list(serial.tools.list_ports.comports())#查询所有串口
    Thread1=threading.Thread(target=Screen_Date_get)
    Thread1.daemon=True  # [v2.4] 重建的截图线程也必须是守护线程，否则退出残留
    if len(port_list) == 0:
        print('未检测到串口,请确保设备已连接到电脑')
        #Label1.config(text="设备已连接",bg="GREEN")
        time.sleep(1)
        Label1.config(text="设备未连接",bg="RED")
        Device_State=0#未能连接
        try:#尝试建立屏幕截屏线程
            Thread1.stop()
        except:
            print("警告,无法关闭截图线程")
    else:#对串口进行监听，确保其为MSN设备
        My_MSN_Device=[]
        My_MSN_Data=[]
        found=False
        for i in range(0,len(port_list)):
            pname = port_list[i].name
            # [v1.0.3 修复] 打开前先关闭上一个端口的句柄，避免多串口时互相占用
            try:
                _p = globals().get('ser')
                if _p is not None and getattr(_p, 'is_open', False):
                    _p.close()
            except Exception:
                pass
            try:#尝试打开串口
                ser=serial.Serial(pname,19200,timeout =2)#初始化串口连接,初始使用
            except Exception as e:#出现异常
                print(pname+'无法打开,请检查是否被其他程序占用: '+str(e))
                time.sleep(0.1)
                continue#执行下一次循环
            # [v1.0.3 修复] 重试读取广播:设备每100ms发一次“MSN01”，读空不立即放弃
            recv=b''
            _got=False
            for _try in range(8):
                time.sleep(0.08)
                _r=SER_Read()
                if _r==0:
                    break
                if isinstance(_r,(bytes,bytearray)) and len(_r)>0:
                    recv=recv+_r
                    if len(recv)>5:
                        _got=True
                        break
            if not _got:#该端口读不到有效广播,关闭后检测下一个
                try:
                    if getattr(ser,'is_open',False): ser.close()
                except Exception:
                    pass
                continue
            recv = recv.decode("latin-1", errors="replace")  # [工程化修复]字节协议#获取串口数据
            if(len(recv)>5):#收到6个字符以上数据时才进行解析
                for n in range(0,len(recv)-5):#逐字解析编码
                    if(ord(recv[n]) == 0):#当前字节为0时进行解析
                        if((recv[n+1] == 'M') and (recv[n+2] == 'S') and (recv[n+3] == 'N')):#确保为MSN设备
                            if((recv[n+4] >= '0') and (recv[n+4] <= '9') and (recv[n+5] >= '0')and (recv[n+5] <= '9')):#确保版本号为数字ASC码
                                My_MSN_Device.append(MSN_Device((pname),(ord(recv[4])-48)*10+(ord(recv[5])-48)))#对MSN设备进行登记
                                hex_code=int(0).to_bytes(1,byteorder="little")#可以逐个加入数组
                                hex_code=hex_code+b'MSNCN'
                                SER_Write(hex_code)#返回消息
                                #等待返回消息，确认连接
                                time.sleep(0.25)#理论上MSN设备100ms要发送一次“ MSN01”,在250ms内至少会收到一次
                                ack = SER_Read()  # [工程化修复]先判返回值
                                ack = ack.decode("latin-1", errors="replace") if isinstance(ack,(bytes,bytearray)) else ''
                                if(len(ack)>=6 and (ord(ack[0]) == 0) and (ack[1] == 'M') and (ack[2] == 'S') and (ack[3] == 'N') and (ack[4] == 'C') and (ack[5] == 'N')):
                                    print('MSN设备'+str(len(My_MSN_Device))+'——'+pname+'连接完成')
                                else:
                                    print('MSN设备'+str(len(My_MSN_Device))+'——'+pname+'已识别,等待数据同步')
                                found=True
                                break#退出当前for循环
            if not found:#非MSN端口或未识别,关闭句柄继续
                try:
                    if getattr(ser,'is_open',False): ser.close()
                except Exception:
                    pass
            else:
                break#找到设备,保持ser打开
        print('[诊断] 扫描串口 %d 个,识别MSN设备 %d 个'%(len(port_list),len(My_MSN_Device)))
        print('MSN设备数量为'+str(len(My_MSN_Device))+'个');#显示MSN设备数量
        if(len(My_MSN_Device)>=1):
            Device_State=1#可以正常连接
            State_change=1#状态发生变化
            #machine_model=5#定义初始状态(保留上一次的状态)
            Screen_Error=0
            Read_M_SFR_Data(256)#读取u8在0x0100之后的128字节
            Print_MSN_Data()#解析字节中的数据格式
            Read_MSN_Data(b'MSN_Status')
            UID=Read_MSN_Data(b'MSN_UID')
            try:#尝试建立屏幕截屏线程
                Thread1.start()
            except:
                try:#尝试建立屏幕截屏线程
                    Thread1.stop()
                except:
                    print("警告,无法关闭截图线程")
                print("警告,无法创建截图线程")
            #获取按键状态
            #LCD_State(1)#配置显示方向
            ADC_det=Read_ADC_CH(9)
            ADC_det=(ADC_det+Read_ADC_CH(9))/2
            ADC_det=ADC_det-125#根据125的阈值判断是否被按下
            Label1.config(text="设备已连接",bg="GREEN")
            LCD_Change_now=0
            Text1.delete(1.0,END)#清除文本框
            #Text1.insert(END,'设备识别码:')#在文本框开始位置插入“内容一”
            
            #Label1=tk.Label(root,text="设备已连接",bg="GREEN")
            
            
            #for i in range(1,37):
             #   Write_Flash_Photo_fast(100*(i-1),str(i))#160*80分辨率彩色图片，占用100个Page

             #Write_Flash_Photo_fast(3600,'Demo1')#240*240单色图片，占用29个Page
             #Write_Flash_Photo_fast(3629,'N48X66P')#48*66分辨率数码管图像，占用22个Page
    
    
    
            #Write_Flash_ZK(3651,'ASC64')#32*64分辨率ASCII表格，占用128个Page
    
             #Write_Flash_Photo_fast(3779,'logo')#240*102单色LOGO,占用12个Page
             #Write_Flash_Photo_fast(3791,'J1')#240*240单色图片，占用29个Page
    
            #Write_Flash_Photo_fast(3820,'MLOGO')#160*68单色图片，占用6个Page
            #Write_Flash_Photo_fast(3826,'CLK_BG')#160*80彩色图片，占用100个Page
            #Write_Flash_Photo_fast(3926,'PH1')#160*80彩色图片，占用100个Page
            #Write_Flash_Photo_fast(4026,'N24X33P')#24*33分辨率数码管图像，占用12个Page
            #Write_Flash_Photo_fast(4038,'MP1')#160*80单色图片，占用7个Page
            
        else:
            Device_State=0#可以正常连接
            #try:#尝试关闭屏幕截屏线程
            #    Thread1.stop()
            #except:
            #    print("警告,无法关闭截图线程")

def MSN_Device_1_State_machine():#MSN设备1的循环状态机
    global machine_model,time_out,key_off,key_on,key_eff,State_change,s1,s2,s3,color_use,Label2, photo_path1,photo_path2,write_path1,write_path2,LCD_Change_use,LCD_Change_now,write_path3,write_path4,Img_data_use,gif_num
    #print("State_machine"+str(machine_model))
    #if write_path1==1:
    if LCD_Change_now!=LCD_Change_use:#显示方向与设置不符合
        LCD_Change_now=LCD_Change_use
        LCD_State(LCD_Change_now)#配置显示方向
        State_change=1
    
    color_La='#{:02x}{:02x}{:02x}'.format(int(s1.get())*8,int(s2.get())*4,int(s3.get())*8)
    Label2.config(bg=color_La)
    if(write_path1==1):
        Write_Flash_hex_fast(_addr_clock(),Img_data_use)  # [v2.5]时钟背景按钮->时钟页地址
        print('[烧录] 时钟背景图已写入Flash页%d' % _addr_clock())
        write_path1=0
        State_change=1
    if(write_path2==1):
        Write_Flash_Photo_fast(0,photo_path2)
        write_path2=0
        State_change=1
        
    if(write_path3==1):
        Write_Flash_hex_fast(_addr_photo(),Img_data_use)  # [v2.5]相册按钮->相册页地址
        print('[烧录] 相册图已写入Flash页%d' % _addr_photo())
        write_path3=0
        State_change=1
    
    if(write_path4==1):
        # [v2.6.4] 强制擦除整块动图区 3600 页，确保旧动图帧被彻底清除
        Write_Flash_hex_fast(0,Img_data_use,force_pages=3600)
        write_path4=0
        # [v2.2 修复] 动图烧录后自动切回动图页并强制从第0帧重放。
        machine_model=0
        gif_num=0
        State_change=1
        _sync_page_ui()
        # [v2.3] 容量与写入自检日志：定位"烧了却是旧图"
        try:
            _n=len(Img_data_use); _pages=_n//256+(1 if _n%256 else 0)
            print("[动图] 写入数据 %d 字节 / %d 页 (动图区共3600页, Flash总共4096页)" % (_n,_pages))
            print("[动图] 已切回动图页从第0帧播放。")
        except Exception:
            pass
        print("[动图] === 若仍是旧动图,按顺序排查 ===")
        print("[动图] 1) 拔下USB再插上,让设备重新上电加载新Flash数据(最常用)。")
        print("[动图] 2) 若你烧过汉字库(255KB): 字库与动图共用4096页Flash,空间会冲突,")
        print("[动图]    后烧的会覆盖先烧的。字库建议只烧一次,动图烧完后不要再烧字库。")
        print("[动图] 3) 图片必须齐全 A0~A35 且格式统一(JPG/PNG/BMP),建议≤2000x1000。")
        print("[动图] 4) 也可点底部\"1.动图\"按钮强制重新从第0帧播放。")
    if(time_out==1):
        time_out=0
        if(Read_ADC_CH(9)<ADC_det):#按键按下
            key_on=1
        elif(key_on==1):
            key_eff=1
            key_on=0
        else:
            key_on=0
        if(key_eff==1):
            key_eff=0
            machine_model=machine_model+1
            if(machine_model>6):
                machine_model=0
            State_change=1
            _sync_page_ui()  # [v2.2] 物理按键翻页也同步高亮
    elif(machine_model==0):
        show_gif()
    elif(machine_model==1):
        show_PC_state(BLUE,BLACK)
    elif(machine_model==2):
        color_now=int(s1.get())*2048+int(s2.get())*32+int(s3.get())
        if color_now!=color_use:
            color_use=color_now
            State_change=1
            
        show_PC_state(color_use,BLACK)
    elif(machine_model==3):
        show_Photo1()
    elif(machine_model==4):
        show_PC_time()
    elif(machine_model==5):
        show_PC_Screen()
    elif(machine_model==6):
        show_PC_Music()  # [v2.1 新增] SMTC 音乐信息页
        


# [v1.0.6] 启动版本横幅——用于确认运行的是最新 exe
print("=" * 64)
print("  >>> 程序版本 v2.8.2 (2026-12-19) · OCR校准节流(同一行不重复刷屏) <<<")
print("  >>> 新增1: 音乐三子页(①唱片 ②播放页仿网易云 ③沉浸歌词) + 自动轮播/手动切换 <<<")
print("  >>> 新增2: 唱片随播放旋转/暂停停止 + 横向滑动淡入淡出切页动画 <<<")
print("  >>> 新增3: 歌词±0.5s校准按钮(按歌曲记忆) + 歌词/封面官方API下载+本地缓存 <<<")
print("  >>> 新增4: SMTC读不到时自动用网易云窗口标题兜底 <<<")
print("  >>> v2.8.0: 桌面歌词窗口OCR校准(读网易云当前歌词行对齐进度,消除计时误差) + 补SMTC采样滞后 + 单调时钟 <<<")
print("  >>> v2.8.2: OCR校准节流(同一行歌词不重复写基准/不刷屏,只在换行时校准) + 推算进度连续防回跳 <<<")
print("  >>> v2.8.1: 缓存按钮拆成两行(提示/按钮分行),修复「封面缓存文件夹」横向溢出看不到 + 按钮文字统一 <<<")
print("  >>> v2.8.0: 新增「歌词缓存文件夹」按钮 + 设置页OCR开关 + 诊断显示OCR状态 <<<")
print("  >>> v2.7.3: 暗化滑块独立一行(不再被挤扁) + 背景主题色加深 + 三行歌词像素级平滑滚动(慢慢划过,行首起步) <<<")
print("  >>> v2.7.2: 长歌词左右滚动(暂停即停) + 单曲循环每轮重滚(修复标记死锁) <<<")
print("  >>> v2.7.1: 暗化对所有背景模式生效(拖滑块即时预览) + 进度对齐提示换行 + 按钮健壮性 <<<")
print("  >>> v2.7.0: 独立「音乐」设置页+各页可滚动 + 暂停唱针抬起 + SMTC进度兼容/手动对齐 <<<")
print("  >>> v2.6.9: 背景面板移到设置页音乐区顶部 + 窗口加高 + 预览缩小 <<<")
print("  >>> v2.6.8: 暂停进度冻结(歌词不回开头) + 暂停时唱片停转 + 窗口兜底沿用状态 <<<")
print("  >>> v2.6.7: 自定义背景(主题渐变/自定义渐变/背景图/纯色) + 实时预览 + 图片暗化 <<<")
print("  >>> v2.6.6: 单曲循环歌词重滚 + 主题色渐变背景 + 歌词颜色可选 + 唱片美化 <<<")
print("  >>> 修复: 搜索接口改/web(旧接口被风控-462) / urlencode异常 / API失败30秒重试 <<<")
print("  >>> 保留: 黑胶/调色/歌词滚动 / 动图烧录修复 / 退出无残留 / 页面直选 <<<")
print("  >>> 若你看到的不是 v2.8.2, 说明运行的是旧文件, 请删除旧 exe 重新下载! <<<")
print("=" * 64)
# [工程化修复] 硬件信息采集容错
try:
    print("该设备具有" + str(psutil.cpu_count(logical=False)) + "个内核和" + str(psutil.cpu_count()) + "个逻辑处理器")
    _f = psutil.cpu_freq(); print("该CPU主频为" + str(round(_f.current/1000,1) if _f else 0.0) + "GHZ")
    print("当前CPU占用率为" + str(psutil.cpu_percent()) + "%")
    _m = psutil.virtual_memory()
    print("该设备具有" + str(round(_m.total/(1024*1024*1024))) + "GB的内存")
    print("当前内存占用率为" + str(_m.percent) + "%")
    print("开始运行时间" + datetime.fromtimestamp(psutil.boot_time()).strftime("%Y-%m-%d %H:%M:%S"))
except Exception as _e:
    print("硬件信息采集跳过:", _e)
try:
    battery = psutil.sensors_battery()
except Exception:
    battery = None
if battery is not None:
    print("电池剩余电量" + str(battery.percent) + "%")
#if battery.power_plugged:
#	print("已连接电源线")
#else:
#	print("已断开电源线")

#创建定时器,延时为0.2秒
D=0
#while(1):
#    D=D+1
#    print(D)
#    time.sleep(0.5)


timer1=threading.Timer(0.2,TIM1)
timer1.daemon=True  # [v2.4] 定时器设为守护线程，不阻塞退出
time_out=0
CPU=0
FC=BLUE
BC=BLACK
key_on=0
key_off=0
key_eff=0  # [v1.0.5 修复] 按键生效标志,原版从未初始化导致 UnboundLocalError
State_change=1#状态发生变化
gif_num=0
machine_model=5#定义初始状态
Device_State=0#初始为未连接
LCD_Change_use=0#初始显示方向
LCD_Change_now=0
color_use=RED
write_path1=0
write_path2=0
write_path3=0
write_path4=0
photo_path1=""
photo_path2=""
photo_path3=""
photo_path4=""

Thread1=threading.Thread(target=Screen_Date_get)
Thread1.daemon=True  # [v2.4] 截图线程 while(1) 不再阻塞进程退出
Thread2=threading.Thread(target=UI_Page)
Thread2.daemon=True  # [v2.4] UI线程设为守护线程



def main():
    """主入口：启动定时任务与 UI 线程，进入设备监听主循环。"""
    global D
    if not _acquire_single_instance():
        print("[错误] 已有另一个 MSU2 助手在运行（防止多开抢占串口），本实例退出。")
        return
    timer1.start()
    start_smtc_reader()  # [v2.1 新增] 启动音乐信息读取线程(失败不影响主程序)
    start_lyric_ocr()    # [v2.8.0 新增] 启动桌面歌词OCR校准线程(失败自动降级)
    try:
        Thread2.start()
    except Exception as exc:
        print("警告,无法创建用户界面:", exc)
    while True:
        D = D + 1
        _sync_tray_state()
        if Thread2.is_alive() is False:
            for th in (Thread1, Thread2):
                stopper = getattr(th, "stop", None)
                if callable(stopper):
                    try: stopper()
                    except Exception: pass
            _release_single_instance()
            # [v2.4] 强制退出整个进程，避免非daemon线程/串口句柄拖住导致残留
            try:
                os._exit(0)
            except Exception:
                sys.exit(0)
        if Device_State == 0:
            Get_MSN_Device()
            time.sleep(0.4)  # 未连接时降低扫描频率,避免反复开关串口导致端口占用
        elif Device_State == 1:
            MSN_Device_1_State_machine()
            time.sleep(0.03)  # [v1.0.5 修复]已连接时轻微节流,避免状态机全速空转导致CPU占用过高
        time.sleep(0.01)  # 让出CPU

if __name__ == "__main__":
    main()
