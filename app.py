# DocSeek — Copyright (c) 2026 reizel — MIT License (LICENSE 파일 참고)
# 본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""DocSeek — hwp/hwpx 등 문서 본문 검색기 (tkinter)"""
import calendar
import datetime as dt
import json
import multiprocessing
import os
import queue
import re
import shutil
import sqlite3
import tempfile
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import tkinter.font as tkfont

from hwpsearch.index import (Index, SearchStopped, group_versions, schema_version, SCHEMA_VER, LARGE_CHUNKS,
                             BYTES_PER_CHUNK)
from hwpsearch.extractors import SUPPORTED, pdf_backend
from hwpsearch.wintray import TrayIcon
from hwpsearch.winwatch import Watcher
from hwpsearch.index import DEFAULT_EXCLUDES, make_chunks, _clean, TITLE_ONLY_EXTS
from hwpsearch import pages as pv_pages

APP_NAME = "DocSeek"
APP_MAKER = "reizel"
_MUTEX = None
APP_VER = "0.08"   # 버전 규칙: 수정한 날 단위로 0.01씩 (같은 날 여러 번 고쳐도 한 번만 올림)
FROZEN = getattr(sys, "frozen", False)
BASE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
if FROZEN:
    # 설치본(Program Files)은 프로그램 폴더에 쓸 수 없으므로 색인·설정은 사용자 폴더에
    _LOCAL = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    DATA = os.path.join(_LOCAL, "DocSeek", "data")
    LEGACY_DATA = [os.path.join(BASE, "data"), os.path.join(_LOCAL, "Programs", "DocSeek", "data")]
else:
    DATA = os.path.join(BASE, "data")  # 실행.bat(개발용)은 지금처럼 프로그램 폴더 안 data
    LEGACY_DATA = []
REQ_FILE = os.path.join(tempfile.gettempdir(), "DocSeek_request.json")  # 이미 켜진 DocSeek에 보내는 요청
ASSETS = os.path.join(getattr(sys, "_MEIPASS", BASE), "assets")
SETTINGS = os.path.join(DATA, "settings.json")
DB = os.path.join(DATA, "index.db")
LOG = os.path.join(DATA, "index_log.txt")
ERRLOG = os.path.join(DATA, "error_log.txt")
SYNFILE = os.path.join(DATA, "비슷한말.txt")
HISTFILE = os.path.join(DATA, "열어본기록.json")
SHOW_MAX = 2000
SYN_VER = 2
SYN_HEAD = "# ===== 기본 사전 v%d — 프로그램이 관리합니다 (새 판에서 이 구역만 갱신) ====="
SYN_MARK = "# ===== 여기 아래는 내가 적은 말 — 새 판으로 바꿔도 그대로 둡니다 ====="
DEFAULT_SYN_BODY = """# 한 줄에 같은 뜻 단어들을 쉼표로. 저장하면 다음 검색부터 적용.
# 띄어쓰기 차이(업무분장/업무 분장)는 사전 없이도 자동으로 찾습니다.
# 쓸모없는 줄은 지워도 됩니다. 다만 기본 사전이 갱신될 때 다시 생깁니다.
# 내가 오래 쓸 말은 맨 아래 '내가 적은 말' 구역에 넣으세요.

# ── 공문서 ──────────────────────────────────────────────
공문, 공문서, 시행문
기안, 기안문, 내부결재
수신, 수신자, 받는이
발신, 발송, 보내는이
붙임, 첨부, 별첨
참조, 참고
결재, 재가
공람, 열람
회신, 회답, 답변
협조, 협조문, 협조요청
통보, 통보서, 알림
안내, 안내문
공고, 공고문
고시, 고시문
훈령, 예규
지침, 가이드라인
규정, 규칙
조례, 자치법규
서식, 양식
대장, 관리대장
명부, 명단
개요, 요약
현황, 실태
계획, 계획서
보고, 보고서
검토, 검토의견
의견조회, 의견수렴

# ── 사람·조직 ───────────────────────────────────────────
담당자, 담당, 책임자
부서, 담당부서, 주관부서
직원, 공무원
민원인, 신청인
업체, 사업자, 업소
수급인, 시공사, 시공업체
감리자, 감리원, 책임감리
위원회, 심의위원회

# ── 계약·예산 ───────────────────────────────────────────
계약, 도급
입찰, 공개입찰
낙찰, 선정
수의계약, 수의
과업, 과업내용
내역, 내역서, 산출내역
견적, 견적서
예산, 사업비
집행, 지출
정산, 정산서
준공, 완공
착공, 개시
검수, 검사
하자, 하자보수

# ── 정보통신 ────────────────────────────────────────────
와이파이, WiFi, Wi-Fi, 무선랜, 무선인터넷
AP, 액세스포인트, 무선공유기
네트워크, 통신망
구내통신, 구내통신선로설비
광케이블, 광선로
방송공동수신, 공시청, 공청
CCTV, 영상정보처리기기, 폐쇄회로
서버, 전산장비
전산, 정보화
정보보호, 정보보안
개인정보, 개인정보보호
접속기록, 접속로그, 접속이력
유지보수, 유지관리
장애, 고장
점검, 정기점검
설치, 설치공사
철거, 해체
이설, 이전설치

# ── 시설·공사 ───────────────────────────────────────────
공사, 시공
설비, 시설
도면, 설계도
설계, 설계서
사양, 규격
자재, 기자재
안전, 안전관리

# ── 일반 업무 ───────────────────────────────────────────
인수인계, 업무인계, 인계인수
업무분장, 사무분장
매뉴얼, 메뉴얼, 설명서, 지침서, 가이드
홈페이지, 누리집, 웹사이트
회의록, 회의결과
교육, 연수
출장, 관외출장
연가, 휴가
복무, 근태
조사, 실태조사
수요조사, 수요파악
설문, 설문조사

# ── 표기 차이 ───────────────────────────────────────────
PC, 컴퓨터, 피씨
프린터, 프린타
모니터, 디스플레이
메일, 이메일, 전자우편
데이터, 자료
프로그램, 소프트웨어
장비, 하드웨어
엑셀, 엑셀파일
한글파일, HWP, 아래아한글
PDF, 피디에프

# ── 기관·지역 ───────────────────────────────────────────
서울시, 서울특별시
주민센터, 동주민센터, 동사무소
"""


QUICK_PERIODS = ["전체 기간", "오늘", "최근 1주", "이번 달", "최근 3개월", "최근 6개월",
                 "올해", "작년", "최근 1년", "최근 3년", "최근 5년"]


def quick_period(name, today=None):
    """빠른 선택 이름 → (시작일, 끝일) date. 전체 기간은 None"""
    t = today or dt.date.today()
    if name == "오늘":
        return t, t
    if name == "최근 1주":
        return t - dt.timedelta(days=6), t
    if name == "이번 달":
        return t.replace(day=1), t
    if name in ("최근 3개월", "최근 6개월"):
        n = 3 if "3" in name else 6
        y, m = t.year, t.month - n
        while m < 1:
            m += 12
            y -= 1
        return dt.date(y, m, min(t.day, calendar.monthrange(y, m)[1])) + dt.timedelta(days=1), t
    if name == "올해":
        return dt.date(t.year, 1, 1), t
    if name == "작년":
        return dt.date(t.year - 1, 1, 1), dt.date(t.year - 1, 12, 31)
    if name.startswith("최근") and name.endswith("년"):
        n = int(name[3:-1])
        try:
            start = t.replace(year=t.year - n)
        except ValueError:  # 2월 29일
            start = t.replace(year=t.year - n, day=28)
        return start + dt.timedelta(days=1), t
    return None


def fmt_period(a, b):
    f = lambda d: "%02d.%02d.%02d" % (d.year % 100, d.month, d.day)
    return f(a) if a == b else "%s~%s" % (f(a), f(b))
# 프로그램 단위 파일 종류 (체크 하나 = 관련 확장자 전부)
TYPE_GROUPS = [("한글", [".hwp", ".hwpx", ".hwt", ".hwtx", ".hml"]),
               ("PDF", [".pdf"]),
               ("워드", [".docx", ".docm", ".dotx", ".doc"]),
               ("엑셀", [".xlsx", ".xlsm", ".csv", ".xls"]),
               ("파워포인트", [".pptx", ".pptm", ".ppsx", ".ppt"]),
               ("텍스트", [".txt", ".md"]),
               ("압축", [".zip"])]
TYPE_HINT = {"한글": "hwp·hwpx 등", "워드": "docx·doc 등", "엑셀": "xlsx·xls·csv 등", "파워포인트": "pptx·ppt 등",
             "PDF": "", "텍스트": "txt·md", "압축": "zip (안의 한글·워드 등 본문, 암호 걸린 것 제외)"}
EXT2GROUP = {e: g for g, es in TYPE_GROUPS for e in es}
C_STAR = "#f0b400"
C_STAR_OFF = "#ddd5c4"

FONT = "맑은 고딕"
C_BG = "#f4f1ea"       # 바탕(따뜻한 회백색)
C_PANEL = "#ffffff"
C_HEAD = "#2f3e46"     # 상단 바(짙은 청회색)
C_ACCENT = "#d17a22"   # 강조(주황)
C_SEL = "#e9dcc9"
C_MUTED = "#7a7a7a"
C_HL = "#ffd65a"
HL_COLORS = ["#ffd65a", "#a8e6a1", "#9fd3ff", "#ffb3d1", "#d4c2ff", "#ffc58a"]  # 검색어별 강조색
C_LINE = "#ddd6c8"     # 테두리
C_SOFT = "#ebe6dc"     # 옅은 면


def shade(color, f):
    """색을 f(<1 어둡게, >1 밝게) 만큼 조정"""
    c = color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    if f >= 1:
        r, g, b = (int(v + (255 - v) * (f - 1)) for v in (r, g, b))
    else:
        r, g, b = (int(v * f) for v in (r, g, b))
    return "#%02x%02x%02x" % (min(r, 255), min(g, 255), min(b, 255))


class Tip:
    """마우스를 올리면 잠시 뒤 작은 설명 표시"""

    def __init__(self, widget, text, font=None):
        self.w, self.text, self.font, self.win, self.job = widget, text, font, None, None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<Button-1>", self._leave, add="+")

    def _enter(self, e=None):
        self.job = self.w.after(450, self._show)

    def _show(self):
        if self.win or not self.text:
            return
        x = self.w.winfo_rootx() + 4
        y = self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.win = tk.Toplevel(self.w)
        self.win.wm_overrideredirect(True)
        self.win.wm_geometry("+%d+%d" % (x, y))
        tk.Label(self.win, text=self.text, font=self.font, bg="#333b40", fg="#ffffff",
                 padx=8, pady=4, justify="left").pack()

    def _leave(self, e=None):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.win:
            self.win.destroy()
            self.win = None


class Pill(tk.Canvas):
    """클릭하면 색이 채워지는 알약 모양 토글"""

    def __init__(self, master, text, var, font, command, bg):
        self.font = font
        h = font.metrics("linespace") + 8
        w = font.measure(text) + 20
        super().__init__(master, width=w, height=h, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.text, self.var, self.cmd, self.W, self.H = text, var, command, w, h
        self.enabled, self.hover = True, False
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self._hov(True), add="+")
        self.bind("<Leave>", lambda e: self._hov(False), add="+")
        self.draw()

    def _hov(self, on):
        self.hover = on
        self.draw()

    def _click(self, e=None):
        if not self.enabled:
            return
        self.var.set(not self.var.get())
        self.draw()
        if self.cmd:
            self.cmd()

    def set_enabled(self, on):
        self.enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self.draw()

    def draw(self):
        self.delete("all")
        w, h, r = self.W - 1, self.H - 1, (self.H - 1) / 2
        on = self.var.get()
        if not self.enabled:
            fill, line, fg = "#f1ede6", "#e4ded3", "#bdb6a9"
        elif on:
            fill = "#f9dcc0" if self.hover else "#fce8d5"   # 파스텔 살구색
            line, fg = "#efc49c", "#9a5418"
        else:
            fill, line, fg = ("#faf7f2" if self.hover else "#ffffff"), ("#c4b9a6" if self.hover else C_LINE), "#5a5a5a"
        for x0 in (0, w - 2 * r):
            self.create_oval(x0, 0, x0 + 2 * r, h, fill=fill, outline=line)
        self.create_rectangle(r, 0, w - r, h, fill=fill, outline="")
        self.create_line(r, 0, w - r, 0, fill=line)
        self.create_line(r, h, w - r, h, fill=line)
        self.create_text(self.W / 2, self.H / 2, text=self.text, font=self.font, fill=fg)

DEFAULT_GROUPS = ["한글", "PDF", "워드", "엑셀", "파워포인트", "텍스트", "압축"]  # 엑셀은 파일명만 색인
TITLE_GROUP = "엑셀"   # 본문 없이 파일명(제목)만 색인 → '제목만' 검색에서만 찾음
SEARCH_MODES = ["내용+제목", "제목만"]
DEFAULT_EXTS = [e for g, es in TYPE_GROUPS if g in DEFAULT_GROUPS for e in es]


def exts_of(groups):
    return [e for g, es in TYPE_GROUPS if g in groups for e in es]


def groups_of(exts):
    return [g for g, es in TYPE_GROUPS if any(e in exts for e in es)]


def load_settings():
    s = {"roots": [], "exclude": [], "include_name": True, "same_para": False, "exts": list(DEFAULT_EXTS),
         "pdf_mode": "ask", "excluded_files": [], "excel_body": False}
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    if s.get("ver", 1) < 2:  # 엑셀은 기본 제외로 변경
        s["exts"] = [e for e in s["exts"] if e != ".xlsx"] or list(DEFAULT_EXTS)
        s["ver"] = 2
    if s["ver"] < 3:  # PDF 지원 추가 → 기본 포함
        if ".pdf" not in s["exts"]:
            s["exts"].append(".pdf")
        s["ver"] = 3
    if s["ver"] < 4:  # 확장자 → 프로그램 단위 묶음 (예: hwp만 있었어도 한글 관련 전부)
        s["exts"] = exts_of(groups_of(s["exts"]))
        s["ver"] = 4
    if s["ver"] < 5:  # 엑셀: 파일명만 색인 → 기본 포함
        s["exts"] = exts_of(set(groups_of(s["exts"])) | {TITLE_GROUP})
        s["ver"] = 5
    if s["ver"] < 6:  # zip 압축파일 지원 추가 → 기본 포함
        s["exts"] = exts_of(set(groups_of(s["exts"])) | {"압축"})
        s["ver"] = 6
    return s


def write_atomic(path, text):
    """임시 파일에 다 쓴 뒤 바꿔치기. 쓰는 도중 꺼져도 원래 파일이 깨지지 않는다."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save_settings(s):
    os.makedirs(DATA, exist_ok=True)
    write_atomic(SETTINGS, json.dumps(s, ensure_ascii=False, indent=2))


def log_error(text):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(ERRLOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + text + "\n")
    except OSError:
        pass


_syn_cache = {"mtime": None, "map": {}}


_syn_ready = False


def default_syn_text():
    return (SYN_HEAD % SYN_VER) + "\n" + DEFAULT_SYN_BODY.rstrip() + "\n\n" + SYN_MARK + "\n"


def ensure_synonyms():
    """기본 사전은 새 판에서 갱신하고, 사용자가 적어 넣은 말은 그대로 둔다.
    - 파일이 없으면 기본 사전으로 새로 만든다
    - 예전 파일(구분선 없음)은 내용 전체를 '내가 적은 말' 구역으로 옮긴다 → 한 줄도 잃지 않음
    - 기본 사전 판이 올라가면 윗구역만 갈아 끼우고 아랫구역은 손대지 않는다"""
    global _syn_ready
    if _syn_ready and os.path.exists(SYNFILE):
        return
    try:
        os.makedirs(DATA, exist_ok=True)
        if not os.path.exists(SYNFILE):
            write_atomic(SYNFILE, default_syn_text())
            _syn_ready = True
            return
        with open(SYNFILE, encoding="utf-8") as f:
            txt = f.read()
        if (SYN_HEAD % SYN_VER) in txt:   # 이미 최신
            _syn_ready = True
            return
        mine = txt.split(SYN_MARK, 1)[1] if SYN_MARK in txt else ("\n" + txt.strip() + "\n")
        try:
            shutil.copyfile(SYNFILE, SYNFILE + ".bak")   # 혹시 모르니 한 벌 남김
        except OSError:
            pass
        write_atomic(SYNFILE, default_syn_text() + mine.lstrip("\n"))
        _syn_ready = True
    except OSError:
        pass


def load_synonyms():
    """data/비슷한말.txt → {띄어쓰기 없는 소문자 단어: [같은 뜻 단어들]} (파일이 바뀌면 다시 읽음)"""
    try:
        ensure_synonyms()
        if not os.path.exists(SYNFILE):
            return _syn_cache["map"]
        m = os.path.getmtime(SYNFILE)
        if m != _syn_cache["mtime"]:
            mp = {}
            with open(SYNFILE, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    g = [w.strip() for w in line.split(",") if w.strip()]
                    for w in g:
                        mp.setdefault(w.replace(" ", "").lower(), [])
                        mp[w.replace(" ", "").lower()] += [x for x in g if x not in mp[w.replace(" ", "").lower()]]
            _syn_cache.update(mtime=m, map=mp)
    except OSError:
        pass
    return _syn_cache["map"]


_bad_dates = set()


def safe_lt(t, path=None):
    """수정 시각 → localtime. 윈도우는 1970년 이전·3000년 이후 같은 이상한 시각(복사·압축 해제로 깨진 파일 등)에서
    OSError(Errno 22)를 내므로 None으로 (이 오류 하나로 검색 결과 표시 전체가 멈추던 문제).
    path를 주면 어떤 파일인지 error_log.txt에 한 번만 남김"""
    if not t:
        return None
    try:
        return time.localtime(t)
    except (OSError, OverflowError, ValueError):
        if path and path not in _bad_dates:
            _bad_dates.add(path)
            log_error("날짜 이상: %s (수정시각 값 %r) — 결과에는 나오고 수정일 칸만 비워 둠" % (path, t))
        return None


def year_of(t, path=None):
    lt = safe_lt(t, path)
    return lt.tm_year if lt else 0


def fmt_time(t, path=None):
    lt = safe_lt(t, path)
    return time.strftime("%Y-%m-%d", lt) if lt else ""


STATUS_KO = {"encrypted": "암호", "empty": "본문없음", "old": "구형HWP", "excluded": "대용량 제외",
             "skipped_pdf": "PDF 미색인", "nameonly": "구형 형식", "titleonly": "파일명만",
             "pending": "색인 전"}


def load_history():
    try:
        with open(HISTFILE, encoding="utf-8") as f:
            return {k: tuple(v) for k, v in json.load(f).items()}
    except Exception:
        return {}


def save_history(h):
    try:
        if len(h) > 5000:  # 오래된 것 정리
            h = dict(sorted(h.items(), key=lambda kv: kv[1][1], reverse=True)[:4000])
        write_atomic(HISTFILE, json.dumps({k: list(v) for k, v in h.items()}, ensure_ascii=False))
    except OSError:
        pass


def status_label(st):
    if st in STATUS_KO:
        return STATUS_KO[st]
    if st.startswith("drm"):
        return "보안문서"
    if st.startswith("error"):
        return "오류"
    return ""


# ---------------------------------------------------------------- Windows 보정
def win_dpi_aware():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def migrate_data():
    """옛 설치본(사용자 AppData\\Programs\\DocSeek\\data)의 색인·설정을 새 위치로 한 번 옮김"""
    if not LEGACY_DATA or os.path.exists(os.path.join(DATA, "settings.json")) \
            or os.path.exists(os.path.join(DATA, "index.db")):
        return
    for old in LEGACY_DATA:
        try:
            if os.path.normcase(os.path.abspath(old)) == os.path.normcase(os.path.abspath(DATA)):
                continue
            if not (os.path.isdir(old) and os.listdir(old)):
                continue
            os.makedirs(os.path.dirname(DATA), exist_ok=True)
            if os.path.isdir(DATA) and not os.listdir(DATA):
                os.rmdir(DATA)
            shutil.move(old, DATA)
            return
        except Exception:
            log_error("data 옮기기 실패: %s\n%s" % (old, traceback.format_exc()))


def single_instance(scope):
    """이미 켜져 있으면 그 창에 요청(앞으로 오기·폴더 범위)을 보내고 False.
    두 개가 동시에 켜져 색인 파일이 잠기는 문제(database is locked)도 막음"""
    global _MUTEX
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        _MUTEX = k32.CreateMutexW(None, 0, "Local\\DocSeek.single")
        if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS 아님 → 처음 실행
            return True
        try:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # 켜진 창이 앞으로 올 수 있게 허락
        except Exception:
            pass
        tmp = REQ_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"scope": scope, "t": time.time()}, f, ensure_ascii=False)
        os.replace(tmp, REQ_FILE)
        return False
    except Exception:
        return True


def parse_scope(argv):
    """탐색기 우클릭 'DocSeek으로 열기' → DocSeek.exe --scope <폴더>"""
    for i, a in enumerate(argv):
        if a == "--scope" and i + 1 < len(argv):
            p = argv[i + 1].strip().strip('"')
            if len(p) == 2 and p[1] == ":":
                p += "\\"  # 드라이브(D:) → D:\\
            return os.path.normpath(p) if p else None
    return None


MENU_KEYS = (r"Software\Classes\Directory\shell\DocSeek", r"Software\Classes\Directory\Background\shell\DocSeek",
             r"Software\Classes\Drive\shell\DocSeek")


def context_menu(register):
    """탐색기 폴더 우클릭 'DocSeek으로 열기' 등록/해제 (이 사용자만, 관리자 권한 불필요).
    설치본은 설치 프로그램이 모든 사용자용으로 등록하므로, 이건 실행.bat(개발용)에서 씀"""
    import winreg
    if FROZEN:
        cmd = '"%s" --scope "%%V"' % sys.executable
        icon = sys.executable
    else:
        exe = sys.executable
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        exe = pyw if os.path.exists(pyw) else exe
        cmd = '"%s" "%s" --scope "%%V"' % (exe, os.path.abspath(__file__))
        icon = os.path.join(ASSETS, "docseek.ico")
    for k in MENU_KEYS:
        if register:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, k) as h:
                winreg.SetValueEx(h, "", 0, winreg.REG_SZ, "DocSeek으로 열기")
                winreg.SetValueEx(h, "Icon", 0, winreg.REG_SZ, icon)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, k + r"\command") as h:
                winreg.SetValueEx(h, "", 0, winreg.REG_SZ, cmd)
        else:
            for sub in (k + r"\command", k):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
                except OSError:
                    pass


def win_app_id():
    """작업표시줄에서 pythonw.exe가 아닌 별도 앱(DocSeek)으로 묶이게 함 → 모든 모니터에서 DocSeek 아이콘"""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Rei.DocSeek")
        except Exception:
            pass


def win_ime_font(widget, family, size_pt):
    """한글 조합 중인 글자를 입력창과 같은 글꼴·크기로 보이게 IME 조합 글꼴 지정"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class LOGFONTW(ctypes.Structure):
            _fields_ = [("lfHeight", wintypes.LONG), ("lfWidth", wintypes.LONG),
                        ("lfEscapement", wintypes.LONG), ("lfOrientation", wintypes.LONG),
                        ("lfWeight", wintypes.LONG), ("lfItalic", wintypes.BYTE),
                        ("lfUnderline", wintypes.BYTE), ("lfStrikeOut", wintypes.BYTE),
                        ("lfCharSet", wintypes.BYTE), ("lfOutPrecision", wintypes.BYTE),
                        ("lfClipPrecision", wintypes.BYTE), ("lfQuality", wintypes.BYTE),
                        ("lfPitchAndFamily", wintypes.BYTE), ("lfFaceName", wintypes.WCHAR * 32)]
        imm = ctypes.windll.imm32
        user32 = ctypes.windll.user32
        imm.ImmGetContext.restype = ctypes.c_void_p
        imm.ImmGetContext.argtypes = [ctypes.c_void_p]
        imm.ImmSetCompositionFontW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        imm.ImmReleaseContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        user32.GetParent.argtypes = [ctypes.c_void_p]
        lf = LOGFONTW()
        lf.lfHeight = -int(round(size_pt * widget.winfo_fpixels("1i") / 72.0))
        lf.lfWeight = 400
        lf.lfCharSet = 129  # HANGUL_CHARSET
        lf.lfQuality = 5    # CLEARTYPE
        lf.lfFaceName = family
        hwnds = {widget.winfo_id()}
        try:
            hwnds.add(int(widget.winfo_toplevel().wm_frame(), 16))
        except Exception:
            pass
        p = user32.GetParent(widget.winfo_id())
        if p:
            hwnds.add(p)
        for h in hwnds:
            ctx = imm.ImmGetContext(h)
            if ctx:
                imm.ImmSetCompositionFontW(ctx, ctypes.byref(lf))
                imm.ImmReleaseContext(h, ctx)
    except Exception:
        pass


def win_ime_composition(widget):
    """한글 입력기에서 아직 확정되지 않은(조합 중인) 글자. 윈도우가 아니거나 실패하면 ''"""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        imm, user32 = ctypes.windll.imm32, ctypes.windll.user32
        imm.ImmGetContext.restype = ctypes.c_void_p
        imm.ImmGetContext.argtypes = [ctypes.c_void_p]
        imm.ImmReleaseContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        imm.ImmGetCompositionStringW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
        imm.ImmGetCompositionStringW.restype = ctypes.c_long
        user32.GetFocus.restype = ctypes.c_void_p
        for h in (user32.GetFocus(), widget.winfo_id()):
            if not h:
                continue
            ctx = imm.ImmGetContext(h)
            if not ctx:
                continue
            try:
                n = imm.ImmGetCompositionStringW(ctx, 0x0008, None, 0)  # GCS_COMPSTR
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n // 2 + 1)
                    imm.ImmGetCompositionStringW(ctx, 0x0008, buf, n)
                    return buf.value[: n // 2]
            finally:
                imm.ImmReleaseContext(h, ctx)
    except Exception:
        pass
    return ""


_IME_HOOKS = {}


def win_hide_ime_window(hwnd):
    """입력기의 '조합 창'을 끄고(조합 글자는 앱이 직접 그림) — 일반 윈도우 편집창과 같은 방식.
    WM_IME_SETCONTEXT 때 ISC_SHOWUICOMPOSITIONWINDOW 플래그를 빼서 넘김. Tk 함수는 호출하지 않음."""
    if sys.platform != "win32" or not hwnd or hwnd in _IME_HOOKS:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowLongPtrW.restype = ctypes.c_void_p
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        user32.CallWindowProcW.restype = LRESULT
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                           wintypes.LPARAM]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        holder = {}
        imm = ctypes.windll.imm32
        imm.ImmGetContext.restype = ctypes.c_void_p
        imm.ImmGetContext.argtypes = [ctypes.c_void_p]
        imm.ImmReleaseContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p]


        def proc(h, msg, wp, lp):
            if msg == 0x0281:  # WM_IME_SETCONTEXT: 조합 창 표시 플래그 끄기
                lp = lp & ~0x80000000
            elif msg == 0x010D:  # WM_IME_STARTCOMPOSITION: 넘기지 않음 → 입력기 조합 창이 생기지 않음
                return 0
            elif msg == 0x010F and not (lp & 0x0800):  # WM_IME_COMPOSITION(조합 중만): 넘기지 않음
                return 0                                 # 확정 글자(GCS_RESULTSTR)가 있으면 Tk로 넘겨 입력
            return user32.CallWindowProcW(holder["old"], h, msg, wp, lp)
        cb = WNDPROC(proc)
        old = user32.SetWindowLongPtrW(hwnd, -4, ctypes.cast(cb, ctypes.c_void_p))  # GWLP_WNDPROC
        if not old:
            return False
        holder["old"] = old
        _IME_HOOKS[hwnd] = (cb, holder)  # 콜백이 GC되지 않게 보관
        user32.SendMessageW(hwnd, 0x0281, 1, 0xC000000F)  # 새 설정 즉시 적용
        return True
    except Exception:
        return False


class App(tk.Tk):
    def __init__(self, scope=None):
        super().__init__()
        self._pending_index = False
        self._pending = {}            # 폴더는 훑었지만 아직 색인 전인 파일 {경로: (크기, 수정시각)} → 파일명으로 먼저 찾음
        self._watch_lock = threading.Lock()
        self._watch_paths, self._watch_full, self._watch_last = set(), False, 0.0
        self._watcher, self._watch_roots = None, None
        self._pv_cache, self._pv_key, self._pv_total, self._pv_chunks = {}, None, 0, []
        self._req_tick = 0
        self._tip_t = 0.0
        try:
            os.remove(REQ_FILE)  # 지난번에 남은 요청은 무시
        except OSError:
            pass
        self.title(APP_NAME)
        self.configure(bg=C_BG)
        self._imgs = {}
        try:
            self._imgs["win"] = tk.PhotoImage(file=os.path.join(ASSETS, "icon_64.png"))
            self._imgs["head"] = tk.PhotoImage(file=os.path.join(ASSETS, "icon_36.png"))
            self.iconphoto(True, self._imgs["win"])
            cz = 24 if float(self.tk.call("tk", "scaling")) >= 1.8 else 18
            self._imgs["cb_on"] = tk.PhotoImage(file=os.path.join(ASSETS, "cb_on_%d.png" % cz))
            self._imgs["cb_off"] = tk.PhotoImage(file=os.path.join(ASSETS, "cb_off_%d.png" % cz))
        except Exception:
            pass
        os.makedirs(DATA, exist_ok=True)
        self.settings = load_settings()
        self._rebuilt = False
        v = schema_version(DB)
        if v is not None and v < SCHEMA_VER:  # 옛 형식 → 새 형식으로 처음부터
            for suf in ("", "-wal", "-shm"):
                try:
                    os.remove(DB + suf)
                except OSError:
                    pass
            self._rebuilt = True
        self.idx = Index(DB)
        self.history = load_history()
        self.all_results = []
        self.facet = {"year": None, "ext": None, "folder": None}
        self._sugg = None
        self.writer = None
        self.q = queue.Queue()
        self.indexing = False
        self.stop_flag = False
        self.results = []
        self.sort_col, self.sort_rev = "rel", True
        self.groups = []
        self.rowmap = {}
        self.search_pool = ThreadPoolExecutor(max_workers=1)
        self._sidx = None
        self._gen = 0
        self._debounce = None
        self._live = ""
        self._caret_hidden = False
        self._inline_ime = False
        self._searching = False
        self._star_pool = []
        self._star_job = None
        self._fonts()
        self._build()
        w, h = int(self.winfo_screenwidth() * 0.75), int(self.winfo_screenheight() * 0.75)
        self.geometry("%dx%d" % (w, h))
        self._refresh_status()
        self.after(100, self._poll)
        self._first_index = False
        if self.settings["roots"]:
            if self._rebuilt:
                self.after(500, self._notice_rebuild)
            else:
                self.after(400, self.start_index)
        elif not scope:
            self.after(200, lambda: self._show_guide("noroot"))
            self.after(500, self._welcome)
        if scope:
            self.after(700, lambda: self.open_scope(scope))
        # 시계 옆(알림 영역) 아이콘: 누르면 열기 · 오른쪽 클릭 → 열기/종료
        self.tray = TrayIcon(os.path.join(ASSETS, "docseek.ico"), "DocSeek - 문서 본문 검색",
                             lambda: self.q.put(("tray_open",)), lambda: self.q.put(("tray_quit",)))
        try:
            self.tray.start()
        except Exception:
            log_error(traceback.format_exc())
        self.after(1500, self._restart_watch)  # 실시간 감시: 파일이 바뀌면 자동 반영
        self.after(250, self._update_empty)   # 초기 빈 화면 안내
        self.after(250, self._update_pv_empty)
        self.after(120, self._ime_poll)
        self.after(300, self._warm_up)

    # ------------------------------------------------------------ UI
    def _fonts(self):
        for name, size in (("TkDefaultFont", 10), ("TkTextFont", 10), ("TkMenuFont", 10),
                           ("TkHeadingFont", 10), ("TkCaptionFont", 10)):
            try:
                tkfont.nametofont(name).configure(family=FONT, size=size)
            except tk.TclError:
                pass
        self.f_body = tkfont.Font(family=FONT, size=10)
        self.f_bold = tkfont.Font(family=FONT, size=10, weight="bold")
        self.f_query = tkfont.Font(family=FONT, size=13)
        self.f_title = tkfont.Font(family=FONT, size=12, weight="bold")
        self.f_pv = tkfont.Font(family=FONT, size=11)
        self.f_pv_b = tkfont.Font(family=FONT, size=11, weight="bold")
        self.f_star = tkfont.Font(family=FONT, size=8)

    def _build(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        rh = int(self.f_body.metrics("linespace") * 1.75)
        st.configure("Treeview", background=C_PANEL, fieldbackground=C_PANEL, rowheight=rh,
                     font=self.f_body, borderwidth=0, relief="flat")
        st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        st.map("Treeview", background=[("selected", C_SEL)], foreground=[("selected", "#000")])
        st.configure("Treeview.Heading", font=self.f_bold, background="#f7f4ee", foreground="#4a4a4a",
                     relief="flat", padding=(6, 5), bordercolor=C_LINE, lightcolor="#f7f4ee",
                     darkcolor=C_LINE)
        st.map("Treeview.Heading", background=[("active", C_SOFT)])
        st.configure("TPanedwindow", background=C_BG)
        st.configure("Sash", sashthickness=8, gripcount=0, background=C_BG, lightcolor=C_BG,
                     darkcolor=C_BG, bordercolor=C_BG)
        # 얇은 스크롤바(화살표 없음)
        st.layout("Slim.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.configure("Slim.Vertical.TScrollbar", troughcolor=C_PANEL, background="#d6cfc2",
                     bordercolor=C_PANEL, lightcolor="#d6cfc2", darkcolor="#d6cfc2",
                     gripcount=0, arrowsize=9, relief="flat", borderwidth=0)
        st.map("Slim.Vertical.TScrollbar", background=[("active", "#b9ae9b"), ("pressed", "#a89c87")],
               lightcolor=[("active", "#b9ae9b")], darkcolor=[("active", "#b9ae9b")])
        st.layout("Slim.Horizontal.TScrollbar", [("Horizontal.Scrollbar.trough", {"sticky": "we", "children": [
            ("Horizontal.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.configure("Slim.Horizontal.TScrollbar", troughcolor=C_PANEL, background="#d6cfc2",
                     bordercolor=C_PANEL, lightcolor="#d6cfc2", darkcolor="#d6cfc2",
                     gripcount=0, arrowsize=9, relief="flat", borderwidth=0)
        st.map("Slim.Horizontal.TScrollbar", background=[("active", "#b9ae9b"), ("pressed", "#a89c87")],
               lightcolor=[("active", "#b9ae9b")], darkcolor=[("active", "#b9ae9b")])
        st.configure("Horizontal.TProgressbar", background=C_ACCENT, troughcolor="#dcd5c8", borderwidth=0,
                     lightcolor=C_ACCENT, darkcolor=C_ACCENT, bordercolor="#dcd5c8", thickness=8)
        st.configure("TCombobox", fieldbackground="#ffffff", background="#ffffff", bordercolor=C_LINE,
                     lightcolor="#ffffff", darkcolor="#ffffff", arrowcolor="#6b6b6b", padding=(6, 3),
                     arrowsize=13)
        st.map("TCombobox", fieldbackground=[("readonly", "#ffffff")], background=[("active", "#faf7f2")],
               bordercolor=[("focus", C_ACCENT), ("hover", "#c4b9a6")],
               selectbackground=[("readonly", "#ffffff")], selectforeground=[("readonly", "#000000")])
        self.option_add("*TCombobox*Listbox.font", self.f_body)
        self.option_add("*TCombobox*Listbox.selectBackground", C_SEL)
        self.option_add("*TCombobox*Listbox.selectForeground", "#000000")
        for name, bgc in (("Opt.TCheckbutton", C_BG), ("Panel.TCheckbutton", C_PANEL)):
            st.configure(name, background=bgc, font=self.f_body, foreground="#333333", focuscolor=bgc,
                         indicatorbackground="#ffffff", indicatorforeground="#ffffff",
                         upperbordercolor="#b8ad9a", lowerbordercolor="#b8ad9a", indicatormargin=(0, 0, 6, 0),
                         padding=(0, 2))
            st.map(name, background=[("active", bgc)],
                   indicatorbackground=[("selected", C_ACCENT), ("active", "#faf7f2")],
                   upperbordercolor=[("selected", C_ACCENT)], lowerbordercolor=[("selected", C_ACCENT)])

        # ── 상단 바: 로고 + 검색창 ─────────────────────────────
        head = tk.Frame(self, bg=C_HEAD, padx=14, pady=10)
        head.pack(fill="x")
        if self._imgs.get("head"):
            tk.Label(head, image=self._imgs["head"], bg=C_HEAD).pack(side="left", padx=(0, 8))
        f_logo = tkfont.Font(family="Segoe UI", size=15, weight="bold")
        tk.Label(head, text="Doc", font=f_logo, fg="#ffffff", bg=C_HEAD, padx=0, bd=0).pack(side="left")
        tk.Label(head, text="Seek", font=f_logo, fg="#ff7a1a", bg=C_HEAD, padx=0, bd=0).pack(side="left")
        box = tk.Frame(head, bg="#ffffff", padx=8, pady=2)
        box.pack(side="left", fill="x", expand=True, padx=(16, 8))
        tk.Label(box, text="⌕", font=self.f_query, fg=C_MUTED, bg="#ffffff").pack(side="left")
        self.qvar = tk.StringVar()
        self.ent = tk.Entry(box, textvariable=self.qvar, font=self.f_query, relief="flat",
                            bg="#ffffff", insertwidth=2, highlightthickness=0)
        self.ent.pack(side="left", fill="x", expand=True, ipady=4, padx=(4, 0))
        self._ph = tk.Label(box, text="검색어를 입력하세요 (예: 계약서, 공고문, 회의록…)",
                            fg="#b4ab9b", bg="#ffffff", font=self.f_query)
        self._ph.place(in_=self.ent, x=2, rely=0.5, anchor="w")
        self._ph.bind("<Button-1>", lambda e: self.ent.focus_set())
        self.ent.bind("<Return>", lambda e: self.do_search())
        self.ent.bind("<FocusIn>", lambda e: (win_ime_font(self.ent, FONT, 13), self._hook_ime()))
        self.ent.bind("<Escape>", self._on_escape)
        self.ent.bind("<KeyRelease>", self._on_key)  # (윈도우 외 환경용) 윈도우는 _ime_poll이 처리
        self.ent.bind("<Down>", lambda e: self._focus_results())
        self.recent_btn = tk.Label(box, text="▾", font=self.f_query, fg=C_MUTED, bg="#ffffff",
                                   cursor="hand2", padx=6)
        self.recent_btn.pack(side="right")
        self.recent_btn.bind("<Button-1>", lambda e: self._recent_menu())
        Tip(self.recent_btn, "최근 검색어 (Enter·검색 단추로 찾은 것만 남습니다)", self.f_body)
        self.btn_search = self._btn(head, "검색", self._search_btn, C_ACCENT, "#ffffff", pad=(16, 5))
        self.btn_search.pack(side="left")
        self._btn(head, "설정", self.open_settings, "#4a5b63", "#ffffff", pad=(12, 5)).pack(side="left", padx=(6, 0))
        self._btn(head, "?", self.show_help, "#4a5b63", "#ffffff", pad=(10, 5)).pack(side="left", padx=(6, 0))

        # ── 필터 줄(한 줄) ─────────────────────────────────────
        opt = tk.Frame(self, bg=C_BG, padx=12, pady=8)
        opt.pack(fill="x")
        self.namevar = tk.BooleanVar(value=self.settings.get("include_name", True))
        self.paravar = tk.BooleanVar(value=self.settings.get("same_para", False))
        self.groupvar = tk.BooleanVar(value=self.settings.get("group_versions", True))
        # 오른쪽부터: 고급 사용 버튼, 제외할 단어
        self.adv_btn = tk.Label(opt, text="고급 사용 ▾", font=self.f_body, bg=C_BG, fg="#4a4a4a",
                                cursor="hand2", padx=6)
        self.adv_btn.pack(side="right")
        self.adv_btn.bind("<Button-1>", lambda e: self._toggle_adv())
        ebox = tk.Frame(opt, bg="#ffffff", highlightthickness=1, highlightbackground=C_LINE,
                        highlightcolor=C_ACCENT)
        ebox.pack(side="right", padx=(0, 10))
        self.exclvar = tk.StringVar()
        self.excl_ent = tk.Entry(ebox, textvariable=self.exclvar, font=self.f_body, relief="flat", width=9,
                                 bg="#ffffff", highlightthickness=0)
        self.excl_ent.pack(side="left", ipady=3, padx=(6, 0))
        self._ph_excl = tk.Label(ebox, text="뺄 단어", fg="#b4ab9b", bg="#ffffff", font=self.f_body)
        self._ph_excl.place(in_=self.excl_ent, x=2, rely=0.5, anchor="w")
        self._ph_excl.bind("<Button-1>", lambda e: self.excl_ent.focus_set())
        self._phs = {self.ent: self._ph, self.excl_ent: self._ph_excl}
        self._ph_shown = {self.ent: True, self.excl_ent: True}
        if sys.platform != "win32":
            self.excl_ent.bind("<KeyRelease>", lambda e: self._schedule_search(500))
        self.excl_ent.bind("<Return>", lambda e: self.do_search())
        self.excl_ent.bind("<FocusIn>", lambda e: (win_ime_font(self.excl_ent, FONT, 10), self._hook_ime()))
        tk.Button(ebox, text="×", font=self.f_body, relief="flat", bd=0, bg="#ffffff", fg=C_MUTED,
                  activebackground="#ffffff", cursor="hand2",
                  command=lambda: (self.exclvar.set(""), self.do_search(auto=True))).pack(side="left", padx=4)
        el = tk.Label(opt, text="제외", font=self.f_body, bg=C_BG, fg="#4a4a4a")
        el.pack(side="right", padx=(12, 6))
        Tip(el, "이 단어가 들어간 문서는 뺍니다. 띄어서 여러 개 입력", self.f_body)
        # 왼쪽: 범위, 기간, 파일 종류
        tk.Label(opt, text="범위", font=self.f_body, bg=C_BG, fg="#4a4a4a").pack(side="left")
        self.scopevar = tk.StringVar(value="전체 폴더")
        self.scope_txt = tk.StringVar(value="전체 폴더")
        self.scope_btn, self.scope_tip = self._dropbtn(opt, self.scope_txt, 13, self._scope_menu,
                                                       "검색할 폴더 고르기 (색인된 폴더를 탐색기처럼 펼쳐서 선택)")
        self.scope_btn.pack(side="left", padx=(6, 14))
        self.scopevar.trace_add("write", lambda *a: self._scope_label())
        self._fill_scope()
        ml = tk.Label(opt, text="검색", font=self.f_body, bg=C_BG, fg="#4a4a4a")
        ml.pack(side="left")
        self.modevar = tk.StringVar(value="제목만" if self.settings.get("title_only") else "내용+제목")
        mc = ttk.Combobox(opt, textvariable=self.modevar, state="readonly", width=9,
                          values=SEARCH_MODES, font=self.f_body)
        mc.pack(side="left", padx=(6, 14))
        mc.bind("<<ComboboxSelected>>", lambda e: self._mode_changed())
        Tip(ml, "내용+제목: 문서 본문과 파일명·제목을 모두 찾습니다\n"
                "제목만: 본문은 보지 않고 파일명·제목만 빠르게 찾습니다 (엑셀은 여기서만 찾음)", self.f_body)
        tk.Label(opt, text="기간", font=self.f_body, bg=C_BG, fg="#4a4a4a").pack(side="left")
        self.period = None          # None = 전체 기간, 아니면 (시작일, 끝일) — 수정일 기준
        self.period_txt = tk.StringVar(value="전체 기간")
        self.period_btn, self.period_tip = self._dropbtn(opt, self.period_txt, 0, self._period_dialog,
                                                         "수정일 기준 기간 (달력에서 시작~끝 선택)")
        self.period_btn.pack(side="left", padx=(6, 14))
        self.btn_clearf = self._btn(opt, "조건 초기화", self.clear_filters, C_SOFT, "#000", pad=(8, 2))
        self.btn_clearf.pack(side="left", padx=(0, 14))
        Tip(self.btn_clearf, "범위·검색·기간·뺄 단어를 처음 상태로 되돌리고,\n"
                             "결과에서 고른 연도·종류·폴더도 함께 풉니다 (형식은 그대로)", self.f_body)
        # 파일 종류 버튼 묶음: 창이 좁으면 다음 줄(_opt2)로 옮김
        self._opt = opt
        self._opt2 = tk.Frame(self, bg=C_BG, padx=12)
        self._typef = tk.Frame(self, bg=C_BG)
        self._typef.pack(in_=opt, side="left")
        self._typesep = tk.Frame(self._typef, bg=C_LINE, width=1, height=20)
        self._typesep.pack(side="left", padx=(0, 12))
        self._fmtlab = tk.Label(self._typef, text="형식", font=self.f_body, bg=C_BG, fg="#4a4a4a")
        self._fmtlab.pack(side="left", padx=(0, 8))
        self.typevars = {}
        self.typechecks = {}
        for label, exts in TYPE_GROUPS:
            v = tk.BooleanVar(value=True)
            pill = Pill(self._typef, label, v, self.f_body, lambda: self._schedule_search(250), C_BG)
            pill.pack(side="left", padx=(0, 3))
            Tip(pill, "%s: %s" % (label, " ".join(exts)), self.f_body)
            self.typevars[label] = v
            self.typechecks[label] = pill
        self._sync_types()

        # 고급 사용(접힘)
        self.adv = tk.Frame(self, bg=C_BG, padx=12)
        self._check(self.adv, "파일명·제목도 검색", self.namevar, C_BG, self._save_opts).pack(side="left", padx=(0, 16))
        self._check(self.adv, "같은 단락 안에서만", self.paravar, C_BG, self._save_opts).pack(side="left", padx=(0, 16))
        tk.Label(self.adv, text="(여러 단어가 한 단락 안에 모두 있는 문서만)",
                 font=self.f_body, fg=C_MUTED, bg=C_BG).pack(side="left", padx=(0, 16))
        gl = tk.Label(self.adv, text="고급 검색 문법 ⓘ", font=self.f_body, fg="#1f5f8b", bg=C_BG, cursor="hand2")
        gl.pack(side="left")
        gl.bind("<Button-1>", lambda e: self.show_adv_help())
        Tip(gl, "필수·선택 단어, 단어별 중요도 정하기 (예: 어린이집 개인정보 점검? 결과?)", self.f_body)
        self._adv_open = False
        self._adv_after = opt
        self._adv_label()
        self.bind("<Configure>", lambda e: e.widget is self and self.after_idle(self._relayout_opts), add="+")

        # ── 하단 상태줄 ───────────────────────────────────────
        foot = tk.Frame(self, bg="#ece7de", padx=10, pady=5)
        foot.pack(fill="x", side="bottom")
        tk.Frame(self, bg=C_LINE, height=1).pack(fill="x", side="bottom")
        self.btn_index = self._btn(foot, "색인 갱신", self.start_index, "#ffffff", "#000")
        self.btn_index.pack(side="left")
        self.btn_pause = self._btn(foot, "일시정지", self.toggle_pause, "#ffffff", "#000")
        self.btn_pause.pack(side="left", padx=4)
        self.btn_pause.configure(state="disabled")
        Tip(self.btn_pause, "색인을 잠시 멈춥니다. 다시 누르면 멈춘 자리에서 이어서 합니다", self.f_body)
        self.btn_stop = self._btn(foot, "중지", self.stop_index, "#ffffff", "#000")
        self.btn_stop.pack(side="left", padx=4)
        self.btn_stop.configure(state="disabled")
        self.pbar = ttk.Progressbar(foot, length=160, mode="determinate")  # 색인 중일 때만 보임
        tk.Label(foot, text="Made by %s" % APP_MAKER, font=self.f_body, fg="#9a9488", bg="#ece7de").pack(side="right")
        self.status = tk.StringVar()
        self.status_lbl = tk.Label(foot, textvariable=self.status, font=self.f_body, bg="#ece7de", fg="#333333",
                                   anchor="w", cursor="hand2")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.status_lbl.bind("<Button-1>", lambda e: self._status_popup())
        Tip(self.status_lbl, "클릭하면 색인 현황을 자세히 봅니다", self.f_body)

        # ── 본문: 왼쪽 결과 / 오른쪽 미리보기 ─────────────────
        body = tk.Frame(self, bg=C_BG, padx=10, pady=0)
        body.pack(fill="both", expand=True, pady=(0, 10))
        pan = ttk.Panedwindow(body, orient="horizontal")
        pan.pack(fill="both", expand=True)

        left = tk.Frame(pan, bg=C_PANEL, highlightthickness=1, highlightbackground=C_LINE)
        lh = tk.Frame(left, bg=C_PANEL, padx=10, pady=6)
        lh.pack(fill="x")
        self.res_title = tk.StringVar(value="검색 결과")
        tk.Label(lh, textvariable=self.res_title, font=self.f_bold, bg=C_PANEL, anchor="w").pack(
            side="left", fill="x", expand=True)
        gc = self._check(lh, "비슷한 문서 묶기", self.groupvar, C_PANEL, self._save_opts)
        gc.pack(side="right")
        Tip(gc, "이름만 조금 다르거나 내용이 거의 같은 문서를 한 줄로 묶습니다", self.f_body)
        self.facet_txt = tk.Text(left, height=1, wrap="word", font=self.f_body, bg=C_PANEL, relief="flat",
                                 padx=10, pady=0, cursor="arrow", spacing1=1, spacing3=3,
                                 highlightthickness=0, bd=0)
        self.facet_txt.tag_configure("lab", foreground=C_MUTED)
        self.facet_txt.tag_configure("chip", foreground="#1f5f8b")
        self.facet_txt.tag_configure("on", foreground="#ffffff", background=C_ACCENT)
        self.facet_txt.tag_configure("sugg", foreground="#b3541e", underline=True)
        self.facet_txt.configure(state="disabled")
        cols = ("name", "title", "mtime", "rel", "hits", "folder")
        tf = tk.Frame(left, bg=C_PANEL)
        tf.pack(fill="both", expand=True)
        self._tree_frame = tf
        self._res_sep = tk.Frame(left, bg=C_LINE, height=1)
        self._res_sep.pack(fill="x", before=tf)
        self.tree = ttk.Treeview(tf, columns=cols, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="")
        self.tree.column("#0", width=26, minwidth=26, stretch=False)
        heads = {"name": ("파일명", 200), "title": ("제목 / 첫 줄", 200), "mtime": ("수정일", 88),
                 "rel": ("관련도", 66), "hits": ("일치", 42), "folder": ("위치", 140)}
        for c in cols:
            t, w = heads[c]
            anc = {"mtime": "e", "rel": "center", "hits": "center"}.get(c, "w")
            self.tree.heading(c, text=t, anchor=anc, command=lambda c=c: self.sort_by(c))
            # 모든 열 stretch=False: 경계를 끌어 바꾼 폭이 그대로 유지됨 (stretch면 창 폭에 맞춰 되돌아감)
            self.tree.column(c, width=w, minwidth={"name": 80, "title": 60, "rel": 66}.get(c, 40),
                             anchor=anc, stretch=False)
        saved = self.settings.get("col_widths") or {}
        self._cols_user = bool(saved)  # 사용자가 폭을 바꾼 적 있으면 그 폭을 그대로 씀
        for c, wd in saved.items():
            if c in cols:
                try:
                    self.tree.column(c, width=int(wd))
                except (tk.TclError, ValueError):
                    pass
        self.tree.bind("<Configure>", lambda e: self._fill_cols(), add="+")
        self.tree.bind("<ButtonPress-1>", self._col_press, add="+")
        self.tree.bind("<ButtonRelease-1>", self._col_release, add="+")
        self.tree.tag_configure("odd", background="#faf8f4")
        self.tree.tag_configure("bad", foreground=C_MUTED)
        self.tree.tag_configure("ver", foreground="#5b6b73", background="#f6f1e7")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview, style="Slim.Vertical.TScrollbar")

        def yscroll(a, b):
            sb.set(a, b)
            if float(a) <= 0.0 and float(b) >= 1.0:
                sb.grid_remove()
            else:
                sb.grid(row=0, column=1, sticky="ns")
            self._star_refresh()
        hsb = ttk.Scrollbar(tf, orient="horizontal", command=self.tree.xview, style="Slim.Horizontal.TScrollbar")

        def xscroll(a, b):
            hsb.set(a, b)
            if float(a) <= 0.0 and float(b) >= 1.0:
                hsb.grid_remove()
            else:
                hsb.grid(row=1, column=0, sticky="ew")
            self._star_refresh()
        self.tree.configure(yscrollcommand=yscroll, xscrollcommand=xscroll)
        for ev in ("<Configure>", "<<TreeviewOpen>>", "<<TreeviewClose>>", "<ButtonRelease-1>", "<B1-Motion>"):
            self.tree.bind(ev, lambda e: self.after(15, self._star_refresh), add="+")
        self.tree.bind("<Shift-MouseWheel>", lambda e: self.tree.xview_scroll(-1 if e.delta > 0 else 1, "units"))
        tf.grid_rowconfigure(0, weight=1)
        tf.grid_columnconfigure(0, weight=1)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self._tree_sb, self._tree_hsb = sb, hsb
        self._empty = tk.Frame(tf, bg=C_PANEL)
        self._empty_icon = tk.Label(self._empty, text="⌕", font=(FONT, 34), fg="#cfc6b4", bg=C_PANEL)
        self._empty_icon.pack()
        self._empty_t1 = tk.Label(self._empty, text="", font=self.f_bold, fg="#8a8578", bg=C_PANEL)
        self._empty_t1.pack(pady=(4, 10))
        self._empty_tips = tk.Frame(self._empty, bg=C_PANEL)
        self._empty_tips.pack()
        self.tree.bind("<<TreeviewSelect>>", lambda e: (self.show_preview(), self._star_refresh()))
        self.tree.bind("<Double-1>", lambda e: (self._sep_dblclick(self.tree, e) and (self._save_cols() or True))
                       or self.open_file())
        self.tree.bind("<Return>", lambda e: self.open_file())
        self.tree.bind("<Button-3>", self.context_menu)
        pan.add(left, weight=5)

        right = tk.Frame(pan, bg=C_PANEL, highlightthickness=1, highlightbackground=C_LINE)
        bar = tk.Frame(right, bg=C_PANEL, padx=10, pady=6)
        bar.pack(fill="x")
        tk.Label(bar, text="미리보기", font=self.f_bold, bg=C_PANEL).pack(side="left")
        sm = dict(pad=(9, 2))
        self._pv_btns = []
        def _pvb(txt, cmd, bg, fg, **kw):
            btn = self._btn(bar, txt, cmd, bg, fg, **sm)
            btn.pack(side="right", **kw)
            self._pv_btns.append(btn)
            return btn
        _pvb("다음 ▶", lambda: self.jump(1), C_SOFT, "#000")
        _pvb("◀ 이전", lambda: self.jump(-1), C_SOFT, "#000", padx=(0, 4))
        tk.Frame(bar, bg=C_LINE, width=1, height=18).pack(side="right", padx=8)
        _pvb("경로 복사", self.copy_path, C_SOFT, "#000")
        _pvb("폴더 열기", self.open_folder, C_SOFT, "#000", padx=4)
        _pvb("열기", self.open_file, C_ACCENT, "#ffffff")
        self.pv_find_btn = self._btn(bar, "찾기 ▾", self.toggle_pv_find, C_SOFT, "#000", **sm)
        self.pv_find_btn.pack(side="left", padx=(10, 0))
        Tip(self.pv_find_btn, "이 문서 안에서 단어 찾기 (Ctrl+Shift+F)", self.f_body)
        self._pv_sep = tk.Frame(right, bg=C_LINE, height=1)
        self._pv_sep.pack(fill="x")

        # ── 문서 안 찾기 줄: 평소엔 숨어 있고 '찾기'를 누르면 나온다 ──
        self.pv_findbar = tk.Frame(right, bg=C_PANEL, padx=10, pady=4)
        fbox = tk.Frame(self.pv_findbar, bg="#ffffff", highlightthickness=1, highlightbackground=C_LINE,
                        highlightcolor=C_ACCENT)
        fbox.pack(side="left")
        self.pvfindvar = tk.StringVar()
        self.pv_find_ent = tk.Entry(fbox, textvariable=self.pvfindvar, font=self.f_body, relief="flat",
                                    width=22, bg="#ffffff", highlightthickness=0)
        self.pv_find_ent.pack(side="left", ipady=2, padx=(6, 0))
        self._ph_pvfind = tk.Label(fbox, text="이 문서 안에서 찾기", fg="#b4ab9b", bg="#ffffff", font=self.f_body)
        self._ph_pvfind.bind("<Button-1>", lambda e: self.pv_find_ent.focus_set())
        # 안내문구·조합 중 한글을 검색창과 똑같은 방식으로 다루게 등록
        self._phs[self.pv_find_ent] = self._ph_pvfind
        self._ph_shown[self.pv_find_ent] = False
        self._ph_set(self.pv_find_ent, True)
        self.pvfindvar.trace_add("write", lambda *a: self._pv_find_mark())
        self.pv_find_ent.bind("<Return>", lambda e: self.pv_find(1))
        self.pv_find_ent.bind("<Shift-Return>", lambda e: self.pv_find(-1))
        self.pv_find_ent.bind("<Escape>", lambda e: self.toggle_pv_find(False))
        self.pv_find_ent.bind("<FocusIn>", lambda e: (win_ime_font(self.pv_find_ent, FONT, 10), self._hook_ime()))
        tk.Button(fbox, text="×", font=self.f_body, relief="flat", bd=0, bg="#ffffff", fg=C_MUTED,
                  activebackground="#ffffff", cursor="hand2",
                  command=lambda: self.pvfindvar.set("")).pack(side="left", padx=4)
        self._btn(self.pv_findbar, "◀ 이전", lambda: self.pv_find(-1), C_SOFT, "#000", **sm).pack(
            side="left", padx=(8, 4))
        self._btn(self.pv_findbar, "다음 ▶", lambda: self.pv_find(1), C_SOFT, "#000", **sm).pack(side="left")
        self.pv_find_lbl = tk.StringVar(value="")
        tk.Label(self.pv_findbar, textvariable=self.pv_find_lbl, font=self.f_body, fg=C_MUTED,
                 bg=C_PANEL).pack(side="left", padx=8)
        self._btn(self.pv_findbar, "닫기", lambda: self.toggle_pv_find(False), C_SOFT, "#000", **sm).pack(
            side="right")
        self.pv_title = tk.StringVar(value="")
        self.pv_path = tk.StringVar(value="")
        self.pv_meta = tk.StringVar(value="")
        info = tk.Frame(right, bg=C_PANEL, padx=10, pady=4)
        self._pv_info = info
        labs = (tk.Label(info, textvariable=self.pv_title, font=self.f_pv_b, bg=C_PANEL, anchor="w",
                         justify="left"),
                tk.Label(info, textvariable=self.pv_path, font=self.f_body, fg=C_MUTED, bg=C_PANEL,
                         anchor="w", justify="left"),
                tk.Label(info, textvariable=self.pv_meta, font=self.f_body, fg="#1f5f8b", bg=C_PANEL,
                         anchor="w", justify="left"))
        info.columnconfigure(0, weight=1)
        self._pv_labs = list(zip(labs, (self.pv_title, self.pv_path, self.pv_meta)))
        for i, (lab, var) in enumerate(self._pv_labs):
            lab.grid(row=i, column=0, sticky="we")
            var.trace_add("write", lambda *a: self.after_idle(self._pv_info_fit))
        info.bind("<Configure>", lambda e: [l.configure(wraplength=max(100, e.width - 20)) for l, v in self._pv_labs])
        pf = tk.Frame(right, bg=C_PANEL)
        pf.pack(fill="both", expand=True, padx=(10, 0), pady=(2, 8))
        self._pv_frame = pf
        self.pv = tk.Text(pf, wrap="word", font=self.f_pv, padx=6, pady=6, bg=C_PANEL,
                          relief="flat", spacing1=2, spacing3=2, cursor="arrow", highlightthickness=0, bd=0)
        # 세로 스크롤바: 끌어서 아래 내용으로 바로 이동 (예전엔 본문이 자리를 다 차지해 스크롤바가 안 보였음)
        sb2 = ttk.Scrollbar(pf, orient="vertical", command=self.pv.yview, style="Slim.Vertical.TScrollbar")

        def _pv_yscroll(a, b):
            sb2.set(a, b)
            if float(a) <= 0.0 and float(b) >= 1.0:   # 다 보이면 스크롤바 숨김
                sb2.grid_remove()
            else:
                sb2.grid(row=0, column=1, sticky="ns")
        self.pv.configure(yscrollcommand=_pv_yscroll, state="disabled")
        pf.grid_rowconfigure(0, weight=1)
        pf.grid_columnconfigure(0, weight=1)
        self.pv.grid(row=0, column=0, sticky="nsew")
        sb2.grid(row=0, column=1, sticky="ns")
        self._pv_empty = tk.Label(pf, text="목록에서 문서를 선택하면\n미리보기가 표시됩니다",
                                  font=self.f_body, fg="#a39a89", bg=C_PANEL, justify="center")
        # 'hl'은 이동(이전/다음)용 표시만 하고 색은 없음 → 색은 검색어별 태그(hl0, hl1…) 하나만 칠함
        # (두 태그가 겹치면 Tk 버전에 따라 노랑이 위에 칠해져 검색어 색이 안 보이는 문제)
        self.pv.tag_configure("hl", font=self.f_pv_b)
        # 검색어마다 다른 색 (어린이 조성 → 어린이=노랑, 조성=연두 …)
        for k, col in enumerate(HL_COLORS):
            self.pv.tag_configure("hl%d" % k, background=col, font=self.f_pv_b)
        self.pv.tag_configure("legend", foreground=C_MUTED, font=self.f_body)
        self.pv.tag_configure("miss", foreground="#a8a296", overstrike=True, font=self.f_body)
        # 현재 위치: 바탕색을 덮어쓰면 '몇 번째 검색어'인지 알 수 없어지고 주황이 검색어 색과 섞인다
        # → 검색어 색은 그대로 두고 글자만 빨갛게·밑줄로 표시
        self.pv.tag_configure("cur", foreground="#c0392b", underline=True, font=self.f_pv_b)
        self.pv.tag_raise("cur")
        self.pv.tag_configure("sep", foreground="#b0a890", font=self.f_body)
        # 이 문서에서 찾기 표시 (검색어 색 위에 보이게 가장 위로)
        self.pv.tag_configure("find", background="#bfe3ff")
        self.pv.tag_configure("findcur", background="#2f80ed", foreground="#ffffff")
        self.pv.tag_raise("find")
        self.pv.tag_raise("findcur")
        # 색 안내(범례)의 검색어를 누르면 그 단어가 있는 자리로 이동
        for k in range(len(HL_COLORS)):
            self.pv.tag_bind("leg%d" % k, "<Button-1>", lambda e, k=k: self.jump_term(k))
            self.pv.tag_bind("leg%d" % k, "<Enter>", lambda e: self.pv.configure(cursor="hand2"))
            self.pv.tag_bind("leg%d" % k, "<Leave>", lambda e: self.pv.configure(cursor="arrow"))
        self._pv_info_fit()
        pan.add(right, weight=4)
        self.pan = pan
        self.after(200, lambda: pan.sashpos(0, int(pan.winfo_width() * 0.6)))

        self.menu = tk.Menu(self, tearoff=0, font=self.f_body)
        self.menu.add_command(label="열기", command=self.open_file)
        self.menu.add_command(label="폴더 열기", command=self.open_folder)
        self.menu.add_command(label="경로 복사", command=self.copy_path)

        self.bind("<Control-f>", lambda e: (self.ent.focus_set(), self.ent.select_range(0, "end")))
        self.bind("<Control-Shift-KeyPress-F>", lambda e: self.toggle_pv_find(True))
        # Ctrl + 휠: 미리보기에서 다음/이전 일치로 (휠만 돌리면 평소처럼 스크롤)
        self.bind_all("<Control-MouseWheel>", self._pv_wheel_jump)
        self.bind("<F5>", lambda e: self.start_index())
        self.bind("<F3>", lambda e: self.jump(1))
        self.bind("<Shift-F3>", lambda e: self.jump(-1))
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        # 확인 창이 떠 있을 때 본 창을 누르면 확인 창을 앞으로 (본 창 뒤로 숨지 않게)
        self.bind("<FocusIn>", lambda e: getattr(e.widget, "winfo_toplevel", lambda: None)() is self
                  and self._raise_modal(), add="+")
        self.ent.focus_set()
        self._hl_pos = 0

    def _listbox(self, parent, height, width):
        """세로·가로 스크롤바가 붙은 목록 (긴 경로도 끝까지 볼 수 있게)"""
        lb = tk.Listbox(parent, selectmode="extended", font=self.f_body, height=height, width=width,
                        relief="flat", highlightthickness=1, highlightbackground="#ddd6c8")
        ys = ttk.Scrollbar(parent, orient="vertical", command=lb.yview)
        xs = ttk.Scrollbar(parent, orient="horizontal", command=lb.xview)
        lb.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        lb.bind("<Shift-MouseWheel>", lambda e: lb.xview_scroll(-1 if e.delta > 0 else 1, "units"))
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_columnconfigure(0, weight=1)
        lb.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        return lb

    def _btn(self, parent, text, cmd, bg, fg, pad=(12, 3)):
        light = bg.lower() in ("#ffffff", C_SOFT.lower())
        hov = "#f3efe8" if light else shade(bg, 0.92)
        bd_c = C_LINE if light else shade(bg, 0.80)   # 흰·옅은 버튼은 연한 테두리, 색 버튼은 살짝 짙은 테두리
        b = tk.Button(parent, text=text, command=cmd, font=self.f_body, bg=bg, fg=fg,
                      activebackground=shade(bg, 0.85), activeforeground=fg, relief="flat",
                      padx=pad[0], pady=pad[1], cursor="hand2", bd=0,
                      highlightthickness=1, highlightbackground=bd_c, highlightcolor=bd_c,
                      disabledforeground="#c2bbae")
        b._bg, b._hov = bg, hov
        b.bind("<Enter>", lambda e: b.configure(bg=b._hov) if str(b["state"]) != "disabled" else None)
        b.bind("<Leave>", lambda e: b.configure(bg=b._bg))
        return b

    def _check(self, parent, text, var, bg, cmd):
        """둥근 주황 체크 이미지를 쓰는 체크박스"""
        if not self._imgs.get("cb_on"):
            return ttk.Checkbutton(parent, text=text, variable=var, command=cmd,
                                   style="Opt.TCheckbutton" if bg == C_BG else "Panel.TCheckbutton")
        return tk.Checkbutton(parent, text=" " + text, variable=var, command=cmd, font=self.f_body,
                              image=self._imgs["cb_off"], selectimage=self._imgs["cb_on"], compound="left",
                              indicatoron=False, bd=0, relief="flat", offrelief="flat", overrelief="flat",
                              bg=bg, activebackground=bg, selectcolor=bg, fg="#333333",
                              highlightthickness=0, cursor="hand2", padx=2, pady=1)

    def _relayout_opts(self):
        """범위·기간 글자가 길어지거나 창이 좁아지면 파일 종류 버튼을 아랫줄로, 넓어지면 다시 윗줄로"""
        try:
            self.update_idletasks()
            W = self.winfo_width()
            if W <= 1:
                return
            inside = str(self._typef.pack_info().get("in")) == str(self._opt)
            need = self._opt.winfo_reqwidth() + (0 if inside else self._typef.winfo_reqwidth() + 12)
            if inside and need > W:
                self._typef.pack_forget()
                self._opt2.pack(fill="x", after=self._opt, pady=(0, 6))
                self._typesep.pack_forget()
                self._typef.pack(in_=self._opt2, side="left")
                self._adv_after = self._opt2
            elif not inside and need <= W - 10:
                self._typef.pack_forget()
                self._opt2.pack_forget()
                self._typef.pack(in_=self._opt, side="left", after=self.btn_clearf)
                for c in self._typef.winfo_children():
                    c.pack_forget()
                self._typesep.pack(side="left", padx=(0, 12))
                self._fmtlab.pack(side="left", padx=(0, 8))
                for c in self.typechecks.values():
                    c.pack(side="left", padx=(0, 3))
                self._adv_after = self._opt
            else:
                return
            if self._adv_open:
                self.adv.pack(fill="x", after=self._adv_after, pady=(0, 8))
        except tk.TclError:
            pass

    def _toggle_adv(self):
        self._adv_open = not self._adv_open
        if self._adv_open:
            self.adv.pack(fill="x", after=self._adv_after, pady=(0, 8))
        else:
            self.adv.pack_forget()
        self._adv_label()

    def _adv_label(self):
        n = int(not self.namevar.get()) + int(self.paravar.get())  # 기본값과 다른 개수
        t = "고급 사용%s %s" % (" (%d)" % n if n else "", "▴" if self._adv_open else "▾")
        self.adv_btn.configure(text=t, fg=C_ACCENT if n else "#4a4a4a")

    def _pv_info_fit(self):
        shown = False
        for lab, var in self._pv_labs:
            if var.get():
                lab.grid()
                shown = True
            else:
                lab.grid_remove()
        if shown:
            if not self._pv_info.winfo_manager():
                self._pv_info.pack(fill="x", before=self._pv_frame)
        else:
            self._pv_info.pack_forget()

    def _save_opts(self):
        self.settings["include_name"] = self.namevar.get()
        self.settings["same_para"] = self.paravar.get()
        self.settings["group_versions"] = self.groupvar.get()
        save_settings(self.settings)
        self._adv_label()
        self.do_search(auto=True)

    def _fill_scope(self):
        """범위가 색인 폴더 밖이 되면(폴더를 설정에서 뺀 경우 등) 전체로"""
        sc = self.scopevar.get()
        if sc != "전체 폴더" and not self._root_of_dir(sc):
            self.scopevar.set("전체 폴더")
        self._scope_label()

    def _root_of_dir(self, d):
        key = lambda x: os.path.normcase(os.path.normpath(x)).rstrip("\\/") + os.sep
        for r in sorted(self.settings["roots"], key=len, reverse=True):
            if key(d).startswith(key(r)):
                return r
        return None

    def _scope_menu(self):
        """범위 목록: 전체 폴더 · 색인 폴더 · 최근 고른 하위 폴더 · 맨 아래 '폴더 직접 찾기…'(가운데 창)"""
        m = tk.Menu(self, tearoff=0, font=self.f_body, bg="#ffffff", activebackground=C_SEL,
                    activeforeground="#000000", selectcolor=C_ACCENT, bd=1, relief="solid")
        go = lambda: self.do_search(auto=True)
        m.add_radiobutton(label="전체 폴더", variable=self.scopevar, value="전체 폴더", command=go)
        roots = list(self.settings["roots"])
        if roots:
            m.add_separator()
            for r in roots:
                m.add_radiobutton(label=r, variable=self.scopevar, value=r, command=go)
        rec = [p for p in self.settings.get("recent_scopes", []) if p not in roots and self._root_of_dir(p)]
        if rec:
            m.add_separator()
            m.add_command(label="최근 고른 폴더", state="disabled")
            for p in rec:
                name = os.path.basename(p.rstrip("\\/")) or p
                m.add_radiobutton(label="  %s   ·  %s" % (name, os.path.dirname(p)), variable=self.scopevar,
                                  value=p, command=go)
        cur = self.scopevar.get()
        if cur != "전체 폴더" and cur not in roots and cur not in rec:
            m.add_separator()
            m.add_radiobutton(label=cur, variable=self.scopevar, value=cur, command=go)
        m.add_separator()
        m.add_command(label="폴더 직접 찾기…", command=self._scope_dialog)
        b = self.scope_btn
        try:
            m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            m.grab_release()

    def _remember_scope(self, p):
        """하위 폴더를 범위로 고르면 '최근 고른 폴더'에 남김 (최대 6개)"""
        if p == "전체 폴더" or p in self.settings["roots"] or not self._root_of_dir(p):
            return
        rec = [x for x in self.settings.get("recent_scopes", []) if x != p]
        self.settings["recent_scopes"] = ([p] + rec)[:6]
        save_settings(self.settings)

    def _scope_label(self):
        sc = self.scopevar.get()
        if sc == "전체 폴더":
            self.scope_txt.set("전체 폴더")
            self.scope_tip.text = "검색할 폴더 고르기 (색인된 폴더를 탐색기처럼 펼쳐서 선택)"
        else:
            name = os.path.basename(sc.rstrip("\\/")) or sc
            self.scope_txt.set(name if len(name) <= 14 else name[:13] + "…")
            self.scope_tip.text = "범위: %s\n누르면 다른 폴더 선택" % sc

    def _dropbtn(self, parent, var, width, cmd, tip):
        """콤보상자처럼 보이는 버튼 (누르면 선택 창)"""
        f = tk.Frame(parent, bg="#ffffff", highlightthickness=1, highlightbackground=C_LINE, cursor="hand2")
        lab = tk.Label(f, textvariable=var, font=self.f_body, bg="#ffffff", anchor="w", padx=6, pady=2,
                       width=width or None)
        lab.pack(side="left")
        arr = tk.Label(f, text="▾", font=self.f_body, bg="#ffffff", fg="#6b6b6b", padx=4)
        arr.pack(side="left")
        for w in (f, lab, arr):
            w.bind("<Button-1>", lambda e: cmd())
            w.bind("<Enter>", lambda e: f.configure(highlightbackground=C_ACCENT), add="+")
            w.bind("<Leave>", lambda e: f.configure(highlightbackground=C_LINE), add="+")
        return f, Tip(f, tip, self.f_body)

    # ------------------------------------------------------------ 범위: 색인 폴더 트리
    def _folder_index(self):
        """색인된 파일 경로 → 폴더별 문서 수(하위 포함)와 하위 폴더 목록 (색인이 바뀔 때까지 재사용)"""
        ck = (getattr(self, "_idx_gen", 0), tuple(self.settings["roots"]))
        cache = getattr(self, "_fidx_cache", None)
        if cache and cache[0] == ck and not self.indexing:  # 색인 중에는 문서 수가 바뀌므로 매번 다시
            return cache[1]
        per_dir = {}
        for (path,) in self.idx.con.execute("SELECT path FROM files"):
            d = os.path.dirname(path)
            per_dir[d] = per_dir.get(d, 0) + 1
        roots = list(self.settings["roots"])
        cnt, kids = {}, {}
        for d, n in per_dir.items():
            r = self._root_of_dir(d)
            if not r:
                continue
            rn = os.path.normcase(os.path.normpath(r)).rstrip("\\/")
            cur = d
            while True:
                cnt[cur] = cnt.get(cur, 0) + n
                if os.path.normcase(cur).rstrip("\\/") == rn:
                    break
                par = os.path.dirname(cur)
                if par == cur:
                    break
                kids.setdefault(par, set()).add(cur)
                cur = par
        top = []
        for r in roots:  # 설정에 적힌 모양 그대로 → 실제 경로 표기와 맞춤
            rn = os.path.normcase(os.path.normpath(r)).rstrip("\\/")
            real = next((d for d in cnt if os.path.normcase(d).rstrip("\\/") == rn), r)
            top.append(real)
        self._fidx_cache = (ck, (top, cnt, kids))
        return top, cnt, kids

    def _scope_dialog(self):
        if not self.settings["roots"]:
            return self._show_guide("noroot")
        w = self._modal("검색 범위 선택", pad=(14, 12))
        top, cnt, kids = self._folder_index()
        tk.Label(w, text="검색할 폴더를 고르세요 · ▸를 눌러 하위 폴더를 펼칩니다 · 더블클릭하면 바로 선택\n제목줄의 열 경계를 끌면 폭 조절, 경계를 더블클릭하면 내용 길이에 맞춤", justify="left",
                 font=self.f_body, fg=C_MUTED, bg=C_BG, anchor="w").pack(fill="x")
        sf = tk.Frame(w, bg="#ffffff", highlightthickness=1, highlightbackground=C_LINE)
        sf.pack(fill="x", pady=(6, 6))
        tk.Label(sf, text="⌕", font=self.f_body, bg="#ffffff", fg=C_MUTED).pack(side="left", padx=(6, 0))
        fvar = tk.StringVar()
        fent = tk.Entry(sf, textvariable=fvar, font=self.f_body, relief="flat", bg="#ffffff",
                        highlightthickness=0)
        fent.pack(side="left", fill="x", expand=True, ipady=3, padx=4)
        fent.bind("<FocusIn>", lambda e: (win_ime_font(fent, FONT, 10)))
        hint = tk.Label(sf, text="폴더 이름으로 찾기", font=self.f_body, bg="#ffffff", fg="#b0a99c")
        hint.place(x=26, rely=0.5, anchor="w")
        fr = tk.Frame(w, bg=C_BG)
        fr.pack(fill="both", expand=True)
        tv = ttk.Treeview(fr, columns=("n",), show="tree headings", selectmode="browse", height=18)
        tv.heading("#0", text="폴더")
        tv.heading("n", text="문서 수")
        tv.column("#0", width=430, minwidth=200, stretch=False)  # 끌어서 넓히면 그대로 유지 (stretch면 되돌아감)
        tv.column("n", width=80, minwidth=70, anchor="e", stretch=False)
        ys = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
        xs = ttk.Scrollbar(fr, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tv.bind("<Shift-MouseWheel>", lambda e: tv.xview_scroll(-1 if e.delta > 0 else 1, "units"))
        fr.grid_rowconfigure(0, weight=1)
        fr.grid_columnconfigure(0, weight=1)
        tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        tv.tag_configure("cur", foreground=C_ACCENT)
        cur = self.scopevar.get()
        sortkey = lambda d: os.path.basename(d).lower()

        def add(parent, d, text=None):
            if tv.exists(d):
                return
            tags = ("cur",) if cur != "전체 폴더" and os.path.normcase(d) == os.path.normcase(cur) else ()
            tv.insert(parent, "end", iid=d, text="  " + (text or os.path.basename(d) or d),
                      values=(format(cnt.get(d, 0), ","),), tags=tags)
            if kids.get(d):
                tv.insert(d, "end", iid=d + "|dummy", text="")

        def fill(d):
            dummy = d + "|dummy"
            if tv.exists(dummy):
                tv.delete(dummy)
                for k in sorted(kids.get(d, ()), key=sortkey):
                    add(d, k)

        def show_tree():
            tv.delete(*tv.get_children())
            for r in top:
                add("", r, r)
            # 지금 범위까지 펼쳐서 보여 줌
            if cur != "전체 폴더":
                r = next((t for t in top if os.path.normcase(cur).startswith(os.path.normcase(t).rstrip("\\/"))),
                         None)
                if r:
                    chain, d = [], cur
                    while d and os.path.normcase(d).rstrip("\\/") != os.path.normcase(r).rstrip("\\/"):
                        chain.append(d)
                        nd = os.path.dirname(d)
                        if nd == d:
                            break
                        d = nd
                    node = r
                    for d in [r] + chain[::-1][:-1]:
                        fill(d)
                        tv.item(d, open=True)
                    if tv.exists(cur):
                        tv.selection_set(cur)
                        tv.see(cur)
                        return
            kids_top = tv.get_children()
            if len(kids_top) == 1:  # 색인 폴더가 하나면 한 단계 펼쳐 둠
                fill(kids_top[0])
                tv.item(kids_top[0], open=True)

        last = {"q": ""}

        def on_hint(*a):
            if fvar.get() or w.focus_get() is fent:
                hint.place_forget()
            else:
                hint.place(x=26, rely=0.5, anchor="w")

        def on_filter(*a):
            q = fvar.get().strip().lower()
            on_hint()
            if q == last["q"]:
                return
            last["q"] = q
            if not q:
                return show_tree()
            tv.delete(*tv.get_children())
            hits = [d for d in cnt if q in os.path.basename(d).lower()]
            hits.sort(key=lambda d: (-cnt.get(d, 0), d.lower()))
            for d in hits[:400]:
                r = self._root_of_dir(d) or ""
                rel = d[len(r):].lstrip("\\/") if r else d
                tv.insert("", "end", iid=d, text="  " + (rel or d), values=(format(cnt.get(d, 0), ","),))
            if not hits:
                tv.insert("", "end", iid="|none", text="  일치하는 폴더가 없습니다", values=("",))
            self._autofit(tv, "#0", grow_only=True, maxw=1400)

        tv.bind("<<TreeviewOpen>>", lambda e: fill(tv.focus()))
        fvar.trace_add("write", on_filter)
        fent.bind("<FocusIn>", lambda e: hint.place_forget(), add="+")
        fent.bind("<FocusOut>", lambda e: on_hint(), add="+")

        def choose(path=None):
            sel = path or (tv.selection()[0] if tv.selection() else None)
            if not sel or sel.startswith("|") or sel.endswith("|dummy"):
                return
            w.destroy()
            self.scopevar.set(sel if self._root_of_dir(sel) else "전체 폴더")
            self._remember_scope(self.scopevar.get())
            self.do_search(auto=True)

        def choose_all():
            w.destroy()
            self.scopevar.set("전체 폴더")
            self.do_search(auto=True)
        tv.bind("<Double-1>", lambda e: self._sep_dblclick(tv, e) or (tv.identify_row(e.y) and choose(tv.identify_row(e.y))))
        # 펼치거나 찾을 때 긴 경로가 잘리지 않게 폴더 열을 넓힘 (줄이지는 않음)
        tv.bind("<<TreeviewOpen>>", lambda e: self.after(30, lambda: self._autofit(tv, "#0", grow_only=True, maxw=1400)),
                add="+")
        tv.bind("<Return>", lambda e: choose())
        w.bind("<Escape>", lambda e: w.destroy())
        bf = tk.Frame(w, bg=C_BG)
        bf.pack(fill="x", pady=(10, 0))
        self._btn(bf, "전체 폴더", choose_all, "#ffffff", "#000").pack(side="left")
        self._btn(bf, "취소", w.destroy, "#ffffff", "#000").pack(side="right")
        self._btn(bf, "이 폴더에서 검색", choose, C_ACCENT, "#ffffff").pack(side="right", padx=6)
        show_tree()
        self._autofit(tv, "#0", grow_only=True, maxw=1400)
        w._size = (620, 560)
        w._focus = fent

    # ------------------------------------------------------------ 기간: 달력
    def _set_period(self, period, label=None):
        self.period = period
        if not period:
            self.period_txt.set("전체 기간")
            self.period_tip.text = "수정일 기준 기간 (달력에서 시작~끝 선택)"
        else:
            a, b = period
            self.period_txt.set(label or fmt_period(a, b))
            self.period_tip.text = "수정일 %s ~ %s\n누르면 기간 바꾸기" % (a.isoformat(), b.isoformat())
        self.after(30, self._relayout_opts)
        self.do_search(auto=True)

    def _period_dialog(self):
        w = self._modal("기간 선택 (수정일 기준)", pad=(14, 12))
        today = dt.date.today()
        st = {"a": self.period[0] if self.period else None, "b": self.period[1] if self.period else None}
        st["view"] = (st["b"] or today).replace(day=1)
        body = tk.Frame(w, bg=C_BG)
        body.pack(fill="both", expand=True)
        # 왼쪽: 빠른 선택
        ql = tk.Frame(body, bg=C_BG)
        ql.pack(side="left", fill="y", padx=(0, 14))
        tk.Label(ql, text="빠른 선택", font=self.f_bold, bg=C_BG, anchor="w").pack(fill="x", pady=(0, 4))

        def quick(name):
            w.destroy()
            per = quick_period(name)
            self._set_period(per, None if not per else name)
        for name in QUICK_PERIODS:
            b = self._btn(ql, name, lambda n=name: quick(n), "#ffffff", "#000")
            b.pack(fill="x", pady=1)
        # 오른쪽: 달력
        cal = tk.Frame(body, bg=C_BG)
        cal.pack(side="left", fill="both", expand=True)
        ef = tk.Frame(cal, bg=C_BG)
        ef.pack(fill="x")
        avar, bvar = tk.StringVar(), tk.StringVar()
        tk.Label(ef, text="시작", font=self.f_body, bg=C_BG).pack(side="left")
        ea = tk.Entry(ef, textvariable=avar, width=11, font=self.f_body, relief="flat",
                      highlightthickness=1, highlightbackground=C_LINE, highlightcolor=C_ACCENT)
        ea.pack(side="left", padx=(4, 8), ipady=2)
        tk.Label(ef, text="~  끝", font=self.f_body, bg=C_BG).pack(side="left")
        eb = tk.Entry(ef, textvariable=bvar, width=11, font=self.f_body, relief="flat",
                      highlightthickness=1, highlightbackground=C_LINE, highlightcolor=C_ACCENT)
        eb.pack(side="left", padx=4, ipady=2)
        msg = tk.Label(cal, text="날짜를 누르면 시작일 → 끝일 순서로 정해집니다", font=self.f_body,
                       fg=C_MUTED, bg=C_BG, anchor="w")
        msg.pack(fill="x", pady=(4, 6))
        nav = tk.Frame(cal, bg=C_BG)
        nav.pack(fill="x")
        title = tk.Label(nav, font=self.f_bold, bg=C_BG)
        grid = tk.Frame(cal, bg=C_PANEL, highlightthickness=1, highlightbackground=C_LINE)
        grid.pack(pady=(6, 0))

        def move(months):
            v = st["view"]
            m = v.month - 1 + months
            st["view"] = dt.date(v.year + m // 12, m % 12 + 1, 1)
            draw()
        for txt, mv, side in (("«", -12, "left"), ("‹", -1, "left"), ("»", 12, "right"), ("›", 1, "right")):
            lb = tk.Label(nav, text=txt, font=self.f_bold, bg=C_BG, fg="#4a4a4a", padx=8, cursor="hand2")
            lb.pack(side=side)
            lb.bind("<Button-1>", lambda e, mv=mv: move(mv))
            Tip(lb, {"«": "1년 전", "‹": "이전 달", "›": "다음 달", "»": "1년 뒤"}[txt], self.f_body)
        title.pack(side="left", expand=True)

        def sync_entries():
            avar.set(st["a"].isoformat() if st["a"] else "")
            bvar.set(st["b"].isoformat() if st["b"] else "")

        def pick(d):
            a, b = st["a"], st["b"]
            if a is None or b is not None:  # 새로 시작
                st["a"], st["b"] = d, None
                msg.configure(text="끝일을 누르세요 (같은 날을 다시 누르면 하루만)")
            else:
                st["a"], st["b"] = (d, a) if d < a else (a, d)
                msg.configure(text="‘적용’을 누르면 이 기간으로 검색합니다")
            sync_entries()
            draw()

        def draw():
            for c in grid.winfo_children():
                c.destroy()
            v = st["view"]
            title.configure(text="%d년 %d월" % (v.year, v.month))
            for i, dn in enumerate("일월화수목금토"):
                tk.Label(grid, text=dn, font=self.f_body, bg=C_SOFT, width=4, pady=3,
                         fg="#c0392b" if i == 0 else ("#2e6da4" if i == 6 else "#4a4a4a")).grid(row=0, column=i,
                                                                                               sticky="nsew")
            a, b = st["a"], st["b"]
            weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(v.year, v.month)
            for r, wk in enumerate(weeks, start=1):
                for c, d in enumerate(wk):
                    inside = d.month == v.month
                    fg = "#c8c2b6" if not inside else ("#c0392b" if c == 0 else ("#2e6da4" if c == 6 else "#222"))
                    bg = C_PANEL
                    if a and (d == a or d == b):
                        bg, fg = C_ACCENT, "#ffffff"
                    elif a and b and a < d < b:
                        bg = "#fce8d5"
                    lb = tk.Label(grid, text=str(d.day), font=self.f_body, bg=bg, fg=fg, width=4, pady=4,
                                  cursor="hand2", relief="flat",
                                  highlightthickness=1 if d == today else 0, highlightbackground=C_ACCENT)
                    lb.grid(row=r, column=c, padx=1, pady=1)
                    lb.bind("<Button-1>", lambda e, d=d: pick(d))

        def parse(sv):
            t = sv.get().strip().replace(".", "-").replace("/", "-")
            if not t:
                return None
            try:
                y, m, d = [int(x) for x in t.split("-")]
                if y < 100:
                    y += 2000
                return dt.date(y, m, d)
            except (ValueError, TypeError):
                raise ValueError(sv.get())

        def typed(e=None):
            try:
                a, b = parse(avar), parse(bvar)
            except ValueError as err:
                msg.configure(text="날짜 형식: 2024-03-01 (입력: %s)" % err)
                return False
            if a and b and b < a:
                a, b = b, a
            st["a"], st["b"] = a, b
            if a:
                st["view"] = (b or a).replace(day=1)
            draw()
            return True
        for e_ in (ea, eb):
            e_.bind("<Return>", typed)
            e_.bind("<FocusOut>", typed)

        def apply():
            if not typed():
                return
            a, b = st["a"], st["b"]
            if a and not b:
                b = a
            w.destroy()
            self._set_period((a, b) if a else None)

        def clear():
            w.destroy()
            self._set_period(None)
        w.bind("<Escape>", lambda e: w.destroy())
        bf = tk.Frame(w, bg=C_BG)
        bf.pack(fill="x", pady=(12, 0))
        self._btn(bf, "전체 기간", clear, "#ffffff", "#000").pack(side="left")
        self._btn(bf, "취소", w.destroy, "#ffffff", "#000").pack(side="right")
        self._btn(bf, "적용", apply, C_ACCENT, "#ffffff").pack(side="right", padx=6)
        sync_entries()
        draw()

    def _focus_results(self):
        kids = self.tree.get_children()
        if kids:
            self.tree.focus_set()
            self.tree.selection_set(kids[0])
            self.tree.focus(kids[0])

    def _on_key(self, e):
        if sys.platform == "win32":
            return  # 윈도우는 _ime_poll이 조합 중 글자까지 보고 처리
        if e.keysym in ("Return", "Escape", "Down", "Up", "Left", "Right", "Home", "End"):
            return
        self._live = self.qvar.get().strip()
        self._schedule_search()

    def _schedule_search(self, delay=300):
        if self._debounce:
            self.after_cancel(self._debounce)
        self._debounce = self.after(delay, lambda: self.do_search(auto=True))

    def _ime_fields(self):
        """조합 글자를 직접 그려 줄 입력칸들: (입력칸, 변수, 글꼴)"""
        f = [(self.ent, self.qvar, self.f_query), (self.excl_ent, self.exclvar, self.f_body)]
        if hasattr(self, "pv_find_ent"):   # 미리보기 '문서 안 찾기' 칸 (화면이 다 만들어진 뒤부터)
            f.append((self.pv_find_ent, self.pvfindvar, self.f_body))
        return tuple(f)

    def _ime_poll(self):
        """입력 중인 글자(조합 중 포함)를 수시로 확인 — 검색창·제외할 단어 칸 공통
        - 조합 중인 글자를 입력칸 안에 직접 그리고(입력기 조합 창 대신), 원래 커서는 숨김
        - 글자가 바뀌면 잠시 뒤 자동 검색"""
        composing = False
        try:
            focus = self.focus_get()
            for w, var, font in self._ime_fields():
                if focus is not w:
                    self._draw_comp(w, var, font, "")
                    self._ph_set(w, not var.get())   # 비어 있으면 안내문구 (포커스 없어도)
                    continue
                comp = win_ime_composition(w)
                self._ph_set(w, not (var.get() or comp))  # 글자·조합 있으면 숨김 (조합 시작 즉시)
                composing = bool(comp)
                if getattr(self, "_inline_ime", False):
                    self._draw_comp(w, var, font, comp)
                hidden = getattr(w, "_caret_hidden", False)
                if composing != hidden:
                    w.configure(insertbackground="#ffffff" if composing else "#000000")
                    w._caret_hidden = composing
                v = var.get()
                try:
                    i = w.index("insert")
                except tk.TclError:
                    i = len(v)
                live = (v[:i] + comp + v[i:]).strip()
                if w is self.ent:
                    if live != self._live:
                        self._live = live
                        self._schedule_search()
                elif w is self.excl_ent:
                    if live != getattr(self, "_excl_live", ""):
                        self._excl_live = live
                        self._schedule_search(500)
                elif w is self.pv_find_ent:
                    if live != getattr(self, "_pvfind_live", ""):
                        self._pvfind_live = live
                        self._pv_find_mark(live)
        except Exception:
            pass
        self.after(30 if composing else 60, self._ime_poll)

    def _hook_ime(self):
        if sys.platform != "win32":
            return
        try:
            import ctypes
            ctypes.windll.user32.GetFocus.restype = ctypes.c_void_p
            h = ctypes.windll.user32.GetFocus()
            ok = win_hide_ime_window(h)
            self._inline_ime = self._inline_ime or ok
        except Exception:
            pass

    def _draw_comp(self, w, var, font, comp):
        """조합 중인 글자를 입력칸 안 커서 자리에 직접 그림 (밑줄 + 뒤에 커서)"""
        cv = getattr(w, "_comp_cv", None)
        if not comp:
            if cv is not None and cv.winfo_ismapped():
                cv.place_forget()
            return
        if cv is None:
            cv = w._comp_cv = tk.Canvas(w, highlightthickness=0, bd=0, bg=w.cget("bg"))
        v = var.get()
        try:
            i = w.index("insert")
            first = w.index("@0")
        except tk.TclError:
            i, first = len(v), 0
        x = font.measure(v[first:i]) + int(w.cget("bd") or 0) + 1
        tw = font.measure(comp)
        h = w.winfo_height()
        cv.configure(width=tw + 4, height=h)
        cv.delete("all")
        lh = font.metrics("linespace")
        top = max(0, (h - lh) // 2)
        cv.create_text(0, top, text=comp, anchor="nw", font=font, fill="#000000")
        cv.create_line(0, top + lh - 1, tw, top + lh - 1, fill="#000000")  # 조합 중 밑줄
        cv.create_line(tw + 1, top + 1, tw + 1, top + lh - 1, fill="#000000", width=2)  # 커서는 글자 뒤
        cv.place(x=x, y=0)

    def _warm_up(self):
        """첫 검색이 느리지 않게 미리 색인을 열어 둠"""
        def work():
            if self._sidx is None:
                self._sidx = Index(DB, readonly=True)
            self._sidx.con.execute("SELECT count(*) FROM files").fetchone()
            self._sidx.con.execute("SELECT count(*) FROM fts_v WHERE term >= '가' AND term < '각'").fetchone()
        self.search_pool.submit(work)

    def _spin(self, n=0):
        if not self._searching:
            return
        self.res_title.set("‘%s’ 찾는 중%s" % (self._q_now, "." * (n % 4)))
        self.after(250, lambda: self._spin(n + 1))

    def clear_filters(self):
        """범위·검색·기간·뺄 단어 + 결과에서 고른 연도·종류·폴더를 처음 상태로"""
        self.facet = {"year": None, "ext": None, "folder": None}
        self.scopevar.set("전체 폴더")
        self.modevar.set("내용+제목")
        self.settings["title_only"] = False
        save_settings(self.settings)
        self._sync_types()
        self.period = None
        self.period_txt.set("전체 기간")
        self.exclvar.set("")
        self._refresh_status("범위·검색·기간·뺄 단어를 처음 상태로 되돌렸습니다")
        self.do_search(auto=True)

    RECENT_MAX = 15

    def _push_recent(self, q):
        """사람이 Enter·검색 단추로 찾은 말만 남긴다 (자동완성 중에는 안 남김)"""
        q = q.strip()
        if not q:
            return
        r = [x for x in self.settings.get("recent", []) if x != q]
        r.insert(0, q)
        self.settings["recent"] = r[: self.RECENT_MAX]
        save_settings(self.settings)

    def _recent_menu(self):
        items = self.settings.get("recent", [])
        m = tk.Menu(self, tearoff=0, font=self.f_body)
        if not items:
            m.add_command(label="최근 검색어가 없습니다", state="disabled")
        else:
            for q in items:
                m.add_command(label=q, command=lambda s=q: self._use_recent(s))
            m.add_separator()
            m.add_command(label="목록 지우기", command=self._clear_recent)
        try:
            m.tk_popup(self.ent.winfo_rootx(), self.ent.winfo_rooty() + self.ent.winfo_height() + 4)
        finally:
            m.grab_release()

    def _use_recent(self, q):
        self.qvar.set(q)
        self._live = q
        self.ent.focus_set()
        self.ent.icursor("end")
        self.do_search()

    def _clear_recent(self):
        self.settings["recent"] = []
        save_settings(self.settings)
        self._refresh_status("최근 검색어를 지웠습니다")

    def _pv_wheel_jump(self, e):
        """Ctrl+휠: 마우스가 미리보기 위에 있을 때만 다음/이전 일치로"""
        try:
            if self.winfo_containing(e.x_root, e.y_root) is not self.pv:
                return
        except Exception:
            return
        self.jump(1 if e.delta < 0 else -1)
        return "break"

    def _ext_filter(self):
        checked = [lab for lab, v in self.typevars.items() if v.get() and self.typechecks[lab].enabled]
        avail = [lab for lab in self.typevars if self.typechecks[lab].enabled]
        if len(checked) == len(avail):
            return None  # 전부 선택 = 거르지 않음
        return {e for lab, exts in TYPE_GROUPS if lab in checked for e in exts}

    def _title_only(self):
        return self.modevar.get() == "제목만"

    def _mode_changed(self):
        self.settings["title_only"] = self._title_only()
        save_settings(self.settings)
        self._sync_types()
        if self.qvar.get().strip():
            self.do_search()

    def _sync_types(self):
        """색인 대상이 아닌 종류는 흐리게 · 엑셀은 '제목만' 검색일 때만"""
        idx = set(self.settings.get("exts", []))
        for lab, exts in TYPE_GROUPS:
            on = any(e in idx for e in exts)
            if lab == TITLE_GROUP and not self._title_only():
                on = False
            self.typechecks[lab].set_enabled(on)

    def _refresh_status(self, extra=""):
        s = self.idx.stats()
        if extra:
            self._last_msg = extra
        if not self.settings["roots"]:
            self.status.set("아직 검색할 폴더가 없습니다 · 여기를 누르면 폴더를 고르고 시작합니다")
            return
        txt = "문서 %s개 색인됨" % format(s["files"], ",")
        if extra and not extra.startswith("완료"):
            txt += " · " + (extra if len(extra) <= 48 else extra[:47] + "…")
        else:
            txt += " · 준비 완료"
        if any(s[k] for k in ("drm", "encrypted", "error", "excluded", "skipped_pdf")):
            txt += "     ⓘ 세부 내역"
        self.status.set(txt)

    def _status_popup(self):
        if not self.settings["roots"]:
            return self._welcome()
        try:
            s = self.idx.stats()
        except Exception:
            return
        w = self._modal("색인 현황")
        rows = (("색인된 문서", s["files"], ""),
                ("본문까지 검색", s["ok"], ""),
                ("엑셀(파일명만)", s.get("titleonly", 0), "‘제목만’ 검색에서 찾을 수 있습니다"),
                ("보안문서·읽을 수 없는 형식", s["drm"], "파일명으로만 찾을 수 있습니다"),
                ("암호 걸린 문서", s["encrypted"], "파일명으로만 찾을 수 있습니다"),
                ("읽기 오류", s["error"], "data\\error_log.txt에 기록"),
                ("대용량 제외", s["excluded"], "설정 › 목록 보기에서 다시 포함"),
                ("PDF 본문 미색인", s["skipped_pdf"], "색인 시작 때 PDF 포함을 고르면 색인"))
        for i, (lab, n, note) in enumerate(rows):
            f = self.f_bold if i == 0 else self.f_body
            fg = "#333333" if (n or i == 0) else "#aaaaaa"
            tk.Label(w, text=lab, font=f, bg=C_BG, fg=fg, anchor="w").grid(row=i, column=0, sticky="w", pady=2)
            tk.Label(w, text=format(n, ","), font=f, bg=C_BG, fg=fg, anchor="e").grid(
                row=i, column=1, sticky="e", padx=(18, 14))
            tk.Label(w, text=note if n else "", font=self.f_body, bg=C_BG, fg=C_MUTED, anchor="w").grid(
                row=i, column=2, sticky="w")
        r = len(rows)
        last = getattr(self, "_last_msg", "")
        if last:
            tk.Frame(w, bg=C_LINE, height=1).grid(row=r, column=0, columnspan=3, sticky="we", pady=8)
            tk.Label(w, text="최근 작업: " + last, font=self.f_body, bg=C_BG, fg="#555555", anchor="w",
                     justify="left", wraplength=520).grid(row=r + 1, column=0, columnspan=3, sticky="w")
        bb = tk.Frame(w, bg=C_BG)
        bb.grid(row=r + 2, column=0, columnspan=3, sticky="e", pady=(12, 0))
        if s["error"] and os.path.exists(ERRLOG):
            self._btn(bb, "오류 기록 열기", lambda: os.startfile(ERRLOG), "#ffffff", "#000").pack(side="left", padx=(0, 6))
        self._btn(bb, "닫기", w.destroy, C_ACCENT, "#ffffff").pack(side="left")
        w.bind("<Escape>", lambda e: w.destroy())

    # ------------------------------------------------------------ 설정
    def open_settings(self):
        w = self._modal("설정", pad=(14, 12))
        roots = list(self.settings["roots"])
        excl = list(self.settings.get("exclude", []))

        def folder_box(title, desc, items):
            tk.Label(w, text=title, font=self.f_bold, bg=C_BG).pack(anchor="w", pady=(8, 0))
            tk.Label(w, text=desc, font=self.f_body, fg=C_MUTED, bg=C_BG).pack(anchor="w")
            row = tk.Frame(w, bg=C_BG)
            row.pack(fill="both", expand=True, pady=4)
            lbf = tk.Frame(row, bg=C_BG)
            lbf.pack(side="left", fill="both", expand=True)
            lb = self._listbox(lbf, height=6, width=72)
            for r in items:
                lb.insert("end", r)
            bc = tk.Frame(row, bg=C_BG, padx=6)
            bc.pack(side="left", fill="y")

            def add():
                d = filedialog.askdirectory(parent=w, title="폴더 선택")
                if d:
                    d = os.path.normpath(d)
                    if d not in items:
                        items.append(d); lb.insert("end", d)

            def remove():
                for i in reversed(lb.curselection()):
                    items.remove(lb.get(i)); lb.delete(i)
            self._btn(bc, "＋ 추가", add, "#ffffff", "#000").pack(fill="x")
            self._btn(bc, "－ 삭제", remove, "#ffffff", "#000").pack(fill="x", pady=4)

        folder_box("색인할 폴더", "이 폴더들 아래의 문서를 모두 색인합니다. 드라이브 전체(D:\\)도 가능.", roots)
        folder_box("제외할 폴더", "색인할 폴더 안에서 빼고 싶은 하위 폴더 (개인 폴더, 백업 등).", excl)

        tk.Label(w, text="색인할 파일 종류", font=self.f_bold, bg=C_BG).pack(anchor="w", pady=(10, 0))
        ef = tk.Frame(w, bg=C_BG)
        ef.pack(fill="x")
        gvars = {}
        cur = set(groups_of(self.settings["exts"]))
        for g, es in TYPE_GROUPS:
            v = tk.BooleanVar(value=g in cur)
            gvars[g] = v
            tk.Checkbutton(ef, text="%s(%s)%s" % (g, "·".join(e[1:] for e in es), " 파일명만" if g == TITLE_GROUP else ""),
                           variable=v, font=self.f_body,
                           bg=C_BG, activebackground=C_BG).pack(side="left", padx=(0, 6))
        tk.Label(w, text="doc·ppt(구형)은 본문을 읽지 못해 파일명으로만 찾습니다. "
                         "엑셀은 내용은 색인하지 않고 파일명만 색인해 ‘제목만’ 검색에서 찾습니다.",
                 font=self.f_body, fg=C_MUTED, bg=C_BG).pack(anchor="w")
        pdf_msg = ("PDF: 글자가 들어 있는 PDF만 검색됩니다 (스캔 이미지 PDF는 제외)." if pdf_backend()
                   else "PDF: 지원 모듈이 없습니다. 실행.bat을 인터넷 연결 상태에서 한 번 실행하면 자동 설치됩니다.")
        tk.Label(w, text=pdf_msg, font=self.f_body, fg=C_MUTED if pdf_backend() else "#b3541e",
                 bg=C_BG).pack(anchor="w")
        pf = tk.Frame(w, bg=C_BG)
        pf.pack(fill="x", pady=(4, 0))
        tk.Label(pf, text="PDF 본문 색인:", font=self.f_body, bg=C_BG).pack(side="left")
        pdfvar = tk.StringVar(value=self.settings.get("pdf_mode", "ask"))
        for val, lab in (("ask", "색인할 때마다 묻기"), ("always", "항상 포함"), ("never", "빼기(파일명만)")):
            tk.Radiobutton(pf, text=lab, value=val, variable=pdfvar, font=self.f_body, bg=C_BG,
                           activebackground=C_BG).pack(side="left", padx=(6, 0))
        xf = tk.Frame(w, bg=C_BG)
        xf.pack(fill="x", pady=(8, 0))
        excelvar = tk.BooleanVar(value=self.settings.get("excel_body", False))
        self._check(xf, "엑셀 내용도 색인 (xlsx·xlsm·csv)", excelvar, C_BG, None).pack(side="left")
        tk.Label(w, text="· 끄면(기본): 엑셀은 파일 이름으로만 찾습니다.\n"
                         "· 켜면: 엑셀 안에 적힌 글자(셀 내용)까지 찾습니다. 대신 색인 파일이 커지고,\n"
                         "   숫자·표가 많은 엑셀은 관련 없는 결과도 많이 걸려 검색이 덜 깔끔할 수 있습니다.\n"
                         "· 켠 뒤 ‘저장하고 색인 갱신’을 누르면 엑셀을 다시 읽습니다. 구형 .xls는 지원 안 함.",
                 font=self.f_body, fg=C_MUTED, bg=C_BG, justify="left").pack(anchor="w", padx=(18, 0))
        lf = tk.Frame(w, bg=C_BG)
        lf.pack(fill="x", pady=(8, 0))
        n_ex = len(self.settings.get("excluded_files", []))
        tk.Label(lf, text="대용량이라 뺀 문서: %d개 (파일명·제목으로만 찾음)" % n_ex, font=self.f_body,
                 bg=C_BG).pack(side="left")
        self._btn(lf, "목록 보기 · 다시 포함", lambda: self._excluded_dialog(w), "#ffffff", "#000").pack(
            side="left", padx=8)

        tk.Label(w, text="도구", font=self.f_bold, bg=C_BG).pack(anchor="w", pady=(10, 2))
        tf = tk.Frame(w, bg=C_BG)
        tf.pack(fill="x")
        self._btn(tf, "비슷한 말 사전 편집", lambda: (load_synonyms(), os.startfile(SYNFILE)),
                  "#ffffff", "#000").pack(side="left", padx=(0, 4))
        self._btn(tf, "색인 기록 보기", lambda: os.path.exists(LOG) and os.startfile(LOG),
                  "#ffffff", "#000").pack(side="left")

        def reset():
            if self.indexing:
                messagebox.showinfo(APP_NAME, "색인 중에는 초기화할 수 없습니다. 먼저 중지하세요.", parent=w)
                return
            if messagebox.askyesno(APP_NAME, "색인을 모두 지우고 처음부터 다시 만듭니다. 계속할까요?", parent=w):
                c = self.idx.con
                c.executescript("INSERT INTO fts(fts) VALUES('delete-all'); DELETE FROM chunks; "
                                "DELETE FROM docs; DELETE FROM files;")
                c.commit()
                c.execute("VACUUM")
                self._refresh_status("색인 초기화됨")
        self._btn(tf, "색인 초기화", reset, "#ffffff", "#000").pack(side="left", padx=4)

        def compact():
            if self.indexing:
                messagebox.showinfo(APP_NAME, "색인 중에는 할 수 없습니다. 끝난 뒤 다시 눌러 주세요.", parent=w)
                return
            mb = self.idx.reclaimable_mb()
            if messagebox.askyesno(APP_NAME, "색인 파일에서 쓰지 않는 공간 약 %.0fMB를 정리합니다.\n"
                                   "1~3분 걸리며 그동안 검색이 잠시 멈춥니다. 계속할까요?" % mb, parent=w):
                w.config(cursor="watch"); w.update()
                try:
                    self.idx.compact()
                    self._refresh_status("용량 정리 완료")
                except Exception as e:
                    messagebox.showerror(APP_NAME, "정리 실패: %s" % e, parent=w)
                finally:
                    w.config(cursor="")
        self._btn(tf, "용량 줄이기", compact, "#ffffff", "#000").pack(side="left")

        bb = tk.Frame(w, bg=C_BG)
        bb.pack(fill="x", pady=(14, 0))

        def ok():
            self.settings["roots"] = roots
            self.settings["exclude"] = excl
            self.settings["exts"] = exts_of([g for g, v in gvars.items() if v.get()]) or exts_of(["한글"])
            self.settings["pdf_mode"] = pdfvar.get()
            self.settings["excel_body"] = excelvar.get()
            save_settings(self.settings)
            self._fill_scope()
            self._sync_types()
            w.destroy()
            self.start_index()
        self._btn(bb, "저장하고 색인 갱신", ok, C_ACCENT, "#ffffff").pack(side="right")
        self._btn(bb, "취소", w.destroy, "#ffffff", "#000").pack(side="right", padx=6)

    # ------------------------------------------------------------ 처음 쓰는 사람 안내
    def _show_guide(self, kind):
        """오른쪽 미리보기 칸에 지금 할 일을 안내"""
        t = self.pv
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.tag_configure("g_h", font=self.f_title, foreground="#1f2d3a", spacing1=6, spacing3=6)
        t.tag_configure("g_b", font=self.f_pv, foreground="#4a4a4a", lmargin1=4, lmargin2=22, spacing3=3)
        t.tag_configure("g_n", font=self.f_pv_b, foreground=C_ACCENT)
        t.tag_configure("g_link", font=self.f_pv_b, foreground="#ffffff", background=C_ACCENT)
        t.tag_bind("g_link", "<Button-1>", lambda e: self._welcome())
        t.tag_bind("g_link", "<Enter>", lambda e: t.configure(cursor="hand2"))
        t.tag_bind("g_link", "<Leave>", lambda e: t.configure(cursor="arrow"))
        if kind == "noroot":
            self.pv_title.set("처음 오셨군요")
            self.pv_path.set("")
            self.pv_meta.set("")
            t.insert("end", "검색할 폴더를 먼저 정해 주세요\n", "g_h")
            for n, line in (("①", " 찾을 문서가 있는 폴더를 고릅니다 (바탕 화면·문서·D 드라이브 등)\n"),
                            ("②", " DocSeek가 문서 내용을 미리 읽어 둡니다(색인). 처음 한 번만 시간이 걸리고, 다음부터는 바뀐 파일만 읽습니다. 엑셀은 파일명만 색인합니다\n"),
                            ("③", " 위 검색창에 단어를 넣으면 파일 안의 내용까지 찾아 줍니다\n")):
                t.insert("end", n, ("g_b", "g_n"))
                t.insert("end", line, "g_b")
            t.insert("end", "\n")
            t.insert("end", "  폴더 고르고 시작하기  ", "g_link")
            t.insert("end", "\n\n나중에 바꾸려면 오른쪽 위 ‘설정’에서 폴더를 추가·삭제할 수 있습니다.", "g_b")
        elif kind == "indexing":
            self.pv_title.set("문서를 읽는 중입니다 (색인)")
            self.pv_path.set("")
            self.pv_meta.set("")
            t.insert("end", "처음 한 번은 시간이 걸립니다\n", "g_h")
            t.insert("end", "· 문서 수에 따라 몇 분에서 수십 분 걸릴 수 있습니다. 진행 상황은 아래 막대에 보입니다.\n", "g_b")
            t.insert("end", "· 끝나기 전에도 검색할 수 있습니다. 읽은 문서부터 결과에 나오고 점점 늘어납니다.\n", "g_b")
            t.insert("end", "· 창을 닫으면 멈추고, 다음에 켜면 이어서 읽습니다.\n", "g_b")
            t.insert("end", "· 엑셀은 내용 없이 파일명만 색인해 금방 끝납니다. ‘검색: 제목만’에서 찾습니다.\n", "g_b")
            t.insert("end", "· 다음부터는 새로 생기거나 바뀐 파일만 읽어 금방 끝납니다.\n", "g_b")
        elif kind == "done":
            self.pv_title.set("준비가 끝났습니다")
            self.pv_path.set("")
            self.pv_meta.set("")
            t.insert("end", "이제 위 검색창에 찾을 단어를 넣어 보세요\n", "g_h")
            t.insert("end", "· 여러 단어를 띄어 쓰면 모두 들어간 문서를 찾습니다 (예: 와이파이 설치)\n", "g_b")
            t.insert("end", "· 결과를 고르면 여기에 본문이 나오고, 찾은 단어가 노랗게 표시됩니다\n", "g_b")
            t.insert("end", "· 더블클릭하면 파일이 열립니다. F3으로 다음 찾은 곳으로 이동\n", "g_b")
            t.insert("end", "· 파일 이름만 찾으려면 ‘검색’을 ‘제목만’으로 바꾸세요. 본문을 보지 않아 빠르고, 엑셀도 찾습니다\n", "g_b")
        t.configure(state="disabled")
        self._update_pv_empty()   # 안내문이 그려졌으면 '문서를 선택하면…' 오버레이는 숨김

    def _welcome(self):
        """첫 실행 안내: 색인할 폴더 고르기 → 색인 시작"""
        if getattr(self, "_welcome_win", None) and self._welcome_win.winfo_exists():
            self._welcome_win.lift()
            return
        w = self._modal("DocSeek 시작하기")
        self._welcome_win = w
        top = tk.Frame(w, bg=C_BG)
        top.pack(fill="x")
        if self._imgs.get("win"):
            tk.Label(top, image=self._imgs["win"], bg=C_BG).pack(side="left", padx=(0, 12))
        tf = tk.Frame(top, bg=C_BG)
        tf.pack(side="left", fill="x")
        tk.Label(tf, text="DocSeek에 오신 것을 환영합니다", font=self.f_title, bg=C_BG, anchor="w").pack(fill="x")
        tk.Label(tf, text="파일 이름이 아니라 문서 안의 내용으로 한글·PDF·워드 문서를 찾습니다.\n"
                          "먼저 찾을 문서가 있는 폴더를 골라 주세요. 고른 폴더 안의 문서를 미리 읽어 둡니다(색인).",
                 font=self.f_body, fg="#555555", bg=C_BG, anchor="w", justify="left").pack(fill="x", pady=(2, 0))

        tk.Label(w, text="색인할 폴더", font=self.f_bold, bg=C_BG, anchor="w").pack(fill="x", pady=(14, 4))
        box = tk.Frame(w, bg="#ffffff", highlightthickness=1, highlightbackground=C_LINE, padx=10, pady=6)
        box.pack(fill="x")
        items = []        # (경로, 변수)

        def add_row(path, label, on):
            v = tk.BooleanVar(value=on)
            items.append((path, v))
            row = tk.Frame(box, bg="#ffffff")
            row.pack(fill="x", pady=1)
            cb = self._check(row, label, v, "#ffffff", refresh)
            cb.pack(side="left")
            tk.Label(row, text=path, font=self.f_body, fg=C_MUTED, bg="#ffffff").pack(side="left", padx=(8, 0))
            refresh()

        def refresh():
            n = sum(1 for _, v in items if v.get())
            start.configure(state="normal" if n else "disabled",
                            text="색인 시작 (%d개 폴더)" % n if n else "폴더를 골라 주세요")

        def add_other():
            d = filedialog.askdirectory(parent=w, title="색인할 폴더 선택")
            if d:
                d = os.path.normpath(d)
                for p, v in items:
                    if os.path.normcase(p) == os.path.normcase(d):
                        v.set(True)
                        refresh()
                        return
                add_row(d, os.path.basename(d) or d, True)

        bf = tk.Frame(w, bg=C_BG)
        start = self._btn(bf, "색인 시작", lambda: go(), C_ACCENT, "#ffffff", pad=(18, 6))
        for path, label, on in self._suggest_roots():
            add_row(path, label, on)
        self._btn(w, "＋ 다른 폴더 추가", add_other, "#ffffff", "#000").pack(anchor="w", pady=(6, 0))
        tk.Label(w, text="· 처음 색인은 문서 수에 따라 몇 분~수십 분 걸리며, 그동안에도 검색할 수 있습니다.\n"
                         "· 한글·PDF·워드·파워포인트는 본문까지, 엑셀은 파일명만 색인합니다.\n"
                         "  엑셀은 검색창 아래 ‘검색: 제목만’으로 찾습니다. 파일 이름만 빨리 찾을 때도 ‘제목만’을 쓰세요.\n"
                         "· PDF가 있으면 본문까지 읽을지 한 번 더 묻습니다.\n"
                         "· 폴더는 나중에 ‘설정’에서 언제든 바꿀 수 있습니다. 문서는 이 PC 밖으로 보내지 않습니다.",
                 font=self.f_body, fg=C_MUTED, bg=C_BG, anchor="w", justify="left").pack(fill="x", pady=(10, 0))
        bf.pack(fill="x", pady=(14, 0))
        start.pack(side="right")
        self._btn(bf, "나중에", w.destroy, "#ffffff", "#000", pad=(14, 6)).pack(side="right", padx=6)
        refresh()

        def go():
            roots = [p for p, v in items if v.get()]
            if not roots:
                return
            self.settings["roots"] = roots
            save_settings(self.settings)
            self._fill_scope()
            w.destroy()
            self.start_index()

    def _suggest_roots(self):
        """추천 폴더: 바탕 화면·문서·다운로드(기본 선택) + 고정 드라이브(D: 등, 선택 안 함)"""
        out, seen = [], set()

        def add(path, label, on):
            if path and os.path.isdir(path) and os.path.normcase(path) not in seen:
                seen.add(os.path.normcase(path))
                out.append((os.path.normpath(path), label, on))
        home = os.path.expanduser("~")
        if sys.platform == "win32":
            import ctypes
            for csidl, label in ((0x10, "바탕 화면"), (0x05, "문서")):
                buf = ctypes.create_unicode_buffer(260)
                if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0:
                    add(buf.value, label, True)
            add(os.path.join(home, "Downloads"), "다운로드", True)
            for L in "DEFGHIJ":
                d = L + ":\\"
                try:
                    if ctypes.windll.kernel32.GetDriveTypeW(d) == 3:      # 고정 디스크
                        add(d, "%s 드라이브 전체" % L, False)
                except Exception:
                    pass
        else:
            for sub, label in (("Desktop", "바탕 화면"), ("Documents", "문서"), ("Downloads", "다운로드")):
                add(os.path.join(home, sub), label, True)
        return out

    # ------------------------------------------------------------ 안내·확인 창
    def _notice_rebuild(self):
        messagebox.showinfo(APP_NAME, "색인을 새 형식으로 바꿉니다.\n\n"
                            "· 같은 내용 파일은 한 번만 저장, 본문은 압축 저장 → 용량 절감\n"
                            "· 공문의 문서번호·시행일·수신·담당자를 뽑아 검색에 사용\n\n"
                            "처음부터 다시 색인하므로 시간이 걸립니다. 색인하는 동안에도 검색은 되며,\n"
                            "결과가 점점 늘어납니다. 끝나면 대용량 문서를 넣을지 묻습니다.")
        self.start_index()

    def _modal(self, title, parent=None, modal=True, pad=(16, 14)):
        """확인·설정 창: 최소화·최대화·닫기 버튼이 보이고 크기 조절 가능.
        transient를 쓰면 윈도우가 닫기 버튼만 남기고 숨기므로 쓰지 않고, 대신 본 창을 누르면 이 창을 앞으로 올림"""
        parent = parent or self
        w = tk.Toplevel(parent, bg=C_BG, padx=pad[0], pady=pad[1])
        w.withdraw()  # 내용을 다 채우고 가운데 자리를 잡은 뒤에 보이게 (왼쪽 위에 떴다가 옮겨지는 깜빡임 방지)
        w.title(title)
        w.resizable(True, True)
        try:
            w.iconphoto(False, self._imgs["win"])
        except Exception:
            pass
        if modal:
            self._modals = [x for x in getattr(self, "_modals", []) if x.winfo_exists()] + [w]
        self.after_idle(lambda: self._show_modal(w, modal))
        return w

    def _show_modal(self, w, modal):
        try:
            if not w.winfo_exists():
                return
            self._center(w)
            w.deiconify()
            w.lift()
            if modal:
                w.grab_set()  # 보이는 창에만 걸 수 있어 표시한 뒤에
            w.focus_force()
            f = getattr(w, "_focus", None)
            if f is not None:
                f.focus_set()
        except tk.TclError:
            pass

    def _raise_modal(self, e=None):
        for w in reversed([x for x in getattr(self, "_modals", []) if x.winfo_exists()]):
            try:
                if w.state() == "iconic":
                    w.deiconify()
                w.lift()
                w.focus_force()
            except tk.TclError:
                pass
            break

    def _work_area(self, w):
        """본 창이 놓인 모니터의 작업 영역 크기. 모니터마다 해상도가 달라도 맞게."""
        try:
            import ctypes

            class _RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            class _MI(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT),
                            ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]

            u = ctypes.windll.user32
            hmon = u.MonitorFromWindow(self.winfo_id(), 2)  # MONITOR_DEFAULTTONEAREST
            mi = _MI()
            mi.cbSize = ctypes.sizeof(_MI)
            if hmon and u.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcWork
                if r.right > r.left and r.bottom > r.top:
                    return r.right - r.left, r.bottom - r.top
        except Exception:
            pass
        return w.winfo_screenwidth(), w.winfo_screenheight()

    def _center(self, w):
        """확인 창을 프로그램 창 가운데에"""
        try:
            w.update_idletasks()
            sw, sh = self._work_area(w)
            # 본 창보다 넓으면 본 창 폭에 맞춤(나머지는 가로 스크롤) → 창이 화면 밖으로 나가지 않게
            fw, fh = getattr(w, "_size", (w.winfo_reqwidth(), w.winfo_reqheight()))
            ww = min(fw, max(self.winfo_width(), 640), sw - 40)
            wh = min(fh, sh - 80)
            x = self.winfo_rootx() + max(0, (self.winfo_width() - ww) // 2)
            y = self.winfo_rooty() + (self.winfo_height() - wh) // 3
            # 제목 표시줄(최소화·최대화·닫기)이 본 창 위쪽 밖으로 나가지 않게 (보조 모니터 좌표는 음수일 수 있어 x는 그대로)
            y = max(self.winfo_rooty(), y)
            w.geometry("%dx%d+%d+%d" % (ww, wh, x, y))
        except tk.TclError:
            pass

    def _ask_pdf_threadsafe(self, n, nbytes):
        """색인 작업 스레드에서 호출 → 화면 스레드에 창을 띄우고 답을 기다림"""
        ev, box = threading.Event(), {"ok": False}
        self.after(0, lambda: self._ask_pdf_dialog(n, nbytes, box, ev))
        while not ev.wait(0.3):      # 창이 답 없이 닫히거나 프로그램이 끝나도 멈추지 않게
            if self.stop_flag:
                return False
        return box["ok"]

    def _ask_pdf_dialog(self, n, nbytes, box, ev):
        w = self._modal("PDF 색인")
        tk.Label(w, text="새로 색인할 PDF가 %s개 있습니다 (파일 합계 %.0fMB)." % (format(n, ","), nbytes / 1048576),
                 font=self.f_bold, bg=C_BG, anchor="w", justify="left").pack(fill="x")
        tk.Label(w, text="⚠ PDF는 쪽수가 많아 색인 용량을 크게 늘립니다.\n"
                         "   (이 PC의 이전 측정: PDF가 전체 색인의 약 58%를 차지)\n"
                         "   빼더라도 PDF는 파일명·제목으로 찾을 수 있습니다.",
                 font=self.f_body, fg="#b3541e", bg=C_BG, anchor="w", justify="left").pack(fill="x", pady=(6, 8))
        remember = tk.BooleanVar(value=False)
        tk.Checkbutton(w, text="다음부터 묻지 않기 (설정에서 바꿀 수 있음)", variable=remember, font=self.f_body,
                       bg=C_BG, activebackground=C_BG).pack(anchor="w")
        bf = tk.Frame(w, bg=C_BG)
        bf.pack(fill="x", pady=(12, 0))

        def answer(ok):
            box["ok"] = ok
            if remember.get():
                self.settings["pdf_mode"] = "always" if ok else "never"
                save_settings(self.settings)
            w.destroy()
            ev.set()
        self._btn(bf, "PDF 본문도 색인", lambda: answer(True), C_ACCENT, "#ffffff").pack(side="right")
        self._btn(bf, "이번엔 빼기 (파일명만)", lambda: answer(False), "#ffffff", "#000").pack(side="right", padx=6)
        w.protocol("WM_DELETE_WINDOW", lambda: answer(False))

    def _large_dialog(self, large):
        """색인 후: 대용량 문서를 계속 포함할지 선택"""
        w = self._modal("대용량 문서 확인")
        tot = sum(n for _, n in large) * BYTES_PER_CHUNK / 1048576
        tk.Label(w, text="이번 색인에서 큰 문서 %d개가 들어갔습니다 (약 %.1fMB 예상)." % (len(large), tot),
                 font=self.f_bold, bg=C_BG, anchor="w").pack(fill="x")
        tk.Label(w, text="설명서·예산서처럼 검색에 덜 필요한 문서는 체크를 풀어 빼면 색인 용량이 줄어듭니다.\n"
                         "뺀 문서도 파일명·제목으로는 찾을 수 있고, 설정에서 다시 넣을 수 있습니다.",
                 font=self.f_body, fg=C_MUTED, bg=C_BG, anchor="w", justify="left").pack(fill="x", pady=(4, 8))
        fr = tk.Frame(w, bg=C_BG)
        fr.pack(fill="both", expand=True)
        tv = ttk.Treeview(fr, columns=("keep", "size", "name", "folder"), show="headings", height=14)
        for c, t, wd in (("keep", "포함", 50), ("size", "예상 용량", 80), ("name", "파일명", 320), ("folder", "위치", 320)):
            tv.heading(c, text=t)
            tv.column(c, width=wd, minwidth=wd if c != "name" else 160,
                      anchor="center" if c in ("keep", "size") else "w", stretch=c == "name")
        sb = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
        hsb = ttk.Scrollbar(fr, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=sb.set, xscrollcommand=hsb.set)
        tv.bind("<Shift-MouseWheel>", lambda e: tv.xview_scroll(-1 if e.delta > 0 else 1, "units"))
        fr.grid_rowconfigure(0, weight=1)
        fr.grid_columnconfigure(0, weight=1)
        tv.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tv.bind("<Double-1>", lambda e: self._sep_dblclick(tv, e) and "break")
        keep = {}
        for i, (p, n) in enumerate(sorted(large, key=lambda x: -x[1])):
            keep[str(i)] = [p, True]
            tv.insert("", "end", iid=str(i), values=("☑", "%.1fMB" % (n * BYTES_PER_CHUNK / 1048576),
                                                      os.path.basename(p), os.path.dirname(p)))
        self._fit_col(tv, "name", (os.path.basename(p) for p, _ in large), 320, 900)
        self._fit_col(tv, "folder", (os.path.dirname(p) for p, _ in large), 320)

        def toggle(e):
            iid = tv.identify_row(e.y)
            if iid:
                keep[iid][1] = not keep[iid][1]
                tv.set(iid, "keep", "☑" if keep[iid][1] else "☐")
        tv.bind("<Button-1>", toggle)

        def set_all(v):
            for iid in keep:
                keep[iid][1] = v
                tv.set(iid, "keep", "☑" if v else "☐")
        bf = tk.Frame(w, bg=C_BG)
        bf.pack(fill="x", pady=(10, 0))
        self._btn(bf, "모두 포함", lambda: set_all(True), "#ffffff", "#000").pack(side="left")
        self._btn(bf, "모두 빼기", lambda: set_all(False), "#ffffff", "#000").pack(side="left", padx=4)

        def ok():
            out = [p for p, k in keep.values() if not k]
            w.destroy()
            if out:
                ex = self.settings.setdefault("excluded_files", [])
                ex.extend(p for p in out if p not in ex)
                save_settings(self.settings)
                self.idx.mark_names_only(out, "excluded")
                self._refresh_status("대용량 문서 %d개를 뺐습니다 · 용량 정리 중…" % len(out))
                self._compact_bg()
        self._btn(bf, "확인", ok, C_ACCENT, "#ffffff").pack(side="right")

    def _compact_bg(self):
        def run():
            try:
                i = Index(DB)
                i.compact()
                i.close()
                self.q.put(("done", "용량 정리 완료", []))
            except Exception:
                log_error(traceback.format_exc())
        threading.Thread(target=run, daemon=True).start()

    def _excluded_dialog(self, parent):
        w = self._modal("대용량이라 뺀 문서", parent=parent, pad=(14, 12))
        lbf = tk.Frame(w, bg=C_BG)
        lbf.pack(fill="both", expand=True)
        lb = self._listbox(lbf, height=14, width=90)
        for p in self.settings.get("excluded_files", []):
            lb.insert("end", p)

        def back():
            sel = [lb.get(i) for i in lb.curselection()]
            if not sel:
                return
            ex = self.settings.get("excluded_files", [])
            self.settings["excluded_files"] = [p for p in ex if p not in sel]
            save_settings(self.settings)
            self.idx.reinclude(sel)
            for i in reversed(lb.curselection()):
                lb.delete(i)
            self._refresh_status("%d개를 다시 포함 — 다음 색인 갱신 때 본문을 색인합니다" % len(sel))
        self._btn(w, "선택한 문서 다시 포함", back, C_ACCENT, "#ffffff").pack(anchor="e", pady=(8, 0))

    # ------------------------------------------------------------ 요약 필터 (연도·종류·폴더)
    def _root_of(self, path):
        pl = path.lower()
        for r in sorted(self.settings["roots"], key=len, reverse=True):
            if pl.startswith(r.lower().rstrip("\\/") + os.sep) or pl.startswith(r.lower().rstrip("\\/") + "\\"):
                return r.rstrip("\\/")
        return os.path.dirname(path)

    def _facet_ok(self, r, skip=None):
        f = self.facet
        if skip != "year" and f["year"] and year_of(r["mtime"], r["path"]) != f["year"]:
            return False
        if skip != "ext" and f["ext"] and EXT2GROUP.get(r["ext"], r["ext"]) != f["ext"]:
            return False
        if skip != "folder" and f["folder"] and not r["path"].lower().startswith(f["folder"].lower() + os.sep) \
                and not r["path"].lower().startswith(f["folder"].lower() + "\\"):
            return False
        return True

    def _apply_facets(self):
        rs = [r for r in self.all_results if self._facet_ok(r)]
        self.results = rs[:SHOW_MAX]
        self.groups = group_versions(self.results) if self.groupvar.get() else [[r] for r in self.results]
        self.top_score = max((r["score"] for r in self.results), default=1) or 1
        self.top_tier = max((r.get("wtier", 0) for r in self.results), default=0)
        self._fill()
        self._render_facets(len(rs))
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0])
            self.tree.focus(kids[0])
            self.tree.see(kids[0])

    def _render_facets(self, n_shown):
        self._render_facets_body(n_shown)
        t = self.facet_txt
        if not t.get("1.0", "end").strip():
            t.pack_forget()
            return
        if not t.winfo_manager():
            t.pack(fill="x", before=self._res_sep, pady=(0, 4))
        t.update_idletasks()
        try:
            n = t.count("1.0", "end", "displaylines")
            n = n[0] if isinstance(n, tuple) else n
        except tk.TclError:
            n = None
        t.configure(height=max(1, min(4, (n or 2))))

    def _render_facets_body(self, n_shown):
        t = self.facet_txt
        t.configure(state="normal")
        t.delete("1.0", "end")
        for tag in t.tag_names():
            if tag.startswith("f_"):
                t.tag_delete(tag)
        k = [0]

        def chip(text, cb, style="chip"):
            k[0] += 1
            tag = "f_%d" % k[0]
            t.insert("end", text, (style, tag))
            t.tag_bind(tag, "<Button-1>", lambda e: cb())
            t.tag_bind(tag, "<Enter>", lambda e: t.configure(cursor="hand2"))
            t.tag_bind(tag, "<Leave>", lambda e: t.configure(cursor="arrow"))
            t.insert("end", "  ")
        if self._sugg:
            t.insert("end", "혹시 ", "lab")
            chip("‘%s’" % self._sugg, lambda: (self.qvar.set(self._sugg), self.do_search()), "sugg")
            t.insert("end", "(으)로 찾으시나요?\n", "lab")
        if not self.all_results:
            t.configure(state="disabled")
            return
        f = self.facet

        def setf(key, val):
            f[key] = val
            self._apply_facets()
        # 연도
        yc = {}
        for r in self.all_results:
            if self._facet_ok(r, "year"):
                y = year_of(r["mtime"], r["path"])
                if not y:
                    continue  # 날짜가 이상한 파일은 연도 묶음에서 뺌
                yc[y] = yc.get(y, 0) + 1
        t.insert("end", "연도 ", "lab")
        if f["year"]:
            chip(" ✕ %d년 " % f["year"], lambda: setf("year", None), "on")
        else:
            for y in sorted(yc, reverse=True)[:8]:
                chip("%d(%d)" % (y, yc[y]), lambda y=y: setf("year", y))
        # 종류
        ec = {}
        for r in self.all_results:
            if self._facet_ok(r, "ext"):
                g = EXT2GROUP.get(r["ext"], r["ext"])
                ec[g] = ec.get(g, 0) + 1
        t.insert("end", "  종류 ", "lab")
        if f["ext"]:
            chip(" ✕ %s " % f["ext"], lambda: setf("ext", None), "on")
        else:
            for e in sorted(ec, key=lambda e: -ec[e])[:6]:
                chip("%s(%d)" % (e, ec[e]), lambda e=e: setf("ext", e))
        # 폴더 (한 단계씩 들어가기)
        fc = {}
        for r in self.all_results:
            if not self._facet_ok(r, "folder"):
                continue
            base = f["folder"] or self._root_of(r["path"])
            rel = r["path"][len(base):].lstrip("\\/")
            parts = re.split(r"[\\/]", rel)
            if len(parts) > 1:
                sub = os.path.join(base, parts[0])
                fc[sub] = fc.get(sub, 0) + 1
        t.insert("end", "\n폴더 ", "lab")
        if f["folder"]:
            chip(" ✕ %s " % os.path.basename(f["folder"]), lambda: setf("folder", None), "on")
            up = os.path.dirname(f["folder"])
            if any(up.lower() == r.lower().rstrip("\\/") or up.lower().startswith(r.lower().rstrip("\\/"))
                   for r in self.settings["roots"]) and up.lower() not in [r.lower().rstrip("\\/") for r in self.settings["roots"]]:
                chip("↑ 위로", lambda up=up: setf("folder", up))
        for sub in sorted(fc, key=lambda x: -fc[x])[:8]:
            chip("%s(%d)" % (os.path.basename(sub), fc[sub]), lambda sub=sub: setf("folder", sub))
        t.configure(state="disabled")

    # ------------------------------------------------------------ 색인
    def start_index(self, only=None):
        """색인 갱신. only=[경로…]이면 실시간 감시로 알아낸 바뀐 파일만 반영(조용히)"""
        if self.indexing or not self.settings["roots"]:
            if only is None:
                self._refresh_status()
            return
        self.indexing, self.stop_flag = True, False
        if only is None:
            self._restart_watch()
            try:
                self._first_index = self.idx.stats()["files"] == 0
            except Exception:
                self._first_index = False
            if self._first_index:
                self._show_guide("indexing")
        self.btn_index.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self._pause_idx = False
        self.btn_pause.configure(state="normal", text="일시정지")
        if only is None:
            try:
                self.pbar.pack(side="left", padx=10, after=self.btn_stop)
            except tk.TclError:
                self.pbar.pack(side="left", padx=10)
            self.pbar.configure(value=0)
        roots = list(self.settings["roots"])
        exts = set(self.settings["exts"]) & SUPPORTED
        excl = list(self.settings.get("exclude", []))
        ex_files = list(self.settings.get("excluded_files", []))
        mode = self.settings.get("pdf_mode", "ask")
        excel_body = bool(self.settings.get("excel_body", False))
        # 엑셀 내용 색인을 켜면 xlsx·xlsm·csv는 본문까지 (구형 .xls는 어차피 본문 못 읽어 파일명만)
        tonly = TITLE_ONLY_EXTS - {".xlsx", ".xlsm", ".csv"} if excel_body else TITLE_ONLY_EXTS
        ask = {"always": (lambda n, b: True), "never": (lambda n, b: False)}.get(mode, self._ask_pdf_threadsafe)
        if only is not None and mode == "ask":
            ask = lambda n, b: False  # 자동 반영 중에는 묻지 않음 (다음 '색인 갱신' 때 물어봄)

        def progress(d, t, m):
            while getattr(self, "_pause_idx", False) and not self.stop_flag:
                time.sleep(0.2)   # 파일 하나 끝낼 때마다 들르므로 여기서 멈춰 세운다
            self.q.put(("prog", d, t, m))

        def run():
            idx = Index(DB, LOG)
            self.writer = idx
            large = []
            try:
                msg = idx.update(roots, progress=progress,
                                 stop=lambda: self.stop_flag, exts=exts, exclude_paths=excl,
                                 excluded_files=ex_files, ask_pdf=ask,
                                 zip_pdf=(".pdf" in exts and mode == "always"), only=only,
                                 on_scan=lambda new: self.q.put(("scan", new)),
                                 title_only=tonly, zip_excel=excel_body)
                large = list(idx.last_large)
            except Exception:
                log_error(traceback.format_exc())
                msg = "색인 오류 (data\\error_log.txt 참고)"
            finally:
                self.writer = None
                idx.close()
            self.q.put(("done", msg, large))
        threading.Thread(target=run, daemon=True).start()

    def toggle_pause(self):
        self._pause_idx = not getattr(self, "_pause_idx", False)
        self.btn_pause.configure(text="재개" if self._pause_idx else "일시정지")
        if self._pause_idx:
            self.status.set("색인을 멈췄습니다 — ‘재개’를 누르면 이어서 합니다")

    def stop_index(self):
        self.stop_flag = True
        self._pause_idx = False   # 멈춰 있던 색인 스레드도 풀어 줘야 끝난다
        if self.writer:
            self.writer.terminate()
        self.status.set("중지하는 중…")

    def _poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "prog":
                    _, d, t, msg = m
                    self.pbar.configure(maximum=max(t, 1), value=d)
                    self.status.set("색인 중 %s / %s   %s" % (format(d, ","), format(t, ","), msg) if t else msg)
                elif m[0] == "scan":  # 폴더 훑기가 끝남 → 아직 색인 안 된 파일도 파일명으로 바로 찾기
                    if m[1]:
                        self._pending = dict(self._pending, **m[1])
                elif m[0] == "pages":  # 미리보기 쪽 번호 계산 끝 → 지금 보는 문서면 다시 그림
                    if m[1] == self._pv_key and self._pv_chunks:
                        y, hl = self.pv.yview()[0], self._hl_pos
                        self._set_preview(self._pv_chunks)
                        self._hl_pos = hl - 1
                        self.jump(1)
                        self.pv.yview_moveto(y)
                elif m[0] == "tray_open":
                    self.bring_front()
                elif m[0] == "tray_quit":
                    self.on_close()
                    return
                elif m[0] == "done":
                    self.indexing = False
                    self._pause_idx = False
                    self.btn_pause.configure(state="disabled", text="일시정지")
                    self._pending = {}  # 색인이 끝나면 색인 결과로 찾음
                    self._idx_gen = getattr(self, "_idx_gen", 0) + 1  # 폴더 트리 다시 계산
                    self.btn_index.configure(state="normal")
                    self.btn_stop.configure(state="disabled")
                    self.pbar.configure(value=0)
                    self.pbar.pack_forget()   # ⑤ 색인 끝나면 진행바 숨김
                    self._update_empty()
                    self._refresh_status(m[1])
                    if self._first_index and not self.results:
                        self._first_index = False
                        self._show_guide("done")
                        self.ent.focus_set()
                    if len(m) > 2 and m[2] and not self.stop_flag:
                        self.after(200, lambda lg=m[2]: self._large_dialog(lg))
                    self.tray.set_tip("DocSeek - 문서 본문 검색")
                    if self._pending_index:  # 색인 중에 추가된 폴더 → 이어서 색인
                        self._pending_index = False
                        self.after(300, self.start_index)
        except queue.Empty:
            pass
        if self.indexing and time.time() - self._tip_t > 1.5:
            self._tip_t = time.time()
            self.tray.set_tip(("DocSeek · " + self.status.get())[:120])
        self._req_tick += 1
        if self._req_tick % 3 == 0:
            self._check_request()
        if self._req_tick % 7 == 0:
            self._flush_watch()
        self.after(150, self._poll)

    # ------------------------------------------------------------ 다른 실행 요청 · 우클릭 메뉴
    # ------------------------------------------------------------ 미리보기 쪽 번호
    def _calc_pages(self, key):
        try:
            pp = pv_pages.para_pages(key[0])
            res = pv_pages.chunk_pages(pp, make_chunks, _clean) if pp else ({}, [])
        except Exception:
            res = ({}, [])
        if len(self._pv_cache) > 300:
            self._pv_cache.clear()
        self._pv_cache[key] = res
        self.q.put(("pages", key))

    # ------------------------------------------------------------ 파일명 즉시 검색 (색인 전 파일)
    def _pending_matches(self, q, opts, have):
        pend = self._pending
        if not pend:
            return []
        terms, excl, exts, folders, years, fields, wt = Index.parse_query(q)
        if fields or not terms:
            return []
        req = [t for t in terms if wt.get(t, (True, 1.0))[0]]
        ef = opts.get("ext_filter")
        if ef is not None:
            exts = (exts & set(ef)) if exts else set(ef)
            if not exts:
                return []
        scope = opts.get("scope")
        scope_n = scope.replace("/", "\\").lower().rstrip("\\") + "\\" if scope else None
        since, until = opts.get("since"), opts.get("until")
        tn = ["".join(t.lower().split()) for t in (req or terms)]
        need_all = bool(req)  # 필수 단어가 없으면(모두 선택) 하나라도 있으면 됨
        xn = ["".join(x.lower().split()) for x in list(excl) + list(opts.get("exclude") or [])]
        fl = [f.lower() for f in folders]
        hits = []
        for p, (size, mt) in list(pend.items()):
            name = os.path.basename(p)
            nn = "".join(name.lower().split())
            if not (all if need_all else any)(t in nn for t in tn) or any(x and x in nn for x in xn):
                continue
            ext = os.path.splitext(name)[1].lower()
            if exts and ext not in exts:
                continue
            pl = p.lower()
            if scope_n and not pl.replace("/", "\\").startswith(scope_n):
                continue
            if (since and mt < since) or (until and mt >= until):
                continue
            if fl and not all(f in pl for f in fl):
                continue
            if years and not (years[0] <= year_of(mt, p) <= years[1]):
                continue
            if p not in have:
                hits.append((p, size, mt, name, ext))
            if len(hits) >= SHOW_MAX:
                break
        if hits:  # 그 사이 색인된 파일은 색인 결과로 나오므로 뺌
            con = self._sidx.con
            done = set()
            ps = [h[0] for h in hits]
            for i in range(0, len(ps), 900):
                part = ps[i:i + 900]
                done.update(r_[0] for r_ in con.execute(
                    "SELECT path FROM files WHERE path IN (%s)" % ",".join("?" * len(part)), part))
            hits = [h for h in hits if h[0] not in done]
        title_only = self._title_only()
        return [{"id": None, "path": p, "name": name, "mtime": mt, "size": size, "status": "pending",
                 "title": "", "terms": terms, "pattern": None, "tpattern": None, "hits": 0,
                 "score": 2.0 * len(terms), "opened": p in self.history, "ext": ext, "docno": "", "sdate": "",
                 "recv": "", "people": "", "sk": None, "wtier": 0, "body": 1 if title_only else 0,
                 "missing": [t for t in terms if "".join(t.lower().split()) not in "".join(name.lower().split())]
                 if wt else []}
                for p, size, mt, name, ext in hits]

    # ------------------------------------------------------------ 실시간 감시
    def _restart_watch(self):
        roots = tuple(self.settings["roots"])
        if self._watcher is not None and roots == self._watch_roots:
            return
        try:
            if self._watcher is not None:
                self._watcher.stop()
            self._watcher, self._watch_roots = None, roots
            if roots:
                w = Watcher(roots, self._on_watch)
                if w.start():
                    self._watcher = w
        except Exception:
            log_error(traceback.format_exc())

    def _on_watch(self, root, paths):
        """감시 스레드에서 불림 → 모아 두었다가 _flush_watch가 처리"""
        with self._watch_lock:
            if paths is None:
                self._watch_full = True
            else:
                self._watch_paths.update(paths)
            self._watch_last = time.time()

    def _flush_watch(self):
        """바뀐 지 3초 동안 조용하면(복사·저장이 끝나면) 바뀐 파일만 색인에 반영"""
        with self._watch_lock:
            if not (self._watch_paths or self._watch_full):
                return
            if time.time() - self._watch_last < 3 or self.indexing:
                return
            paths, full = self._watch_paths, self._watch_full
            self._watch_paths, self._watch_full = set(), False
        if full:
            return self.start_index()
        exts = set(self.settings["exts"]) & SUPPORTED
        excl = [os.path.normcase(os.path.normpath(x)) for x in self.settings.get("exclude", [])]
        ex_names = {e.lower() for e in DEFAULT_EXCLUDES}
        data_n = os.path.normcase(os.path.abspath(DATA))
        todo = set()
        for p in paths:
            pn = os.path.normcase(os.path.normpath(p))
            if pn.startswith(data_n) or any(pn == e or pn.startswith(e + os.sep) for e in excl):
                continue
            r = self._root_of_dir(p)
            if not r:
                continue
            parts = os.path.relpath(p, r).split(os.sep)
            if any(x.lower() in ex_names or x.startswith(".") for x in parts[:-1]) or parts[-1].startswith("~$"):
                continue
            ext = os.path.splitext(parts[-1])[1].lower()
            try:
                if os.path.isdir(p):  # 새로 생기거나 이름이 바뀐 폴더 → 그 안의 문서 전부
                    todo.update(Index.scan([p], exts=exts)[0])
                elif ext in exts:
                    todo.add(os.path.normpath(p))
                elif not os.path.exists(p):  # 지워졌거나 이름이 바뀐 폴더의 옛 경로 → 그 아래 색인된 파일
                    like = os.path.normpath(p) + os.sep
                    for (x,) in self.idx.con.execute("SELECT path FROM files WHERE substr(path,1,?)=?",
                                                     (len(like), like)):
                        todo.add(x)
            except Exception:
                pass
        if todo:
            if len(todo) > 3000:
                self.start_index()
            else:
                self.start_index(only=sorted(todo))

    def _check_request(self):
        if not os.path.exists(REQ_FILE):
            return
        try:
            with open(REQ_FILE, encoding="utf-8") as f:
                req = json.load(f)
            os.remove(REQ_FILE)
        except (OSError, ValueError):
            return
        self.bring_front()
        if req.get("scope"):
            self.open_scope(req["scope"])

    def bring_front(self):
        try:
            if self.state() in ("iconic", "withdrawn"):
                self.deiconify()
            self.lift()
            self.attributes("-topmost", True)
            self.after(300, lambda: self.attributes("-topmost", False))
            self.focus_force()
            self.ent.focus_set()
            self._raise_modal()
        except tk.TclError:
            pass

    def open_scope(self, path):
        """탐색기 우클릭 'DocSeek으로 열기': 그 폴더 안에서 검색. 색인 안 된 폴더면 추가할지 물음"""
        p = os.path.normpath(path)
        if not os.path.isdir(p):
            return
        key = lambda x: os.path.normcase(os.path.normpath(x)).rstrip("\\/") + os.sep
        roots = self.settings["roots"]
        covered = any(key(p).startswith(key(r)) for r in roots)
        if not covered:
            if not messagebox.askyesno(APP_NAME, "‘%s’ 폴더는 아직 색인되어 있지 않습니다.\n\n"
                                       "색인할 폴더에 추가하고 바로 색인할까요?\n"
                                       "(색인이 끝나야 이 폴더 안의 문서가 검색됩니다)" % p, parent=self):
                return
            # 이 폴더 안에 있던 기존 색인 폴더는 새 폴더에 포함되므로 정리
            self.settings["roots"] = [r for r in roots if not key(r).startswith(key(p))] + [p]
            save_settings(self.settings)
            if self.indexing:
                self._pending_index = True
                self._refresh_status("‘%s’ 추가됨 · 지금 색인이 끝나면 이어서 색인합니다" % (os.path.basename(p) or p))
            else:
                self.after(200, self.start_index)
        same = [r for r in self.settings["roots"] if key(p) == key(r)]
        if same:
            p = same[0]
        self.scopevar.set(p)
        self._remember_scope(p)
        self._fill_scope()
        self.res_title.set("검색 범위: %s · 검색어를 입력하세요" % p)
        self.ent.focus_set()
        if self.qvar.get().strip():
            self.do_search()

    # ------------------------------------------------------------ 검색
    def do_search(self, auto=False):
        """검색은 별도 스레드에서 → 입력·화면이 멈추지 않음. 늦게 끝난 이전 검색 결과는 버림."""
        if self._debounce:
            self.after_cancel(self._debounce)
            self._debounce = None
        q = (self._live if auto and self._live else self.qvar.get()).strip()
        if not q or (auto and len(q.replace(" ", "")) < 2):
            return
        if self._searching and self._sidx is not None:
            try:
                self._sidx.con.interrupt()  # 앞 검색이 끝나길 기다리지 않고 바로 새 검색
            except Exception:
                pass
        if not auto:
            self._push_recent(q)
        self._gen += 1
        gen = self._gen
        scope = self.scopevar.get()
        scope = None if scope == "전체 폴더" else scope
        since = until = None
        if self.period:
            a_, b_ = self.period
            since = time.mktime(a_.timetuple())
            until = time.mktime((b_ + dt.timedelta(days=1)).timetuple())  # 끝일 하루 전체 포함
        opts = dict(include_name=self.namevar.get(), same_para=self.paravar.get(), scope=scope,
                    since=since, until=until,
                    synonyms=load_synonyms(), ext_filter=self._ext_filter(),
                    exclude=((getattr(self, "_excl_live", "") if self.focus_get() is self.excl_ent
                              else self.exclvar.get()) or "").split(),
                    history=dict(self.history), title_only=self._title_only())
        self._q_now = q
        if not self._searching:
            self._searching = True
            self._spin()
        self.btn_search.configure(text="중지")
        t0 = time.time()
        stop = lambda: gen != self._gen  # 새 검색·중지 버튼이면 이 검색은 그만

        def work():
            t_start = time.time()
            self._t_wait = t_start - t0  # 앞 검색이 끝나길 기다린 시간
            if self._sidx is None:
                self._sidx = Index(DB, readonly=True)
            if stop():
                raise SearchStopped()
            for attempt in (0, 1):
                try:
                    res, total = self._sidx.search(q, stop=stop, **opts)
                    break
                except sqlite3.OperationalError as e:
                    # 이전 검색을 끊으려던 중단 신호가 이번 검색에 걸린 경우 → 한 번 다시
                    if "interrupt" not in str(e).lower() or stop() or attempt:
                        raise SearchStopped() if stop() else e
            if self._pending:  # 아직 색인 전인 파일도 파일명으로 바로 찾음
                try:
                    extra = self._pending_matches(q, opts, {r_["path"] for r_ in res})
                except Exception:
                    log_error(traceback.format_exc())
                    extra = []
                if extra:
                    res = res + extra
                    total += len(extra)
            self._t_search = time.time() - t_start
            t_sugg = time.time()
            sugg = None
            if total < 3 and not auto:  # 결과가 거의 없으면 오타 교정 제안 (Enter·검색 버튼으로 찾을 때만 — 입력 중엔 생략)
                terms = Index.parse_query(q)[0]
                fixed, changed = [], False
                for t in terms:
                    if stop():
                        raise SearchStopped()
                    try:
                        s2 = self._sidx.suggest(t) if len(t) >= 3 else None
                    except sqlite3.OperationalError:  # 새 검색이 앞 검색을 끊은 경우 → 제안 생략
                        if stop():
                            raise SearchStopped()
                        s2 = None
                    fixed.append(s2 or t)
                    changed = changed or bool(s2)
                if changed:
                    # 앞쪽에 같은 글자가 있으면 엉뚱한 자리가 바뀌므로 찾은 위치부터 차례로 갈아끼운다
                    out, pos = [], 0
                    for a, b in zip(terms, fixed):
                        i = q.find(a, pos)
                        if i < 0:
                            continue
                        out.append(q[pos:i])
                        out.append(b)
                        pos = i + len(a)
                    out.append(q[pos:])
                    sugg = "".join(out)
            return res, total, sugg

        def done(fut):
            try:
                res, total, sugg = fut.result()
                err = None
            except SearchStopped:
                return
            except Exception as e:
                log_error(traceback.format_exc())
                res, total, sugg, err = [], 0, None, e
            self.after(0, lambda: self._show_results(gen, q, res, total, time.time() - t0, err, sugg))
        self.search_pool.submit(work).add_done_callback(done)

    def _search_btn(self):
        if self._searching:
            self.stop_search()
        else:
            self.do_search()

    def _ph_set(self, w, show):
        """안내문구 표시/숨김 (입력칸마다). 상태가 바뀔 때만 실제로 그림 → 깜빡임 없음"""
        if self._ph_shown.get(w) == show:
            return
        self._ph_shown[w] = show
        ph = self._phs.get(w)
        if ph is None:
            return
        if show:
            ph.place(in_=w, x=2, rely=0.5, anchor="w")
        else:
            ph.place_forget()

    def _on_escape(self, e=None):
        if self._searching:
            self.stop_search()
        else:
            self.qvar.set("")

    def stop_search(self):
        """검색 중지: 진행 중인 검색은 결과를 버리고 SQLite 질의도 바로 끊음"""
        if not self._searching:
            return
        self._gen += 1
        self._searching = False
        self.btn_search.configure(text="검색")
        try:
            if self._sidx is not None:
                self._sidx.con.interrupt()
        except Exception:
            pass
        self.res_title.set("검색을 중지했습니다 (‘%s’)" % self._q_now)

    def _log_slow(self, q, parts):
        """오래 걸린 검색은 단계별 시간을 data\\search_log.txt에 기록 (느린 원인 찾기용)"""
        try:
            with open(os.path.join(DATA, "search_log.txt"), "a", encoding="utf-8") as f:
                f.write("%s | %s | 종류=%s | %s\n" % (
                    time.strftime("%Y-%m-%d %H:%M:%S"), q,
                    ",".join(lab for lab, v in self.typevars.items() if v.get()) or "-",
                    " · ".join("%s %s" % kv for kv in parts)))
        except OSError:
            pass

    def _show_results(self, gen, q, res, total, took, err, sugg=None):
        if gen != self._gen:
            return  # 더 새로운 검색이 있음
        self._searching = False
        self.btn_search.configure(text="검색")
        if err:
            self.res_title.set("검색 오류: %s" % err)
            return
        self._sugg = sugg
        self.all_results = res
        self.facet = {"year": None, "ext": None, "folder": None}
        self.sort_col, self.sort_rev = "rel", True
        _r0 = time.time()
        try:
            self._apply_facets()
        except Exception:  # 결과 하나 때문에 표시가 멈추면 '찾는 중'에 계속 머묾 → 기록하고 계속
            log_error(traceback.format_exc())
        _render = time.time() - _r0
        if took + _render > 1.0:  # 1초 넘게 걸리면 단계별 시간을 기록 (느린 원인 찾기)
            tw, ts = getattr(self, "_t_wait", 0), getattr(self, "_t_search", 0)
            self._log_slow(q, [("결과", "%d개" % total), ("대기", "%.2f초" % tw), ("검색", "%.2f초" % ts),
                               ("제안", "%.2f초" % max(0.0, took - tw - ts)), ("묶기·표시", "%.2f초" % _render),
                               ("모드", self.modevar.get()), ("범위", self.scopevar.get())])
        shown = "" if total <= SHOW_MAX else " (상위 %s개 표시)" % format(SHOW_MAX, ",")
        grp = ""
        if len(self.groups) < len(self.results):
            grp = " → 문서 %s개로 묶음" % format(len(self.groups), ",")
        self.res_title.set("‘%s’ %s개%s%s · 관련도순 · %.2f초" % (q, format(total, ","), shown, grp, took))
        if not res:
            self._set_preview([])
            self._update_empty()
            if not self.settings["roots"]:
                return self._show_guide("noroot")
            self.pv_title.set("검색 결과가 없습니다")
            self._update_pv_empty()
            self.pv_meta.set("")
            if self.indexing:
                self.pv_path.set("아직 문서를 읽는 중입니다(색인). 끝나면 더 많은 문서에서 찾을 수 있습니다.")
            elif self._title_only():
                self.pv_path.set("지금은 ‘제목만’ 검색입니다. 문서 본문까지 찾으려면 ‘검색’을 ‘내용+제목’으로 바꾸세요.")
            else:
                self.pv_path.set("단어를 줄이거나, 기간·범위를 넓히거나, ‘같은 단락 안에서만’을 꺼 보세요. "
                                 "엑셀은 ‘검색’을 ‘제목만’으로 바꾸면 파일명으로 찾습니다.")

    def sort_by(self, col):
        if self.sort_col == col:
            self.sort_rev = not self.sort_rev
        else:
            self.sort_col, self.sort_rev = col, col in ("rel", "hits", "mtime")
        self._fill()

    def _stars(self, r):
        if r.get("wtier", 0) < getattr(self, "top_tier", 0):
            return 1  # 영문 검색어가 다른 단어 속에만 섞여 있는 문서(sharp·darpa 등)
        return max(1, min(5, int(round(5 * r["score"] / self.top_score)))) if r.get("score") else 1

    def _values(self, r, extra=""):
        name = r["name"]
        lab = status_label(r["status"])
        if lab:
            name = "[%s] %s" % (lab, name)
        miss = r.get("missing")
        if miss:  # 고급 검색(선택 단어)에서 빠진 단어가 있는 문서: 일치 수 표시
            n = len(r.get("terms") or [])
            name = "[%d/%d] %s" % (n - len(miss), n, name)
        return (extra + name, r["title"], fmt_time(r["mtime"], r["path"]), "", r["hits"] or "",
                os.path.dirname(r["path"]))

    def _fill(self):
        key = {"rel": lambda g: max((x.get("wtier", 0), x["score"]) for x in g),  # 영문 단독 단어 일치 우선
               "name": lambda g: g[0]["name"].lower(), "title": lambda g: g[0]["title"],
               "hits": lambda g: (g[0]["hits"], g[0]["mtime"] or 0), "mtime": lambda g: g[0]["mtime"] or 0,
               "folder": lambda g: os.path.dirname(g[0]["path"]).lower()}[self.sort_col]
        self.groups.sort(key=key, reverse=self.sort_rev)
        self.tree.delete(*self.tree.get_children())
        self.rowmap = {}
        for i, g in enumerate(self.groups):
            rep_, rest = g[0], g[1:]
            tags = ["odd"] if i % 2 else []
            if status_label(rep_["status"]):
                tags.append("bad")
            extra = "(+%d) " % len(rest) if rest else ""
            iid = "g%d" % i
            self.tree.insert("", "end", iid=iid, tags=tags, values=self._values(rep_, extra))
            self.rowmap[iid] = rep_
            for j, r in enumerate(rest):
                cid = "g%d_%d" % (i, j)
                self.tree.insert(iid, "end", iid=cid, tags=["ver"], values=self._values(r))
                self.rowmap[cid] = r
        if not self._cols_user:  # 사용자가 정한 폭은 건드리지 않음
            self._fit_col(self.tree, "folder", (os.path.dirname(g[0]["path"]) for g in self.groups[:400]), 140)
            self._fill_cols()
        self._star_refresh()
        self._update_empty()

    def _fill_cols(self):
        """사용자가 열 폭을 바꾸기 전까지는 남는 폭을 파일명·제목에 나눠 줌 (창 크기에 맞게)"""
        if getattr(self, "_cols_user", False):
            return
        try:
            tv = self.tree
            W = tv.winfo_width()
            if W <= 1:
                return
            cols = list(tv["columns"])
            other = int(tv.column("#0", "width")) + sum(int(tv.column(c, "width")) for c in cols
                                                         if c not in ("name", "title"))
            room = W - other - 4
            n, t = max(200, room * 55 // 100), max(160, room - room * 55 // 100)
            tv.column("name", width=n)
            tv.column("title", width=t)
        except tk.TclError:
            pass

    def _col_press(self, e):
        self._col_drag = self.tree.identify_region(e.x, e.y) == "separator"

    def _col_release(self, e):
        if getattr(self, "_col_drag", False):
            self._col_drag = False
            self._save_cols()

    def _save_cols(self):
        """결과 목록 열 폭을 기억 (다음 실행에도 그대로)"""
        self._cols_user = True
        try:
            self.settings["col_widths"] = {c: int(self.tree.column(c, "width")) for c in self.tree["columns"]}
            save_settings(self.settings)
        except tk.TclError:
            pass

    def reset_cols(self):
        """열 폭 처음대로"""
        self.settings.pop("col_widths", None)
        save_settings(self.settings)
        self._cols_user = False
        for c, w in (("mtime", 88), ("rel", 66), ("hits", 42), ("folder", 140)):
            self.tree.column(c, width=w)
        if self.groups:
            self._fit_col(self.tree, "folder", (os.path.dirname(g[0]["path"]) for g in self.groups[:400]), 140)
        self._fill_cols()

    def _autofit(self, tv, col, grow_only=False, minw=40, maxw=2400):
        """열 폭을 보이는 내용에 맞춤 (윈도우 탐색기에서 열 경계를 더블클릭한 것처럼)"""
        try:
            f = self.f_body
            w = [f.measure(tv.heading(col, "text") or "") + 30]

            def walk(parent, depth):
                for iid in tv.get_children(parent):
                    if col == "#0":
                        w[0] = max(w[0], f.measure(tv.item(iid, "text")) + depth * 20 + 44)
                    else:
                        w[0] = max(w[0], f.measure(str(tv.set(iid, col))) + 24)
                    if tv.item(iid, "open"):
                        walk(iid, depth + 1)
            walk("", 0)
            nw = min(max(w[0], minw), maxw)
            if grow_only and nw <= int(tv.column(col, "width")):
                return
            tv.column(col, width=nw)
        except tk.TclError:
            pass

    def _sep_dblclick(self, tv, e):
        """제목줄의 열 경계를 더블클릭하면 그 열(경계 왼쪽)을 내용에 맞춤. 처리했으면 True"""
        try:
            if tv.identify_region(e.x, e.y) != "separator":
                return False
            cid = tv.identify_column(max(0, e.x - 6))  # 경계 바로 왼쪽 열
            if cid == "#0":
                col = "#0"
            else:
                disp = tv["displaycolumns"]
                cols = list(tv["columns"]) if not disp or disp in ("#all", ("#all",)) else list(disp)
                col = cols[int(cid[1:]) - 1]
            self._autofit(tv, col)
            return True
        except (tk.TclError, ValueError, IndexError):
            return False

    def _fit_col(self, tv, col, texts, minw, maxw=1800):
        """열 폭을 가장 긴 글자에 맞춤 (경로가 잘리지 않고 가로 스크롤로 끝까지 보이게)"""
        try:
            longest = max(texts, key=len, default="")
            w = self.f_body.measure(longest) + 24 if longest else minw
            tv.column(col, width=max(minw, min(maxw, w)))
        except tk.TclError:
            pass

    # ---- 관련도 별: 표 위에 작은 그림판을 얹어 노란 별로 표시 (보이는 줄만)
    def _star_refresh(self, *_):
        if self._star_job is None:
            self._star_job = self.after_idle(self._draw_stars)

    def _star_canvas(self):
        cv = tk.Canvas(self.tree, highlightthickness=0, bd=0, cursor="arrow")

        def sel(e, dbl=False):
            iid = getattr(cv, "iid", None)
            if iid:
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self.tree.focus_set()
                if dbl:
                    self.open_file()
        cv.bind("<Button-1>", sel)
        cv.bind("<Double-1>", lambda e: sel(e, True))
        cv.bind("<Button-3>", lambda e: (sel(e), self.menu.tk_popup(e.x_root, e.y_root)))
        cv.bind("<MouseWheel>", lambda e: self.tree.yview_scroll(int(-e.delta / 120), "units"))
        return cv

    def _draw_stars(self):
        self._star_job = None
        used, seen_visible = 0, False
        sel = set(self.tree.selection())
        rows = []
        for top in self.tree.get_children():
            rows.append(top)
            if self.tree.item(top, "open"):
                rows.extend(self.tree.get_children(top))
        for iid in rows:
            try:
                bb = self.tree.bbox(iid, "rel")
            except tk.TclError:
                bb = None
            if not bb:
                if seen_visible:
                    break
                continue
            seen_visible = True
            x, y, w, h = bb
            if used >= len(self._star_pool):
                self._star_pool.append(self._star_canvas())
            cv = self._star_pool[used]
            used += 1
            tags = self.tree.item(iid, "tags")
            bg = C_SEL if iid in sel else ("#f6f1e7" if "ver" in tags else "#faf8f4" if "odd" in tags else C_PANEL)
            cv.configure(width=max(1, w - 2), height=max(1, h - 2), bg=bg)
            cv.delete("all")
            r = self.rowmap.get(iid)
            n = self._stars(r) if r else 0
            for k in range(5):
                cv.create_text(8 + k * 11, (h - 2) // 2, text="★", font=self.f_star,
                               fill=C_STAR if k < n else C_STAR_OFF)
            cv.iid = iid
            cv.place(in_=self.tree, x=x + 1, y=y + 1)
        for cv in self._star_pool[used:]:
            cv.place_forget()

    def _set_pv_buttons(self, on):
        st = "normal" if on else "disabled"
        for b in getattr(self, "_pv_btns", []):
            try:
                b.configure(state=st)
            except tk.TclError:
                pass

    def _update_pv_empty(self):
        """미리보기에 보여줄 게 없을 때만 '문서를 선택하면…' 안내"""
        try:
            has_text = bool(self.pv.get("1.0", "end").strip())
        except tk.TclError:
            has_text = True
        show = (self._cur() is None) and not self.pv_title.get() and not self.pv_path.get() and not has_text
        try:
            if show:
                self._pv_empty.place(relx=0.5, rely=0.42, anchor="center")
                self._pv_empty.lift()
            else:
                self._pv_empty.place_forget()
        except tk.TclError:
            pass
        self._set_pv_buttons(self._cur() is not None)

    def _update_empty(self):
        """결과 목록이 비었을 때 초기 안내(문서 수·검색 팁) 또는 '결과 없음' 안내"""
        try:
            has_rows = bool(self.tree.get_children())
        except tk.TclError:
            has_rows = True
        if has_rows:
            self._empty.place_forget()
            return
        try:
            self._tree_sb.grid_remove()
            self._tree_hsb.grid_remove()
        except (AttributeError, tk.TclError):
            pass
        q = self.qvar.get().strip()
        for w in self._empty_tips.winfo_children():
            w.destroy()
        if q and self.all_results is not None and self.settings["roots"]:
            self._empty_icon.configure(text="⌕")
            self._empty_t1.configure(text="‘%s’ 검색 결과가 없습니다" % (q if len(q) <= 20 else q[:20] + "…"))
            for txt in ("단어 수를 줄여 보세요", "기간·범위를 넓혀 보세요", "엑셀은 ‘제목만’으로 찾기"):
                self._tip_chip(txt)
        else:
            try:
                n = self.idx.stats()["files"]
            except Exception:
                n = 0
            self._empty_icon.configure(text="⌕")
            self._empty_t1.configure(text=("%s개 문서에서 빠르게 찾습니다" % format(n, ",")) if n
                                     else "검색할 폴더를 추가하면 여기서 찾을 수 있습니다")
            if n:
                for txt in ("제외어:  계획 -취소", "구문:  \"업무 분장\"", "고급 검색 문법은 ‘고급 사용’에서"):
                    self._tip_chip(txt)
        self._empty.place(relx=0.5, rely=0.42, anchor="center")
        self._empty.lift()

    def _tip_chip(self, txt):
        tk.Label(self._empty_tips, text=txt, font=self.f_body, fg="#7a7365", bg="#f3efe7",
                 padx=10, pady=3).pack(side="left", padx=4)

    def _cur(self):
        sel = self.tree.selection()
        return self.rowmap.get(sel[0]) if sel else None

    def show_preview(self):
        r = self._cur()
        if not r:
            self._update_pv_empty()
            return
        self._set_pv_buttons(True)
        chunks, total = self.idx.hits_in_file(r["id"], r.get("pattern"), tpattern=r.get("tpattern"))
        self._pv_total = total
        self._pv_key = (r["path"], r.get("mtime"))
        if chunks and os.path.splitext(r["path"])[1].lower() in (".hwp", ".hwt", ".hwpx", ".hwtx", ".pdf") \
                and self._pv_key not in self._pv_cache:
            self._pv_cache[self._pv_key] = None  # 계산 중
            threading.Thread(target=self._calc_pages, args=(self._pv_key,), daemon=True).start()
        self._pv_terms = r.get("terms") if r.get("tpattern") else None
        self._pv_missing = set(r.get("missing") or [])
        self.pv_title.set(r["name"])
        self._update_pv_empty()
        self.pv_path.set("%s   ·   일치 %d곳" % (os.path.dirname(r["path"]), r["hits"]))
        meta = []
        if r.get("docno"):
            meta.append("문서번호 " + r["docno"])
        if r.get("sdate"):
            meta.append("시행 " + r["sdate"])
        if r.get("recv"):
            meta.append("수신 " + r["recv"])
        if r.get("people"):
            meta.append("담당 " + r["people"])
        hv = self.history.get(r["path"])
        if hv:
            meta.append("열어 본 횟수 %d (마지막 %s)" % (hv[0], fmt_time(hv[1])))
        self.pv_meta.set("   ·   ".join(meta))
        lab = status_label(r["status"])
        if lab and not chunks:
            why = {"암호": "암호가 걸린 문서", "보안문서": "문서보안(DRM)이 적용된 문서",
                   "구형HWP": "HWP 3.0 이하 구형 문서", "본문없음": "본문 글자가 없는 문서(스캔 PDF·그림 등)",
                   "대용량 제외": "대용량이라 색인에서 뺀 문서(설정에서 다시 포함 가능)",
                   "PDF 미색인": "PDF 본문 색인을 빼기로 한 문서",
                   "구형 형식": "doc·xls·ppt 같은 구형 오피스 문서(본문 읽기 미지원)"}
            msg = "%s라 본문을 읽을 수 없습니다. 파일명·제목으로 찾은 결과입니다." % why.get(lab, "읽을 수 없는 문서")
            if lab == "PDF 미색인":
                msg += "\n설정에서 ‘PDF 본문 색인 → 항상 포함’으로 바꾸고 색인을 갱신하면 본문도 찾을 수 있습니다."
            if lab == "파일명만":
                msg = "엑셀 파일은 내용을 색인하지 않고 파일명만 색인합니다. 더블클릭하면 파일이 열립니다."
            if lab == "색인 전":
                msg = ("아직 색인하기 전인 파일입니다. 지금은 파일명으로 찾은 결과이고, "
                       "색인이 끝나면 본문도 검색되고 미리보기가 나옵니다. 더블클릭하면 파일이 열립니다.")
            if lab == "오류":
                msg += "\n(%s)" % r["status"][6:]
            self._pv_terms = None
            self._set_preview([(0, msg, [])], label=False)
        else:
            self._set_preview(chunks)

    def _set_preview(self, chunks, label=True):
        pv = self.pv
        pv.configure(state="normal")
        pv.delete("1.0", "end")
        terms = getattr(self, "_pv_terms", None) if label else None
        if terms and chunks:  # 색 안내: 검색어별 색
            pv.insert("end", "검색어 색  ", "legend")
            for k, t in enumerate(terms):
                leg = "leg%d" % (k % len(HL_COLORS))
                if t in getattr(self, "_pv_missing", ()):  # 이 문서에 없는 (선택) 단어
                    pv.insert("end", " %s " % t, ("miss", leg))
                else:
                    pv.insert("end", " %s " % t, ("hl%d" % (k % len(HL_COLORS)), leg))
                pv.insert("end", "  ", "legend")
            if getattr(self, "_pv_missing", None):
                pv.insert("end", "(회색: 이 문서에 없는 단어)", "legend")
            pv.insert("end", "\n\n", "legend")
        self._pv_body = pv.index("end-1c")   # 범례 다음 = 본문 시작 (범례 글자는 이동 대상에서 뺌)
        self._term_pos = {}
        self._pv_chunks = chunks if label else []
        pg = self._pv_cache.get(self._pv_key) if label else None
        for seq, text, spans in chunks:
            if label:
                page = None
                if pg:  # 쪽 번호 (한글·PDF): 묶음 순서가 색인과 같으면 순서로, 아니면 글자로 찾음
                    by_text, order = pg
                    if len(order) == self._pv_total and 0 <= seq < len(order):
                        page = order[seq]
                    if page is None:
                        page = by_text.get(text)
                if page:
                    pv.insert("end", "· %d쪽\n" % page, "sep")
                else:
                    pv.insert("end", "· %d번째 단락\n" % (seq + 1), "sep")
            start = pv.index("end-1c")
            pv.insert("end", text + "\n\n")
            for sp in spans:  # 띄어쓰기 무시·비슷한 말까지 포함된 일치 위치 (+검색어 번호)
                a, b = sp[0], sp[1]
                k = sp[2] % len(HL_COLORS) if terms and len(sp) > 2 else 0
                for tg in ("hl", "hl%d" % k):
                    pv.tag_add(tg, "%s+%dc" % (start, a), "%s+%dc" % (start, b))
        for k in range(len(HL_COLORS)):  # 색 태그 우선순위를 확실히: 검색어 색 < 현재 위치(주황)
            pv.tag_raise("hl%d" % k, "hl")
        pv.tag_raise("cur")
        pv.configure(state="disabled")
        self._hl_pos = -1
        self.jump(1)
        self._pv_find_mark()

    def jump_term(self, k):
        """범례에서 검색어를 누르면 그 단어가 나오는 다음 자리로 이동"""
        pv, body = self.pv, getattr(self, "_pv_body", "1.0")
        rng = pv.tag_ranges("hl%d" % k)
        spots = [(rng[i], rng[i + 1]) for i in range(0, len(rng), 2)
                 if pv.compare(rng[i], ">=", body)]
        terms = getattr(self, "_pv_terms", None) or []
        name = terms[k] if k < len(terms) else ""
        if not spots:
            self._refresh_status("‘%s’는 이 문서에 없습니다" % name)
            return
        pos = (getattr(self, "_term_pos", {}).get(k, -1) + 1) % len(spots)
        self._term_pos[k] = pos
        a, b = spots[pos]
        pv.tag_remove("cur", "1.0", "end")
        pv.tag_add("cur", a, b)
        pv.see(a)
        allr = pv.tag_ranges("hl")        # 이전/다음(F3)도 이 자리에서 이어지게
        for i in range(0, len(allr), 2):
            if pv.compare(allr[i], "==", a):
                self._hl_pos = i // 2
                break
        self._refresh_status("‘%s’ %d / %d" % (name, pos + 1, len(spots)))

    def toggle_pv_find(self, on=None):
        """미리보기 아래 '문서 안 찾기' 줄을 폈다 접었다"""
        open_now = bool(self.pv_findbar.winfo_manager())
        if on is None:
            on = not open_now
        if on:
            if not open_now:
                self.pv_findbar.pack(fill="x", after=self._pv_sep)
            self.pv_find_btn.configure(text="찾기 ▴")
            self.pv_find_ent.focus_set()
            self.pv_find_ent.select_range(0, "end")
        else:
            self.pvfindvar.set("")
            self.pv_find_lbl.set("")
            self.pv_findbar.pack_forget()
            self.pv_find_btn.configure(text="찾기 ▾")
        return "break"

    def _pv_find_mark(self, text=None):
        """미리보기 안에서 찾을 말에 표시를 해 둔다 (조합 중인 한글도 바로 반영)"""
        pv = self.pv
        if not hasattr(self, "pv_find_lbl"):
            return
        pv.tag_remove("find", "1.0", "end")
        pv.tag_remove("findcur", "1.0", "end")
        pv.tag_raise("find")        # 검색어 색·현재 위치 표시보다 위에 보이게
        pv.tag_raise("findcur")
        self._pv_find_spots, self._pv_find_pos = [], -1
        s = (self.pvfindvar.get() if text is None else text).strip()
        if not s:
            self.pv_find_lbl.set("")
            return
        idx = getattr(self, "_pv_body", "1.0")
        while True:
            idx = pv.search(s, idx, stopindex="end", nocase=True)
            if not idx:
                break
            end = "%s+%dc" % (idx, len(s))
            pv.tag_add("find", idx, end)
            self._pv_find_spots.append((idx, end))
            idx = end
        self.pv_find_lbl.set("%d곳" % len(self._pv_find_spots) if self._pv_find_spots else "없음")

    def pv_find(self, step):
        spots = getattr(self, "_pv_find_spots", [])
        if not spots:
            self.pv_find_lbl.set("없음")
            return "break"
        self._pv_find_pos = (getattr(self, "_pv_find_pos", -1) + step) % len(spots)
        a, b = spots[self._pv_find_pos]
        self.pv.tag_remove("findcur", "1.0", "end")
        self.pv.tag_add("findcur", a, b)
        self.pv.see(a)
        self.pv_find_lbl.set("%d / %d" % (self._pv_find_pos + 1, len(spots)))
        return "break"

    def jump(self, step):
        rng = self.pv.tag_ranges("hl")
        n = len(rng) // 2
        if not n:
            return
        self._hl_pos = (self._hl_pos + step) % n
        self.pv.tag_remove("cur", "1.0", "end")
        a, b = rng[self._hl_pos * 2], rng[self._hl_pos * 2 + 1]
        self.pv.tag_add("cur", a, b)
        self.pv.see(a)

    # ------------------------------------------------------------ 파일 동작
    def open_file(self):
        r = self._cur()
        if r:
            cnt, _ = self.history.get(r["path"], (0, 0))
            self.history[r["path"]] = (cnt + 1, time.time())  # 다음 검색부터 위로
            save_history(self.history)
            try:
                os.startfile(r["path"])
            except Exception as e:
                messagebox.showerror(APP_NAME, "열 수 없습니다: %s" % e)

    def open_folder(self):
        r = self._cur()
        if r:
            subprocess.Popen(["explorer", "/select,", r["path"]])

    def copy_path(self):
        r = self._cur()
        if r:
            self.clipboard_clear()
            self.clipboard_append(r["path"])
            self._refresh_status("경로 복사됨")

    def context_menu(self, e):
        if self.tree.identify_region(e.x, e.y) in ("heading", "separator"):  # 제목줄 우클릭 → 열 폭 처음대로
            m = tk.Menu(self, tearoff=0, font=self.f_body)
            m.add_command(label="열 너비 처음대로", command=self.reset_cols)
            try:
                m.tk_popup(e.x_root, e.y_root)
            finally:
                m.grab_release()
            return
        iid = self.tree.identify_row(e.y)
        if iid:
            self.tree.selection_set(iid)
            self.menu.tk_popup(e.x_root, e.y_root)

    def show_adv_help(self):
        messagebox.showinfo(APP_NAME + " · 고급 검색 문법", (
            "단어마다 꼭 있어야 하는지(필수), 없어도 되는지(선택), 얼마나 중요한지 정할 수 있습니다.\n"
            "아무 표시가 없으면 지금처럼 필수(모두 들어 있는 문서만)입니다.\n\n"
            "  단어?        선택 — 없어도 결과에 나옴, 있으면 순위가 올라감 (중요도 0.5)\n"
            "  단어^0.3     선택 — 중요도 0.3 (1보다 작으면 선택)\n"
            "  단어^2       필수 — 중요도 2배 (1 이상이면 필수)\n"
            "  -단어        제외 — 들어 있으면 뺌\n"
            "  \"구문\"?     따옴표 구문에도 똑같이 붙일 수 있음\n\n"
            "예) 어린이집 개인정보 보고 점검? 결과?\n"
            "    → 어린이집·개인정보·보고는 꼭 있어야 하고, 점검·결과는 있으면 위로\n"
            "예) 어린이집^2 개인정보 점검^0.3\n"
            "    → 어린이집을 가장 중요하게, 점검은 없어도 됨\n\n"
            "· 선택 단어가 빠진 문서는 파일명 앞에 [3/5]처럼 일치한 단어 수가 붙습니다.\n"
            "· 미리보기 맨 위 ‘검색어 색’ 줄에서 이 문서에 없는 단어는 회색 취소선으로 보입니다.\n"
            "· 모든 단어를 선택(?)으로 하면 그중 하나라도 있는 문서가 나옵니다 (결과가 많아질 수 있음)."))

    def show_help(self):
        messagebox.showinfo(APP_NAME, (
            "검색 방법\n"
            "  와이파이 서울        두 단어가 파일 안 어디든 모두 들어간 문서\n"
            "  \"업무 분장\"          붙어 있는 구문 그대로\n"
            "  계획 -취소           '취소'가 없는 문서만\n"
            "  ext:hwp,hwpx 예산    확장자 지정\n"
            "  폴더:2024 예산       경로에 '2024'가 들어간 것만\n"
            "  연도:2024 / 연도:2022-2024   수정한 연도로 거르기\n"
            "  담당:홍길동 · 수신:서울시 · 번호:정보통신과-123 · 시행:2024-03   공문 정보로 찾기\n\n"
            "고급 사용 ▾ → ‘고급 검색 문법’: 필수·선택 단어 (예: 어린이집 개인정보 점검? 결과?)\n\n"
            "검색 대상 (검색창 아래 ‘검색’)\n"
            "  내용+제목   문서 본문과 파일명·제목을 모두 찾음 (엑셀 제외)\n"
            "  제목만      본문은 보지 않고 파일명·제목만 찾음 · 빠름 · 엑셀 포함\n\n"
            "자동으로 해 주는 것\n"
            "  · 띄어쓰기 무시: 업무분장 ↔ 업무 분장\n"
            "  · 비슷한 말: 와이파이 ↔ WiFi ↔ 무선랜 (설정 → 비슷한 말 사전 편집)\n"
            "  · 관련도순: 제목·파일명 일치, 단어끼리 가까움, 드문 단어, 최신 문서 우선\n"
            "  · 같은·비슷한 문서 묶기: 계획(최종)·계획(수정)·복사본, 그리고 파일명이 달라도\n"
            "    내용이 80% 이상 같은 문서(월별 현황 등) → 최신 하나 + ▸ 펼치기\n"
            "  · 조사 무시: 와이파이를 → 와이파이\n"
            "  · 내가 열어 본 문서 우선 · 결과가 없으면 오타 교정 제안\n"
            "  · 결과 위 연도·종류·폴더 개수를 누르면 바로 좁혀짐\n\n"
            "단축키\n"
            "  Enter 검색 · Esc 검색 중지(검색 중) / 지우기 · ↓ 결과로 이동 · 더블클릭 열기 · 우클릭 메뉴\n"
            "  Shift+마우스 휠  결과 목록 가로 스크롤 (긴 경로 보기)\n"
            "  F3 / Shift+F3 미리보기에서 다음/이전 일치 · F5 색인 갱신\n\n"
            "지원: 한글(hwp·hwpx·hwt·hwtx·hml, 배포용 포함), PDF(글자 PDF), 워드(docx·docm·dotx),\n"
            "      파워포인트(pptx·pptm·ppsx), 텍스트(txt·md)\n"
            "      압축(zip): 안에 든 한글·워드·파워포인트·텍스트 본문과 파일명 (암호 걸린 zip 제외)\n"
            "탐색기에서 폴더 우클릭 → ‘DocSeek으로 열기’: 그 폴더 안에서 검색\n"
            "      엑셀(xlsx·xlsm·xls·csv)은 파일명만 색인 → ‘제목만’ 검색에서 찾음\n"
            "      doc·ppt(구형)은 파일명으로만 찾음\n"
            "암호·보안(DRM) 문서는 파일명으로만 찾습니다.\n\n"
            "본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.\n"
            "DocSeek v%s · Made by %s · MIT License (설치 폴더 LICENSE·THIRD_PARTY_NOTICES.md)\n색인 위치: %s" % (APP_VER, APP_MAKER, DATA)))

    def report_callback_exception(self, exc, val, tb):
        log_error("".join(traceback.format_exception(exc, val, tb)))

    def on_close(self):
        self.stop_flag = True
        try:
            self.tray.remove()  # 시계 옆 아이콘 정리
        except Exception:
            pass
        try:
            if self.writer:
                self.writer.terminate()
        except Exception:
            pass
        try:
            self.idx.close()
        except Exception:
            pass
        self.destroy()
        os._exit(0)  # 남은 스레드·작업 프로세스 없이 완전 종료


def main():
    multiprocessing.freeze_support()
    if "--register-menu" in sys.argv or "--unregister-menu" in sys.argv:
        reg = "--register-menu" in sys.argv
        try:
            context_menu(reg)
            msg = ("탐색기 폴더 우클릭에 ‘DocSeek으로 열기’를 넣었습니다.\n"
                   "(Windows 11은 우클릭 → ‘더 많은 옵션 표시’ 안에 있습니다)") if reg else "우클릭 메뉴를 뺐습니다."
        except Exception as e:
            msg = "우클릭 메뉴 설정 실패: %s" % e
        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo(APP_NAME, msg, parent=r)
        r.destroy()
        return
    scope = parse_scope(sys.argv[1:])
    if not single_instance(scope):
        return  # 이미 켜진 DocSeek이 요청을 받아 처리
    win_dpi_aware()
    win_app_id()
    migrate_data()
    try:
        App(scope).mainloop()
    except Exception:
        log_error(traceback.format_exc())
        try:
            messagebox.showerror(APP_NAME, "실행 오류. data\\error_log.txt를 확인하세요.")
        except Exception:
            pass


if __name__ == "__main__":
    main()
