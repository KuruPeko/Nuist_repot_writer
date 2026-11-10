# -*- coding: utf-8 -*-
"""
ReportWriter · 后端（南信大理工科实验报告）
=========================================
打开软件 → 填封面信息 → 丢入实验材料 → 自动交给 DSH 写实验报告。

只依赖 Python 标准库 + python-docx + Pillow（DSH 自带环境里都有）。
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote
import urllib.request

import replay as replay_engine   # 自动复现引擎（同目录 replay.py）

# ---------------------------------------------------------------- 基础路径
ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DSH_ACCOUNT_PATCH = ROOT / "assets" / "dsh-account.patch.yml"
DSH_AUTH_ENABLE_PATCH = ROOT / "assets" / "dsh-auth-enable.patch.yml"
# 任务目录默认放在用户目录下的纯 ASCII 路径。DSH 的 Windows 沙箱要给工作区
# 追加 ACL，当前用户必须对 work_root 有 WRITE_DAC/WRITE_OWNER；安装器会尝试
# 给自定义工作区补 FullControl，手工改 work_root 时也要确保目录有完全控制权。
TASKS = Path(os.environ.get("LOCALAPPDATA") or ROOT) / "ReportWriter" / "tasks"
CONFIG_PATH = ROOT / "config.json"
LOG_PATH = ROOT / "app.log"
_local_appdata = os.environ.get("LOCALAPPDATA")
COVER_HISTORY_PATH = ((Path(_local_appdata) / "ReportWriter") if _local_appdata else ROOT) / "cover_history.json"
COVER_HISTORY_LIMIT = 30
COVER_HISTORY_FIELDS = ("course", "title", "name", "cls", "sid", "teacher", "date",
                        "school", "school_font", "school_color")
_COVER_HISTORY_LOCK = threading.Lock()

SKILL_REPO_URL = "https://github.com/Yutai233/NUIST-stem-lab-report-skill"
SKILL_UPDATE_URL = ("https://codeload.github.com/Yutai233/NUIST-stem-lab-report-skill/"
                    "zip/refs/heads/main")
SKILL_UPDATE_STATE_PATH = ((Path(_local_appdata) / "ReportWriter") if _local_appdata else ROOT) / "skill_update_state.json"
SKILL_BACKUP_ROOT = ((Path(_local_appdata) / "ReportWriter") if _local_appdata else ROOT) / "skill_backups"
SKILL_UPDATE_MAX_BYTES = 200 * 1024 * 1024
_SKILL_UPDATE_APPLY_LOCK = threading.Lock()
_SKILL_UPDATE = {
    "checking": False, "available": False, "latest": "",
    "checked_at": "", "error": "", "repo_url": SKILL_REPO_URL,
}
_SKILL_UPDATE_LOCK = threading.Lock()

TASKS.mkdir(parents=True, exist_ok=True)

DEFAULT_CONFIG = {
    "dsh": r"D:\dsh\resources\runtime\cli\bin\dsh.cmd",
    "python": sys.executable,
    "vendor": "vendor",
    # 两个 skill 默认都放在程序目录的 skill\ 下，随软件一起管理
    "skill_root": "skill/nuist-stem-lab-report",
    # 考前复习笔记 skill（exam-cram-notes）
    "note_skill_root": "skill/exam-cram-notes",
    "note_timeout": 3600,
    "work_root": "%LOCALAPPDATA%\\ReportWriter\\tasks",
    "timeout": 2700,
    "replay_timeout": 900,
    "port": 8791,
    "open_browser": True,
    # 封面顶部的红色毛体校名（图片素材，留空则用文字兜底）
    "school_logo": "assets/校名.png",
    "school_logo_cm": 11.0,
    "school_text": "南京信息工程大学",
    # 校名默认样式：毛体=用图片素材；其余字体名=直接排文字
    "school_font": "毛体",
    "school_color": "#C41E23",
    # DSH 执行权限：workspace-write（默认，安全）| danger-full-access（允许 MATLAB 等外部程序）
    "dsh_permission_mode": "workspace-write",
    # 运行结束后删除本次 dsh headless 的会话，避免 DSH 侧栏堆出“未分组”
    "cleanup_dsh_session": True,
    # 启动时检查 nuist-stem-lab-report skill 是否有更新
    "skill_update_check": True,
}

CONFIG = dict(DEFAULT_CONFIG)


def find_dsh():
    """config 里没写 dsh（或写的路径不存在）时，按常见安装位置探测一遍。"""
    candidates = [
        Path(os.environ.get("LOCALAPPDATA") or "") / "Programs/dsh/resources/runtime/cli/bin/dsh.cmd",
        Path.home() / ".dsh/dsh/resources/runtime/cli/bin/dsh.cmd",
        Path("D:/dsh/resources/runtime/cli/bin/dsh.cmd"),
        Path("C:/dsh/resources/runtime/cli/bin/dsh.cmd"),
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "dsh/resources/runtime/cli/bin/dsh.cmd",
    ]
    for c in candidates:
        try:
            if str(c) and c.exists():
                return str(c)
        except OSError:
            continue
    return ""


def find_report_skill() -> str:
    """探测 nuist-stem-lab-report skill 目录（目录里必须有 SKILL.md）。"""
    candidates = [
        ROOT / "skill/nuist-stem-lab-report",
        Path.home() / ".agents/skills/nuist-stem-lab-report",
        Path.home() / ".claude/skills/nuist-stem-lab-report",
        Path("D:/Code/skills/nuist-stem-lab-report"),
    ]
    for c in candidates:
        try:
            if (c / "SKILL.md").is_file():
                return str(c)
        except OSError:
            continue
    return ""


def find_note_skill() -> str:
    """探测 exam-cram-notes skill 目录（目录里必须有 SKILL.md）。"""
    candidates = [
        ROOT / "skill/exam-cram-notes",
        Path("D:/Code/skills/note/exam-cram-notes"),
        Path("D:/Code/skills/exam-cram-notes"),
        Path.home() / ".agents/skills/exam-cram-notes",
        Path.home() / ".claude/skills/exam-cram-notes",
        ROOT.parent / "skills/note/exam-cram-notes",
    ]
    for c in candidates:
        try:
            if (c / "SKILL.md").is_file():
                return str(c)
        except OSError:
            continue
    return ""


def note_skill_dir() -> Path | None:
    raw = str(CONFIG.get("note_skill_root") or "").strip()
    if not raw:
        return None
    p = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not p.is_absolute():
        p = ROOT / p
    return p if (p / "SKILL.md").is_file() else None


def load_config():
    global CONFIG, TASKS
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text("utf-8-sig"))
            CONFIG.update({k: v for k, v in data.items() if v is not None})
        except Exception:
            log("config.json 解析失败，使用默认配置")
    else:
        save_config()
    work_root = Path(os.path.expandvars(os.path.expanduser(str(CONFIG["work_root"]))))
    if not work_root.is_absolute():
        work_root = ROOT / work_root
    CONFIG["work_root"] = str(work_root)
    # 其余路径：支持 %ENV%、~，相对路径按本程序目录解析（换机器也能用）
    for key in ("python", "vendor", "skill_root", "note_skill_root", "school_logo"):
        v = str(CONFIG.get(key) or "")
        if not v:
            continue
        v = os.path.expandvars(os.path.expanduser(v))
        p = Path(v)
        if not p.is_absolute():
            p = ROOT / p
        CONFIG[key] = str(p)
    TASKS = Path(CONFIG["work_root"])
    TASKS.mkdir(parents=True, exist_ok=True)
    # 配的路径不存在（或干脆留空）就自动探测一下，别人 clone 下来不用先改两处
    dsh_now = str(CONFIG.get("dsh") or "").strip()
    if not dsh_now or not Path(dsh_now).exists():
        cand = shutil.which("dsh") or shutil.which("dsh.cmd") or find_dsh()
        if cand:
            CONFIG["dsh"] = cand
    if not Path(str(CONFIG["python"])).exists():
        CONFIG["python"] = sys.executable
    # 配的报告 skill 不存在（或留空）时，优先用程序目录里自带的 skill
    report_raw = str(CONFIG.get("skill_root") or "").strip()
    report_root = Path(report_raw) if report_raw else None
    if not report_root or not (report_root / "SKILL.md").is_file():
        cand = find_report_skill()
        if cand:
            CONFIG["skill_root"] = cand
    # 配的笔记 skill 不存在（或留空）时自动探测常见位置
    note_raw = str(CONFIG.get("note_skill_root") or "").strip()
    note_root = Path(note_raw) if note_raw else None
    if not note_root or not (note_root / "SKILL.md").is_file():
        cand = find_note_skill()
        if cand:
            CONFIG["note_skill_root"] = cand


def save_config():
    try:
        CONFIG_PATH.write_text(json.dumps(CONFIG, ensure_ascii=False, indent=2), "utf-8")
    except Exception:
        pass


def dsh_home() -> Path:
    """DSH 的数据目录；安装了 DSH 就会在这里保存登录凭据。"""
    return Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))


def _credentials_block(text: str, key: str) -> list[str]:
    """从 credentials.yaml 里取出某个记录键下面的缩进块（不依赖 PyYAML）。"""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)" + re.escape(key) + r":\s*$", line)
        if not m:
            continue
        base = len(m.group(1))
        block = []
        for nxt in lines[i + 1:]:
            if not nxt.strip() or nxt.lstrip().startswith("#"):
                continue
            if len(nxt) - len(nxt.lstrip()) <= base:
                break
            block.append(nxt)
        return block
    return []


def dsh_auth_state() -> tuple[str, str]:
    """返回 (鉴权方式, 给日志看的说明)。

    api_key       : 启动环境里有 DEEPSEEK_API_KEY
    account       : DSH 桌面端已登录，且凭据可用于正式模型
    account_stale : 有账号记录，但 token 缺失 / 是 mock 凭据 / 来自本机开发环境
    missing       : 两者都没检测到
    """
    if str(os.environ.get("DEEPSEEK_API_KEY") or "").strip():
        return "api_key", "使用环境变量 DEEPSEEK_API_KEY"
    cred = dsh_home() / ".credentials.yaml"
    try:
        text = cred.read_text("utf-8-sig", errors="replace")
    except OSError:
        text = ""

    block = _credentials_block(text, "deepseek-account-platform/default")
    if block:
        token = issuer = ""
        for line in block:
            m = re.match(r"^\s*token:\s*(.+?)\s*$", line)
            if m:
                token = m.group(1).strip().strip("'\"")
            m = re.match(r"^\s*issuer:\s*(.+?)\s*$", line)
            if m:
                issuer = m.group(1).strip().strip("'\"")
        if not token:
            return "account_stale", "DSH 账号记录缺少 token，请重新登录 DeepSeek Harness"
        if token.startswith("dsh_mock_"):
            return "account_stale", "DSH 当前是 mock/开发凭据，不能用于正式模型，请重新登录"
        if not issuer:
            return "account_stale", "DSH 账号记录缺少 issuer，请重新登录 DeepSeek Harness"
        host = (urlparse(issuer).hostname or "").lower()
        if host in ("localhost", "127.0.0.1", "::1", "[::1]"):
            return "account_stale", "DSH 账号凭据来自本机开发环境，不能用于正式模型，请重新登录"
        return "account", "使用 DSH 已登录账号"

    if "DEEPSEEK_API_KEY" in text:
        return "api_key", "使用 DSH 凭据库里的 DEEPSEEK_API_KEY"
    return "missing", "未检测到 DSH 登录凭据或 DEEPSEEK_API_KEY"


def dsh_launch_command(api_key: str = "", session_id: str = "") -> tuple[list[str], str]:
    """组装 dsh 命令：有账号凭据时，用补丁临时切到账号路由。

    不会修改 ~/.dsh 里的全局 profile。若用户自己在 headless profile 里配置过
    agent-default-model，则尊重用户配置，不叠加补丁。
    界面临时填写的 API Key 优先于账号补丁。
    """
    args = [CONFIG["dsh"], "headless"]
    profile_patch = dsh_home() / "profiles" / "headless" / "cordis.patch.yml"
    custom_route = False
    try:
        custom_route = (profile_patch.exists()
                        and "agent-default-model" in profile_patch.read_text("utf-8-sig", errors="replace"))
    except OSError:
        pass

    mode, note = dsh_auth_state()
    if str(api_key or "").strip():
        mode, note = "api_key", "使用本次填写的 DEEPSEEK_API_KEY"
    if custom_route:
        note = "使用 DSH headless profile 的自定义模型配置"
        if mode == "account" and DSH_AUTH_ENABLE_PATCH.exists():
            # 用户的路由可能指向 deepseek-account，但 headless 默认把
            # credentials/authorization 关掉了；只补启用，不覆盖 provider/model。
            args += ["--patch", str(DSH_AUTH_ENABLE_PATCH)]
            note += "（已启用账号鉴权插件）"
        elif mode in ("missing", "account_stale"):
            note += "（账号凭据不可用，仍可能报鉴权错误）"
    elif mode == "account" and DSH_ACCOUNT_PATCH.exists():
        args += ["--patch", str(DSH_ACCOUNT_PATCH)]
        note = "使用 DSH 已登录账号（临时 headless 路由补丁）"
    elif mode == "account":
        note = "检测到 DSH 登录凭据，但缺少 assets/dsh-account.patch.yml"
    elif mode == "missing":
        note = "未检测到 DSH 登录凭据或 DEEPSEEK_API_KEY"

    if session_id:
        args += ["--session-id", str(session_id)]
    if dsh_supports_json():
        args += ["--json", "-"]
    else:
        note += "（该 DSH 不支持 --json，无法统计 token）"
        args.append("-")
    return args, note


_DSH_JSON_CACHE = None


def dsh_supports_json() -> bool:
    """缓存检测当前 dsh 是否支持 headless --json（老版本没有这个选项）。"""
    global _DSH_JSON_CACHE
    if _DSH_JSON_CACHE is not None:
        return _DSH_JSON_CACHE
    dsh = str(CONFIG.get("dsh") or "")
    try:
        r = subprocess.run(
            [dsh, "headless", "--help"],
            capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = (r.stdout or b"").decode("utf-8", "replace") + \
               (r.stderr or b"").decode("utf-8", "replace")
        _DSH_JSON_CACHE = "--json" in text
    except Exception:
        # 探测失败时按支持处理；真遇到老版本，pump 仍会退回普通文本解析。
        _DSH_JSON_CACHE = True
    return _DSH_JSON_CACHE


def cleanup_dsh_session(session_id: str, timeout: float = 6.0) -> bool:
    """删除本次 dsh headless 创建的会话，避免它在 DSH 侧栏堆成“未分组”。

    只按 DSH 返回的 session id 精确匹配，且限定在 $DSH_HOME/sessions 下。
    DSH 可能等进程退出后才落盘，所以最多重试 timeout 秒。
    """
    sid = Path(str(session_id or "")).name
    if not sid or sid != str(session_id or ""):
        return False
    root = (dsh_home() / "sessions").resolve()
    if not root.is_dir():
        return False
    deadline = time.time() + max(0.0, timeout)
    while True:
        matches = []
        try:
            for p in root.rglob(sid):
                if p.name != sid:
                    continue
                rp = p.resolve()
                if root in rp.parents:
                    matches.append(rp)
        except OSError:
            pass
        if matches:
            ok = False
            for p in matches:
                try:
                    if p.is_dir():
                        shutil.rmtree(p)
                    else:
                        p.unlink()
                    ok = True
                except OSError:
                    log(f"清理 DSH 会话失败：{p}\n{traceback.format_exc()}")
            for parent in {p.parent for p in matches}:
                try:
                    if parent != root and parent.is_dir() and not any(parent.iterdir()):
                        parent.rmdir()
                except OSError:
                    pass
            return ok
        if time.time() >= deadline:
            return False
        time.sleep(0.5)


PERMISSION_MODES = ("read-only", "workspace-write", "danger-full-access")
PERMISSION_LABELS = {
    "read-only": "只读",
    "workspace-write": "标准（仅任务目录）",
    "danger-full-access": "完全访问（DSH 沙箱关闭）",
}


def permission_mode(opts: dict | None = None) -> str:
    """本次运行的 DSH 权限；默认 workspace-write。"""
    value = str((opts or {}).get("permission_mode")
                or CONFIG.get("dsh_permission_mode")
                or "workspace-write").strip()
    return value if value in PERMISSION_MODES else "workspace-write"


def log(msg: str):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n"
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def load_cover_history() -> list:
    """读取本地封面填写历史（只保留已知字段，最多 30 条）。"""
    try:
        if not COVER_HISTORY_PATH.exists():
            return []
        data = json.loads(COVER_HISTORY_PATH.read_text("utf-8-sig"))
        records = data.get("records") if isinstance(data, dict) else data
        if not isinstance(records, list):
            return []
        out = []
        for item in records:
            if not isinstance(item, dict):
                continue
            rec = {k: str(item.get(k) or "").strip() for k in COVER_HISTORY_FIELDS}
            if any(rec.values()):
                rec["updated"] = str(item.get("updated") or "")
                out.append(rec)
            if len(out) >= COVER_HISTORY_LIMIT:
                break
        return out
    except Exception:
        log("读取封面历史失败\n" + traceback.format_exc())
        return []


def save_cover_history(info: dict) -> list:
    """保存一份封面填写记录；相同内容只更新时间并移到最前。"""
    record = {k: str((info or {}).get(k) or "").strip() for k in COVER_HISTORY_FIELDS}
    if not any(record.values()):
        return load_cover_history()
    record["updated"] = datetime.now().isoformat(timespec="seconds")
    with _COVER_HISTORY_LOCK:
        records = load_cover_history()
        key = tuple(record[k] for k in COVER_HISTORY_FIELDS)
        records = [r for r in records
                   if tuple(r.get(k, "") for k in COVER_HISTORY_FIELDS) != key]
        records.insert(0, record)
        records = records[:COVER_HISTORY_LIMIT]
        try:
            COVER_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = COVER_HISTORY_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 1, "records": records},
                                      ensure_ascii=False, indent=2), "utf-8")
            tmp.replace(COVER_HISTORY_PATH)
        except Exception:
            log("保存封面历史失败\n" + traceback.format_exc())
        return records


def clear_cover_history():
    with _COVER_HISTORY_LOCK:
        try:
            COVER_HISTORY_PATH.unlink(missing_ok=True)
        except Exception:
            log("清除封面历史失败\n" + traceback.format_exc())


def local_skill_signature() -> str:
    """本地 skill 的轻量指纹：关键文件内容 + 所有文件路径/大小/mtime。"""
    root = Path(str(CONFIG.get("skill_root") or ""))
    if not (root / "SKILL.md").is_file():
        return ""
    h = hashlib.sha256()
    for rel in ("SKILL.md", "README.md",
                "references/course-registry.md",
                "references/general-stem-lab-prompt.md"):
        p = root / rel
        if p.is_file():
            h.update(rel.encode("utf-8"))
            h.update(p.read_bytes())
    try:
        for p in sorted(root.rglob("*"), key=lambda x: str(x).lower()):
            if not p.is_file() or p.name in ("Thumbs.db", "desktop.ini"):
                continue
            try:
                st = p.stat()
                rel = p.relative_to(root).as_posix()
                h.update(rel.encode("utf-8"))
                h.update(f"|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8"))
            except OSError:
                continue
    except OSError:
        pass
    return h.hexdigest()


def _read_skill_update_state() -> dict:
    try:
        if SKILL_UPDATE_STATE_PATH.exists():
            data = json.loads(SKILL_UPDATE_STATE_PATH.read_text("utf-8-sig"))
            return data if isinstance(data, dict) else {}
    except Exception:
        log("读取 skill 更新状态失败\n" + traceback.format_exc())
    return {}


def _write_skill_update_state(remote_etag: str, local_sig: str):
    try:
        SKILL_UPDATE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = SKILL_UPDATE_STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "remote_etag": remote_etag,
            "local_signature": local_sig,
            "checked_at": datetime.now().isoformat(timespec="seconds"),
        }, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(SKILL_UPDATE_STATE_PATH)
    except Exception:
        log("写入 skill 更新状态失败\n" + traceback.format_exc())


def fetch_skill_etag() -> str:
    """读取远端 ZIP 的 ETag；Python SSL 失败时回退到系统 curl。"""
    first_error = None
    try:
        req = urllib.request.Request(
            SKILL_UPDATE_URL, method="HEAD",
            headers={"User-Agent": "ReportWriter/1.0"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            etag = str(resp.headers.get("ETag") or "").strip()
        if etag:
            return etag
    except Exception as e:
        first_error = e

    curl = shutil.which("curl.exe") or shutil.which("curl")
    if curl:
        try:
            r = subprocess.run(
                [curl, "-s", "-I", "-L", "--max-time", "12", SKILL_UPDATE_URL],
                capture_output=True, timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            text = (r.stdout or b"").decode("utf-8", "replace")
            m = re.search(r"(?im)^ETag:\s*(.+?)\s*$", text)
            if m:
                return m.group(1).strip()
        except Exception:
            pass
    raise RuntimeError(f"GitHub 未返回版本标识{('：' + str(first_error)) if first_error else ''}")


def check_skill_update_worker():
    with _SKILL_UPDATE_LOCK:
        _SKILL_UPDATE["checking"] = True
        _SKILL_UPDATE["error"] = ""
        _SKILL_UPDATE["available"] = False
    try:
        local_sig = local_skill_signature()
        if not local_sig:
            raise RuntimeError("未找到 nuist-stem-lab-report skill")
        state = _read_skill_update_state()
        etag = fetch_skill_etag()
        available = False
        baseline = str(state.get("remote_etag") or "")
        old_local = str(state.get("local_signature") or "")
        if not baseline or (old_local and old_local != local_sig):
            # 第一次检查，或本地 skill 已被手动更新：建立新基线
            _write_skill_update_state(etag, local_sig)
        elif etag != baseline:
            available = True
            # 不更新 remote_etag：在用户确认前，每次启动继续提示
            _write_skill_update_state(baseline, local_sig)
        else:
            _write_skill_update_state(baseline, local_sig)
        with _SKILL_UPDATE_LOCK:
            _SKILL_UPDATE.update({
                "checking": False,
                "available": available,
                "latest": etag if available else "",
                "checked_at": datetime.now().isoformat(timespec="seconds"),
                "error": "",
            })
        log("skill 更新检查：" + ("有更新" if available else "已是最新或首次建立基线"))
    except Exception as e:
        with _SKILL_UPDATE_LOCK:
            _SKILL_UPDATE.update({
                "checking": False, "available": False, "latest": "",
                "checked_at": datetime.now().isoformat(timespec="seconds"),
                "error": str(e),
            })
        log(f"skill 更新检查失败：{e}")


def start_skill_update_check():
    if not CONFIG.get("skill_update_check", True):
        return
    with _SKILL_UPDATE_LOCK:
        if _SKILL_UPDATE.get("checking"):
            return
        _SKILL_UPDATE["checking"] = True
    threading.Thread(target=check_skill_update_worker, daemon=True).start()


def ack_skill_update():
    with _SKILL_UPDATE_LOCK:
        latest = str(_SKILL_UPDATE.get("latest") or "")
        available = bool(_SKILL_UPDATE.get("available"))
    if not available or not latest:
        return
    local_sig = local_skill_signature()
    _write_skill_update_state(latest, local_sig)
    with _SKILL_UPDATE_LOCK:
        _SKILL_UPDATE["available"] = False
        _SKILL_UPDATE["latest"] = ""
        _SKILL_UPDATE["checked_at"] = datetime.now().isoformat(timespec="seconds")


def _skill_zip_member_ok(name: str) -> bool:
    if not name or name.endswith("/"):
        return False
    parts = re.split(r"[\\/]+", name)
    if any(p in ("..",) for p in parts):
        return False
    if name.startswith(("/", "\\")) or (len(name) > 1 and name[1] == ":"):
        return False
    return True


def _download_skill_zip(dest: Path):
    """下载官方 skill zip；urllib 失败时回退到系统 curl。"""
    first_error = None
    try:
        req = urllib.request.Request(
            SKILL_UPDATE_URL, headers={"User-Agent": "ReportWriter/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as f:
            total = 0
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > SKILL_UPDATE_MAX_BYTES:
                    raise RuntimeError("下载的 skill 超过大小限制")
                f.write(chunk)
        return
    except Exception as e:
        first_error = e

    curl = shutil.which("curl.exe") or shutil.which("curl")
    if curl:
        try:
            r = subprocess.run(
                [curl, "-L", "--fail", "--max-time", "300",
                 "-o", str(dest), SKILL_UPDATE_URL],
                capture_output=True, timeout=320,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
                return
            tail = (decode_bytes(r.stderr) or decode_bytes(r.stdout)).strip()
            raise RuntimeError("下载 skill 失败" + (f"：{tail[:200]}" if tail else ""))
        except Exception as e:
            first_error = e
    raise RuntimeError(f"下载 skill 失败：{first_error}")


def apply_skill_update() -> dict:
    """下载并替换内置 skill：先备份，校验失败或替换失败时保留/恢复旧版。"""
    import tempfile
    import zipfile

    if not _SKILL_UPDATE_APPLY_LOCK.acquire(blocking=False):
        raise RuntimeError("另一个 skill 更新正在进行中，请稍候")
    tmp = Path(tempfile.mkdtemp(prefix="rw_skill_update_"))
    zip_path = tmp / "skill.zip"
    extract_dir = tmp / "extract"
    target = None
    staging = old_dir = None
    try:
        with INDEX_LOCK:
            running = [t.id for t in TASK_INDEX.values() if t.run.state == "running"]
        if running:
            raise RuntimeError("有任务正在运行（" + "、".join(running[:3])
                               + "），结束后再更新 skill")

        target = Path(str(CONFIG.get("skill_root") or "")).resolve()
        if not (target / "SKILL.md").is_file():
            raise RuntimeError(f"当前 skill 目录无效：{target}")

        _download_skill_zip(zip_path)

        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as z:
            for info in z.infolist():
                if info.is_dir() or not _skill_zip_member_ok(info.filename):
                    continue
                if info.file_size > 60 * 1024 * 1024:
                    raise RuntimeError(f"skill 里有异常大的文件：{info.filename}")
                out = extract_dir / Path(info.filename.replace("\\", "/"))
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)

        roots = [p.parent for p in extract_dir.rglob("SKILL.md") if p.is_file()]
        if not roots:
            raise RuntimeError("下载的 skill 里没有 SKILL.md，已取消更新")
        src = min(roots, key=lambda p: len(p.parts))

        SKILL_BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = SKILL_BACKUP_ROOT / f"{target.name}-{stamp}-{uuid.uuid4().hex[:6]}"
        shutil.copytree(target, backup)

        staging = target.parent / f".{target.name}.new-{uuid.uuid4().hex}"
        shutil.copytree(src, staging)
        old_dir = target.parent / f".{target.name}.old-{uuid.uuid4().hex}"
        target.rename(old_dir)
        try:
            staging.rename(target)
        except Exception:
            old_dir.rename(target)
            raise
        shutil.rmtree(old_dir, ignore_errors=True)
        old_dir = None
        staging = None

        try:
            backups = sorted(SKILL_BACKUP_ROOT.glob(f"{target.name}-*"),
                             key=lambda p: p.name, reverse=True)
            for b in backups[5:]:
                shutil.rmtree(b, ignore_errors=True)
        except OSError:
            pass

        etag = ""
        try:
            etag = fetch_skill_etag()
        except Exception:
            pass
        _write_skill_update_state(etag, local_skill_signature())
        with _SKILL_UPDATE_LOCK:
            _SKILL_UPDATE.update({
                "checking": False, "available": False, "latest": "", "error": "",
                "checked_at": datetime.now().isoformat(timespec="seconds"),
            })
        log(f"skill 已更新：{target}（备份：{backup}）")
        return {
            "ok": True,
            "skill_root": str(target),
            "backup": str(backup),
            "message": "skill 已更新；下一次写报告时生效。"
                       "如果新版本新增了课程，课程下拉列表可能需要软件更新后才能看到。",
        }
    finally:
        _SKILL_UPDATE_APPLY_LOCK.release()
        if old_dir and old_dir.exists():
            if target is not None and not target.exists():
                try:
                    old_dir.rename(target)
                except Exception:
                    log("skill 更新失败后恢复旧版失败\n" + traceback.format_exc())
            elif target is not None:
                shutil.rmtree(old_dir, ignore_errors=True)
        for p in (staging, tmp):
            if p and p.exists():
                shutil.rmtree(p, ignore_errors=True)


# ---------------------------------------------------------------- 课程资源映射
# 与 skill 的 references/course-registry.md 保持一致
COURSES = [
    {
        "key": "单片机", "name": "单片机",
        "aliases": ["单片机", "微机原理", "mcu", "51单片机", "单片机实验",
                    "单片机技术实验", "微机原理与单片机技术实验"],
        "prompt": "单片机/单片机实验报告通用提示词.md",
        "template": "单片机/单片机实验模板.docx",
        "examples": "单片机/example",
    },
    {
        "key": "模拟集成电路实验", "name": "模拟集成电路实验",
        "aliases": ["模拟集成电路", "模拟集成电路实验", "模拟集成电路设计实验",
                    "集成电路实验", "analog integrated circuits"],
        "prompt": "模拟集成电路实验报告/模拟集成电路实验报告通用提示词.md",
        "template": "模拟集成电路实验报告/模拟集成电路实验报告模板.docx",
        "examples": "模拟集成电路实验报告/example",
    },
    {
        "key": "电路分析实验", "name": "电路分析实验",
        "aliases": ["电路分析", "电路实验", "电路原理", "电路基础",
                    "电路分析实验", "电路基础实验", "电路原理实验",
                    "circuit analysis", "circuit analysis lab"],
        "prompt": "电路分析实验/电路实验通用版提示词.md",
        "template": "电路分析实验/电路实验实验模板.docx",
        "examples": "电路分析实验/example",
    },
    {
        "key": "高频电子线路", "name": "高频电子线路",
        "aliases": ["高频", "高频电子线路", "高频电子技术", "高频实验",
                    "高频电子线路实验", "高频电子技术实验", "high-frequency"],
        "prompt": "高频电子线路/高频电子线路通用版提示词.md",
        "template": "高频电子线路/高频电子线路通用实验报告模板.docx",
        "examples": "",
    },
    {
        "key": "工程制图", "name": "工程制图",
        "aliases": ["工程制图", "工程图学", "机械制图", "cad制图",
                    "engineering graphics"],
        "prompt": "工程制图/工图报告通用提示词.md",
        "template": "工程制图/工图模板.docx",
        "examples": "",
    },
    {
        "key": "模电实验", "name": "模电实验",
        "aliases": ["模电", "模拟电子", "模拟电路", "模拟电子技术",
                    "模拟电路实验", "模拟电子技术实验", "模电实验",
                    "analog electronics"],
        "prompt": "模电实验/模电实验通用版提示词.md",
        "template": "模电实验/模电实验模板.docx",
        "examples": "",
    },
    {
        "key": "数电实验", "name": "数电实验",
        "aliases": ["数电", "数字电子", "数字电路", "逻辑电路",
                    "数字电子技术", "数字电路实验", "数字电子技术实验",
                    "数电实验", "digital electronics"],
        "prompt": "数电实验/数电实验报告通用提示词.md",
        "template": "数电实验/数电实验模板.docx",
        "examples": "数电实验/example",
    },
    {
        "key": "数字信号处理", "name": "数字信号处理",
        "aliases": ["数字信号处理", "数字信号处理实验", "dsp实验",
                    "digital signal processing"],
        "prompt": "数字信号处理/数字信号处理实验报告通用提示词.md",
        "template": "数字信号处理/数字信号处理实验报告模板.docx",
        "examples": "",
    },
    {
        "key": "信息论基础", "name": "信息论基础",
        "aliases": ["信息论", "信息论基础", "信息论实验", "信息论基础实验",
                    "information theory", "information theory lab"],
        "prompt": "信息论基础/信息论基础版提示词.md",
        "template": "信息论基础/信息论基础实验报告基础模板.docx",
        "examples": "",
    },
    {
        "key": "电子设计自动化实验", "name": "电子设计自动化实验",
        "aliases": ["电子设计自动化", "电子设计自动化实验", "ads实验",
                    "hfss", "hfss实验", "altium designer", "altium",
                    "altium designer实验"],
        "prompt": "电子设计自动化/电子设计自动化实验报告通用提示词.md",
        "template": "电子设计自动化/example/ADS/ADS实验报告.docx",
        "examples": "电子设计自动化/example",
        "prompt_note": "先读通用提示词，再按实验软件读取 ADS / HFSS / Altium Designer 专用提示词。",
        "template_note": "ADS 模板只适用于 ADS 分支；HFSS / Altium 按对应提示词和实例参考，不要套用 ADS 版式。",
    },
    {
        "key": "EDA设计与仿真", "name": "EDA设计与仿真",
        "aliases": ["eda设计与仿真", "eda设计仿真", "eda设计与仿真实验",
                    "eda设计仿真实验", "eda design and simulation"],
        "prompt": "eda设计与仿真/EDA设计与仿真实验报告通用提示词.md",
        "template": "eda设计与仿真/EDA设计与仿真实验报告模板_Multisim.docx",
        "examples": "",
        "template_note": "Multisim 分支用该模板；Altium 分支改用 eda设计与仿真/EDA设计与仿真实验报告模板_Altium.docx。",
    },
]


def match_course(text: str):
    t = (text or "").strip().lower()
    if not t:
        return None
    # 命中多个别名时优先最长、最具体的那个，避免“模拟电路实验”被“电路实验”抢走
    best, best_len = None, 0
    for c in COURSES:
        for a in c["aliases"]:
            al = a.lower()
            if al in t and len(al) > best_len:
                best, best_len = c, len(al)
    return best


# ---------------------------------------------------------------- 封面规格
# 参考往期课程实验报告的封面版式：
# 标题 26pt 黑体加粗居中，个人信息 14pt 居中，日期 12pt 居中，页面 A4。
PAGE = {
    "w_cm": 21.0, "h_cm": 29.7,
    "top_cm": 2.54, "bottom_cm": 2.54,
    "left_cm": 3.17, "right_cm": 3.17,
    "header_cm": 1.27, "footer_cm": 1.27,
}

TITLE_PT, SUBTITLE_PT, INFO_PT, DATE_PT = 26, 16, 14, 12
EXPECTED_SECONDS = 540        # 一次完整写作大约多久（进度条时间估算用，只影响观感）
EXPECTED_NOTE_SECONDS = 1800  # 复习笔记通常比实验报告长，进度条按 30 分钟估算
# 顶部先放红色毛体校名（图片），再是报告标题；spacer 由 150pt 让位给校名高度
SPACER_PT, TITLE_AFTER_PT, SUB_AFTER_PT, INFO_AFTER_PT, DATE_BEFORE_PT = 84, 48, 36, 14, 40
SCHOOL_AFTER_PT = 20          # 校名与报告标题之间的间距
SCHOOL_RED = (196, 30, 35)    # 兜底文字的颜色（与素材红一致）
# 校名可选字体：毛体=图片素材（无对应字体文件），其余为系统字体名
SCHOOL_FONTS = ("毛体", "华文行楷", "楷体", "仿宋", "黑体", "宋体", "微软雅黑", "华文新魏")
INFO_LABEL_EM = 5.0           # 「姓名：」这类标签占几个字宽（汉字宽=1em），冒号后补空格补齐
INFO_FIELD_EM = 10.0          # 下划线栏位宽（em）——四行一样长，右端自然对齐
TEXT_W_PT = (PAGE["w_cm"] - PAGE["left_cm"] - PAGE["right_cm"]) / 2.54 * 72


def school_logo_path() -> Path | None:
    """红色毛体校名素材；找不到就返回 None（走文字兜底）。"""
    rel = str(CONFIG.get("school_logo") or "").strip()
    if not rel:
        return None
    p = Path(rel)
    p = p if p.is_absolute() else (ROOT / p)
    return p if p.exists() else None


def parse_color(s) -> tuple | None:
    """'#C41E23' / 'c41e23' / '#c12' → (r, g, b)；解析不了返回 None。"""
    t = str(s or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{6}", t):
        return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))
    if re.fullmatch(r"[0-9a-fA-F]{3}", t):
        return tuple(int(c * 2, 16) for c in t)
    return None


# ---------------------------------------------------------------- 设置面板
# 只允许从界面修改下列键；其余键（例如未来新增的）会原样保留在 config.json
CONFIG_FIELDS = [
    {"key": "dsh", "label": "dsh 可执行文件", "type": "text", "group": "运行环境", "wide": True,
     "hint": "例如 D:\\dsh\\resources\\runtime\\cli\\bin\\dsh.cmd；留空会自动探测"},
    {"key": "python", "label": "Python 解释器", "type": "text", "group": "运行环境", "wide": True,
     "hint": "推荐用 DSH 自带的 python.exe；修改后下一次运行生效"},
    {"key": "vendor", "label": "额外依赖目录", "type": "text", "group": "运行环境", "wide": True,
     "hint": "默认 vendor（相对程序目录），内含 pypdf 等依赖"},

    {"key": "skill_root", "label": "实验报告 skill 目录", "type": "text", "group": "Skill", "wide": True,
     "hint": "目录里必须有 SKILL.md；默认 skill/nuist-stem-lab-report"},
    {"key": "note_skill_root", "label": "复习笔记 skill 目录", "type": "text", "group": "Skill", "wide": True,
     "hint": "目录里必须有 SKILL.md；默认 skill/exam-cram-notes"},

    {"key": "work_root", "label": "工作区目录", "type": "text", "group": "任务与超时", "wide": True,
     "hint": "任务/材料/报告根目录；修改后需要重启软件才完全生效"},
    {"key": "timeout", "label": "报告超时（秒）", "type": "number", "group": "任务与超时",
     "min": 60, "max": 86400, "step": 60, "hint": "默认 2700（45 分钟）"},
    {"key": "note_timeout", "label": "笔记超时（秒）", "type": "number", "group": "任务与超时",
     "min": 60, "max": 86400, "step": 60, "hint": "默认 3600（1 小时）"},
    {"key": "replay_timeout", "label": "自动复现超时（秒）", "type": "number", "group": "任务与超时",
     "min": 30, "max": 86400, "step": 30, "hint": "默认 900（15 分钟）"},
    {"key": "dsh_permission_mode", "label": "DSH 默认执行权限", "type": "select", "group": "任务与超时",
     "options": [{"value": k, "label": v} for k, v in PERMISSION_LABELS.items()],
     "hint": "标准=只允许写任务目录；完全访问=关闭沙箱和审批（风险高）"},
    {"key": "cleanup_dsh_session", "label": "运行后清理 DSH 会话", "type": "bool", "group": "任务与超时",
     "hint": "开启后不在 DSH 侧栏留下“未分组”会话"},
    {"key": "skill_update_check", "label": "启动时检查 skill 更新", "type": "bool", "group": "任务与超时",
     "hint": "只提示，不自动覆盖本地 skill"},

    {"key": "port", "label": "首选端口", "type": "number", "group": "启动",
     "min": 1024, "max": 65535, "step": 1, "hint": "被占用会自动顺延；修改后需要重启软件"},
    {"key": "open_browser", "label": "启动后自动打开窗口", "type": "bool", "group": "启动",
     "hint": "下一次启动生效"},

    {"key": "school_logo", "label": "封面校名素材路径", "type": "text", "group": "封面默认", "wide": True,
     "hint": "相对程序目录；留空则用文字校名兜底"},
    {"key": "school_logo_cm", "label": "校名图片宽度（cm）", "type": "number", "group": "封面默认",
     "min": 1, "max": 20, "step": 0.5, "hint": "默认 11.0"},
    {"key": "school_text", "label": "校名默认文字", "type": "text", "group": "封面默认",
     "hint": "界面「封面校名」留空时使用"},
    {"key": "school_font", "label": "校名默认字体", "type": "select", "group": "封面默认",
     "options": [{"value": f, "label": f} for f in SCHOOL_FONTS],
     "hint": "毛体=使用图片素材"},
    {"key": "school_color", "label": "校名默认颜色", "type": "color", "group": "封面默认",
     "hint": "毛体素材会按这个颜色重新上色"},
]
CONFIG_EDITABLE_KEYS = {f["key"] for f in CONFIG_FIELDS}
CONFIG_INT_RANGES = {
    "timeout": (60, 86400), "note_timeout": (60, 86400),
    "replay_timeout": (30, 86400), "port": (1024, 65535),
}
CONFIG_FLOAT_RANGES = {"school_logo_cm": (1.0, 20.0)}
CONFIG_BOOL_KEYS = {"open_browser", "cleanup_dsh_session", "skill_update_check"}
CONFIG_ENUM_VALUES = {
    "dsh_permission_mode": tuple(PERMISSION_MODES),
    "school_font": tuple(SCHOOL_FONTS),
}
CONFIG_RESTART_KEYS = {"work_root", "port"}


def read_raw_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(CONFIG_PATH.read_text("utf-8-sig"))
    except Exception:
        log("config.json 解析失败，设置面板按默认值显示\n" + traceback.format_exc())
        return {}


def config_values_for_ui() -> dict:
    raw = read_raw_config()
    values = {}
    for f in CONFIG_FIELDS:
        k = f["key"]
        v = raw.get(k)
        if v is None:
            v = CONFIG.get(k)
        values[k] = v if v is not None else ""
    return values


def config_effective_for_ui() -> dict:
    skill = Path(str(CONFIG.get("skill_root") or ""))
    note = note_skill_dir()
    return {
        "dsh": str(CONFIG.get("dsh") or ""),
        "python": str(CONFIG.get("python") or ""),
        "skill_root": str(CONFIG.get("skill_root") or ""),
        "note_skill_root": str(CONFIG.get("note_skill_root") or ""),
        "work_root": str(CONFIG.get("work_root") or ""),
        "skill_ok": (skill / "SKILL.md").is_file(),
        "note_skill_ok": bool(note),
        "note_skill_path": str(note) if note else "",
    }


def _coerce_config_value(field: dict, value):
    key = field["key"]
    typ = field["type"]
    if typ == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if typ == "number":
        try:
            if key in CONFIG_FLOAT_RANGES:
                num = float(value)
                lo, hi = CONFIG_FLOAT_RANGES[key]
            else:
                num = int(float(value))
                lo, hi = CONFIG_INT_RANGES.get(key, (0, 0))
        except (TypeError, ValueError):
            raise ValueError(f"「{field['label']}」必须是数字")
        if lo or hi:
            if not (lo <= num <= hi):
                raise ValueError(f"「{field['label']}」应在 {lo} 到 {hi} 之间")
        return num
    if typ == "select":
        v = str(value or "").strip()
        allowed = CONFIG_ENUM_VALUES.get(key) or tuple(
            o["value"] if isinstance(o, dict) else o for o in (field.get("options") or []))
        if v not in allowed:
            raise ValueError(f"「{field['label']}」的取值无效")
        return v
    if typ == "color":
        v = str(value or "").strip()
        if not v:
            return ""
        rgb = parse_color(v)
        if not rgb:
            raise ValueError(f"「{field['label']}」不是有效颜色")
        return "#%02X%02X%02X" % rgb
    return str(value if value is not None else "").strip()


def save_config_from_ui(payload: dict) -> dict:
    """把设置面板提交的键合并回 config.json，并热加载运行配置。"""
    global TASKS
    if not isinstance(payload, dict):
        raise ValueError("设置内容格式不正确")
    payload = payload.get("values") if isinstance(payload.get("values"), dict) else payload
    fields = {f["key"]: f for f in CONFIG_FIELDS}
    unknown = [k for k in payload if k not in CONFIG_EDITABLE_KEYS]
    if unknown:
        raise ValueError("不支持的设置项：" + "、".join(unknown))

    raw = read_raw_config()
    old_work_root = CONFIG.get("work_root")
    old_port = CONFIG.get("port")
    changes = []
    for key, value in payload.items():
        field = fields[key]
        new = _coerce_config_value(field, value)
        if raw.get(key) != new:
            changes.append(key)
        raw[key] = new

    # 工作区先确认能创建，避免写进配置后在启动时炸掉
    if "work_root" in payload:
        work = os.path.expandvars(os.path.expanduser(str(raw.get("work_root") or "")))
        if not work:
            raise ValueError("工作区目录不能为空")
        p = Path(work)
        if not p.is_absolute():
            p = ROOT / p
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise ValueError(f"工作区目录无法创建或不可写：{p}（{e}）")

    old_text = CONFIG_PATH.read_text("utf-8-sig") if CONFIG_PATH.exists() else None
    try:
        CONFIG_PATH.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", "utf-8")
        load_config()
    except Exception:
        if old_text is not None:
            try:
                CONFIG_PATH.write_text(old_text, "utf-8")
            except Exception:
                pass
        try:
            load_config()
        except Exception:
            pass
        raise

    # 工作区目录改动只写进 config.json，当前进程继续用旧目录，重启后切换，
    # 避免把界面上正在查看的任务切走；端口本来也只在启动时使用。
    restart = False
    if "work_root" in changes and old_work_root and old_work_root != CONFIG.get("work_root"):
        CONFIG["work_root"] = old_work_root
        TASKS = Path(old_work_root)
        restart = True
    if "port" in changes and old_port != CONFIG.get("port"):
        restart = True

    warnings = []
    eff = config_effective_for_ui()
    dsh = str(CONFIG.get("dsh") or "")
    if dsh and not Path(dsh).exists() and not shutil.which(dsh):
        warnings.append(f"找不到 dsh：{dsh}")
    py = str(CONFIG.get("python") or "")
    if py and not Path(py).exists() and not shutil.which(py):
        warnings.append(f"找不到 Python：{py}")
    vendor = str(CONFIG.get("vendor") or "")
    if vendor and not Path(vendor).exists():
        warnings.append(f"依赖目录不存在：{vendor}")
    if str(CONFIG.get("school_logo") or "").strip() and not school_logo_path():
        warnings.append(f"封面校名素材不存在：{CONFIG.get('school_logo')}")
    raw_after = read_raw_config()
    for key, label, ok in (("skill_root", "实验报告", eff["skill_ok"]),
                           ("note_skill_root", "复习笔记", eff["note_skill_ok"])):
        raw_value = str(raw_after.get(key) or "").strip()
        p = Path(os.path.expandvars(os.path.expanduser(raw_value))) if raw_value else None
        if p is not None and not p.is_absolute():
            p = ROOT / p
        if p is not None and not (p / "SKILL.md").is_file():
            warnings.append(f"{label} skill 目录里没有 SKILL.md：{raw_value}"
                            f"（当前实际使用：{CONFIG.get(key)}）")
        elif not ok:
            warnings.append(f"没找到{label} skill（当前配置：{CONFIG.get(key)}）")
    if restart:
        warnings.append("端口 / 工作区目录的改动需要重启软件后生效")
    return {
        "ok": True,
        "values": config_values_for_ui(),
        "effective": eff,
        "changed": changes,
        "warnings": warnings,
        "restart": restart,
    }


def school_style(info: dict) -> tuple[str, str, tuple]:
    """从表单信息里解析 (字体键, 校名文字, 颜色)，缺省回落到 config。"""
    info = info or {}
    font = str(info.get("school_font") or CONFIG.get("school_font") or "毛体").strip() or "毛体"
    text = str(info.get("school") or CONFIG.get("school_text") or "南京信息工程大学").strip()
    color = (parse_color(info.get("school_color"))
             or parse_color(CONFIG.get("school_color"))
             or SCHOOL_RED)
    return font, text or "南京信息工程大学", color


_LOGO_CACHE: dict = {}


def logo_png(path: Path, color: tuple) -> bytes:
    """把单色毛体校名重新上色，返回 PNG 字节（同一素材+颜色只算一次）。"""
    key = (str(path), tuple(color))
    if key in _LOGO_CACHE:
        return _LOGO_CACHE[key]
    from PIL import Image
    src = Image.open(str(path)).convert("RGBA")
    solid = Image.new("RGBA", src.size, tuple(color) + (255,))
    solid.putalpha(src.getchannel("A"))
    buf = io.BytesIO()
    solid.save(buf, format="PNG", optimize=True)
    data = buf.getvalue()
    _LOGO_CACHE[key] = data
    return data


def cover_title(course: str, title: str) -> str:
    c = (course or "").strip()
    if not c:
        return (title or "").strip() or "实验报告"
    if c.endswith("报告"):
        return c
    if c.endswith("实验"):
        return c + "报告"
    return c + "实验报告"


def norm_date(s: str) -> str:
    s = (s or "").strip()
    if not s:
        return datetime.now().strftime("%Y 年 %m 月 %d 日")
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m:
        return f"{int(m.group(1))} 年 {int(m.group(2))} 月 {int(m.group(3))} 日"
    return s


def _em_width(s: str) -> float:
    """粗估一行字占多少 em：汉字/全角 1，ASCII 0.5。用于对齐下划线栏位。"""
    return sum(1.0 if ord(ch) >= 0x2E80 else 0.5 for ch in s)


def _pad_to_em(s: str, target: float) -> str:
    """用全角/半角空格把 s 补到 target em 宽（用于四个信息行等长）。"""
    need = target - _em_width(s)
    if need <= 0:
        return s
    full = int(need)
    pad = "　" * full
    if need - full >= 0.5:
        pad += " "
    return s + pad


# ---------------------------------------------------------------- 课程封面模板
TPL_FIELDS = [
    ("course", "实验课名称", ["课程名称", "实验课程", "课程", "科目"]),
    ("title", "实验名称", ["实验名称", "实验项目", "实验题目", "项目名称", "题目"]),
    ("name", "姓名", ["姓名"]),
    ("cls", "班级", ["班级", "班别", "专业班级"]),
    ("sid", "学号", ["学号"]),
    ("teacher", "任课教师", ["任课教师", "指导教师", "指导老师", "教师"]),
    ("date", "实验日期", ["实验日期", "日期"]),
]


def tpl_dir() -> Path:
    d = TASKS / "_templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _label_score(text: str, labels) -> int:
    flat = re.sub(r"\s+", "", text or "")
    best = 0
    for lb in labels:
        i = flat.find(lb)
        if i < 0:
            continue
        rest = flat[i + len(lb):i + len(lb) + 2]
        if rest.startswith(("：", ":")):
            best = max(best, 3)
        elif flat.startswith(lb):
            best = max(best, 2)
        else:
            best = max(best, 1)
    return best


def _looks_like_label(text: str) -> bool:
    return any(_label_score(text, keys) > 0 for _, _, keys in TPL_FIELDS)


def analyze_template(path: Path) -> dict:
    """读模板：列出段落/表格单元格，并猜每个字段该填到哪里。"""
    import docx
    doc = docx.Document(str(path))
    paras, cells = [], []
    for i, p in enumerate(doc.paragraphs):
        txt = (p.text or "").strip()
        if txt:
            paras.append({"index": i, "text": txt[:120]})
    for ti, table in enumerate(doc.tables):
        for ri, row in enumerate(table.rows):
            for ci, cell in enumerate(row.cells):
                txt = (cell.text or "").strip()
                if txt:
                    cells.append({"table": ti, "row": ri, "cell": ci, "text": txt[:60]})

    suggestions, used = {}, set()
    for field, _label, keys in TPL_FIELDS:
        best, best_loc = 0, None
        for p in paras:
            sc = _label_score(p["text"], keys)
            if sc <= 0 or ("para", p["index"]) in used:
                continue
            if sc > best:
                best, best_loc = sc, {"kind": "para", "index": p["index"]}
        for c in cells:
            sc = _label_score(c["text"], keys)
            if sc <= 0:
                continue
            same_key = ("cell", c["table"], c["row"], c["cell"])
            if sc >= 3:
                if same_key not in used and sc + 1 > best:
                    best, best_loc = sc + 1, {"kind": "cell", "table": c["table"],
                                              "row": c["row"], "cell": c["cell"]}
                continue
            nxt = next((x for x in cells
                        if x["table"] == c["table"] and x["row"] == c["row"]
                        and x["cell"] == c["cell"] + 1), None)
            if nxt and same_key not in used and sc + 2 > best \
                    and len(nxt["text"]) <= 16 and not _looks_like_label(nxt["text"]):
                best, best_loc = sc + 2, {"kind": "cell", "table": nxt["table"],
                                          "row": nxt["row"], "cell": nxt["cell"]}
            elif same_key not in used and sc > best:
                best, best_loc = sc, {"kind": "cell", "table": c["table"],
                                      "row": c["row"], "cell": c["cell"]}
        if best_loc and best >= 2:
            suggestions[field] = best_loc
            used.add(("para", best_loc["index"]) if best_loc["kind"] == "para"
                     else ("cell", best_loc["table"], best_loc["row"], best_loc["cell"]))
    return {
        "paragraphs": paras, "cells": cells, "suggestions": suggestions,
        "n_paragraphs": len(doc.paragraphs), "n_tables": len(doc.tables),
    }


def _fill_paragraph(p, value: str) -> bool:
    from copy import deepcopy
    from docx.oxml.ns import qn
    value = (value or "").strip()
    runs = list(p.runs)
    tgt = next((r for r in runs if "_" in r.text or "＿" in r.text), None)
    if tgt is not None:
        tgt.text = re.sub(r"[_＿]{2,}", value, tgt.text, count=1)
        for r in runs:
            if r is not tgt and ("_" in r.text or "＿" in r.text):
                r.text = re.sub(r"[_＿]{2,}", "", r.text)
        return True
    if not value:
        return False
    tail = (p.text or "").rstrip()
    prefix = "" if not tail or tail.endswith(("：", ":", " ")) else " "
    run = p.add_run(prefix + value)
    if runs:
        src = runs[-1]._element.find(qn("w:rPr"))
        if src is not None:
            run._element.insert(0, deepcopy(src))
    return True


def _fill_cell(cell, value: str) -> bool:
    value = (value or "").strip()
    if not value:
        return False
    ps = [p for p in cell.paragraphs if (p.text or "").strip()] or list(cell.paragraphs)
    if not ps:
        return False
    p = ps[0]
    if not (cell.text or "").strip():
        if p.runs:
            p.runs[0].text = value
            for r in p.runs[1:]:
                r.text = ""
        else:
            p.add_run(value)
        return True
    return _fill_paragraph(p, value)


def _strip_trailing_page_break(doc):
    from docx.oxml.ns import qn
    for p in reversed(doc.paragraphs):
        if (p.text or "").strip():
            return
        has_br = any(br.get(qn("w:type")) == "page" for br in p._element.iter(qn("w:br")))
        has_obj = next(iter(p._element.iter(qn("w:drawing"))), None) is not None
        if has_br and not has_obj:
            p._element.getparent().remove(p._element)
        else:
            return


def fill_template_cover(tpl_path: Path, info: dict, mapping: dict, out_path: Path) -> Path:
    """把封面信息填进课程模板，并在末尾补一个分节符（正文从新页开始）。"""
    import docx
    from docx.enum.section import WD_SECTION
    doc = docx.Document(str(tpl_path))
    for field, loc in (mapping or {}).items():
        value = (info.get(field) or "").strip()
        if not value or not isinstance(loc, dict):
            continue
        try:
            if loc.get("kind") == "para":
                i = int(loc["index"])
                if 0 <= i < len(doc.paragraphs):
                    _fill_paragraph(doc.paragraphs[i], value)
            elif loc.get("kind") == "cell":
                ti, ri, ci = int(loc["table"]), int(loc["row"]), int(loc["cell"])
                _fill_cell(doc.tables[ti].rows[ri].cells[ci], value)
        except (IndexError, KeyError, ValueError, TypeError):
            log(f"模板字段 {field} 填充失败：{loc}")
    _strip_trailing_page_break(doc)
    last = doc.sections[-1]
    new_sec = doc.add_section(WD_SECTION.NEW_PAGE)
    for attr in ("page_width", "page_height", "top_margin", "bottom_margin",
                 "left_margin", "right_margin", "header_distance", "footer_distance",
                 "orientation"):
        try:
            setattr(new_sec, attr, getattr(last, attr))
        except Exception:
            pass
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return out_path


def build_cover(t: "Task"):
    """生成封面：有课程模板就填模板，否则用内置版式。"""
    tpl = (t.path / t.cover_template) if t.cover_template else None
    if tpl and tpl.exists():
        fill_template_cover(tpl, t.info, t.cover_map, t.cover_path)
    else:
        build_cover_docx(t.info, t.cover_path)


def cover_lines(info: dict):
    """返回封面排版块列表（docx 与预览共用同一份规格）。"""
    blocks = []
    blocks.append({"type": "spacer", "pt": SPACER_PT})
    font_key, school_text, school_color = school_style(info)
    logo = school_logo_path()
    if font_key == "毛体" and logo is not None:
        # 毛体没有可分发字体，用图片素材；按用户选的颜色重新上色
        blocks.append({"type": "logo", "path": str(logo),
                       "data": logo_png(logo, school_color),
                       "cm": float(CONFIG.get("school_logo_cm") or 11.0),
                       "after": SCHOOL_AFTER_PT})
    else:
        ea = "华文行楷" if font_key == "毛体" else font_key
        blocks.append({"type": "school", "pt": 24, "ea": ea, "bold": False,
                       "text": school_text,
                       "color": school_color, "after": SCHOOL_AFTER_PT})
    main_title = cover_title(info.get("course", ""), info.get("title", ""))
    blocks.append({"type": "title", "pt": TITLE_PT, "ea": "黑体", "bold": True,
                   "text": main_title, "after": TITLE_AFTER_PT})
    sub = (info.get("title") or "").strip()
    if sub and sub != main_title:
        blocks.append({"type": "subtitle", "pt": SUBTITLE_PT, "ea": "黑体", "bold": False,
                       "text": sub, "after": SUB_AFTER_PT})
    rows = [
        ("姓名", info.get("name", "")),
        ("班级", info.get("cls", "")),
        ("学号", info.get("sid", "")),
        ("任课教师", info.get("teacher", "")),
    ]
    # 每个信息行单独判断：留空的字段整行省略。标签/下划线栏位宽度保持不变，
    # 多个字段同时填写时左边缘和下划线起止点仍然对齐。
    indent_pt = (TEXT_W_PT - (INFO_LABEL_EM + INFO_FIELD_EM) * INFO_PT) / 2
    for label, value in rows:
        value = (value or "").strip()
        if not value:
            continue
        head = _pad_to_em(f"{label}：", INFO_LABEL_EM)   # 冒号后补空格，让下划线起点一致
        field = _pad_to_em(value, INFO_FIELD_EM)
        blocks.append({"type": "info", "pt": INFO_PT, "ea": "宋体", "bold": False,
                       "text": head + field,
                       "segs": [(head, False), (field, True)],
                       "indent_pt": indent_pt, "align": "left",
                       "after": INFO_AFTER_PT})
    date = (info.get("date") or "").strip()
    if date:
        blocks.append({"type": "date", "pt": DATE_PT, "ea": "宋体", "bold": False,
                       "text": f"实验日期：{norm_date(date)}",
                       "before": DATE_BEFORE_PT})
    return blocks


# ---------------------------------------------------------------- 封面 DOCX
def build_cover_docx(info: dict, out_path: Path) -> Path:
    import docx
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.section import WD_SECTION
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    def set_font(run, ea="宋体", ascii_="Times New Roman"):
        run.font.name = ascii_
        rPr = run._element.get_or_add_rPr()
        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = OxmlElement("w:rFonts")
            rPr.append(rFonts)
        rFonts.set(qn("w:ascii"), ascii_)
        rFonts.set(qn("w:hAnsi"), ascii_)
        rFonts.set(qn("w:eastAsia"), ea)
        rFonts.set(qn("w:cs"), ascii_)

    doc = docx.Document()

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(PAGE["w_cm"]), Cm(PAGE["h_cm"])
    sec.top_margin, sec.bottom_margin = Cm(PAGE["top_cm"]), Cm(PAGE["bottom_cm"])
    sec.left_margin, sec.right_margin = Cm(PAGE["left_cm"]), Cm(PAGE["right_cm"])
    sec.header_distance, sec.footer_distance = Cm(PAGE["header_cm"]), Cm(PAGE["footer_cm"])

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    nfmt = normal.paragraph_format
    nfmt.space_before = Pt(0)
    nfmt.space_after = Pt(0)
    nfmt.line_spacing = 1.0

    for block in cover_lines(info):
        if block["type"] == "spacer":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(block["pt"])
            p.paragraph_format.line_spacing = Pt(1)
            continue
        if block["type"] == "logo":
            # 毛体校名：以图片形式插入（毛体没有对应的可分发字体），颜色已在 data 里染好
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            pf = p.paragraph_format
            pf.line_spacing = 1.0
            pf.space_before = Pt(0)
            pf.space_after = Pt(block.get("after", 0))
            src = io.BytesIO(block["data"]) if block.get("data") else block["path"]
            p.add_run().add_picture(src, width=Cm(block["cm"]))
            continue
        p = doc.add_paragraph()
        if block.get("align") == "left":
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.left_indent = Pt(block.get("indent_pt") or 0)
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf = p.paragraph_format
        pf.line_spacing = 1.0
        pf.space_before = Pt(block.get("before", 0))
        pf.space_after = Pt(block.get("after", 0))
        # 「姓名：张三」这类信息行：标签正常、值那一栏带下划线
        for txt, underlined in (block.get("segs") or [(block.get("text", ""), False)]):
            if not txt:
                continue
            run = p.add_run(txt)
            run.font.size = Pt(block["pt"])
            run.bold = bool(block["bold"])
            if underlined:
                run.underline = True
            if block.get("color"):
                from docx.shared import RGBColor
                run.font.color.rgb = RGBColor(*block["color"])
            set_font(run, block["ea"])

    # 封面之后分节，正文从第 2 页开始
    new_sec = doc.add_section(WD_SECTION.NEW_PAGE)
    new_sec.page_width, new_sec.page_height = Cm(PAGE["w_cm"]), Cm(PAGE["h_cm"])
    new_sec.top_margin, new_sec.bottom_margin = Cm(PAGE["top_cm"]), Cm(PAGE["bottom_cm"])
    new_sec.left_margin, new_sec.right_margin = Cm(PAGE["left_cm"]), Cm(PAGE["right_cm"])
    new_sec.header_distance, new_sec.footer_distance = Cm(PAGE["header_cm"]), Cm(PAGE["footer_cm"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return out_path


# ---------------------------------------------------------------- 封面预览 PNG
FONT_FILES = {
    "黑体": r"C:\Windows\Fonts\simhei.ttf",
    "宋体": r"C:\Windows\Fonts\simsun.ttc",
    "楷体": r"C:\Windows\Fonts\simkai.ttf",
    "仿宋": r"C:\Windows\Fonts\simfang.ttf",
    "微软雅黑": r"C:\Windows\Fonts\msyh.ttc",
    "华文行楷": r"C:\Windows\Fonts\STXINGKA.TTF",
    "华文新魏": r"C:\Windows\Fonts\STXINWEI.TTF",
}


def render_cover_png(info: dict, dpi: int = 150) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    scale = dpi / 72.0
    W, H = int(PAGE["w_cm"] / 2.54 * dpi), int(PAGE["h_cm"] / 2.54 * dpi)
    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)

    cx = W // 2
    y = PAGE["top_cm"] / 2.54 * dpi  # 正文起点（pt→px 统一用 dpi 换算）

    def font_of(ea, pt):
        path = FONT_FILES.get(ea, FONT_FILES["宋体"])
        return ImageFont.truetype(path, max(8, int(round(pt * scale))))

    for block in cover_lines(info):
        if block["type"] == "spacer":
            y += block["pt"] * scale
            continue
        if block["type"] == "logo":
            from PIL import Image
            if block.get("data"):
                logo = Image.open(io.BytesIO(block["data"])).convert("RGBA")
            else:
                logo = Image.open(block["path"]).convert("RGBA")
            w = block["cm"] / 2.54 * dpi
            h = w * logo.height / logo.width
            logo = logo.resize((int(round(w)), int(round(h))), Image.LANCZOS)
            img.paste(logo, (int(round(cx - w / 2)), int(round(y))), logo)
            y += h + block.get("after", 0) * scale
            continue
        f = font_of(block["ea"], block["pt"])
        if block.get("before"):
            y += block["before"] * scale
        line_h = block["pt"] * 1.32 * scale
        fill = "black"
        if block.get("color"):
            fill = tuple(block["color"])
        segs = block.get("segs")
        if segs:
            # 分段绘制，值那一栏下面画横线（与 DOCX 的下划线对应）；带左缩进的块从固定 x 起笔
            widths = [draw.textlength(t, font=f) for t, _ in segs]
            total = sum(widths)
            if block.get("indent_pt") is not None:
                x = PAGE["left_cm"] / 2.54 * dpi + block["indent_pt"] * scale
            else:
                x = cx - total / 2
            base_y = y + line_h / 2
            asc = f.getmetrics()[0]
            ul_w = max(1, int(round(block["pt"] * scale / 16)))
            for (txt, underlined), w in zip(segs, widths):
                if txt:
                    draw.text((x, base_y), txt, font=f, fill=fill, anchor="lm")
                if underlined and w > 0:
                    uy = base_y + asc * 0.34
                    draw.line([(x, uy), (x + w, uy)], fill=fill, width=ul_w)
                x += w
        else:
            draw.text((cx, y + line_h / 2), block["text"], font=f, fill=fill, anchor="mm")
        y += line_h
        if block.get("after"):
            y += block["after"] * scale

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- 工具函数
def safe_name(s: str, fallback="未命名", limit=40) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", (s or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        return fallback
    return s[:limit]


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def read_text_any(path: Path) -> str:
    for enc in ("utf-8-sig", "utf-8", "gbk", "utf-16"):
        try:
            return path.read_text(encoding=enc)
        except Exception:
            continue
    return path.read_bytes().decode("utf-8", "replace")


IMG_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
TEXT_EXT = {".md", ".markdown", ".txt", ".csv", ".json", ".py", ".c", ".h", ".cpp",
            ".java", ".m", ".v", ".hdl", ".log", ".err", ".cs", ".ps1", ".sh",
            ".html", ".htm", ".xml", ".yaml", ".yml"}
DOCX_EXT = {".docx", ".doc"}
PDF_EXT = {".pdf"}
PPTX_EXT = {".pptx"}
PPT_EXT = {".ppt"}
TEMPLATE_EXT = {".docx", ".doc", ".dotx", ".pdf"}
TEMPLATE_MAX_BYTES = 30 * 1024 * 1024

# 工程文件 / 压缩包（从 beta 分支合并）
ENG_KINDS = {
    "MATLAB": [".m", ".mlx", ".mat", ".fig", ".mlapp", ".mltbx"],
    "LabVIEW": [".vi", ".lvproj", ".lvlb", ".vim", ".ctl", ".rtm"],
    "CAD": [".dwg", ".dxf", ".step", ".stp", ".iges", ".igs", ".stl", ".jt",
            ".sldprt", ".sldasm", ".slddrw", ".ipt", ".iam", ".idw",
            ".prt", ".catpart", ".catproduct", ".catdrawing"],
    "EDA": [".pdsprj", ".dsn", ".ms12", ".ms13", ".ms14", ".schdoc", ".pcbdoc",
            ".prjpcb", ".brd", ".kicad_pcb", ".kicad_sch", ".sch", ".pcb", ".fzz"],
    "Keil工程": [".uvproj", ".uvprojx", ".uvopt", ".uvoptx", ".ewp", ".eww", ".ioc"],
    "HDL": [".vhd", ".vhdl", ".sv", ".qpf", ".qsf", ".qar", ".xpr", ".bit", ".sdc", ".xci"],
    "固件": [".hex", ".elf", ".axf", ".cof"],
    "Arduino": [".ino", ".pde"],
}
ARCHIVE_EXT = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".tbz", ".xz"}
ENG_TEXT_EXT = {".ino", ".pde", ".sv", ".vhd", ".vhdl", ".tcl", ".do", ".sdc",
                ".qsf", ".ioc", ".asm", ".dxf", ".hex", ".stl"}
ENG_TO_TEXT = {}
for _g, _exts in ENG_KINDS.items():
    for _e in _exts:
        ENG_TO_TEXT[_e] = _g
ARCHIVE_MAX_FILES = 500
ARCHIVE_MAX_BYTES = 800 * 1024 * 1024

MATERIAL_EXT = (IMG_EXT | PDF_EXT | DOCX_EXT | PPTX_EXT | PPT_EXT | TEXT_EXT |
                ARCHIVE_EXT | set(ENG_TEXT_EXT) | set(ENG_TO_TEXT))
FOLDER_MAX_FILES = 200
FOLDER_MAX_FILE_BYTES = 80 * 1024 * 1024
FOLDER_MAX_TOTAL_BYTES = 300 * 1024 * 1024
SKIP_DIR_NAMES = {".git", ".svn", "node_modules", "__pycache__", ".venv", "venv",
                  ".idea", ".vscode", "System Volume Information"}

MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(\s*([^)\s]+)")
HTML_IMG_RE = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.I)


def kind_of(ext: str) -> str:
    ext = ext.lower()
    if ext in IMG_EXT:
        return "图片"
    if ext in PDF_EXT:
        return "PDF"
    if ext in DOCX_EXT:
        return "Word"
    if ext in PPTX_EXT or ext in PPT_EXT:
        return "PPT"
    if ext in TEXT_EXT or ext in ENG_TEXT_EXT:
        return "文本"
    if ext in ENG_TO_TEXT:
        return ENG_TO_TEXT[ext]
    if ext in ARCHIVE_EXT:
        return "压缩包"
    return "其它"


# ---------------------------------------------------------------- 任务
def redact_text(text: str, values) -> str:
    """把个人信息原文替换成等长星号（日志、回答、落盘记录用）。"""
    for v in values or []:
        if v and v in text:
            text = text.replace(v, "*" * len(v))
    return text


class RunState:
    def __init__(self):
        self.state = "idle"          # idle | running | done | failed | canceled
        self.lines = []              # [seq, stream, text]
        self.lock = threading.Lock()
        self.proc = None
        self.started = None
        self.finished = None
        self.exit_code = None
        self.answer = ""
        self.prompt_path = ""
        self.pct = 0                 # 进度条走到过的最大值（只进不退）
        self.redact = []             # 日志脱敏用的个人信息原文
        self.last_output = None      # DSH 最近一次输出（判断是否真的开始干活）
        self.session_id = ""
        self.streamed_text = ""
        self.pause_requested = False
        self.cancel_requested = False
        self.pause_reason = ""
        self.usage = {
            "inputTokens": 0, "outputTokens": 0,
            "cacheReadTokens": 0, "cacheWriteTokens": 0,
            "totalTokens": 0, "steps": 0,
        }

    def add(self, stream: str, text: str):
        text = text.rstrip("\r\n")
        if not text:
            return
        if stream in ("stdout", "stderr"):
            self.last_output = time.time()
        if self.redact:
            text = redact_text(text, self.redact)
        with self.lock:
            self.lines.append([len(self.lines), stream, text])

    def add_usage(self, usage: dict):
        if not isinstance(usage, dict):
            return
        def num(key):
            try:
                return int(usage.get(key) or 0)
            except (TypeError, ValueError):
                return 0
        fields = {k: num(k) for k in
                  ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens")}
        total = num("totalTokens") or sum(fields.values())
        for k, v in fields.items():
            self.usage[k] += v
        self.usage["totalTokens"] += total
        self.usage["steps"] += 1

    def handle_event(self, ev: dict):
        """把 DSH headless --json 的 run event 转成日志、回答和 token 统计。"""
        typ = str(ev.get("type") or "")
        if typ == "session":
            sid = str(ev.get("sessionId") or "").strip()
            if sid:
                self.session_id = sid
                self.add("app", f"DSH session：{sid}")
        elif typ == "thinking":
            text = str(ev.get("text") or "").strip()
            if text:
                self.add("stderr", text)
        elif typ == "text":
            text = str(ev.get("text") or "")
            if text:
                if self.redact:
                    text = redact_text(text, self.redact)
                self.streamed_text += text
                self.answer = self.streamed_text
                self.add("stdout", text)
        elif typ == "final":
            text = str(ev.get("text") or "")
            if text:
                if self.redact:
                    text = redact_text(text, self.redact)
                self.answer = text
                if not self.streamed_text:
                    self.add("stdout", text)
        elif typ == "status":
            if ev.get("phase") == "step_end" and isinstance(ev.get("usage"), dict):
                usage = ev["usage"]
                self.add_usage(usage)
                def num(key):
                    try:
                        return int(usage.get(key) or 0)
                    except (TypeError, ValueError):
                        return 0
                parts = [f"输入 {num('inputTokens'):,}", f"输出 {num('outputTokens'):,}"]
                if num("cacheReadTokens"):
                    parts.append(f"缓存读 {num('cacheReadTokens'):,}")
                if num("cacheWriteTokens"):
                    parts.append(f"缓存写 {num('cacheWriteTokens'):,}")
                step = ev.get("step", "?")
                self.add("app", f"Token（第 {step} 步）：" + " · ".join(parts) +
                         f"；累计 {self.usage['totalTokens']:,}")
        elif typ == "tool_call":
            tool = str(ev.get("tool") or "tool")
            detail = json.dumps(ev.get("input"), ensure_ascii=False) if ev.get("input") is not None else ""
            if len(detail) > 800:
                detail = detail[:800] + "…"
            self.add("app", f"🔧 {tool} {detail}".rstrip())
        elif typ == "tool_result":
            result = ev.get("result")
            if not isinstance(result, str):
                result = json.dumps(result, ensure_ascii=False) if result is not None else ""
            if len(result) > 4000:
                result = result[:4000] + "…"
            stream = "error" if str(ev.get("status") or "").lower() in ("failed", "error") else "stdout"
            if result:
                self.add(stream, result)
        elif typ == "error":
            self.add("error", str(ev.get("message") or json.dumps(ev, ensure_ascii=False)))
        else:
            self.add("stdout", json.dumps(ev, ensure_ascii=False))

    def snapshot(self, start: int = 0):
        with self.lock:
            return self.lines[start:], len(self.lines)


class Task:
    def __init__(self, tid: str, path: Path, info: dict, kind: str = "report"):
        self.id = tid
        self.path = path
        self.info = info
        self.kind = kind if kind in ("report", "notes") else "report"
        self.opts = {}               # {outname, course_key, export_pdf, extra}
        self.materials = []          # [{name, path(rel), kind, size, text, note, pages, images, role}]
        self.template = None         # 教师提供的实验报告模板（可选）
        self.last_usage = {}         # 上一次运行的 token 统计（历史任务用）
        self.paused = None           # 暂停中的 DSH 会话（可继续）
        self._replay = None          # 自动复现状态（懒加载）
        self.replay_info = {}        # 最近一次复现的持久化摘要
        self.cover_template = ""     # 课程封面模板文件名
        self.cover_map = {}          # 封面字段 → 模板位置
        self.run = RunState()
        self.created = datetime.now().isoformat(timespec="seconds")

    # -- 目录
    @property
    def mat_dir(self) -> Path:
        return self.path / "材料"

    @property
    def txt_dir(self) -> Path:
        return self.mat_dir / "抽取文本"

    @property
    def img_dir(self) -> Path:
        return self.mat_dir / "附件图"

    @property
    def out_dir(self) -> Path:
        return self.path / "输出"

    @property
    def cover_path(self) -> Path:
        return self.path / "封面.docx"

    @property
    def template_dir(self) -> Path:
        return self.path / "模板"

    @property
    def replay_dir(self) -> Path:
        return self.path / "复现"

    @property
    def is_note(self) -> bool:
        return self.kind == "notes"

    @property
    def note_dir(self) -> Path:
        """复习笔记交付目录（skill 默认的 复习笔记/ 结构）。"""
        return self.out_dir / "复习笔记"

    @property
    def work_dir(self) -> Path:
        return self.path / "_work"

    def replay_state(self) -> replay_engine.ReplayState:
        if self._replay is None:
            self._replay = replay_engine.ReplayState()
            if self.replay_info:
                st = self._replay
                st.state = self.replay_info.get("state") or "idle"
                st.summary = self.replay_info.get("summary") or ""
                st.finished = self.replay_info.get("finished") or ""
                st.pct = int(self.replay_info.get("pct") or 0)
                st.stage = self.replay_info.get("stage") or ""
                st.artifacts = list(self.replay_info.get("artifacts") or [])
        return self._replay

    def init_dirs(self):
        for d in (self.mat_dir, self.txt_dir, self.img_dir, self.out_dir,
                  self.template_dir, self.replay_dir, self.work_dir):
            d.mkdir(parents=True, exist_ok=True)

    # -- 持久化
    def save(self):
        data = {
            "id": self.id, "info": self.info, "created": self.created,
            "kind": self.kind,
            "opts": self.opts,
            "materials": self.materials,
            "template": self.template,
            "last_usage": self.last_usage,
            "paused": self.paused,
            "replay_info": self.replay_info,
            "cover_template": self.cover_template,
            "cover_map": self.cover_map,
        }
        try:
            (self.path / "task.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        except Exception:
            log("task.json 写入失败\n" + traceback.format_exc())

    @classmethod
    def load(cls, path: Path) -> "Task | None":
        fp = path / "task.json"
        if not fp.exists():
            return None
        try:
            data = json.loads(fp.read_text("utf-8"))
        except Exception:
            return None
        t = cls(data.get("id") or path.name, path, data.get("info") or {},
                kind=data.get("kind") or "report")
        t.opts = data.get("opts") or {}
        t.materials = data.get("materials") or []
        t.template = data.get("template") or None
        t.last_usage = data.get("last_usage") or {}
        t.paused = data.get("paused") or None
        t.replay_info = data.get("replay_info") or {}
        t.cover_template = data.get("cover_template") or ""
        t.cover_map = data.get("cover_map") or {}
        if isinstance(t.paused, dict):
            u = dict(t.run.usage)
            src = t.paused.get("usage") or {}
            for k in u:
                try:
                    u[k] = int(src.get(k) or 0)
                except (TypeError, ValueError):
                    pass
            t.run.usage = u
            t.run.state = "paused"
            t.run.session_id = str(t.paused.get("session_id") or "")
            t.run.pause_reason = str(t.paused.get("reason") or "")
            try:
                t.run.pct = int(t.paused.get("pct") or 0)
            except (TypeError, ValueError):
                t.run.pct = 0
            t.last_usage = dict(u)
        t.created = data.get("created") or ""
        return t

    def progress(self) -> dict:
        """进度：产物里程碑优先，写作期用时间估算兜住。

        100% 只有一个含义：实验报告已经完成——主 DOCX 已落盘，或 PDF 已导出。
        DOCX 还在写、DSH 还没退出时，最多停在 96%，不会提前报 100%。
        """
        if self.is_note:
            return self.note_progress()
        st = self.run.state
        out = self.out_dir
        docx = pdf = False
        # 重跑时输出目录里可能还留着上一轮的文件；只把本轮开始后写出的文件算作产物
        started_ts = None
        if self.run.started:
            try:
                started_ts = datetime.fromisoformat(self.run.started).timestamp() - 2
            except ValueError:
                started_ts = None
        if out.exists():
            try:
                for f in out.iterdir():
                    # 跳过 Word 的 ~$ 临时文件和空文件，避免把半成品当成报告
                    if not f.is_file() or f.name.startswith("~$"):
                        continue
                    try:
                        stat = f.stat()
                        if stat.st_size <= 0:
                            continue
                        if started_ts is not None and stat.st_mtime < started_ts:
                            continue
                    except OSError:
                        continue
                    if f.suffix.lower() == ".docx":
                        docx = True
                    elif f.suffix.lower() == ".pdf":
                        pdf = True
            except OSError:
                pass

        elapsed = 0.0
        if self.run.started:
            try:
                # started 是 ISO 字符串（也会写进运行记录），这里必须先转成 datetime
                started_dt = datetime.fromisoformat(self.run.started)
                elapsed = max(0.0, (datetime.now() - started_dt).total_seconds())
            except (TypeError, ValueError):
                elapsed = 0.0

        export_pdf = bool((self.opts or {}).get("export_pdf", True))
        complete = False
        if st == "idle" and (docx or pdf):
            # 服务重启后加载的历史任务：输出目录里已有报告，说明上次已经完成
            complete = True
            pct, stage = 100, "报告已完成"
        elif st == "done":
            complete = docx or pdf
            if complete:
                pct, stage = 100, "报告已完成"
            else:
                pct, stage = 98, "完成，但没找到报告文件"
        elif st == "paused":
            pct = min(95, max(self.run.pct, 5))
            reason = self.run.pause_reason or (self.paused or {}).get("reason", "")
            stage = f"已暂停：{reason}" if reason else "已暂停，等待用户操作"
        elif pdf:
            # PDF 只有模型交付 DOCX 后才会生成，因此它出现就代表报告已经完成
            complete = True
            pct, stage = 100, "报告已完成"
        elif st == "canceled":
            pct, stage = self.run.pct, "已中止"
        elif st == "failed":
            pct, stage = self.run.pct, "生成失败"
        elif docx:
            pct = 96
            if self.run.exit_code is None:
                stage = "正文已生成，等待 DSH 收尾"
            elif export_pdf:
                stage = "正文已生成，正在导出 PDF"
            else:
                stage = "正文已生成，正在收尾"
        elif st == "running":
            pct = 8 + 84 * min(1.0, elapsed / EXPECTED_SECONDS)
            pct = min(92, pct)
            if not self.run.last_output and elapsed < 20:
                stage = "启动 DSH"
            elif elapsed < 15:
                stage = "加载 skill · 读取材料"
            else:
                stage = "AI 正在撰写正文"
        else:
            pct, stage = 0, "未开始"

        pct = int(min(100, max(0, round(pct))))
        if complete:
            pct = max(pct, self.run.pct)
            self.run.pct = pct
        elif st == "running":
            # 写作期间只进不退，但没完成前最高只到 99%
            pct = max(pct, min(self.run.pct, 99))
            self.run.pct = pct
        else:
            # done/failed/canceled/idle：没有完成就不能显示 100%
            pct = min(pct, 99)

        return {
            "pct": pct,
            "stage": stage,
            "state": st,
            "elapsed": int(elapsed),
            "complete": complete,
            "export_pdf": export_pdf,
            "steps": self._progress_steps(st, docx, pdf, export_pdf, complete),
        }

    def _progress_steps(self, st: str, docx: bool, pdf: bool,
                        export_pdf: bool, complete: bool) -> list:
        """给前端渲染的步骤清单；每步只表达确定的状态。"""
        def state_of(done: bool, active: bool = False) -> str:
            if done:
                return "done"
            if active:
                return "active"
            if st == "failed":
                return "failed"
            if st == "canceled":
                return "canceled"
            if st == "paused":
                return "paused"
            return "pending"

        write_done = docx or complete or st == "done"
        pdf_done = pdf
        pdf_skipped = not export_pdf and not pdf
        if pdf_done:
            pdf_state = "done"
        elif pdf_skipped:
            pdf_state = "skipped"
        elif docx and st == "running":
            pdf_state = "active"
        elif st == "done" and docx and not pdf:
            pdf_state = "failed"
        else:
            pdf_state = state_of(False)

        if docx or complete:
            docx_state = "done"
        elif st == "done":
            docx_state = "failed"
        else:
            docx_state = state_of(False)

        finish_state = "done" if complete else state_of(False)
        if not complete and st == "done":
            finish_state = "failed"

        return [
            {"key": "start", "label": "启动 DSH",
             "state": "done" if (self.run.started or complete) else
                      state_of(False, st == "running")},
            {"key": "write", "label": "读取材料 · 撰写正文",
             "state": state_of(write_done, st == "running" and not docx)},
            {"key": "docx", "label": "生成 DOCX", "state": docx_state},
            {"key": "pdf", "label": "导出 PDF" if export_pdf else "PDF（未勾选）",
             "state": pdf_state},
            {"key": "finish", "label": "报告完成", "state": finish_state},
        ]

    def note_progress(self) -> dict:
        """复习笔记进度：以 复习笔记/ 下的 Markdown 产物为里程碑。"""
        st = self.run.state
        nd = self.note_dir
        mds = []
        if nd.exists():
            try:
                mds = [p for p in nd.rglob("*.md") if p.is_file() and p.stat().st_size > 0]
            except OSError:
                mds = []
        analysis = any(p.name.startswith("00-") for p in mds)
        appendix = any(p.name.startswith("99-") for p in mds)
        chapters = [p for p in mds
                    if re.match(r"^\d{2}-", p.name)
                    and not p.name.startswith(("00-", "99-"))]
        outline = (self.work_dir / "课件大纲.md").is_file()
        has_output = bool(mds)
        deliverable = bool(chapters) and (analysis or appendix)

        elapsed = 0.0
        if self.run.started:
            try:
                elapsed = max(0.0, (datetime.now()
                                    - datetime.fromisoformat(self.run.started)).total_seconds())
            except (TypeError, ValueError):
                elapsed = 0.0

        complete = False
        if st == "idle" and deliverable:
            # 服务重启后加载的历史任务：输出目录里已有完整笔记，说明上次已经完成
            complete = True
            pct, stage = 100, "复习笔记已完成"
        elif st == "done":
            complete = deliverable
            pct, stage = (100, "复习笔记已完成") if complete else (98, "完成，但笔记不完整")
        elif st == "paused":
            pct = min(95, max(self.run.pct, 5))
            reason = self.run.pause_reason or (self.paused or {}).get("reason", "")
            stage = f"已暂停：{reason}" if reason else "已暂停，等待用户操作"
        elif st == "canceled":
            pct, stage = self.run.pct, "已中止"
        elif st == "failed":
            pct, stage = self.run.pct, "生成失败"
        elif has_output:
            pct = 55 + min(38, len(chapters) * 3 + (6 if analysis else 0)
                           + (5 if appendix else 0))
            pct = min(96, pct)
            stage = "附录与自检" if appendix else "逐章撰写笔记"
        elif st == "running":
            pct = min(50, 8 + 42 * min(1.0, elapsed / EXPECTED_NOTE_SECONDS))
            if not self.run.last_output and elapsed < 20:
                stage = "启动 DSH"
            elif elapsed < 15:
                stage = "加载 skill · 抽取课件"
            else:
                stage = "分析课件与考频"
        else:
            pct, stage = 0, "未开始"

        pct = int(min(100, max(0, round(pct))))
        if complete:
            pct = max(pct, self.run.pct)
            self.run.pct = pct
        elif st == "running":
            pct = max(pct, min(self.run.pct, 99))
            self.run.pct = pct
        else:
            pct = min(pct, 99)

        def state_of(done: bool, active: bool = False) -> str:
            if done:
                return "done"
            if active:
                return "active"
            if st in ("failed", "canceled", "paused"):
                return st
            return "pending"

        chapters_done = complete or appendix
        steps = [
            {"key": "start", "label": "启动 DSH",
             "state": state_of(bool(self.run.started or complete), st == "running")},
            {"key": "outline", "label": "抽取课件 · 建立大纲",
             "state": state_of(outline or bool(mds), st == "running" and not outline)},
            {"key": "analysis", "label": "分析考点 · 统计考频",
             "state": state_of(analysis, bool(outline) and st == "running" and not analysis)},
            {"key": "chapters", "label": "逐章撰写笔记",
             "state": state_of(chapters_done, analysis and st == "running" and not appendix)},
            {"key": "appendix", "label": "附录 · 公式口诀",
             "state": state_of(appendix, bool(chapters) and st == "running" and not appendix)},
            {"key": "finish", "label": "笔记完成",
             "state": "done" if complete else ("failed" if st == "done" else state_of(False))},
        ]
        return {
            "pct": pct, "stage": stage, "state": st,
            "elapsed": int(elapsed), "complete": complete,
            "export_pdf": False, "steps": steps,
            "chapters": len(chapters), "files": len(mds),
        }

    def note_files(self) -> list:
        """复习笔记产物列表（Markdown / 图片 / 绘图脚本），路径相对任务目录。"""
        out = []
        if not self.out_dir.exists():
            return out
        try:
            for f in sorted(self.out_dir.rglob("*")):
                if not f.is_file() or f.name.startswith("~$"):
                    continue
                if f.suffix.lower() not in {".md", ".png", ".jpg", ".jpeg",
                                            ".py", ".csv", ".docx", ".pdf"}:
                    continue
                try:
                    size = human_size(f.stat().st_size)
                except OSError:
                    continue
                out.append({
                    "name": f.name,
                    "path": f.relative_to(self.path).as_posix(),
                    "rel": f.relative_to(self.out_dir).as_posix(),
                    "size": size,
                    "mtime": f.stat().st_mtime,
                    "is_dir": False,
                })
        except OSError:
            pass
        return out

    def usage(self):
        """当前/最近一次运行的 token 统计。"""
        if self.run.state == "running" or self.run.usage.get("steps"):
            return self.run.usage
        return self.last_usage or self.run.usage

    def public(self):
        if self.is_note:
            files = self.note_files()
        else:
            files = []
            if self.out_dir.exists():
                for f in sorted(self.out_dir.iterdir()):
                    if f.is_file() and f.suffix.lower() in {".docx", ".pdf", ".md", ".png", ".jpg"}:
                        files.append({"name": f.name,
                                      "path": f.relative_to(self.path).as_posix(),
                                      "size": human_size(f.stat().st_size),
                                      "mtime": f.stat().st_mtime})
        return {
            "id": self.id,
            "kind": self.kind,
            "info": self.info,
            "opts": self.opts,
            "created": self.created,
            "dir": str(self.path),
            "cover": (str(self.cover_path) if self.cover_path.exists()
                      and not self.is_note else None),
            "cover_template": self.cover_template or None,
            "materials": self.materials,
            "template": self.template,
            "files": files,
            "note_dir": str(self.note_dir) if self.is_note else None,
            "progress": self.progress(),
            "run": {
                "state": self.run.state,
                "started": self.run.started,
                "finished": self.run.finished,
                "exit": self.run.exit_code,
                "answer": self.run.answer,
                "usage": self.usage(),
                "pause_reason": self.run.pause_reason or (self.paused or {}).get("reason", ""),
            },
            "replay": self.replay_state().public(),
        }


TASK_INDEX: dict[str, Task] = {}
INDEX_LOCK = threading.Lock()


def new_task(info: dict, kind: str = "report") -> Task:
    # 目录名保持纯 ASCII；中文信息存在 task.json 里用于展示。
    # 工作区本身的 ACL（WRITE_DAC/WRITE_OWNER）由安装器或用户保证。
    stamp = "t" + datetime.now().strftime("%y%m%d-%H%M%S")
    base = TASKS / stamp
    path, n = base, 1
    while path.exists():
        n += 1
        path = TASKS / f"{stamp}-{n}"
    path.mkdir(parents=True, exist_ok=True)
    tid = path.name
    t = Task(tid, path, dict(info), kind=kind)
    t.init_dirs()
    t.save()
    with INDEX_LOCK:
        TASK_INDEX[tid] = t
    return t


def get_task(tid: str) -> Task | None:
    with INDEX_LOCK:
        t = TASK_INDEX.get(tid)
    if t:
        return t
    p = TASKS / tid
    if p.exists():
        t = Task.load(p)
        if t:
            with INDEX_LOCK:
                TASK_INDEX[tid] = t
            return t
    return None


def delete_task(t: Task) -> dict:
    """删掉一个任务：先停掉在跑的 dsh，再把整个任务目录连文件夹一起删。"""
    sid = t.run.session_id or (t.paused or {}).get("session_id") or ""
    if t.run.state == "running" and t.run.proc:
        kill_tree(t.run.proc.pid)
        t.run.state = "canceled"
    try:
        rst = t.replay_state()
        if rst.state == "running":
            rst.cancel.set()
            for pid in list(rst.pids):
                kill_tree(pid)
    except Exception:
        pass
    # 只允许删 TASKS 里面的目录
    target = t.path.resolve()
    root = TASKS.resolve()
    if target == root or root not in target.parents:
        return {"ok": False, "error": f"拒绝删除任务目录之外的路径：{target}"}
    try:
        shutil.rmtree(target)
    except Exception as e:
        log(f"删除任务目录失败：{target}\n{traceback.format_exc()}")
        return {"ok": False, "error": f"删除失败：{e}"}
    with INDEX_LOCK:
        TASK_INDEX.pop(t.id, None)
    if sid:
        threading.Thread(target=lambda: cleanup_dsh_session(sid), daemon=True).start()
    return {"ok": True, "deleted": str(target), "id": t.id}


# ---------------------------------------------------------------- 材料入库
def _copy_image(src: Path, t: Task, prefix: str) -> dict:
    t.img_dir.mkdir(parents=True, exist_ok=True)
    name = f"{prefix}_{safe_name(src.stem, 'img', 30)}{src.suffix.lower()}"
    dst = t.img_dir / name
    n = 1
    while dst.exists():
        n += 1
        dst = t.img_dir / f"{prefix}_{safe_name(src.stem, 'img', 30)}_{n}{src.suffix.lower()}"
    shutil.copy2(src, dst)
    try:
        from PIL import Image
        with Image.open(dst) as im:
            size = f"{im.width}×{im.height}"
            mode = im.mode
    except Exception:
        size, mode = "", ""
    rel = dst.relative_to(t.path).as_posix()
    return {"name": dst.name, "path": rel, "size": size, "mode": mode}


def collect_folder_files(folder: Path, warn: list) -> list[Path]:
    """递归收集文件夹里可入库的实验材料（图片/PDF/Word/文本）。"""
    found = []
    skipped = skipped_big = 0
    total = 0
    try:
        entries = sorted(folder.rglob("*"), key=lambda p: str(p).lower())
    except OSError as e:
        warn.append(f"{folder}：读取失败（{e}）")
        return []
    for p in entries:
        try:
            if not p.is_file():
                continue
            rel = p.relative_to(folder)
            if any(part.startswith(".") for part in rel.parts):
                continue
            if any(part in SKIP_DIR_NAMES for part in rel.parts[:-1]):
                continue
            if p.name.startswith("~$") or p.name.lower() in ("thumbs.db", "desktop.ini"):
                continue
            if p.suffix.lower() not in MATERIAL_EXT:
                skipped += 1
                continue
            size = p.stat().st_size
            if size > FOLDER_MAX_FILE_BYTES:
                skipped_big += 1
                continue
            if total + size > FOLDER_MAX_TOTAL_BYTES:
                warn.append(f"{folder}：内容超过 {FOLDER_MAX_TOTAL_BYTES // (1024 * 1024)} MB，已停止继续读取")
                break
            found.append(p)
            total += size
            if len(found) >= FOLDER_MAX_FILES:
                warn.append(f"{folder}：文件超过 {FOLDER_MAX_FILES} 个，只读取前 {FOLDER_MAX_FILES} 个")
                break
        except OSError:
            continue
    if skipped:
        warn.append(f"{folder}：跳过 {skipped} 个不支持的文件")
    if skipped_big:
        warn.append(f"{folder}：跳过 {skipped_big} 个超过 {FOLDER_MAX_FILE_BYTES // (1024 * 1024)} MB 的文件")
    return found


def _arc_member_ok(name: str) -> bool:
    """拒绝压缩包里的绝对路径 / 上跳路径（zip-slip），以及系统垃圾文件。"""
    if not name or name.endswith("/"):
        return False
    parts = re.split(r"[\\/]+", name)
    if any(p in ("..",) for p in parts):
        return False
    if name.startswith(("/", "\\")) or (len(name) > 1 and name[1] == ":"):
        return False
    base = parts[-1]
    if base.startswith(("__MACOSX", ".DS_Store", "Thumbs.db", "~$")):
        return False
    return True


def _7z_or_winrar() -> list:
    for tool in (replay_engine.find_tool("sevenzip"), replay_engine.find_tool("winrar")):
        if tool and Path(tool).exists():
            return [tool]
    return []


def extract_archive(src: Path, dest: Path, warn: list, depth: int = 0) -> list:
    """解压 zip/tar/gz/7z/rar，返回其中的普通文件。"""
    ext = src.suffix.lower()
    stem = src.stem.lower()
    dest.mkdir(parents=True, exist_ok=True)
    files = []
    if depth > 3:
        warn.append(f"{src.name}：嵌套压缩包超过 3 层，不再深入解包")
        return files

    def _guard(n_files: int, n_bytes: int):
        if n_files > ARCHIVE_MAX_FILES:
            raise ValueError(f"解出的文件超过 {ARCHIVE_MAX_FILES} 个，已中止")
        if n_bytes > ARCHIVE_MAX_BYTES:
            raise ValueError("解出的内容超过 800MB，已中止")

    if ext == ".zip":
        import zipfile
        n_f = n_b = 0
        with zipfile.ZipFile(src) as z:
            for info in z.infolist():
                if info.is_dir() or not _arc_member_ok(info.filename):
                    continue
                n_f += 1
                n_b += info.file_size
                _guard(n_f, n_b)
                target = dest / Path(info.filename.replace("\\", "/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as fsrc, open(target, "wb") as fdst:
                    shutil.copyfileobj(fsrc, fdst)
                files.append(target)
    elif ext in (".tar", ".tgz", ".tbz") or (ext in (".gz", ".bz2", ".xz") and stem.endswith(".tar")):
        import tarfile
        n_f = n_b = 0
        with tarfile.open(src) as tf:
            for info in tf:
                if not info.isfile() or not _arc_member_ok(info.name):
                    continue
                n_f += 1
                n_b += info.size
                _guard(n_f, n_b)
                target = dest / Path(info.name.replace("\\", "/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                with tf.extractfile(info) as fsrc, open(target, "wb") as fdst:
                    shutil.copyfileobj(fsrc, fdst)
                files.append(target)
    elif ext in (".gz", ".xz", ".bz2"):
        import bz2
        import gzip
        import lzma
        opener = {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}[ext]
        out = dest / src.stem
        with opener(src, "rb") as fsrc, open(out, "wb") as fdst:
            shutil.copyfileobj(fsrc, fdst, length=1024 * 1024)
        files.append(out)
    elif ext in (".7z", ".rar"):
        tools = _7z_or_winrar()
        if not tools:
            warn.append(f"{src.name}：系统里没有 7-Zip / WinRAR，无法解包（装一个 7-Zip 即可支持）")
            return files
        tool = tools[0]
        cmd = [tool, "x", f"-o{dest}", "-y", str(src)]
        if "winrar" in tool.lower():
            cmd = [tool, "x", "-ibck", "-y", str(src), str(dest) + "\\"]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=600,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:
            warn.append(f"{src.name}：解包工具运行失败（{e}）")
            return files
        if r.returncode != 0 or not any(dest.iterdir()):
            tail = decode_bytes(r.stderr) or decode_bytes(r.stdout)
            warn.append(f"{src.name}：解包失败（{tail.strip().splitlines()[-1][:120] if tail.strip() else '未知原因'}）")
            return files
        for p in sorted(dest.rglob("*")):
            if p.is_file() and _arc_member_ok(str(p.relative_to(dest))):
                files.append(p)
    else:
        warn.append(f"{src.name}：暂不支持的压缩格式")
        return files

    total = sum(f.stat().st_size for f in files if f.exists())
    _guard(len(files), total)
    return files


def dxf_summary(path: Path, max_chars: int = 60000) -> str:
    try:
        text = read_text_any(path)
    except Exception as e:
        return f"（DXF 读取失败：{e}）"
    lines = text.splitlines()
    sections, layers, entities = [], [], {}
    in_entities = False
    prev0 = ""
    i = 0
    n = len(lines)
    while i + 1 < n and i * 2 < max_chars * 4:
        code = lines[i].strip()
        val = lines[i + 1].strip()
        if code == "2" and prev0 == "SECTION":
            sections.append(val)
            in_entities = val.upper() == "ENTITIES"
        if code == "2" and prev0 == "LAYER":
            layers.append(val)
        if code == "0" and in_entities and val and not val.startswith("EOF"):
            entities[val.upper()] = entities.get(val.upper(), 0) + 1
        prev0 = val if code == "0" else prev0
        i += 2
    out = [f"DXF 文件摘要（自动提取）：共 {len(lines)} 行文本",
           f"段（SECTION）：{', '.join(sections) or '—'}"]
    if layers:
        out.append(f"图层（LAYER）：{', '.join(layers[:40])}" + ("…" if len(layers) > 40 else ""))
    if entities:
        tops = sorted(entities.items(), key=lambda kv: -kv[1])[:20]
        out.append("实体统计：" + "，".join(f"{k}×{v}" for k, v in tops))
    out.append("（DXF 为文本格式，完整内容见原文件）")
    return "\n".join(out)


def _analyze_entry(t: Task, dst: Path, entry: dict, warn: list, orig_parent: Path,
                   extract_range: str = ""):
    """对一个已在任务目录里的文件做内容抽取（不复制）。"""
    ext = dst.suffix.lower()
    if ext in IMG_EXT:
        from PIL import Image
        with Image.open(dst) as im:
            entry["note"] = f"图片 {im.width}×{im.height}"
            entry["px"] = f"{im.width}×{im.height}"

    elif ext in TEXT_EXT or ext in ENG_TEXT_EXT:
        if ext == ".dxf":
            text = dxf_summary(dst)
            entry["note"] = "CAD 图纸 DXF（已提取图层/实体摘要）"
        elif ext == ".hex":
            text = read_text_any(dst)[:40000]
            entry["note"] = f"烧录文件 HEX（{len(text)} 字符，通常只需知道其存在）"
        else:
            text = read_text_any(dst)
            refs = MD_IMG_RE.findall(text) + HTML_IMG_RE.findall(text)
            picked = 0
            for ref in refs:
                p = _resolve_ref(ref, orig_parent)
                if p and p.exists() and p.suffix.lower() in IMG_EXT:
                    entry["images"].append(_copy_image(p, t, safe_name(dst.stem, "材料", 20)))
                    picked += 1
            extra = f"，关联图片 {picked} 张" if picked else ""
            if ext in ENG_TO_TEXT:
                entry["note"] = f"{ENG_TO_TEXT[ext]} 文件，{len(text)} 字{extra}"
            else:
                entry["note"] = f"{len(text)} 字{extra}"
        txt = t.txt_dir / f"{dst.stem}.txt"
        txt.write_text(text, "utf-8")
        entry["text"] = txt.relative_to(t.path).as_posix()

    elif ext in PDF_EXT:
        text, pages, used, range_warn = extract_pdf(dst, extract_range)
        entry["pages"] = pages
        entry["range"] = extract_range
        entry["used_pages"] = used
        if range_warn:
            warn.append(f"{dst.name}：{range_warn}")
        checks = len(used) or 1
        if len(re.sub(r"\s", "", text)) < 30 * max(1, checks):
            entry["note"] = (f"共 {pages} 页"
                             + (f"，已抽取第 {format_page_ranges(used)} 页" if extract_range else "")
                             + "，未提取到文字（可能是扫描件），建议补图片")
            warn.append(f"{dst.name}：PDF 无文字层，可能是扫描件")
        elif extract_range:
            entry["note"] = (f"共 {pages} 页，已抽取第 {format_page_ranges(used)} 页"
                             f"（{len(used)} 页，{len(text)} 字）")
        else:
            entry["note"] = f"{pages} 页，已抽取 {len(text)} 字"
        txt = t.txt_dir / f"{dst.stem}.txt"
        txt.write_text(text, "utf-8")
        entry["text"] = txt.relative_to(t.path).as_posix()

    elif ext in PPTX_EXT:
        text, slides, used, imgs, range_warn = extract_pptx(dst, t, extract_range)
        entry["pages"] = slides
        entry["range"] = extract_range
        entry["used_pages"] = used
        entry["images"] = imgs
        if range_warn:
            warn.append(f"{dst.name}：{range_warn}")
        if extract_range:
            entry["note"] = (f"共 {slides} 张幻灯片，已抽取第 {format_page_ranges(used)} 张"
                             f"（{len(used)} 张，{len(text)} 字）")
        else:
            entry["note"] = (f"{slides} 张幻灯片，已抽取 {len(text)} 字"
                             + (f"，内嵌图片 {len(imgs)} 张" if imgs else ""))
        if len(re.sub(r"\s", "", text)) < 30 * max(1, len(used) or 1):
            entry["note"] += "；文字很少（可能是图片型课件）"
            warn.append(f"{dst.name}：PPT 文字很少，可能是图片型课件")
        txt = t.txt_dir / f"{dst.stem}.txt"
        txt.write_text(text, "utf-8")
        entry["text"] = txt.relative_to(t.path).as_posix()

    elif ext in PPT_EXT:
        entry["note"] = "旧版 .ppt 无法直接解析；请用 PowerPoint 另存为 .pptx 后重新上传"
        warn.append(f"{dst.name}：旧版 .ppt 无法解析，请另存为 .pptx")
        # 仍尝试用本机 PowerPoint 转成 pptx（失败就算了）
        try:
            out = dst.with_suffix(".converted.pptx")
            ps = (f"$p=New-Object -ComObject PowerPoint.Application; "
                  f"$d=$p.Presentations.Open('{str(dst)}',$true,$false,$false); "
                  f"$d.SaveAs('{str(out)}',24); $d.Close(); $p.Quit()")
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           timeout=120, capture_output=True)
            if out.exists():
                text, slides, used, imgs, range_warn = extract_pptx(out, t, extract_range)
                entry["pages"] = slides
                entry["range"] = extract_range
                entry["used_pages"] = used
                entry["images"] = imgs
                if range_warn:
                    warn.append(f"{dst.name}：{range_warn}")
                if extract_range:
                    entry["note"] = (f"已转换为 pptx：共 {slides} 张，"
                                     f"已抽取第 {format_page_ranges(used)} 张，{len(text)} 字")
                else:
                    entry["note"] = f"已转换为 pptx：{slides} 张幻灯片，{len(text)} 字"
                txt = t.txt_dir / f"{dst.stem}.txt"
                txt.write_text(text, "utf-8")
                entry["text"] = txt.relative_to(t.path).as_posix()
        except Exception:
            log("ppt 转换失败\n" + traceback.format_exc())

    elif ext in DOCX_EXT:
        real = dst
        if ext == ".doc":
            conv = convert_doc_to_docx(dst)
            if conv:
                real = conv
            else:
                warn.append(f"{dst.name}：旧版 .doc 无法解析，建议另存为 .docx")
        if real.suffix.lower() == ".docx":
            if extract_range:
                warn.append(f"{dst.name}：DOCX 暂不支持页码范围，已抽取全文")
            text, imgs = extract_docx(real, t)
            entry["images"] = imgs
            entry["note"] = f"{len(text)} 字" + (f"，内嵌图片 {len(imgs)} 张" if imgs else "")
            txt = t.txt_dir / f"{dst.stem}.txt"
            txt.write_text(text, "utf-8")
            entry["text"] = txt.relative_to(t.path).as_posix()

    elif ext in ENG_TO_TEXT:
        entry["note"] = (f"{ENG_TO_TEXT[ext]} 工程文件（二进制），已作为附件保存；"
                         "AI 只能看到文件名，报告素材建议同时导出图片/PDF")
    else:
        entry["note"] = "未识别的格式，仅作为附件交给 DSH"


def _ingest_loose_file(t: Task, f: Path, warn: list, depth: int = 0,
                       extract_range: str = "") -> dict:
    """登记一个已解包出来的文件（不复制，就地分析）；嵌套压缩包递归解。"""
    ext = f.suffix.lower()
    try:
        size = f.stat().st_size
    except OSError:
        size = 0
    entry = {
        "name": f.name,
        "path": f.relative_to(t.path).as_posix(),
        "kind": kind_of(ext),
        "size": human_size(size),
        "bytes": size,
        "note": "",
        "text": "",
        "pages": None,
        "images": [],
    }
    try:
        if ext in ARCHIVE_EXT and depth <= 3:
            unpack = f.parent / (f.stem + "_x")
            got = extract_archive(f, unpack, warn, depth=depth)
            subs = []
            for g in got:
                subs.extend(_flatten_entry(_ingest_loose_file(
                    t, g, warn, depth=depth + 1, extract_range=extract_range)))
            entry["_subs"] = subs
            entry["note"] = f"嵌套压缩包，已解出 {len(subs)} 个文件"
        else:
            _analyze_entry(t, f, entry, warn, f.parent, extract_range=extract_range)
    except Exception as e:
        entry["note"] = f"解析失败：{e}"
        warn.append(f"{f.name}：解析失败（{e}）")
        log(traceback.format_exc())
    return entry


def _flatten_entry(entry: dict) -> list:
    subs = entry.pop("_subs", None) or []
    return [entry] + subs


def ingest_file(t: Task, src: Path, warn: list, display_name: str | None = None,
                extract_range: str = "") -> dict:
    """把一份材料复制进任务目录并抽取文本/图片。"""
    src = Path(src)
    named = Path(display_name) if display_name else src
    ext = named.suffix.lower() or src.suffix.lower()
    kind = kind_of(ext)
    dst = t.mat_dir / safe_name(named.name, "材料" + ext, 80)
    n = 1
    while dst.exists():
        n += 1
        dst = t.mat_dir / f"{safe_name(named.stem, '材料', 60)}_{n}{ext}"
    shutil.copy2(src, dst)

    entry = {
        "name": dst.name,
        "path": dst.relative_to(t.path).as_posix(),
        "kind": kind,
        "size": human_size(dst.stat().st_size),
        "bytes": dst.stat().st_size,
        "note": "",
        "text": "",
        "pages": None,
        "images": [],
    }

    try:
        if ext in ARCHIVE_EXT:
            unpack = t.mat_dir / "解包" / f"{safe_name(dst.stem, 'archive', 40)}_{n}"
            got = extract_archive(dst, unpack, warn)
            subs = []
            for f in got:
                subs.extend(_flatten_entry(_ingest_loose_file(
                    t, f, warn, depth=1, extract_range=extract_range)))
            entry["_subs"] = subs
            entry["note"] = f"压缩包，已解出 {len(subs)} 个文件（存于 材料/解包/{unpack.name}/）"
        else:
            _analyze_entry(t, dst, entry, warn, src.parent, extract_range=extract_range)
    except Exception as e:
        entry["note"] = f"解析失败：{e}"
        warn.append(f"{dst.name}：解析失败（{e}）")
        log(traceback.format_exc())

    return entry


def _remove_template_files(t: Task):
    """删除任务里当前记录的模板文件（用于替换/移除模板）。"""
    old = t.template or {}
    root = t.path.resolve()
    for key in ("path", "text"):
        rel = old.get(key)
        if not rel:
            continue
        try:
            p = (t.path / rel).resolve()
            if root in p.parents and p.is_file():
                p.unlink()
        except OSError:
            pass


def _write_docx_template_outline(path: Path, out: Path) -> tuple[int, int]:
    """给 DSH 一份可快速浏览的模板大纲；正式排版仍以模板 DOCX 为准。"""
    import docx
    d = docx.Document(str(path))
    paras = [p.text.strip() for p in d.paragraphs if p.text.strip()]
    lines = ["# 实验报告模板大纲（辅助阅读；以模板 DOCX 本身为准）", ""]
    lines += paras[:400]
    if len(paras) > 400:
        lines.append(f"……其余 {len(paras) - 400} 段略")
    if d.tables:
        lines += ["", "## 表格"]
        for i, tb in enumerate(d.tables, 1):
            try:
                head = " | ".join(c.text.strip() for c in tb.rows[0].cells) if tb.rows else ""
            except Exception:
                head = ""
            lines.append(f"- 表 {i}：{len(tb.rows)} 行 × {len(tb.columns)} 列"
                         + (f"；首行：{head[:200]}" if head else ""))
    out.write_text("\n".join(lines), "utf-8")
    return len(paras), len(d.tables)


def ingest_template(t: Task, src: Path, display_name: str | None = None,
                    warn: list | None = None) -> dict:
    """把教师提供的报告模板复制进任务目录，并生成可读大纲。"""
    src = Path(src)
    named = Path(display_name) if display_name else src
    ext = (named.suffix or src.suffix).lower()
    if ext not in TEMPLATE_EXT:
        raise ValueError("模板只支持 DOCX / DOC / DOTX / PDF")
    t.template_dir.mkdir(parents=True, exist_ok=True)
    dst = t.template_dir / safe_name(named.name, "实验报告模板" + ext, 80)
    n = 1
    while dst.exists():
        n += 1
        dst = t.template_dir / f"{safe_name(named.stem, '实验报告模板', 60)}_{n}{ext}"
    shutil.copy2(src, dst)

    entry = {
        "name": dst.name,
        "path": dst.relative_to(t.path).as_posix(),
        "kind": "模板",
        "size": human_size(dst.stat().st_size),
        "bytes": dst.stat().st_size,
        "note": "",
        "text": "",
        "pages": None,
    }

    try:
        if ext in (".doc", ".dotx"):
            conv = convert_doc_to_docx(dst)
            if not conv:
                entry["note"] = "旧版/模板格式无法转换为 DOCX；DSH 可能无法读取"
                if warn is not None:
                    warn.append(f"{dst.name}：无法转换，建议另存为 .docx 后再上传")
                return entry
            target = dst.with_suffix(".docx")
            if target.exists():
                target = t.template_dir / f"{safe_name(dst.stem, '实验报告模板', 60)}_converted.docx"
            conv.replace(target)
            try:
                dst.unlink()
            except OSError:
                pass
            entry.update(name=target.name, path=target.relative_to(t.path).as_posix(),
                         kind="Word 模板", size=human_size(target.stat().st_size),
                         bytes=target.stat().st_size)
            dst = target

        if ext in (".docx", ".dotx", ".doc"):
            outline = t.template_dir / f"{dst.stem}_大纲.txt"
            paras, tables = _write_docx_template_outline(dst, outline)
            entry["kind"] = "Word 模板"
            entry["note"] = f"{paras} 段，{tables} 个表格"
            entry["text"] = outline.relative_to(t.path).as_posix()
        elif ext == ".pdf":
            text, pages, _used, _range_warn = extract_pdf(dst)
            entry["kind"] = "PDF 模板"
            entry["pages"] = pages
            if len(re.sub(r"\s", "", text)) < 30 * max(1, pages or 1):
                entry["note"] = f"{pages} 页，未提取到文字（可能是扫描件），只能参考版式"
                if warn is not None:
                    warn.append(f"{dst.name}：PDF 模板没有文字层，只能参考版式")
            else:
                entry["note"] = f"{pages} 页，已抽取 {len(text)} 字（仅作结构参考）"
            txt = t.template_dir / f"{dst.stem}_大纲.txt"
            txt.write_text(text, "utf-8")
            entry["text"] = txt.relative_to(t.path).as_posix()
    except Exception as e:
        entry["note"] = f"模板解析失败：{e}"
        if warn is not None:
            warn.append(f"{dst.name}：模板解析失败（{e}）")
        log(traceback.format_exc())

    return entry


def _resolve_ref(ref: str, base: Path) -> Path | None:
    ref = ref.strip().strip("<>").strip()
    if not ref or ref.startswith(("http://", "https://", "data:")):
        return None
    if ref.lower().startswith("file:///"):
        ref = ref[8:]
    try:
        p = Path(ref.replace("/", "\\")) if re.match(r"^[a-zA-Z]:[\\/]", ref) else base / ref
        return p
    except Exception:
        return None


def parse_page_range(spec: str, total: int) -> tuple[list, str]:
    """解析 1-20,35,40-45 这类页码/幻灯片范围；返回 1 基序号列表和警告。"""
    spec = str(spec or "").strip()
    if total <= 0:
        return [], ""
    if not spec:
        return list(range(1, total + 1)), ""
    pages, bad = set(), []
    for part in re.split(r"[,，;；\s]+", spec):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*[-~—–]\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > b:
                a, b = b, a
            pages.update(range(max(1, a), min(total, b) + 1))
        elif part.isdigit():
            n = int(part)
            if 1 <= n <= total:
                pages.add(n)
        else:
            bad.append(part)
    if not pages:
        return (list(range(1, total + 1)),
                f"范围“{spec}”没有有效页码，已按全部 {total} 页/张抽取")
    msg = f"忽略了无法识别的范围片段：{'、'.join(bad[:5])}" if bad else ""
    return sorted(pages), msg


def format_page_ranges(nums: list) -> str:
    nums = sorted(set(nums))
    out = []
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ",".join(out)


def extract_pdf(path: Path, page_range: str = ""):
    vendor = CONFIG.get("vendor")
    if vendor and Path(vendor).exists() and vendor not in sys.path:
        sys.path.insert(0, vendor)
    try:
        from pypdf import PdfReader
    except Exception:
        return "", 0, [], "pypdf 不可用"
    reader = PdfReader(str(path))
    total = len(reader.pages)
    used, range_warn = parse_page_range(page_range, total)
    chunks = []
    for n in used:
        try:
            text = reader.pages[n - 1].extract_text() or ""
        except Exception:
            text = ""
        if page_range:
            chunks.append(f"## 第 {n} 页\n{text}")
        else:
            chunks.append(text)
    return "\n".join(chunks).strip(), total, used, range_warn


def extract_docx(path: Path, t: Task):
    import docx
    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for tb in d.tables:
        for row in tb.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    imgs = []
    try:
        for rel in d.part.rels.values():
            if "image" in rel.reltype:
                part = rel.target_part
                ext = Path(part.partname).suffix or ".png"
                tmp = t.mat_dir / f"__tmp{ext}"
                tmp.write_bytes(part.blob)
                imgs.append(_copy_image(tmp, t, safe_name(path.stem, "docx", 20)))
                tmp.unlink(missing_ok=True)
    except Exception:
        log("docx 图片抽取失败\n" + traceback.format_exc())
    return "\n".join(parts), imgs


def extract_pptx(path: Path, t: Task, slide_range: str = ""):
    """纯标准库抽取 PPTX 文本，并把内嵌图片收进 材料/附件图/。"""
    import zipfile
    from xml.etree import ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    chunks = []
    slides = 0
    imgs = []
    warn_parts = []
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)]
        names.sort(key=lambda n: int(re.search(r"slide(\d+)\.xml$", n).group(1)))
        slides = len(names)
        used, range_warn = parse_page_range(slide_range, slides)
        if range_warn:
            warn_parts.append(range_warn)
        used_set = set(used)
        for idx, name in enumerate(names, 1):
            if idx not in used_set:
                continue
            try:
                root = ET.fromstring(z.read(name))
            except Exception:
                continue
            paras = []
            for p in root.iter(ns + "p"):
                line = "".join(tt.text or "" for tt in p.iter(ns + "t")).strip()
                if line:
                    paras.append(line)
            if paras:
                chunks.append(f"## 幻灯片 {idx}\n" + "\n".join(paras))
        media = [i for i in z.infolist()
                 if i.filename.startswith("ppt/media/")
                 and Path(i.filename).suffix.lower() in IMG_EXT
                 and 4096 <= i.file_size <= 20 * 1024 * 1024]
        if slide_range and len(used) < slides and media:
            warn_parts.append("指定幻灯片范围时未提取内嵌图片")
            media = []
        media.sort(key=lambda i: i.filename)
        for n, info in enumerate(media[:60], 1):
            ext = Path(info.filename).suffix.lower()
            dst = t.img_dir / f"pptx_{safe_name(path.stem, '课件', 30)}_{n}{ext}"
            try:
                dst.write_bytes(z.read(info))
                size = mode = ""
                try:
                    from PIL import Image
                    with Image.open(dst) as im:
                        size, mode = f"{im.width}×{im.height}", im.mode
                except Exception:
                    pass
                imgs.append({"name": dst.name, "path": dst.relative_to(t.path).as_posix(),
                             "size": size, "mode": mode})
            except Exception:
                log("pptx 图片抽取失败\n" + traceback.format_exc())
    text = "\n\n".join(chunks)
    if len(text) > 300000:
        text = text[:300000] + "\n……（文本过长，已截断）"
    return text, slides, used, imgs, "；".join(warn_parts)


def convert_doc_to_docx(path: Path) -> Path | None:
    """用已安装的 Word 把 .doc 另存为 .docx（失败就算了）。"""
    out = path.with_suffix(".converted.docx")
    ps = (
        "$w=New-Object -ComObject Word.Application; $w.Visible=$false; "
        f"$d=$w.Documents.Open('{str(path)}',$false,$true); "
        f"$d.SaveAs2('{str(out)}',16); $d.Close($false); $w.Quit()"
    )
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       timeout=120, capture_output=True)
    except Exception:
        return None
    return out if out.exists() else None


NOTE_ROLE_LABELS = {"courseware": "课件", "paper": "往年试卷", "extra": "补充材料"}


def note_role(m: dict) -> str:
    return str((m or {}).get("role") or "courseware")


# 章标题识别：第1章 / 第一章 / Chapter 1 / 1 函数 / 一、函数
CHAPTER_HEAD_RE = re.compile(
    r"^\s*(?:第\s*[0-9一二三四五六七八九十百零〇]+\s*[章讲篇部分]|chapter\s*\d+)", re.I)
NUMBERED_CHAPTER_RE = re.compile(r"^\s*\d{1,2}\s*[、.．:：]?\s+\S")
SECTION_NUMBER_RE = re.compile(r"^\s*\d{1,2}\.\d+")
CN_CHAPTER_RE = re.compile(r"^\s*[一二三四五六七八九十]+\s*[、.．]\s*\S")


def _chapter_like(title: str) -> bool:
    t = (title or "").strip()
    if not t or len(t) > 80:
        return False
    # 1.1 / 1.2.3 是节，不是章
    if SECTION_NUMBER_RE.match(t):
        return False
    return bool(CHAPTER_HEAD_RE.match(t)
                or NUMBERED_CHAPTER_RE.match(t)
                or CN_CHAPTER_RE.match(t))


def clean_chapter_list(value) -> list:
    """把界面传来的章节列表/多行文本整理成去重列表。"""
    if isinstance(value, str):
        value = re.split(r"[\n,，;；]+", value)
    if not isinstance(value, (list, tuple)):
        return []
    out, seen = [], set()
    for item in value:
        s = str(item or "").strip()
        if not s or len(s) > 120:
            continue
        key = re.sub(r"\s+", "", s).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
        if len(out) >= 80:
            break
    return out


def note_chapter_candidates(t: Task) -> list:
    """从课件抽取文本里识别章级标题，供界面勾选。"""
    found, seen = [], set()

    def add(title: str, source: str):
        title = re.sub(r"\s+", " ", title).strip()
        key = re.sub(r"\s+", "", title).lower()
        if not title or key in seen:
            return
        seen.add(key)
        found.append({"title": title, "source": source})

    for m in t.materials:
        if note_role(m) != "courseware":
            continue
        text_rel = m.get("text") or ""
        if not text_rel:
            continue
        fp = t.path / text_rel
        if not fp.is_file():
            continue
        try:
            text = read_text_any(fp)
        except Exception:
            continue
        source = m.get("name") or ""
        # PPTX 抽取文本按 “## 幻灯片 N” 分块；每块第一行通常是标题
        blocks = re.split(r"(?m)^##\s*幻灯片\s*\d+\s*$", text)
        if len(blocks) > 1:
            for block in blocks[1:]:
                lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
                if lines and _chapter_like(lines[0]):
                    add(lines[0], source)
        # PDF / DOCX / PPTX 再按行扫一遍
        for line in text.splitlines():
            line = line.strip()
            if _chapter_like(line):
                add(line, source)
        if len(found) >= 120:
            break
    # “第1章”和“第1章 函数与极限”同时出现时，保留更完整的标题
    if len(found) > 1:
        keys = [re.sub(r"\s+", "", x["title"]).lower() for x in found]
        keep = []
        for i, item in enumerate(found):
            k = keys[i]
            if any(j != i and len(keys[j]) > len(k) and keys[j].startswith(k)
                   for j in range(len(keys))):
                continue
            keep.append(item)
        found = keep
    return found[:80]


def write_note_manifest(t: Task):
    info = t.info or {}
    lines = ["# 复习笔记材料清单", "",
             f"课程：{info.get('course','')}",
             f"考试类型：{info.get('exam_type','')}",
             f"考试时间：{info.get('exam_date') or '未提供'}",
             f"开闭卷：{info.get('open_book') or '未知'}",
             f"题型：{info.get('question_types') or '未提供'}",
             f"生成时间：{datetime.now():%Y-%m-%d %H:%M}", ""]
    for role in ("courseware", "paper", "extra"):
        items = [m for m in t.materials if note_role(m) == role]
        if not items:
            continue
        lines += [f"## {NOTE_ROLE_LABELS[role]}", "",
                  "| # | 文件 | 类型 | 大小 | 抽取内容 | 说明 |", "|---|---|---|---|---|---|"]
        for i, m in enumerate(items, 1):
            lines.append(f"| {i} | {m['path']} | {m['kind']} | {m.get('size','')} | "
                         f"{m.get('text') or '—'} | {m.get('note','')} |")
            for img in (m.get("images") or [])[:40]:
                lines.append(f"| | 　↳ {img['path']} | 图片 | | | {img.get('size','')} |")
        lines.append("")
    if not any(m for m in t.materials if note_role(m) == "courseware"):
        lines += ["## ⚠ 缺少课件", "还没有上传课件（PPTX / PDF / DOCX），复习笔记无法生成。", ""]
    if not any(m for m in t.materials if note_role(m) == "paper"):
        lines += ["## 说明：没有往年试卷",
                  "本次没有提供往年试卷：跳过考频统计，改用课件强调程度 + 课时占比估算，"
                  "并在笔记和 制作说明.md 中明确标注为“估算，非统计”。", ""]
    lines += ["说明：表格中的“抽取内容”是软件自动生成的可读文本副本；"
              "PPTX 内嵌图片在 `材料/附件图/` 下，原始课件仍在 `材料/` 中。",
              "所有考点、分值与年份必须回到原始课件/试卷核对，禁止编造。"]
    (t.mat_dir / "材料清单.md").write_text("\n".join(lines), "utf-8")


def write_manifest(t: Task):
    if t.is_note:
        return write_note_manifest(t)
    lines = ["# 材料清单", "", f"任务：{t.info.get('course','')} / {t.info.get('title','')}",
             f"生成时间：{datetime.now():%Y-%m-%d %H:%M}", "",
             "| # | 文件 | 类型 | 大小 | 抽取内容 | 说明 |", "|---|---|---|---|---|---|"]
    for i, m in enumerate(t.materials, 1):
        lines.append(f"| {i} | {m['path']} | {m['kind']} | {m.get('size','')} | "
                     f"{m.get('text') or '—'} | {m.get('note','')} |")
        for img in m.get("images") or []:
            lines.append(f"| | 　↳ {img['path']} | 图片 | | | {img.get('size','')} |")
    if t.template:
        lines += ["", "## 实验报告模板（教师提供）",
                  f"- `{t.template.get('path') or '—'}`（{t.template.get('kind','模板')}，"
                  f"{t.template.get('size','')}）{t.template.get('note','')}"]
        if t.template.get("text"):
            lines.append(f"- 模板大纲：`{t.template['text']}`")
        lines.append("- 模板只决定报告结构与版式，不是本次实验的事实来源。")
    lines += ["", "说明：表格中的“抽取内容”是软件自动生成的可读文本副本，图片在 `材料/附件图/` 下。",
              "所有实验事实必须回到原始材料核对。"]
    (t.mat_dir / "材料清单.md").write_text("\n".join(lines), "utf-8")


# ---------------------------------------------------------------- 提示词
WIN_BAD = '\\/:*?"<>|'


def clean_outname(name: str) -> str:
    """把用户填的文件名洗成安全的主文件名（不含扩展名）。空串表示由 AI 自己决定。"""
    s = (name or "").strip()
    if not s:
        return ""
    for ch in WIN_BAD + "\r\n\t":
        s = s.replace(ch, " ")
    s = re.sub(r"\s+", " ", s).strip().strip(".")
    # 去掉常见扩展名，避免出现 报告.docx.docx
    for ext in (".docx", ".doc", ".pdf", ".md"):
        if s.lower().endswith(ext):
            s = s[: -len(ext)].strip()
            break
    # 去掉首尾的点与空格（Windows 不允许以点结尾）
    s = s.strip(" .")
    return s[:80]


def out_docx(t: Task, opts: dict) -> Path:
    """主交付 DOCX 的目标路径：填了文件名就用它，否则沿用默认的 实验报告.docx。"""
    name = clean_outname((opts or {}).get("outname") or "")
    return t.out_dir / (f"{name}.docx" if name else "实验报告.docx")


def build_prompt(t: Task, opts: dict) -> str:
    info = t.info
    course = info.get("course", "").strip()
    title = info.get("title", "").strip()
    skill_root = Path(CONFIG["skill_root"])
    tpl = t.template or None
    perm = permission_mode(opts)
    if perm == "danger-full-access":
        perm_block = """- 本次运行权限：**完全访问**（DSH 命令沙箱和审批已关闭）。
  如果材料或用户要求使用 MATLAB / Octave 等外部程序，可以实际运行并保留真实输出/图；
  仍然禁止编造结果，启动失败要如实记录。不要访问 HTTP 接口或操控 ReportWriter。
"""
    elif perm == "read-only":
        perm_block = "- 本次运行权限：只读。不要尝试写文件；这会阻碍报告交付。\n"
    else:
        perm_block = ""

    cur = (opts.get("course_key") or "").strip()
    if cur and cur != "auto":
        c = next((x for x in COURSES if x["key"] == cur), None)
    elif cur == "none":
        c = None
    else:
        c = match_course(f"{course} {title}")

    if c:
        res = (
            f"- 本次课程资源：**{c['name']}**\n"
            f"- 课程提示词（先读）：`{skill_root / c['prompt']}`\n"
            f"- 报告模板 DOCX（排版依据）：`{skill_root / c['template']}`\n"
        )
        if c.get("prompt_note"):
            res += f"- 提示词分支：{c['prompt_note']}\n"
        if c.get("template_note"):
            res += f"- 模板说明：{c['template_note']}\n"
        if c.get("examples") and (skill_root / c["examples"]).exists():
            res += f"- 完成版实例目录（仅参照版式/语气，禁止照搬数据与结论）：`{skill_root / c['examples']}`\n"
    else:
        res = (
            f"- 课程「{course or '未填写'}」当前**未在本 skill 登记**。\n"
            f"- 请按 `{skill_root / 'references' / 'general-stem-lab-prompt.md'}` 和 "
            f"`{skill_root / 'references' / 'common-rules.md'}` 建立符合理工科实验报告逻辑的结构，"
            f"不要套用单片机/数电/模电等其他课程的固定章节与专业规则。\n"
            f"- 报告排版以本任务自带封面为基准（A4、页边距上下 2.54cm 左右 3.17cm、"
            f"正文中文宋体、西文 Times New Roman、一级标题黑体）。\n"
        )
    if tpl:
        res += "- **本任务已上传教师模板：模板的结构与版式优先于上述课程模板。**\n"

    if tpl:
        template_block = f"""## 二、实验报告模板（教师提供，优先）
- 模板文件：`{tpl.get('path')}`（{tpl.get('kind') or '模板'}，{tpl.get('size') or ''}）
- 模板说明：{tpl.get('note') or '—'}
"""
        if tpl.get("text"):
            template_block += f"- 模板大纲/文本副本：`{tpl['text']}`（快速浏览用；实际以模板文件为准）\n"
        template_block += """
**模板使用规则（硬要求）：**
1. 动笔前先读取模板与大纲，梳理章节顺序、标题层级、表格字段、评分项、图表/编号格式。
2. **教师模板优先于 skill 的课程模板**：结构、章节、表格字段、版式冲突时以教师模板为准；
   实验事实、专业规则与真实性约束仍按 skill 和材料执行。
3. 主交付仍以封面 DOCX 为基底：保留第 1 页封面与分节符，从第 2 页开始按模板组织正文；
   可从模板复制样式、表格、页眉页脚和页面设置，但不要改动封面页和分节符。
4. 模板若自带封面、姓名/学号栏或签署页：不要复制、不要填写；封面使用 ReportWriter 已生成的页面。
5. 模板中的占位符、提示语、示例数据必须替换为本次实验内容，**不得照抄模板示例数据**。
6. 模板要求但材料没有的数据不要编造；留空或写“材料未提供”，并在 `制作说明.md` 里列出。
7. PDF 模板只能沿用其章节、字段和文字要求，Word 样式按封面文档与通用排版规则处理。
"""
    else:
        template_block = """## 二、实验报告模板
- 本任务未上传教师模板。按「四、课程资源」中的课程模板与通用规则执行。
"""

    mat_lines = []
    for m in t.materials:
        bits = [m["kind"], m.get("size", "")]
        if m.get("pages"):
            bits.append(f"{m['pages']} 页")
        if m.get("note"):
            bits.append(m["note"])
        line = f"- `{m['path']}`（" + "，".join([b for b in bits if b]) + "）"
        if m.get("text"):
            line += f"；文本副本：`{m['text']}`"
        mat_lines.append(line)
        for img in (m.get("images") or [])[:20]:
            mat_lines.append(f"    - 关联图片：`{img['path']}`")
    if not mat_lines:
        mat_lines = ["- （未添加材料文件，请以用户在提示中粘贴的文字内容为准）"]

    paste = (opts.get("paste_text") or "").strip()
    paste_block = ""
    if paste:
        paste_file = t.mat_dir / "粘贴的实验内容.md"
        paste_file.write_text(paste, "utf-8")
        paste_block = (
            f"\n用户直接粘贴的实验内容（同样已保存到 `{paste_file.relative_to(t.path).as_posix()}`）：\n"
            "```\n" + paste[:6000] + "\n```\n"
        )

    replay_mats = [m for m in t.materials if m.get("kind") == "复现"]
    replay_block = ""
    if replay_mats:
        lines = []
        for m in replay_mats:
            line = f"- `{m['path']}`" + (f"（{m.get('note')}）" if m.get("note") else "")
            if m.get("text"):
                line += f"；文本副本：`{m['text']}`"
            lines.append(line)
            for img in (m.get("images") or [])[:20]:
                lines.append(f"    - 关联图片：`{img['path']}`")
        replay_block = (
            "\n## 二点五、自动复现产物（真实运行证据，优先使用）\n"
            "下列截图 / 日志由 ReportWriter 在本机自动运行实验软件采集，是本次实验**真实发生**的运行结果：\n"
            + "\n".join(lines)
            + "\n- 「实验结果 / 运行结果 / 结果分析」**必须**以这些截图与日志为准："
              "截图插入正文并配图题（图 1、图 2…），串口/控制台日志摘录关键输出进正文；\n"
              f"- 复现的操作过程按 `复现/复现记录.md` 如实写进「实验步骤」，不要虚构软件操作细节；\n"
              "- 除这些产物外，**不得编造**任何额外的运行结果、波形或测量值。\n"
        )

    extra = (opts.get("extra") or "").strip()
    extra_block = f"\n## 七、教师/用户附加要求（优先）\n{extra}\n" if extra else ""

    timeout_min = max(5, int(int(opts.get("timeout") or CONFIG["timeout"]) / 60))

    want = clean_outname(opts.get("outname") or "")
    main_docx = out_docx(t, opts)
    name_block = ""
    if want:
        name_block = (
            f"- **文件名（硬要求）**：主交付必须命名为 `{main_docx.name}`，一字不改，"
            f"不要加日期、姓名、v1 之类的后缀；`DONE:` 行里也必须是这个文件名。\n"
        )

    return f"""# 任务：撰写并交付本次实验报告

## 零、你的身份与边界（先读这一段）
- 你就是这份报告的**作者**，唯一目标：在本目录产出 `输出/{main_docx.name}`（PDF 可选）。
- 工作目录就是本任务根目录 `{t.path}`，材料 / 封面 / 输出都在这里，**在这里写文件是允许的**。
- 不要访问任何 HTTP 接口、不要启动或操控「ReportWriter」、不要找本地服务、不要试图提权或在别的目录里找捷径——
  那些都不是你的任务，只会浪费整轮时间。
- 某个工具报错（例如 pwsh 报沙箱 ACL 拒绝）时，**换一条路**继续，不要在同一处反复试探：
  用 write/read 工具直接落盘，或用 `{CONFIG['python']}` 跑 python-docx；只要最终 DOCX 出来就算成功。
  关键错误原文记进 `制作说明.md` 即可。
- **暂停规则**：只有确实缺少用户操作、材料或信息、无法继续时，才停止本轮，并**只输出一行**
  `PAUSE: <需要用户做什么>`，不要输出 DONE。ReportWriter 会暂停，用户补充后继续；
  能根据现有材料完成的部分先完成，不要因为小的不确定就暂停。
{perm_block}
请**先加载 skill `nuist-stem-lab-report`** 并严格按它的工作流程执行（读材料 → 识别课程 → 判断模式 → 选资源 → 提取证据 → 生成 → 导出 → 验收 → 交付）。

## 一、封面（已由「ReportWriter」生成，不要重做）
- 封面文件：`{t.cover_path}`（A4 纵向；标题「{cover_title(course, title)}」26pt 黑体加粗居中；封面页之后已插入**分节符**）
- 实验课名称：{course}
- 实验名称：{title}

**隐私约束（硬要求）**：封面第 1 页里有学生的个人信息（姓名、班级、学号、任课教师、实验日期），
ReportWriter 刻意**没有**把它们写进本提示词，所以你不需要、也不可以去获取它们：
- 为了追加正文你可以打开封面 DOCX，但**不要 dump、引用、复述或记录**其中的姓名 / 班级 / 学号 / 任课教师 / 日期；
- 正文、图题、表注、页眉页脚、致谢、`制作说明.md` 里**一律不得出现**任何个人信息；
- 也不要写进文档属性（`core_properties` 的作者 / 最后修改者 / 备注等）；
- 正文提到封面时只写「见封面」，不要抄封面内容；也不要自己编造姓名学号。
- 教师模板里若含前任学生/示例姓名、学号、签名等个人信息，**不要复制**到正文、表格、页眉页脚或文档属性中。

要求：以该封面 DOCX 为基底，**在分节符之后追加正文**（正文从第 2 页开始），封面页的文字、字号、居中与分页一律不要改动。

{template_block}
## 三、实验内容材料（唯一的事实来源）
材料目录：`{t.mat_dir}`
材料清单：`{t.mat_dir / '材料清单.md'}`

> 模板只决定报告的结构与版式，不是本次实验的事实来源；模板里的示例数据、结论不得当成实测数据。

{chr(10).join(mat_lines)}
{paste_block}
{replay_block}
读取方式：DOCX/PDF 用 `{CONFIG['python']}` + python-docx / pypdf 取文本；PNG/JPG 用 `read_image` 直接看。**先逐个读完材料再动笔**。

## 四、课程资源
{res}
## 五、输出要求
- 输出目录：`{t.out_dir}`
- 主交付：`{t.out_dir / '实验报告.docx'}`（封面 + 正文；正文结构、编号、图表题注按教师模板（如有）、skill 与课程资源）
{name_block}
- **PDF 不用你做**：不要调用 Word COM / win32com / docx2pdf / soffice 去转 PDF。
  本机的 DSH 沙箱里 Word 起不来（报「Word 无法创建工作文件，请检查临时环境变量」，随后卡死十几分钟），
  这一坑已经踩过，**不要在 Word/PowerShell COM 上浪费任何时间**；软件会在你交付 DOCX 后自己转 PDF。
- 过程笔记写到 `{t.out_dir / '制作说明.md'}`：材料清单、缺失证据、待用户补充项、版本与命名。**不要把内部提示、占位符、待补说明塞进正式报告正文。**
- 完成后逐项自检：分页（封面独立第 1 页）、图表编号连续、正文引用一致、无空白页、图片清晰度、字体字号统一。
  **自检用 python-docx 复读 DOCX 即可，不要打开 Word。**
- 最后一行输出：`DONE: <实验报告 docx 的绝对路径>`

## 六、真实性约束
- 所有步骤、命令、截图、数据、结论都必须能在材料中找到依据；材料里没有的实测值、运行结果、截图**一律不编造**，不要用“预计”“可能”之类的字眼伪装成实测。
- 实验性质（实物/仿真/结合）材料里说不清时，先按材料能支撑的写法完成，并在 `制作说明.md` 里列出待确认项。
- 不联网检索；需要理论依据时读 skill 的课程提示词与公开常识。
- 时间预算约 {timeout_min} 分钟，请先保证交付一份完整可读的 DOCX，再考虑润色。
{extra_block}
现在开始。"""


def stage_note_skill(t: Task) -> Path | None:
    """把笔记 skill 复制进任务目录，保证 DSH 沙箱内一定能读到全部 references/模板/脚本。"""
    src = note_skill_dir()
    if not src:
        return None
    dst = t.path / "_skill" / src.name
    try:
        if not (dst / "SKILL.md").is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dst, dirs_exist_ok=True)
        return dst
    except Exception:
        log("复制笔记 skill 失败，退回原路径\n" + traceback.format_exc())
        return src


def note_has_deliverable(t: Task) -> bool:
    """至少要有“逐章笔记”和（考试分析或附录），才算完成，避免半成品报 100%。"""
    nd = t.note_dir
    if not nd.exists():
        return False
    try:
        mds = [p for p in nd.rglob("*.md") if p.is_file() and p.stat().st_size > 0]
    except OSError:
        return False
    analysis = any(p.name.startswith("00-") for p in mds)
    appendix = any(p.name.startswith("99-") for p in mds)
    chapters = [p for p in mds
                if re.match(r"^\d{2}-", p.name)
                and not p.name.startswith(("00-", "99-"))]
    return bool(chapters) and (analysis or appendix)


# ---------------------------------------------------------------- 复习笔记整合导出
MATH_BRACE_OPEN, MATH_BRACE_CLOSE = "", ""
MATH_SYMBOLS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε",
    "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "iota": "ι",
    "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ",
    "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒",
    "Leftarrow": "⇐", "Leftrightarrow": "⇔", "infty": "∞", "cdot": "·",
    "times": "×", "div": "÷", "pm": "±", "mp": "∓", "le": "≤", "leq": "≤",
    "ge": "≥", "geq": "≥", "neq": "≠", "ne": "≠", "approx": "≈",
    "equiv": "≡", "sim": "∼", "propto": "∝", "in": "∈", "notin": "∉",
    "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩",
    "emptyset": "∅", "forall": "∀", "exists": "∃", "sum": "Σ",
    "prod": "Π", "int": "∫", "iint": "∬", "oint": "∮", "partial": "∂",
    "nabla": "∇", "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot",
    "sec": "sec", "csc": "csc", "arcsin": "arcsin", "arccos": "arccos",
    "arctan": "arctan", "ln": "ln", "log": "log", "exp": "exp",
    "lim": "lim", "max": "max", "min": "min", "sup": "sup", "inf": "inf",
    "det": "det", "deg": "deg", "gcd": "gcd", "ldots": "…", "cdots": "⋯",
    "dots": "…", "mid": "|", "vert": "|", "Vert": "‖",
    "because": "∵", "therefore": "∴",
    "langle": "⟨", "rangle": "⟩", "lfloor": "⌊",
    "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "quad": "  ", "qquad": "    ",
    "left": "", "right": "", "displaystyle": "", "textstyle": "",
    "big": "", "Big": "", "bigg": "", "Bigg": "", "bigl": "", "bigr": "",
    "middle": "", "lbrace": "", "rbrace": "",
}
SUP_MAP = {"0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵",
           "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹", "+": "⁺", "-": "⁻",
           "=": "⁼", "(": "⁽", ")": "⁾", "n": "ⁿ", "i": "ⁱ"}
SUB_MAP = {"0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄", "5": "₅",
           "6": "₆", "7": "₇", "8": "₈", "9": "₉", "+": "₊", "-": "₋",
           "=": "₌", "(": "₍", ")": "₎", "n": "ₙ", "i": "ᵢ"}


def _latex_to_text(s: str) -> str:
    """把常见 LaTeX 公式转成 Word 里能直接读的文本（不渲染成公式对象）。"""
    s = str(s or "").strip()
    s = s.replace("\\{", MATH_BRACE_OPEN).replace("\\}", MATH_BRACE_CLOSE)
    s = re.sub(r"\\(?:begin|end)\{[^{}]*\}", "", s)
    for _ in range(3):
        s = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", s)
        s = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", s)
    s = re.sub(
        r"\\(?:text|mathrm|mathbf|mathcal|mathbb|operatorname|vec|hat|bar|"
        r"overline|underline|widehat|widetilde)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\([a-zA-Z]+)", lambda m: MATH_SYMBOLS.get(m.group(1), m.group(1)), s)

    def sup(m):
        x = m.group(1)
        return "".join(SUP_MAP.get(c, c) for c in x) if all(c in SUP_MAP for c in x) else f"^({x})"

    def sub(m):
        x = m.group(1)
        return "".join(SUB_MAP.get(c, c) for c in x) if all(c in SUB_MAP for c in x) else f"_({x})"

    s = re.sub(r"\^\{([^{}]*)\}", sup, s)
    s = re.sub(r"_\{([^{}]*)\}", sub, s)
    s = re.sub(r"\^(\w)", lambda m: SUP_MAP.get(m.group(1), "^" + m.group(1)), s)
    s = re.sub(r"_(\w)", lambda m: SUB_MAP.get(m.group(1), "_" + m.group(1)), s)
    s = s.replace("\\\\", "\n").replace("\\,", " ").replace("\\;", " ")
    s = s.replace("\\!", "").replace("\\ ", " ").replace("&", "")
    s = s.replace("{", "").replace("}", "").replace("\\", "")
    s = s.replace(MATH_BRACE_OPEN, "{").replace(MATH_BRACE_CLOSE, "}")
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def _set_run_font(run, name: str, size: float | None = None,
                  color: tuple | None = None, bold=None, italic=None):
    from docx.shared import Pt, RGBColor
    from docx.oxml.ns import qn
    run.font.name = name
    if size:
        run.font.size = Pt(size)
    if color:
        run.font.color.rgb = RGBColor(*color)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)


MD_INLINE_RE = re.compile(r"(\*\*.+?\*\*|`[^`\n]+`|\$[^$\n]+\$|\*[^*\n]+\*)")


def _add_plain_run(par, text: str, bold=False, italic=False, size=None):
    from docx.shared import Pt
    r = par.add_run(text)
    if size:
        r.font.size = Pt(size)
    if bold:
        r.bold = True
    if italic:
        r.italic = True
    return r


def _add_md_inline(par, text: str, bold=False, italic=False, size=None):
    pos = 0
    for m in MD_INLINE_RE.finditer(text or ""):
        if m.start() > pos:
            _add_plain_run(par, text[pos:m.start()], bold, italic, size)
        tok = m.group(0)
        if tok.startswith("**") or tok.startswith("__"):
            _add_md_inline(par, tok[2:-2], bold=True, italic=italic, size=size)
        elif tok.startswith("`"):
            r = par.add_run(tok[1:-1])
            _set_run_font(r, "Consolas", 9.5, bold=bold)
        elif tok.startswith("$"):
            r = par.add_run(_latex_to_text(tok[1:-1]))
            _set_run_font(r, "Cambria Math", size or 11, bold=bold)
        elif tok.startswith("*"):
            _add_md_inline(par, tok[1:-1], bold=bold, italic=True, size=size)
        pos = m.end()
    if pos < len(text or ""):
        _add_plain_run(par, text[pos:], bold, italic, size)


def _split_md_row(line: str) -> list:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [p.strip().replace("\\|", "|") for p in re.split(r"(?<!\\)\|", line)]


def _is_md_table_sep(line: str) -> bool:
    s = line.strip()
    return bool(s) and set(s) <= set("|:- \t") and "-" in s


def _add_md_table(doc, lines: list):
    from docx.shared import Pt
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    rows = []
    for idx, line in enumerate(lines):
        if idx == 1 and _is_md_table_sep(line):
            continue
        rows.append(_split_md_row(line))
    if not rows:
        return
    cols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=cols)
    table.style = "Table Grid"
    for r_idx, row in enumerate(rows):
        for c_idx in range(cols):
            cell = table.cell(r_idx, c_idx)
            cell.text = ""
            p = cell.paragraphs[0]
            _add_md_inline(p, row[c_idx] if c_idx < len(row) else "",
                           bold=(r_idx == 0), size=9.5)
    for c_idx in range(cols):
        tc_pr = table.cell(0, c_idx)._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:fill"), "EAF0FF")
        tc_pr.append(shd)


def _resolve_note_image(src: str, base_dir: Path, note_dir: Path) -> Path | None:
    src = (src or "").strip().strip("<>")
    if not src or src.startswith(("http://", "https://", "data:")):
        return None
    p = Path(src.replace("/", "\\")) if re.match(r"^[a-zA-Z]:[\\/]", src) else Path(src)
    candidates = []
    if p.is_absolute():
        candidates.append(p)
    else:
        candidates += [base_dir / p, note_dir / p]
        if src.startswith("figs/"):
            candidates.append(note_dir / src[5:])
    for c in candidates:
        try:
            if c.is_file():
                return c
        except OSError:
            continue
    return None


def _note_md_to_docx(doc, text: str, base_dir: Path, note_dir: Path):
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    buf = []

    def _is_cjk(ch: str) -> bool:
        return bool(ch) and ("\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f")

    def flush():
        nonlocal buf
        if not buf:
            return
        text_line = ""
        for piece in buf:
            if not text_line:
                text_line = piece
            elif _is_cjk(text_line[-1]) or _is_cjk(piece[0]):
                text_line += piece
            else:
                text_line += " " + piece
        p = doc.add_paragraph()
        _add_md_inline(p, text_line)
        buf = []

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if stripped.startswith("```"):
            flush()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            if code:
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(0.5)
                r = p.add_run("\n".join(code))
                _set_run_font(r, "Consolas", 9)
            continue

        if stripped.startswith("$$"):
            flush()
            parts = [stripped[2:]]
            if stripped[2:].count("$$") or stripped[2:].rstrip().endswith("$$"):
                content = stripped[2:].split("$$", 1)[0]
                parts = [content]
            else:
                i += 1
                while i < len(lines) and "$$" not in lines[i]:
                    parts.append(lines[i])
                    i += 1
                if i < len(lines):
                    parts.append(lines[i].split("$$", 1)[0])
                    i += 1
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(_latex_to_text("\n".join(parts)))
            _set_run_font(r, "Cambria Math", 10.5)
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and _is_md_table_sep(lines[i + 1]):
            flush()
            table_lines = [stripped]
            i += 1
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_lines.append(lines[i].strip())
                i += 1
            _add_md_table(doc, table_lines)
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            flush()
            level = min(len(m.group(1)), 4)
            p = doc.add_heading("", level=level)
            _add_md_inline(p, m.group(2).strip(), bold=True)
            i += 1
            continue

        if stripped.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q = lines[i].strip()[1:].strip()
                if q:
                    quote.append(q)
                i += 1
            if quote:
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(0.6)
                for j, q in enumerate(quote):
                    _add_md_inline(p, q)
                    if j < len(quote) - 1:
                        p.add_run("\n")
                for r in p.runs:
                    r.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
            continue

        if re.match(r"^\s*([-*_])\1{2,}\s*$", stripped):
            flush()
            i += 1
            continue

        m = re.match(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$", raw)
        if m:
            flush()
            indent = len(m.group(1)) // 2
            marker = m.group(2)
            prefix = "• " if marker in "-*+" else marker + " "
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6 + 0.5 * indent)
            p.paragraph_format.first_line_indent = Cm(-0.4)
            p.add_run(prefix)
            _add_md_inline(p, m.group(3))
            i += 1
            continue

        m = re.match(r"^!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)\s*$", stripped)
        if m:
            flush()
            alt, src = m.group(1), m.group(2)
            path = _resolve_note_image(src, base_dir, note_dir)
            if path:
                try:
                    doc.add_picture(str(path), width=Cm(14.5))
                    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                except Exception:
                    p = doc.add_paragraph()
                    _add_md_inline(p, f"[图片插入失败：{alt or src}]", italic=True)
            else:
                p = doc.add_paragraph()
                _add_md_inline(p, f"[图片缺失：{alt or src}]", italic=True)
            if alt:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                r = p.add_run(alt)
                _set_run_font(r, "宋体", 9.5, color=(0x66, 0x66, 0x66), italic=True)
            i += 1
            continue

        if not stripped:
            flush()
            i += 1
            continue

        buf.append(stripped)
        i += 1
    flush()


def _note_first_heading(path: Path) -> str:
    try:
        for line in read_text_any(path).splitlines():
            m = re.match(r"^#\s+(.+)$", line.strip())
            if m:
                return m.group(1).strip()
    except Exception:
        pass
    return path.stem


def note_export_sources(t: Task) -> list:
    nd = t.note_dir
    if not nd.exists():
        return []
    files = []
    try:
        for p in nd.glob("*.md"):
            if p.is_file() and p.name.lower() != "readme.md" and p.stat().st_size > 0:
                files.append(p)
    except OSError:
        return []

    def key(p: Path):
        if p.name.startswith("00-"):
            return (0, p.name)
        if p.name.startswith("99-"):
            return (2, p.name)
        return (1, p.name)

    return sorted(files, key=key)


def build_note_docx(t: Task, sources: list) -> Path:
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin = sec.bottom_margin = Cm(2.54)
    sec.left_margin = sec.right_margin = Cm(3.17)

    def style_font(style, name, size, bold=None, color=None):
        style.font.name = name
        style.font.size = Pt(size)
        if bold is not None:
            style.font.bold = bold
        if color:
            style.font.color.rgb = RGBColor(*color)
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.get_or_add_rFonts()
        rfonts.set(qn("w:eastAsia"), name)
        rfonts.set(qn("w:ascii"), name)
        rfonts.set(qn("w:hAnsi"), name)

    style_font(doc.styles["Normal"], "宋体", 11, color=(0x16, 0x23, 0x3B))
    for lvl, size in ((1, 18), (2, 14), (3, 12), (4, 11)):
        try:
            style_font(doc.styles[f"Heading {lvl}"], "黑体", size, bold=True,
                       color=(0, 0, 0))
        except KeyError:
            pass

    # 页眉
    info = t.info or {}
    course = str(info.get("course") or "课程")
    header = sec.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hr = header.add_run(f"{course} · 考前复习笔记（整合版）")
    _set_run_font(hr, "宋体", 9, color=(0x66, 0x66, 0x66))

    # 封面
    for _ in range(2):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(course)
    _set_run_font(r, "黑体", 26, bold=True)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("考前复习笔记（整合版）")
    _set_run_font(r, "黑体", 18, bold=True)
    bits = [str(info.get("exam_type") or ""), str(info.get("exam_date") or ""),
            str(info.get("open_book") or "")]
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(" · ".join(b for b in bits if b) or " ")
    _set_run_font(r, "宋体", 12)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(f"生成时间：{datetime.now():%Y-%m-%d %H:%M}")
    _set_run_font(r, "宋体", 10, color=(0x66, 0x66, 0x66))

    doc.add_paragraph()
    p = doc.add_paragraph()
    r = p.add_run("目录")
    _set_run_font(r, "黑体", 16, bold=True)
    for src in sources:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.3)
        r = p.add_run(_note_first_heading(src))
        _set_run_font(r, "宋体", 11)
    doc.add_page_break()

    for idx, src in enumerate(sources):
        if idx:
            doc.add_page_break()
        _note_md_to_docx(doc, read_text_any(src), src.parent, t.note_dir)

    out = t.out_dir / "复习笔记整合版.docx"
    doc.save(str(out))
    return out


def normalize_note_output(t: Task):
    """模型偶尔会按 skill 默认的 ./复习笔记/ 落盘；这里统一挪进 输出/复习笔记/。"""
    if not t.is_note or t.note_dir.exists():
        return
    alt = t.path / "复习笔记"
    try:
        if alt.is_dir():
            t.out_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(alt), str(t.note_dir))
            return
    except OSError:
        pass
    try:
        items = list(t.out_dir.iterdir()) if t.out_dir.exists() else []
    except OSError:
        return
    mds = [p for p in items if p.is_file() and p.suffix.lower() == ".md"]
    if not any(p.name.lower() == "readme.md" or p.name.startswith("00-") for p in mds):
        return
    try:
        t.note_dir.mkdir(parents=True, exist_ok=True)
        for p in items:
            if p.is_file() and p.suffix.lower() in {".md", ".png", ".jpg", ".jpeg", ".csv"}:
                shutil.move(str(p), str(t.note_dir / p.name))
            elif p.is_dir() and p.name == "figs":
                shutil.move(str(p), str(t.note_dir / p.name))
    except OSError:
        log("整理复习笔记输出目录失败\n" + traceback.format_exc())


def build_note_prompt(t: Task, opts: dict) -> str:
    """全自动复习笔记提示词：把 skill 直接指给 DSH，信息一次给全，不让它反问。"""
    info = t.info or {}
    course = str(info.get("course") or "").strip() or "未命名课程"
    exam_type = str(info.get("exam_type") or "期末").strip()
    exam_date = str(info.get("exam_date") or "").strip() or "未提供"
    open_book = str(info.get("open_book") or "未知").strip() or "未知"
    question_types = str(info.get("question_types") or "").strip() or "未提供"
    extra = str((opts or {}).get("extra") or "").strip()
    chapters = clean_chapter_list((opts or {}).get("chapters"))
    skill = stage_note_skill(t) or note_skill_dir()
    skill_path = str(skill) if skill else str(CONFIG.get("note_skill_root") or "")
    note_dir = t.note_dir
    timeout_min = max(5, int(int((opts or {}).get("timeout")
                                or CONFIG.get("note_timeout") or 3600) / 60))
    perm = permission_mode(opts)
    perm_block = ""
    if perm == "danger-full-access":
        perm_block = ("- 本次运行权限：**完全访问**。仍禁止编造数据；需要外部程序时可以运行，"
                      "但启动失败要如实记录。\n")
    elif perm == "read-only":
        perm_block = "- 本次运行权限：只读；这会阻碍交付，请立即说明。\n"

    def mat_lines(role: str) -> list:
        items = [m for m in t.materials if note_role(m) == role]
        lines = []
        for m in items:
            bits = [m.get("kind", "文件"), m.get("size", "")]
            if m.get("pages"):
                bits.append(f"{m['pages']} 页/张")
            if m.get("note"):
                bits.append(m["note"])
            line = f"- `{m['path']}`（" + "，".join(b for b in bits if b) + "）"
            if m.get("text"):
                line += f"；文本副本：`{m['text']}`"
            if m.get("range"):
                line += f"；**抽取范围**：{m['range']}"
            lines.append(line)
            for img in (m.get("images") or [])[:24]:
                lines.append(f"    - 关联图片：`{img['path']}`"
                             + (f"（{img.get('size')}）" if img.get("size") else ""))
        return lines

    courseware = mat_lines("courseware")
    papers = mat_lines("paper")
    extras = mat_lines("extra")
    has_papers = bool(papers)

    paper_block = ("\n".join(papers) if has_papers else
                   "- **本任务没有提供往年试卷。**\n"
                   "  - 跳过“阶段 2 的考频统计”，改用“课件强调程度 + 课时占比”估算复习优先级；\n"
                   "  - 在 `00-考试分析与考频总览.md` 和 `制作说明.md` 里明确写“估算，非统计结果”；\n"
                   "  - 不要把估算伪装成历史考频，也不要编造年份、题号或分值。")

    if chapters:
        chapter_lines = (
            "- **本次笔记范围（硬要求）**：只生成以下章节 / 范围："
            + "、".join(f"「{c}」" for c in chapters) + "。\n"
            "  - 未列出的章节不要生成对应笔记文件；总览中的考频统计、模块占比和 Top 20 只统计本次范围。\n"
            "  - 条目可能是范围写法（如“第1-4章”“1.1-1.4”），按课件实际章节展开；标题按语义匹配。\n"
            "  - 章节编号沿用课件原编号，不要重新编号。\n"
        )
    else:
        chapter_lines = "- 本次笔记范围：用户未限定，生成课件的全部章节。\n"

    range_mats = [m for m in t.materials
                  if note_role(m) == "courseware" and m.get("range")]
    if range_mats:
        rlines = ["", "## 二点五、课件抽取范围（硬要求）"]
        for m in range_mats:
            rlines.append(f"- `{m['path']}`：{m['range']}")
        rlines.append("- 这些课件的文本副本只包含上述页码/幻灯片范围；不要读取或补全范围外的内容。")
        rlines.append("- 原始文件仅用于核对范围内的公式/图片，不得把范围外内容写进笔记。")
        range_block = "\n".join(rlines) + "\n"
    else:
        range_block = ""

    return f"""# 任务：全自动制作《{course}》考前复习笔记

## 零、身份、skill 与硬约束（先读）
- 你现在是临近{exam_type}、需要最高效复习的大学生，目标不是学会整门课，而是用最少时间拿到最高分。
- **必须严格按 skill `exam-cram-notes` 执行**：
  - skill 目录：`{skill_path}`
  - 先完整读取 `{skill_path}\\SKILL.md`，再按里面的指引读 `references/workflow.md`、
    `references/exam-analysis.md`、`references/note-format.md`、`references/diagrams.md` 和模板。
  - 如果上面的路径在你那边不存在，先在 `D:\\Code\\skills` 下查找 `exam-cram-notes/SKILL.md`；
    找到后以它为准。
- **这是全自动任务**：不要向用户提问、不要等待确认、不要输出“请提供……”。下面已经给出当前能给出的全部信息；
  缺失的信息按本提示词的约定处理，并写进 `制作说明.md`，然后继续完成。
- 工作目录就是本任务根目录 `{t.path}`，课件、试卷、输出都在这里；写文件是允许的。
- 不要访问任何 HTTP 接口、不要启动或操控「ReportWriter」、不要找本地服务或提权。
- Python 用绝对路径：`{CONFIG['python']}`（含标准库；不要依赖联网安装）。
  PPTX/DOCX 文本抽取优先用：
  `{skill_path}\\assets\\scripts\\extract_office.py`（纯标准库，无需装 python-pptx）。
- 事实来源只有本任务的课件与试卷：**不编造考点、分值、年份、答案、公式条件**；
  拿不准的标“存疑”，明确写出来。
- 只有课件完全无法读取（例如全是图片且看不到内容）时，才停止并**只输出一行**
  `PAUSE: <需要用户补充什么>`；其他情况先完成能完成的部分，不要因小问题暂停。
{perm_block}
## 一、课程与考试信息
- 课程：{course}
- 考试类型：{exam_type}
- 考试日期：{exam_date}
- 开闭卷：{open_book}
- 题型（用户提供）：{question_types}
- 附加要求：{extra or '无'}
- 输出目录：`{note_dir}`
{chapter_lines}

## 二、材料（唯一事实来源）
材料清单：`{t.mat_dir / '材料清单.md'}`

### 2.1 课件（必需）
{chr(10).join(courseware) if courseware else '- （缺少课件：请输出 PAUSE，说明需要用户上传 PPTX/PDF/DOCX）'}

### 2.2 往年试卷（可选）
{paper_block}

### 2.3 补充材料
{chr(10).join(extras) if extras else '- （无）'}

读取方式：PPTX/DOCX 用 skill 的 `extract_office.py` 或 python 标准库；PDF 用 Python + pypdf 取文字；
图片用 read_image 直接看。**先逐个读完材料再动笔**，不要只看文件名。
{range_block}
## 三、必须执行的五阶段工作流
1. **材料清点与目录大纲**：抽取课件文本，只保留标题层级，整理成 `x / x.x / x.x.x` 目录；
   中间产物放 `{t.work_dir}`，例如 `{t.work_dir / '课件大纲.md'}`。
2. **考点与考频分析**：逐题拆解试卷，建立考点映射表，按累计分值划出 80% 核心区，标注 ★ 星级；
   没有试卷时按上面的“估算”规则处理。
3. **逐章写笔记**：只为本次范围内（或用户未限定时为全部）的每一章生成
   `{note_dir}\\NN-第N章-章节名.md`；未选章节不要生成文件、不要散写进其他章节；星级只标在节标题编号前；
   ★★★ 及以上每节至少 1 道例题（来源优先：往年试卷 > 课件例题 > 自编），
   每道例题必须有解析、考点分析，能验算。
4. **附录**：生成 `99-附录-公式口诀与抱佛脚.md`，包含公式速查表、口诀、最常考 Top 20、
   考前 24 小时 / 3 小时 / 1 小时的抱佛脚路径与考场策略。
5. **自检**：按 skill 的清单逐项检查（不漏章、星级与数据一致、例题可复现、图片路径正确、
   公式可渲染、附录四件套齐全、存疑项已标注），生成 `README.md` 索引。

需要画图时用 matplotlib（中文字体按 `references/diagrams.md` 处理），
PNG 放 `{note_dir}\\figs\\`，生成脚本留在 `{note_dir}\\figs\\src\\`；不要把脚本输出当图。

## 四、输出要求（硬要求）
- 最终交付目录：`{note_dir}`，必须包含：
  - `README.md`（索引与使用说明）
  - `00-考试分析与考频总览.md`（目录大纲、模块占比、Top 20、80% 核心区、复习路线）
  - `01-第1章-XXX.md`、`02-第2章-XXX.md` …（按课件章节）
  - `99-附录-公式口诀与抱佛脚.md`
  - `figs/`（如有图）及 `figs/src/`（绘图脚本）
- **只输出本次笔记范围内的章节文件；未选章节不要生成。**
- 过程记录写到 `{t.out_dir / '制作说明.md'}`：材料清点、缺失信息、存疑项、估算说明、本次范围、生成时间。
- **不要生成 DOCX / PDF，不要调用 Word COM / win32com / docx2pdf / soffice**。
- 文件名、章节编号、目录大纲三者必须一致；编号只用 `1 / 1.1 / 1.1.1`。
- 全部完成后，最后一行输出：`DONE: {note_dir}`（只写这一行，路径必须是绝对路径）。

## 五、真实性与时间预算
- 考点、分值、年份必须能在课件/试卷中找到依据；找不到就写“存疑”或“课件未强调”，不要编。
- 例题答案必须自己验算；自编题标注“自编”。
- 不联网检索；需要理论依据时以课件和公开常识为准。
- 时间预算约 {timeout_min} 分钟。先保证完整交付（00 + 各章 + 99 + README），再润色。

现在开始。"""


def build_note_resume_prompt(t: Task, opts: dict, reason: str) -> str:
    """复习笔记暂停后继续：沿用同一个 DSH 会话。"""
    note_dir = t.note_dir
    extra = str((opts or {}).get("extra") or "").strip()
    extra_block = f"\n## 继续前新增要求\n{extra}\n" if extra else ""
    skill = stage_note_skill(t) or note_skill_dir()
    skill_path = str(skill) if skill else str(CONFIG.get("note_skill_root") or "")
    info = t.info or {}
    chapters = clean_chapter_list((opts or {}).get("chapters"))
    if not chapters:
        chapters = clean_chapter_list((t.opts or {}).get("chapters"))
    if chapters:
        chapter_line = "、".join(f"「{c}」" for c in chapters)
        chapter_block = (f"- 本次笔记范围：{chapter_line}（只补齐这些章节，不要新增未选章节）\n")
    else:
        chapter_block = "- 本次笔记范围：全部章节\n"
    range_mats = [m for m in t.materials
                  if note_role(m) == "courseware" and m.get("range")]
    if range_mats:
        range_block = ("- 课件抽取范围仍有效："
                       + "；".join(f"`{m['path']}`：{m['range']}" for m in range_mats)
                       + "（不要补全范围外内容）\n")
    else:
        range_block = ""
    return f"""# 继续复习笔记任务

用户已经暂停本轮，并完成了需要手动操作或补充材料的步骤。请从当前进度继续，**不要重新开始**。

## 零、任务信息
- 课程：{info.get('course') or '未命名课程'}
- 考试类型：{info.get('exam_type') or '期末'}
- 开闭卷：{info.get('open_book') or '未知'}
{chapter_block}{range_block}- skill 目录：`{skill_path}`（继续遵循 `SKILL.md`）
- 交付目录：`{note_dir}`（README、00、各章、99-附录）

## 一、上次暂停原因
{reason or '用户手动暂停'}

## 二、当前材料（可能已有新增）
材料目录：`{t.mat_dir}`
材料清单：`{t.mat_dir / '材料清单.md'}`
如需查看新增材料，先重新读取材料清单和新增文件。

## 三、继续要求
- 继续遵循 skill `exam-cram-notes` 的规范；不要重做已经完成且正确的章节。
- 只补齐本次范围内缺失的章节，统一编号、星级、图表和附录；未选章节不要新增。
- 仍然缺少用户操作/材料时，输出一行 `PAUSE: <需要用户做什么>`，不要输出 DONE。
- 否则完成笔记，最后一行输出：`DONE: {note_dir}`
- 交付目录仍是 `{note_dir}`，包含 README、00、各章、99-附录。
{extra_block}
现在继续。"""


def build_resume_prompt(t: Task, opts: dict, reason: str) -> str:
    """暂停后继续：沿用原 DSH 会话，只补充新增材料和继续要求。"""
    main_docx = out_docx(t, opts)
    mat_lines = []
    for m in t.materials:
        bits = [m.get("kind", ""), m.get("size", "")]
        if m.get("note"):
            bits.append(m["note"])
        line = f"- `{m['path']}`（" + "，".join(b for b in bits if b) + "）"
        if m.get("text"):
            line += f"；文本副本：`{m['text']}`"
        mat_lines.append(line)
    if not mat_lines:
        mat_lines = ["- （当前没有材料文件）"]

    paste = (opts.get("paste_text") or "").strip()
    paste_block = ""
    if paste:
        paste_file = t.mat_dir / "继续补充的实验内容.md"
        paste_file.write_text(paste, "utf-8")
        paste_block = (
            f"\n用户在继续前补充的文字（已保存到 `{paste_file.relative_to(t.path).as_posix()}`）：\n"
            "```\n" + paste[:6000] + "\n```\n"
        )

    replay_mats = [m for m in t.materials if m.get("kind") == "复现"]
    replay_block = ""
    if replay_mats:
        lines = []
        for m in replay_mats:
            line = f"- `{m['path']}`" + (f"（{m.get('note')}）" if m.get("note") else "")
            if m.get("text"):
                line += f"；文本副本：`{m['text']}`"
            lines.append(line)
        replay_block = ("\n自动复现产物（真实运行证据，优先使用）：\n" + "\n".join(lines) + "\n")

    extra = (opts.get("extra") or "").strip()
    extra_block = f"\n## 四、继续前新增要求\n{extra}\n" if extra else ""
    tpl_line = ""
    if t.template:
        tpl_line = f"- 教师模板仍有效：`{t.template.get('path')}`（结构与版式继续优先）\n"

    return f"""# 继续实验报告任务

用户已经暂停本轮，并完成了需要手动操作或补充材料的步骤。请从当前进度继续，**不要重新开始**。

## 一、上次暂停原因
{reason or '用户手动暂停'}

## 二、当前材料（可能已有新增）
材料目录：`{t.mat_dir}`
材料清单：`{t.mat_dir / '材料清单.md'}`
{tpl_line}{chr(10).join(mat_lines)}
{paste_block}
{replay_block}
先重新读取新增/变化的材料，再继续写。原有 `任务说明.md` 里的真实性、隐私和封面约束全部继续有效。

## 三、继续要求
- **不要重做**已经完成且正确的章节；只补完缺失内容并统一图表编号。
- 如果仍然缺少用户操作/材料，继续输出一行 `PAUSE: <需要用户做什么>`，不要输出 DONE。
- 否则完成报告，最后一行输出：`DONE: {(t.out_dir / main_docx.name).resolve()}`
- 主交付：`{t.out_dir / main_docx.name}`（封面仍保留，正文从第 2 页开始）
- 真实记录进度：不要编造新增材料里没有的数据；新增材料不足时写进 `制作说明.md`。
{extra_block}
现在继续。"""


def build_replay_plan(t: Task, body: dict):
    """把界面提交的复现参数整理成引擎可执行的 plan；出错返回 (None, 原因)。"""
    runner = (body.get("runner") or "auto").strip()
    file_rel = (body.get("file") or "").strip()
    exe = (body.get("exe") or "").strip()
    args = (body.get("args") or "").strip()
    window = (body.get("window") or "").strip()
    serial = body.get("serial") or {}
    keep_open = bool(body.get("keep_open"))
    file_abs = None
    if file_rel:
        fp = (t.path / file_rel).resolve()
        if not fp.exists() or not fp.is_file():
            return None, "目标文件不存在（可能已被移除）"
        file_abs = fp
        if runner in ("", "auto"):
            runner = replay_engine.detect_runner(fp)
    if runner in ("", "auto"):
        runner = "generic"
    if runner not in replay_engine.RUNNERS:
        return None, f"不支持的复现方式：{runner}"
    if runner == "serial" and not str(serial.get("port") or "").strip():
        return None, "串口复现需要先选择 COM 口"

    steps_text = str(body.get("steps") or "")
    try:
        if steps_text.strip():
            steps = replay_engine.parse_steps(steps_text)
        else:
            steps = replay_engine.default_steps(
                runner, file_abs,
                shots=int(body.get("shots") or 2),
                interval=float(body.get("interval") or 5))
    except ValueError as e:
        return None, f"复现步骤有误：{e}"

    if any(s.get("op") == "launch" for s in steps) and not (exe or file_abs):
        return None, "步骤里有 launch，但没有目标文件也没有软件路径"
    if any(s.get("op") == "matlab_batch" for s in steps) and not file_abs:
        return None, "MATLAB 批处理需要先选择一个 .m / .mlx 文件"
    if not window and file_abs:
        window = file_abs.stem

    plan = {
        "runner": runner, "file": str(file_abs or ""), "exe": exe, "args": args,
        "window": window, "serial": serial, "keep_open": keep_open,
        "steps": steps, "pass_file": bool(body.get("pass_file", True)),
    }
    return plan, ""


def replay_worker(t: Task, plan: dict):
    """后台线程：跑复现 → 产物自动入库为「复现」材料 → 保存任务。"""
    st = t.replay_state()
    warn = []
    try:
        timeout = int(CONFIG.get("replay_timeout") or 900)
        res = replay_engine.run_replay(plan, t.replay_dir, st, st.cancel, timeout, log)
        added = []
        for art in res.get("artifacts") or []:
            p = (t.path / art["path"]).resolve()
            if not p.exists() or t.path.resolve() not in p.parents:
                continue
            if p.suffix.lower() not in {".png", ".jpg", ".jpeg", ".txt", ".md", ".log"}:
                continue
            try:
                entry = ingest_file(t, p, warn)
                entry["kind"] = "复现"
                label = {"复现截图": "自动复现运行截图", "复现日志": "自动复现日志",
                         "复现记录": "自动复现操作记录"}.get(art.get("kind"), "自动复现产物")
                entry["note"] = (label + "：" + entry.get("note", "")).strip("：")
                added.append(entry)
            except Exception:
                log("复现产物入库失败\n" + traceback.format_exc())
        if added:
            t.materials.extend(added)
        t.replay_info = {
            "state": st.state,
            "pct": st.pct,
            "stage": st.stage,
            "finished": st.finished,
            "summary": st.summary,
            "artifacts": st.public()["artifacts"],
            "runner": plan.get("runner"),
        }
        t.save()
        write_manifest(t)
    except Exception:
        log("复现线程异常\n" + traceback.format_exc())
        st.state = "failed"
        st.stage = "复现线程异常"
        st.summary = "复现线程异常，详见 app.log"


# ---------------------------------------------------------------- 运行 dsh
def start_run(t: Task, opts: dict, resume: bool = False) -> dict:
    if t.run.state == "running":
        return {"ok": False, "error": "任务已在运行中"}

    perm = permission_mode(opts)
    resume_session = ""
    base_usage = None
    if resume:
        if t.run.state != "paused":
            return {"ok": False, "error": "当前任务没有处于暂停状态"}
        paused = t.paused or {}
        resume_session = str(paused.get("session_id") or t.run.session_id or "").strip()
        if not resume_session:
            return {"ok": False, "error": "没有可继续的 DSH 会话，请重新开始"}
        base_usage = dict(t.run.usage)
        if t.is_note:
            prompt = build_note_resume_prompt(t, opts, str(paused.get("reason") or "用户手动暂停"))
        else:
            prompt = build_resume_prompt(t, opts, str(paused.get("reason") or "用户手动暂停"))
        prompt_path = t.path / "继续说明.md"
    else:
        prompt = build_note_prompt(t, opts) if t.is_note else build_prompt(t, opts)
        prompt_path = t.path / "任务说明.md"
    prompt_path.write_text(prompt, "utf-8")
    t.work_dir.mkdir(parents=True, exist_ok=True)
    if t.is_note:
        # 这次会重新生成笔记；旧的整合版先删掉，避免结果区出现过期文件
        for name in ("复习笔记整合版.docx", "复习笔记整合版.pdf"):
            try:
                (t.out_dir / name).unlink(missing_ok=True)
            except OSError:
                pass

    if not t.is_note and not t.cover_path.exists():
        build_cover(t)

    t.run = RunState()
    if resume:
        t.run.session_id = resume_session
        t.run.usage = base_usage or dict(t.run.usage)
    t.run.state = "running"
    t.run.started = datetime.now().isoformat(timespec="seconds")
    t.run.prompt_path = str(prompt_path)
    # 日志/回答里若出现封面上的个人信息，落盘前替换成 *，避免日志文件外泄
    t.run.redact = [(t.info.get(k) or "").strip()
                    for k in ("name", "cls", "sid", "teacher")
                    if len((t.info.get(k) or "").strip()) >= 2]
    t.run.add("app", f"任务目录：{t.path}")
    t.run.add("app", f"任务类型：{'全自动复习笔记' if t.is_note else '实验报告'}")
    t.run.add("app", f"提示词：{prompt_path.name}（{len(prompt)} 字）")
    if t.is_note:
        skill = note_skill_dir()
        t.run.add("app", "笔记 skill：" + (str(skill) if skill else
                  f"未找到 SKILL.md（配置值：{CONFIG.get('note_skill_root')}）"))
    if t.template:
        t.run.add("app", f"教师模板：{t.template.get('path')}（优先于课程模板）")
    t.run.add("app", f"执行权限：{PERMISSION_LABELS.get(perm, perm)}")
    if perm == "danger-full-access":
        t.run.add("app", "⚠ 已启用完全访问：DSH 命令沙箱和审批关闭，模型可执行任意本机命令")
    if resume:
        t.run.add("app", f"继续 DSH 会话：{resume_session}")
    t.run.add("app", "正在启动 DSH …")

    dsh = CONFIG["dsh"]
    if not Path(dsh).exists() and not shutil.which(dsh):
        t.run.state = "failed"
        t.run.add("error", f"找不到 dsh 命令：{dsh}，请在 config.json 里修改 dsh 路径")
        return {"ok": False, "error": "dsh 不存在"}

    api_key = str(opts.get("api_key") or "").strip()
    cmd, auth_note = dsh_launch_command(api_key, resume_session)
    mode = "api_key" if api_key else dsh_auth_state()[0]
    t.run.add("app", f"鉴权：{auth_note}")
    if mode == "missing":
        t.run.add("error", "未检测到 DSH 登录凭据或 DEEPSEEK_API_KEY；如果 DSH 报 no API key，"
                           "请先打开 DeepSeek Harness 登录账号，或在界面里填写 DEEPSEEK_API_KEY 后再试")
    elif mode == "account_stale":
        t.run.add("error", "DSH 账号凭据不可用（可能是 mock/开发凭据、过期或未完成登录）；"
                           "请打开 DeepSeek Harness 重新登录，或在界面里填写 DEEPSEEK_API_KEY")

    # 只保留 DSH_HOME，剥掉 DSH_SESSION_ID / DSH_PROFILE / DSH_SHELL 等
    # 会话级变量：否则子进程会误以为自己是"桌面会话里的嵌套 shell"，
    # 继承到不属于它的沙箱与会话状态。
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("DSH_") or k == "DSH_HOME"}
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if api_key:
        # 只传给本次 DSH 子进程，不落盘、不写日志
        env["DEEPSEEK_API_KEY"] = api_key
    # 父进程的 DSH_* 已被过滤掉；这里按本轮选择显式设置
    env["DSH_PERMISSION_MODE"] = perm

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=str(t.path), env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as e:
        t.run.state = "failed"
        t.run.add("error", f"启动失败：{e}")
        return {"ok": False, "error": str(e)}

    t.run.proc = proc
    t.run.add("app", f"已启动 dsh headless（pid {proc.pid}），把材料交给模型…")

    def feed():
        try:
            proc.stdin.write(prompt.encode("utf-8"))
            proc.stdin.close()
        except Exception as e:
            t.run.add("error", f"写入提示词失败：{e}")

    def emit(name, line):
        if name == "stdout":
            try:
                ev = json.loads(line)
            except Exception:
                t.run.add("stdout", line)
                t.run.answer += redact_text(line, t.run.redact) + "\n"
            else:
                t.run.handle_event(ev)
        else:
            t.run.add(name, line)

    def pump(stream, name, sink):
        buf = b""
        try:
            while True:
                chunk = stream.read(1)
                if not chunk:
                    break
                buf += chunk
                if chunk in b"\n":
                    emit(name, decode_bytes(buf))
                    buf = b""
            if buf:
                emit(name, decode_bytes(buf))
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    threading.Thread(target=feed, daemon=True).start()
    out_thread = threading.Thread(target=pump, args=(proc.stdout, "stdout", None), daemon=True)
    err_thread = threading.Thread(target=pump, args=(proc.stderr, "stderr", None), daemon=True)
    out_thread.start()
    err_thread.start()

    def drain_pumps():
        # 进程退出后等 stdout/stderr 读完，确保 final 和最后一个 step 的 token 用量都已入库
        for th in (out_thread, err_thread):
            th.join(5)

    def schedule_session_cleanup():
        if not CONFIG.get("cleanup_dsh_session", True):
            return
        sid = t.run.session_id
        if not sid:
            return
        run = t.run

        def work():
            if cleanup_dsh_session(sid):
                log(f"已清理 DSH headless 会话：{sid}")
                if t.run is run:
                    run.add("app", "已清理本次 DSH headless 会话（不会留在 DSH 未分组里）")
                    save_run_log(t)

        threading.Thread(target=work, daemon=True).start()

    def wait():
        timeout_default = CONFIG.get("note_timeout") if t.is_note else CONFIG["timeout"]
        timeout = int(opts.get("timeout") or timeout_default or 3600)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(proc.pid)
            drain_pumps()
            t.run.add("error", f"超过 {timeout // 60} 分钟仍未完成，已中止")
            t.run.state = "failed"
            t.paused = None
            t.run.finished = datetime.now().isoformat(timespec="seconds")
            t.run.exit_code = -1
            save_run_log(t)
            t.last_usage = dict(t.run.usage)
            t.save()
            schedule_session_cleanup()
            return
        drain_pumps()
        if t.is_note:
            normalize_note_output(t)
        t.run.exit_code = code
        t.run.finished = datetime.now().isoformat(timespec="seconds")
        if t.run.cancel_requested:
            t.run.state = "canceled"
            t.paused = None
            save_run_log(t)
            t.last_usage = dict(t.run.usage)
            t.save()
            schedule_session_cleanup()
            return
        if t.is_note:
            dm = re.search(r"DONE:\s*(.+?)\s*$", t.run.answer, re.M)
            has_output = note_has_deliverable(t)
        else:
            dm = re.search(r"DONE:\s*(.+?\.docx)", t.run.answer)
            has_output = any(t.out_dir.glob("*.docx"))
        pause_mark = re.search(r"(?m)^PAUSE:\s*(.+?)\s*$", t.run.answer)
        reason = ""
        if t.run.pause_requested and not (code == 0 and (dm or has_output)):
            reason = "用户手动暂停"
        elif pause_mark:
            reason = pause_mark.group(1).strip() or "模型请求用户操作"
        if reason:
            if not t.run.session_id:
                t.run.state = "failed"
                t.paused = None
                t.run.add("error", "暂停失败：DSH 会话尚未建立，无法继续")
                save_run_log(t)
                t.last_usage = dict(t.run.usage)
                t.save()
                return
            t.run.state = "paused"
            t.run.pause_reason = reason
            t.run.add("app", f"⏸ 已暂停：{reason}")
            t.paused = {
                "session_id": t.run.session_id,
                "reason": reason,
                "usage": dict(t.run.usage),
                "pct": t.run.pct,
                "at": datetime.now().isoformat(timespec="seconds"),
            }
            t.last_usage = dict(t.run.usage)
            save_run_log(t)
            t.save()
            return
        want_docx = out_docx(t, opts)
        want_name = clean_outname((opts or {}).get("outname") or "")
        if code == 0 and (dm or has_output):
            if t.is_note:
                files = t.note_files()
                t.run.add("app", f"✅ 复习笔记已生成：{t.note_dir}"
                                 f"（{len(files)} 个文件）")
            else:
                t.run.add("app", "✅ 报告已生成" + (f"：{dm.group(1).strip()}" if dm else ""))
                if want_name:
                    if want_docx.is_file():
                        t.run.add("app", f"文件名已按你的要求设为 `{want_docx.name}`")
                    else:
                        t.run.add("error", f"注意：没找到你指定的 `{want_docx.name}`，下面按实际产出的文件交付")
                if opts.get("export_pdf", True):
                    target = None
                    # 用户指定了文件名时，优先用它
                    if want_name and want_docx.is_file():
                        target = want_docx
                    if target is None and dm:
                        cand = Path(dm.group(1).strip().strip("`"))
                        if cand.is_file():
                            target = cand
                    if target is None:
                        found = sorted(t.out_dir.glob("*.docx"), key=lambda p: p.stat().st_mtime)
                        target = found[-1] if found else None
                    if target is not None:
                        t.run.add("app", "正在用本机 Word 转 PDF（首次启动可能较慢）…")
                        res = export_pdf(target)
                        if res.get("ok"):
                            t.run.add("app", f"📄 PDF 已生成：{res['pdf']}")
                        else:
                            t.run.add("error", f"PDF 转换失败：{res.get('error')}")
            # 等 PDF 导出结束再标记完成：前端会一直轮询到此时刻，100% 才代表整份交付完成
            if t.run.state == "running":
                t.run.state = "done"
            t.paused = None
            t.run.pause_reason = ""
        else:
            t.run.state = "failed"
            t.paused = None
            t.run.add("error", f"DSH 退出码 {code}，未确认产出"
                               + ("复习笔记 Markdown" if t.is_note else "DOCX"))
            lines, _ = t.run.snapshot(0)
            auth_errors = ("no api key", "missing_credential",
                           "account_sign_in_required", "account_token_invalid")
            if any(any(k in txt.lower() for k in auth_errors) for _, _, txt in lines):
                t.run.add("error", "DSH 鉴权失败：请打开 DeepSeek Harness 重新登录账号，"
                                   "或在界面里填写 DEEPSEEK_API_KEY 后重试")
        save_run_log(t)
        t.last_usage = dict(t.run.usage)
        t.save()
        schedule_session_cleanup()

    threading.Thread(target=wait, daemon=True).start()
    return {"ok": True, "taskId": t.id}


def decode_bytes(b: bytes) -> str:
    for enc in ("utf-8", "gbk"):
        try:
            return b.decode(enc)
        except Exception:
            continue
    return b.decode("utf-8", "replace")


def kill_tree(pid: int):
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, timeout=30)
    except Exception:
        pass


def save_run_log(t: Task):
    lines, _ = t.run.snapshot(0)
    body = "\n".join(f"[{s}] {txt}" for _, s, txt in lines)
    u = t.run.usage
    if u.get("steps"):
        body += (f"\n[usage] input={u.get('inputTokens', 0)} output={u.get('outputTokens', 0)} "
                 f"cache_read={u.get('cacheReadTokens', 0)} cache_write={u.get('cacheWriteTokens', 0)} "
                 f"total={u.get('totalTokens', 0)} steps={u.get('steps', 0)}")
    try:
        (t.path / "运行记录.log").write_text(body, "utf-8")
    except Exception:
        pass


def export_pdf(docx_path: Path) -> dict:
    """用本机 Word 把 DOCX 转 PDF。路径一律转绝对路径：Word 的 cwd 是 system32，相对路径必失败。"""
    docx_path = Path(docx_path).resolve()
    out = docx_path.with_suffix(".pdf")
    # 关闭隐藏对话框、拼写/语法检查和链接更新，尽量缩短 Word COM 的启动/打开时间。
    ps = (
        "$ErrorActionPreference='Stop';"
        "$w=New-Object -ComObject Word.Application;"
        "$w.Visible=$false; $w.DisplayAlerts=0; $w.ScreenUpdating=$false;"
        "$w.Options.UpdateLinksAtOpen=$false;"
        "$w.Options.CheckSpellingAsYouType=$false;"
        "$w.Options.CheckGrammarAsYouType=$false;"
        "$w.Options.SaveInterval=0;"
        f"$d=$w.Documents.Open('{docx_path}',$false,$true,$false);"
        f"$d.ExportAsFixedFormat('{out}',17,$false);"
        "$d.Close($false); $w.Quit()"
    )
    started = time.time()
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        elapsed = time.time() - started
        if out.exists():
            log(f"PDF 导出完成：{out}（{elapsed:.1f} 秒）")
            return {"ok": True, "pdf": str(out)}
        log(f"PDF 导出失败（{elapsed:.1f} 秒）：{decode_bytes(r.stderr)[-400:]}")
        return {"ok": False, "error": decode_bytes(r.stderr)[-400:] or "转换失败（未安装 Word？）"}
    except Exception as e:
        log(f"PDF 导出异常：{e}")
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "ReportWriter/1.0"

    def log_message(self, fmt, *args):
        pass

    # ---------- 基础 ----------
    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _err(self, msg, code=400):
        self._json({"ok": False, "error": msg}, code)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _json_body(self) -> dict:
        raw = self._body()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        try:
            self.route_get()
        except Exception as e:
            log(traceback.format_exc())
            self._err(f"服务端错误：{e}", 500)

    def do_POST(self):
        try:
            self.route_post()
        except Exception as e:
            log(traceback.format_exc())
            self._err(f"服务端错误：{e}", 500)

    # ---------- GET ----------
    def route_get(self):
        u = urlparse(self.path)
        p, q = unquote(u.path), parse_qs(u.query)

        if p == "/api/bootstrap":
            courses = [{"key": c["key"], "name": c["name"]} for c in COURSES]
            auth_mode, auth_note = dsh_auth_state()
            return self._json({
                "ok": True,
                "auth": {"mode": auth_mode, "note": auth_note},
                "dsh_permission_mode": permission_mode(),
                "cover_history": load_cover_history(),
                "courses": courses,
                "skill_root": CONFIG["skill_root"],
                "note_skill_root": str(CONFIG.get("note_skill_root") or ""),
                "note_skill_ok": bool(note_skill_dir()),
                "note_timeout": int(CONFIG.get("note_timeout") or 3600),
                "dsh": CONFIG["dsh"],
                "python": CONFIG["python"],
                "timeout": CONFIG["timeout"],
                "port": self.server.server_address[1],
                "today": datetime.now().strftime("%Y-%m-%d"),
                "school_text": CONFIG.get("school_text") or "南京信息工程大学",
                "school_font": CONFIG.get("school_font") or "毛体",
                "school_color": CONFIG.get("school_color") or "#C41E23",
            })

        if p == "/api/config":
            return self._json({
                "ok": True,
                "fields": CONFIG_FIELDS,
                "values": config_values_for_ui(),
                "effective": config_effective_for_ui(),
                "path": str(CONFIG_PATH),
            })

        if p == "/api/skill/update":
            with _SKILL_UPDATE_LOCK:
                state = dict(_SKILL_UPDATE)
            state["ok"] = True
            return self._json(state)

        if p == "/api/tasks":
            items = []
            for d in sorted(TASKS.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)[:30]:
                if not d.is_dir():
                    continue
                t = Task.load(d)
                if t:
                    items.append({"id": t.id, "kind": t.kind, "info": t.info,
                                  "created": t.created})
            return self._json({"ok": True, "tasks": items})

        m = re.match(r"^/api/task/([^/]+)$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            return self._json({"ok": True, "task": t.public()})

        m = re.match(r"^/api/task/([^/]+)/log$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            start = int((q.get("from") or ["0"])[0])
            lines, total = t.run.snapshot(start)
            return self._json({
                "ok": True, "from": start, "total": total,
                "lines": lines,
                "state": t.run.state,
                "exit": t.run.exit_code,
                "files": t.public()["files"],
                "progress": t.progress(),
                "usage": t.usage(),
                "pause_reason": t.run.pause_reason or (t.paused or {}).get("reason", ""),
            })

        m = re.match(r"^/api/task/([^/]+)/chapters$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            if not t.is_note:
                return self._err("只有复习笔记任务支持章节选择")
            return self._json({"ok": True, "chapters": note_chapter_candidates(t)})

        m = re.match(r"^/api/task/([^/]+)/replay/env$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            cands = []
            for mat in t.materials:
                rel = mat.get("path") or ""
                if not rel:
                    continue
                fp = t.path / rel
                if fp.exists() and fp.is_file():
                    cands.append({"name": mat.get("name"), "path": rel,
                                  "kind": mat.get("kind", "")})
            return self._json({
                "ok": True,
                "env": replay_engine.env_report(),
                "candidates": cands,
                "replay_timeout": int(CONFIG.get("replay_timeout") or 900),
            })

        m = re.match(r"^/api/task/([^/]+)/replay/state$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            start = int((q.get("from") or ["0"])[0])
            st = t.replay_state()
            lines, total = st.snapshot(start)
            return self._json({
                "ok": True, "from": start, "total": total, "lines": lines,
                "state": st.state, "pct": st.pct, "stage": st.stage,
                "summary": st.summary,
                "artifacts": st.public()["artifacts"],
            })

        if p == "/api/replay/testshot":
            import tempfile
            out = Path(tempfile.gettempdir()) / f"rw_shot_{uuid.uuid4().hex}.png"
            try:
                replay_engine.test_shot(out)
                return self._send(200, out.read_bytes(), "image/png")
            except Exception as e:
                return self._err(f"截图失败：{e}")
            finally:
                try:
                    out.unlink(missing_ok=True)
                except Exception:
                    pass

        if p == "/api/cover.png":
            info = {
                "course": (q.get("course") or [""])[0],
                "title": (q.get("title") or [""])[0],
                "name": (q.get("name") or [""])[0],
                "cls": (q.get("cls") or [""])[0],
                "sid": (q.get("sid") or [""])[0],
                "teacher": (q.get("teacher") or [""])[0],
                "date": (q.get("date") or [""])[0],
                "school": (q.get("school") or [""])[0],
                "school_font": (q.get("school_font") or [""])[0],
                "school_color": (q.get("school_color") or [""])[0],
            }
            return self._send(200, render_cover_png(info), "image/png")

        if p.startswith("/api/file/"):
            # /api/file/<taskid>/<relpath>
            rest = p[len("/api/file/"):]
            if "/" in rest:
                tid, rel = rest.split("/", 1)
                t = get_task(tid)
                if t:
                    fp = (t.path / rel).resolve()
                    if str(fp).startswith(str(t.path.resolve())) and fp.exists():
                        ctype = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
                        return self._send(200, fp.read_bytes(), ctype)

        return self.static(p)

    def static(self, p: str):
        if p in ("/", ""):
            p = "/index.html"
        fp = (WEB / p.lstrip("/")).resolve()
        if not str(fp).startswith(str(WEB.resolve())) or not fp.exists() or not fp.is_file():
            return self._send(404, b"not found", "text/plain; charset=utf-8")
        ctype = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        return self._send(200, fp.read_bytes(), ctype)

    # ---------- POST ----------
    def route_post(self):
        u = urlparse(self.path)
        p = unquote(u.path)

        if p == "/api/preview":
            info = self._json_body()
            return self._send(200, render_cover_png(info), "image/png")

        if p == "/api/template/upload":
            files = parse_multipart(self._body(), self.headers.get("Content-Type") or "")
            if not files:
                return self._err("没有收到模板文件")
            name, data = files[0]
            if not name.lower().endswith(".docx"):
                return self._err("只支持 .docx 模板（.doc 请先用 Word 另存为 .docx）")
            dst = tpl_dir() / f"{uuid.uuid4().hex}.docx"
            dst.write_bytes(data)
            try:
                meta = analyze_template(dst)
            except Exception as e:
                dst.unlink(missing_ok=True)
                log("模板解析失败\n" + traceback.format_exc())
                return self._err(f"模板解析失败：{e}")
            meta.update({"ok": True, "id": dst.name, "name": name,
                         "size": human_size(len(data))})
            try:
                cutoff = time.time() - 30 * 86400
                for f in tpl_dir().glob("*.docx"):
                    if f.stat().st_mtime < cutoff:
                        f.unlink(missing_ok=True)
            except OSError:
                pass
            return self._json(meta)

        if p == "/api/config":
            payload = self._json_body()
            try:
                return self._json(save_config_from_ui(payload))
            except ValueError as e:
                return self._err(str(e))
            except Exception as e:
                log(traceback.format_exc())
                return self._err(f"保存设置失败：{e}", 500)

        if p == "/api/note/task":
            payload = self._json_body()
            info = clean_note_info(payload.get("info") or {})
            tid = payload.get("taskId")
            t = get_task(tid) if tid else None
            if t and not t.is_note:
                return self._err("这个任务不是复习笔记任务")
            if t and t.run.state == "running":
                return self._err("任务正在运行中，暂时不能修改课程信息")
            if t:
                if not info["course"]:
                    info["course"] = t.info.get("course", "")
                t.info.update(info)
                t.save()
            else:
                if not info["course"]:
                    return self._err("请先填写课程名称")
                t = new_task(info, kind="notes")
            write_manifest(t)
            return self._json({"ok": True, "task": t.public()})

        if p == "/api/cover":
            payload = self._json_body()
            info = clean_info(payload.get("info") or {})
            tid = payload.get("taskId")
            t = get_task(tid) if tid else None
            if t:
                t.info = info
            else:
                t = new_task(info)

            tpl = payload.get("template") or {}
            mode = str(payload.get("template_mode") or "").strip()
            if tpl.get("id"):
                src = tpl_dir() / Path(str(tpl["id"])).name
                if not src.exists():
                    return self._err("模板文件已失效，请重新选择课程模板")
                dst = t.path / "封面模板.docx"
                shutil.copy2(src, dst)
                t.cover_template = dst.name
                t.cover_map = tpl.get("mapping") or {}
            elif mode == "custom":
                # 沿用这个任务之前导入并保存的封面模板
                if not (t.cover_template and (t.path / t.cover_template).exists()):
                    return self._err("请先导入课程封面模板", 400)
            elif mode == "builtin" or (not mode and not t.cover_template):
                t.cover_template = ""
                t.cover_map = {}
            t.save()
            build_cover(t)
            history = save_cover_history(t.info)
            return self._json({"ok": True, "task": t.public(), "cover_history": history})

        if p == "/api/cover/history/clear":
            clear_cover_history()
            return self._json({"ok": True, "cover_history": []})

        if p == "/api/skill/update/apply":
            try:
                return self._json(apply_skill_update())
            except RuntimeError as e:
                return self._err(str(e))
            except Exception as e:
                log(traceback.format_exc())
                return self._err(f"skill 更新失败：{e}", 500)

        if p == "/api/skill/update/ack":
            ack_skill_update()
            with _SKILL_UPDATE_LOCK:
                state = dict(_SKILL_UPDATE)
            state["ok"] = True
            return self._json(state)

        if p == "/api/shutdown":
            threading.Thread(target=lambda: (time.sleep(0.4), os._exit(0)), daemon=True).start()
            return self._json({"ok": True})

        m = re.match(r"^/api/task/([^/]+)/upload$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            raw = self._body()
            ctype = self.headers.get("Content-Type") or ""
            files = parse_multipart(raw, ctype)
            if not files:
                return self._err("没有收到文件")
            warn, added = [], []
            role = (parse_qs(u.query).get("role") or ["courseware"])[0]
            if role not in NOTE_ROLE_LABELS:
                role = "courseware"
            range_spec = (parse_qs(u.query).get("range") or [""])[0].strip()
            extract_range = range_spec if (t.is_note and role == "courseware") else ""
            for filename, data in files:
                tmp = t.path / f"__upload_{uuid.uuid4().hex}{Path(filename).suffix.lower()}"
                tmp.write_bytes(data)
                try:
                    batch = _flatten_entry(ingest_file(
                        t, tmp, warn, display_name=filename,
                        extract_range=extract_range))
                    if t.is_note:
                        for e in batch:
                            e["role"] = role
                    added.extend(batch)
                finally:
                    tmp.unlink(missing_ok=True)
            t.materials.extend(added)
            t.save()
            write_manifest(t)
            return self._json({"ok": True, "added": added, "warnings": warn, "task": t.public()})

        m = re.match(r"^/api/task/([^/]+)/template$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            if t.run.state == "running":
                return self._err("任务正在运行中，暂时不能更换模板")
            files = parse_multipart(self._body(), self.headers.get("Content-Type") or "")
            if not files:
                return self._err("没有收到模板文件")
            if len(files) > 1:
                return self._err("一次只能上传一个模板文件")
            filename, data = files[0]
            ext = Path(filename).suffix.lower()
            if ext not in TEMPLATE_EXT:
                return self._err("模板只支持 DOCX / DOC / DOTX / PDF")
            if len(data) > TEMPLATE_MAX_BYTES:
                return self._err("模板文件不能超过 30 MB")
            tmp = t.path / f"__template_{uuid.uuid4().hex}{ext}"
            tmp.write_bytes(data)
            warn = []
            try:
                tpl = ingest_template(t, tmp, display_name=filename, warn=warn)
            except Exception as e:
                log(traceback.format_exc())
                return self._err(f"模板解析失败：{e}")
            finally:
                tmp.unlink(missing_ok=True)
            _remove_template_files(t)
            t.template = tpl
            t.save()
            write_manifest(t)
            return self._json({"ok": True, "template": tpl, "warnings": warn, "task": t.public()})

        m = re.match(r"^/api/task/([^/]+)/template/remove$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            if t.run.state == "running":
                return self._err("任务正在运行中，暂时不能更换模板")
            _remove_template_files(t)
            t.template = None
            t.save()
            write_manifest(t)
            return self._json({"ok": True, "task": t.public()})

        m = re.match(r"^/api/task/([^/]+)/materials/paths$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            body = self._json_body()
            paths = (body.get("paths") or [])
            role = (parse_qs(u.query).get("role") or ["courseware"])[0]
            if role not in NOTE_ROLE_LABELS:
                role = "courseware"
            range_spec = str(body.get("range") or "").strip()
            extract_range = range_spec if (t.is_note and role == "courseware") else ""
            warn, added = [], []
            for ps in paths:
                raw = str(ps).strip().strip('"')
                src = Path(os.path.expandvars(os.path.expanduser(raw)))
                if src.is_dir():
                    files = collect_folder_files(src, warn)
                    if not files:
                        warn.append(f"{raw}：没有找到可读取的图片 / PDF / DOCX / PPTX / 文本 / 工程文件 / 压缩包")
                    for f in files:
                        batch = _flatten_entry(ingest_file(t, f, warn,
                                                          extract_range=extract_range))
                        if t.is_note:
                            for e in batch:
                                e["role"] = role
                        added.extend(batch)
                elif src.exists() and src.is_file():
                    batch = _flatten_entry(ingest_file(t, src, warn,
                                                      extract_range=extract_range))
                    if t.is_note:
                        for e in batch:
                            e["role"] = role
                    added.extend(batch)
                else:
                    warn.append(f"{raw}：路径不存在")
            t.materials.extend(added)
            t.save()
            write_manifest(t)
            return self._json({"ok": True, "added": added, "warnings": warn, "task": t.public()})

        m = re.match(r"^/api/task/([^/]+)/materials/remove$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            name = self._json_body().get("path")
            t.materials = [x for x in t.materials if x["path"] != name]
            t.save()
            write_manifest(t)
            return self._json({"ok": True, "task": t.public()})

        m = re.match(r"^/api/task/([^/]+)/run$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            opts = self._json_body()
            if t.run.state == "running":
                return self._err("任务正在运行中")
            if t.run.state == "paused":
                return self._err("任务已暂停，请先继续或结束当前任务")
            if t.is_note:
                info = clean_note_info(opts.get("info") or t.info)
                if not info["course"]:
                    return self._err("请先填写课程名称")
                if not note_skill_dir():
                    return self._err("找不到笔记 skill：请把 config.json 的 note_skill_root "
                                     "指向 exam-cram-notes 目录（里面要有 SKILL.md）")
                if not any(note_role(m) == "courseware" for m in t.materials):
                    return self._err("还没有上传课件：请先添加 PPTX / PDF / DOCX 课件")
                t.info = info
                opts["chapters"] = clean_chapter_list(opts.get("chapters"))
                t.opts = {
                    "permission_mode": permission_mode(opts),
                    "extra": opts.get("extra") or "",
                    "chapters": opts["chapters"],
                }
                t.save()
                write_manifest(t)
                return self._json(start_run(t, opts))
            if not t.materials and not (opts.get("paste_text") or "").strip():
                return self._err("还没有实验材料：请拖入文件或在文本框里粘贴实验内容")
            opts["outname"] = clean_outname(opts.get("outname") or "")
            if not opts["outname"]:
                opts.pop("outname", None)
            # 记住本轮选项，历史任务里能还原
            t.opts = {
                "outname": opts.get("outname") or "",
                "export_pdf": bool(opts.get("export_pdf", True)),
                "course_key": opts.get("course_key") or "auto",
                "permission_mode": permission_mode(opts),
                "extra": opts.get("extra") or "",
            }
            t.save()
            res = start_run(t, opts)
            return self._json(res)

        m = re.match(r"^/api/task/([^/]+)/pause$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            if t.run.state != "running":
                return self._err("任务没有在运行")
            if not t.run.session_id:
                return self._err("DSH 会话还在启动中，请稍后再试")
            t.run.pause_requested = True
            t.run.add("app", "收到暂停请求，正在保存会话…")
            if t.run.proc:
                kill_tree(t.run.proc.pid)
            return self._json({"ok": True})

        m = re.match(r"^/api/task/([^/]+)/resume$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            if t.run.state != "paused":
                return self._err("当前任务没有暂停")
            opts = self._json_body()
            if t.is_note:
                if opts.get("info"):
                    info = clean_note_info(opts["info"])
                    if info["course"]:
                        t.info.update(info)
                if not opts.get("permission_mode"):
                    opts["permission_mode"] = (t.opts or {}).get("permission_mode") or permission_mode()
                if not opts.get("extra"):
                    opts["extra"] = (t.opts or {}).get("extra") or ""
                if opts.get("chapters") is None:
                    opts["chapters"] = (t.opts or {}).get("chapters") or []
                opts["chapters"] = clean_chapter_list(opts.get("chapters"))
                t.opts = {
                    "permission_mode": permission_mode(opts),
                    "extra": opts.get("extra") or "",
                    "chapters": opts["chapters"],
                }
                t.save()
                return self._json(start_run(t, opts, resume=True))
            if not opts.get("permission_mode"):
                opts["permission_mode"] = (t.opts or {}).get("permission_mode") or permission_mode()
            if "export_pdf" not in opts:
                opts["export_pdf"] = (t.opts or {}).get("export_pdf", True)
            if not opts.get("course_key"):
                opts["course_key"] = (t.opts or {}).get("course_key") or "auto"
            if not opts.get("extra"):
                opts["extra"] = (t.opts or {}).get("extra") or ""
            opts["outname"] = clean_outname(opts.get("outname") or (t.opts or {}).get("outname") or "")
            if not opts["outname"]:
                opts.pop("outname", None)
            t.opts = {
                "outname": opts.get("outname") or "",
                "export_pdf": bool(opts.get("export_pdf", True)),
                "course_key": opts.get("course_key") or "auto",
                "permission_mode": permission_mode(opts),
                "extra": opts.get("extra") or "",
            }
            t.save()
            return self._json(start_run(t, opts, resume=True))

        m = re.match(r"^/api/task/([^/]+)/cancel$", p)
        if m:
            t = get_task(m.group(1))
            if not t or t.run.state not in ("running", "paused"):
                return self._err("没有正在运行或暂停的任务")
            sid = t.run.session_id or (t.paused or {}).get("session_id") or ""
            if t.run.state == "running" and t.run.proc:
                t.run.cancel_requested = True
                kill_tree(t.run.proc.pid)
            t.run.state = "canceled"
            t.run.pause_reason = ""
            t.paused = None
            t.run.add("app", "已手动中止")
            save_run_log(t)
            t.save()
            if sid:
                threading.Thread(target=lambda: cleanup_dsh_session(sid), daemon=True).start()
            return self._json({"ok": True})

        m = re.match(r"^/api/task/([^/]+)/delete$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            return self._json(delete_task(t))

        m = re.match(r"^/api/task/([^/]+)/open$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            body = self._json_body()
            target = (body.get("target") or "dir")
            path = {
                "dir": t.path,
                "mat": t.mat_dir,
                "out": t.out_dir,
                "cover": t.cover_path,
                "notes": t.note_dir,
            }.get(target)
            if target == "notes_readme":
                path = t.note_dir / "README.md"
                if not path.is_file():
                    hits = [p for p in t.note_dir.glob("*.md") if p.name.lower() == "readme.md"]
                    path = hits[0] if hits else None
            elif target == "notes_analysis":
                hits = sorted(t.note_dir.glob("00-*.md")) if t.note_dir.exists() else []
                path = hits[0] if hits else None
            elif target == "file":
                rel = str(body.get("path") or "").strip()
                cand = (t.path / rel).resolve()
                root = t.path.resolve()
                path = cand if (root in cand.parents and cand.is_file()) else None
            if target in ("docx", "pdf"):
                cands = [t.out_dir / "实验报告" / ("实验报告.docx" if target == "docx" else "实验报告.pdf")]
                cands += list(t.out_dir.rglob(f"*.{target}"))
                path = next((c for c in cands if c.exists()), None)
            if not path or not Path(path).exists():
                return self._err("文件还不存在")
            os.startfile(str(path))
            return self._json({"ok": True})

        m = re.match(r"^/api/task/([^/]+)/pdf$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            if t.is_note:
                return self._err("复习笔记是 Markdown，不需要导出 PDF")
            docxs = [t.out_dir / "实验报告.docx"] + list(t.out_dir.rglob("*.docx"))
            src = next((d for d in docxs if d.exists()), None)
            if not src:
                return self._err("还没有 DOCX")
            return self._json(export_pdf(src))

        m = re.match(r"^/api/task/([^/]+)/note/export$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            if not t.is_note:
                return self._err("只有复习笔记任务支持整合导出")
            if t.run.state == "running":
                return self._err("笔记还在生成中，等完成后再导出整合版")
            body = self._json_body()
            fmt = str(body.get("format") or "docx").strip().lower()
            if fmt in ("word", "docx"):
                fmt = "docx"
            elif fmt == "pdf":
                fmt = "pdf"
            else:
                return self._err("导出格式只支持 docx 或 pdf")
            sources = note_export_sources(t)
            if not sources:
                return self._err("还没有可导出的笔记内容（需要 00 / 章节 / 99 等 Markdown）")
            try:
                docx_path = build_note_docx(t, sources)
            except Exception as e:
                log("生成复习笔记整合 Word 失败\n" + traceback.format_exc())
                return self._err(f"生成整合 Word 失败：{e}")
            result = {"ok": True, "docx": str(docx_path), "files": t.public()["files"]}
            if fmt == "pdf":
                res = export_pdf(docx_path)
                if not res.get("ok"):
                    return self._err("整合 Word 已生成，但 PDF 转换失败："
                                     + str(res.get("error") or "未知错误"))
                result["pdf"] = res.get("pdf")
                result["files"] = t.public()["files"]
            return self._json(result)

        m = re.match(r"^/api/task/([^/]+)/replay/start$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            st = t.replay_state()
            if st.state == "running":
                return self._err("复现已经在进行中了")
            plan, err = build_replay_plan(t, self._json_body())
            if err:
                return self._err(err)
            st.reset()
            st.state = "running"
            threading.Thread(target=replay_worker, args=(t, plan), daemon=True).start()
            return self._json({"ok": True, "runner": plan["runner"],
                               "steps": len(plan["steps"])})

        m = re.match(r"^/api/task/([^/]+)/replay/stop$", p)
        if m:
            t = get_task(m.group(1))
            if not t:
                return self._err("任务不存在", 404)
            st = t.replay_state()
            if st.state != "running":
                return self._err("没有正在进行的复现")
            st.cancel.set()
            for pid in list(st.pids):
                kill_tree(pid)
            st.add("app", "已请求停止复现…")
            return self._json({"ok": True})

        return self._err("未知接口", 404)


NOTE_EXAM_TYPES = ("期中", "期末", "补考", "其他")
NOTE_OPEN_BOOK = ("闭卷", "开卷", "未知")


def clean_note_info(info: dict) -> dict:
    info = info or {}
    exam_type = str(info.get("exam_type") or "期末").strip()
    open_book = str(info.get("open_book") or "未知").strip()
    return {
        "course": str(info.get("course") or "").strip()[:80],
        "exam_type": exam_type if exam_type in NOTE_EXAM_TYPES else "其他",
        "exam_date": str(info.get("exam_date") or "").strip()[:20],
        "open_book": open_book if open_book in NOTE_OPEN_BOOK else "未知",
        "question_types": str(info.get("question_types") or "").strip()[:200],
    }


def clean_info(info: dict) -> dict:
    out = {}
    for k in ("course", "title", "name", "cls", "sid", "teacher", "date"):
        out[k] = str(info.get(k) or "").strip()
    # 封面校名样式：文字、字体、颜色（留空表示用 config.json 的默认值）
    out["school"] = str(info.get("school") or "").strip()[:60]
    font = str(info.get("school_font") or "").strip()
    out["school_font"] = font if font in SCHOOL_FONTS else ""
    rgb = parse_color(info.get("school_color"))
    out["school_color"] = ("#%02X%02X%02X" % rgb) if rgb else ""
    return out


def parse_multipart(body: bytes, ctype: str):
    m = re.search(r'boundary="?([^";]+)"?', ctype)
    if not m or not body:
        return []
    boundary = m.group(1).encode()
    out = []
    for part in body.split(b"--" + boundary):
        if not part.strip() or part.strip() == b"--":
            continue
        head, _, data = part.partition(b"\r\n\r\n")
        if not _:
            continue
        hd = head.decode("utf-8", "replace")
        fn = re.search(r'filename="([^"]*)"', hd)
        if not fn:
            continue
        name = fn.group(1)
        if not name:
            continue
        if data.endswith(b"\r\n"):
            data = data[:-2]
        # 浏览器可能带路径
        name = name.replace("\\", "/").split("/")[-1]
        out.append((name, data))
    return out


# ---------------------------------------------------------------- 启动
def free_port(start: int) -> int:
    for port in range(start, start + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("找不到可用端口")


def open_window(url: str):
    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    profile = Path(os.environ.get("LOCALAPPDATA", str(ROOT))) / "ReportWriter" / "edge-profile"
    for e in edge_paths:
        if Path(e).exists():
            try:
                subprocess.Popen([e, f"--app={url}", "--window-size=1440,1000",
                                  f"--user-data-dir={profile}"])
                return
            except Exception:
                continue
    webbrowser.open(url)


def main():
    load_config()
    start_skill_update_check()
    port = free_port(int(CONFIG.get("port") or 8791))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    log(f"启动 http://127.0.0.1:{port}")
    print(url, flush=True)
    if CONFIG.get("open_browser", True):
        threading.Timer(0.8, lambda: open_window(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
