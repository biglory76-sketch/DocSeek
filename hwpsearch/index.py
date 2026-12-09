# DocSeek — Copyright (c) 2026 reizel — MIT License (LICENSE 파일 참고)
# 본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""SQLite FTS5(trigram) 기반 본문 색인/검색 — v4

구조
- docs   : 내용 단위. 같은 내용(복사본)은 한 번만 저장 (hash로 판별)
- chunks : 단락 묶음. 원문은 zlib 압축 저장 (미리보기용)
- fts    : 3글자 조각 색인 (contentless — 원문을 중복 저장하지 않음)
- files  : 파일 단위. 같은 doc을 여러 파일이 공유할 수 있음. 공문 정보(문서번호·시행일·수신·사람) 포함
"""
import hashlib
import math
import multiprocessing
import os
import re
import sqlite3
import struct
import time
import zlib
from collections import deque

from .extractors import SUPPORTED, extract

SCHEMA_VER = 4
SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  ext TEXT, size INTEGER, mtime REAL, status TEXT, indexed_at REAL, title TEXT,
  doc_id INTEGER, docno TEXT, sdate TEXT, recv TEXT, people TEXT);
CREATE INDEX IF NOT EXISTS ix_files_doc ON files(doc_id);
CREATE TABLE IF NOT EXISTS docs(
  id INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL, nchunks INTEGER, refs INTEGER);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL, seq INTEGER, z BLOB);
CREATE INDEX IF NOT EXISTS ix_chunks_doc ON chunks(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(content, tokenize='trigram', content='');
CREATE VIRTUAL TABLE IF NOT EXISTS fts_v USING fts5vocab(fts, 'row');
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""

CHUNK_CHARS = 400
FILE_TIMEOUT = 60           # 파일 하나 처리 제한(초)
LARGE_CHUNKS = 300          # 이 이상(약 12만 자)이면 '대용량 문서' — 색인 후 포함 여부를 물음
BYTES_PER_CHUNK = 2600      # 대략적인 단락 묶음 1개당 색인 용량(압축 저장 기준 추정)
CLOUD_ATTRS = 0x1000 | 0x40000 | 0x400000  # OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS
TITLE_ONLY_EXTS = {".xlsx", ".xlsm", ".xls", ".csv"}  # 엑셀: 본문은 읽지 않고 파일명(제목)만 색인
DEFAULT_EXCLUDES = {"$recycle.bin", "system volume information", "windows", "program files",
                    "program files (x86)", "programdata", "appdata", "node_modules", ".git",
                    "__pycache__", ".venv", "venv"}
_HANGUL = re.compile(r"[가-힣]")
_TITLE_RE = re.compile(r"^\s*제\s*목\s*[:：]?\s*(.+)")
# 검색어 끝 조사 (긴 것부터). 남는 말이 2글자 이상일 때만 떼어 냄
_JOSA = sorted(["에서는", "으로서", "으로써", "에게서", "까지", "부터", "에서", "에게", "으로", "처럼", "보다",
                "이나", "이랑", "하고", "은", "는", "이", "가", "을", "를", "의", "에", "와", "과", "도", "만", "로"],
               key=len, reverse=True)


# ---------------------------------------------------------------- 추출 보조
def make_chunks(paras, limit=CHUNK_CHARS):
    out, cur, n = [], [], 0
    for p in paras:
        while len(p) > limit * 2:  # 아주 긴 문단은 잘라서
            if cur:
                out.append("\n".join(cur)); cur, n = [], 0
            out.append(p[:limit]); p = p[limit:]
        if n + len(p) > limit and cur:
            out.append("\n".join(cur)); cur, n = [], 0
        cur.append(p); n += len(p) + 1
    if cur:
        out.append("\n".join(cur))
    return out


def make_title(paras):
    """공문의 '제목 : …' 줄을 우선, 없으면 첫 의미 있는 문단"""
    for p in paras[:60]:
        m = _TITLE_RE.match(p)
        if m and len(m.group(1).strip()) > 1:
            return m.group(1).strip()[:120]
    for p in paras[:8]:
        t = " ".join(p.split())
        if len(t) >= 2:
            return t[:120]
    return ""


_RE_SIHAENG = re.compile(r"시\s*행\s+([^\s(]{2,30}?-\d{1,7})\s*\(\s*(\d{4})\s*[.\-]\s*(\d{1,2})\s*[.\-]\s*(\d{1,2})")
_RE_DOCNO = re.compile(r"([가-힣A-Za-z]{2,15}-\d{2,7})")
_RE_RECV = re.compile(r"^\s*수\s*신\s*(?:자)?\s*[:：]?\s*(.+)")
_RE_PERSON = re.compile(r"(?:주무관|팀장|과장|국장|구청장|부구청장|시장|부시장|담당관|담당자|담당|주사|사무관|서기관|"
                        r"실무관|전문관|기안자|검토자|결재권자|협조자)\s*[:：]?\s*([가-힣]{2,4})(?![가-힣])")
_NOT_NAME = {"전결", "대결", "협조", "검토", "결재", "기안", "담당", "주무관", "팀장", "과장", "국장", "시행", "접수",
             "수신", "참조", "경유", "부서", "업무", "내용", "관련", "우편", "전화", "전송", "공개", "비공개", "사항",
             "직무", "대리", "서명", "보고", "확인"}


def extract_meta(paras):
    """공문 정보: 문서번호, 시행일자(YYYY-MM-DD), 수신, 사람(담당·기안·결재)"""
    docno = sdate = recv = ""
    people = []
    head, tail = paras[:40], paras[-40:]
    for p in head:
        m = _RE_RECV.match(p)
        if m and not recv:
            recv = " ".join(m.group(1).split())[:80]
    for p in tail + head:
        m = _RE_SIHAENG.search(p)
        if m:
            docno = m.group(1)
            sdate = "%s-%02d-%02d" % (m.group(2), int(m.group(3)), int(m.group(4)))
            break
    if not docno:
        for p in tail:
            m = _RE_DOCNO.search(p) if ("시행" in p or "접수" in p) else None
            if m:
                docno = m.group(1)
                break
    for p in tail:
        for m in _RE_PERSON.finditer(p):
            n = m.group(1)
            if n not in _NOT_NAME and n not in people:
                people.append(n)
    return {"docno": docno, "sdate": sdate, "recv": recv, "people": " ".join(people[:12])}


SK_SIZE = 64          # 내용 지문 크기 (가장 작은 해시 64개)
NEAR_DUP = 0.8        # 이 이상 겹치면 '거의 같은 문서'
_TOK = re.compile(r"[0-9A-Za-z가-힣]+")


def sketch(chunks):
    """내용 지문: 연속 두 단어(2-shingle)의 crc32 중 가장 작은 64개 → bytes. 너무 짧으면 None"""
    toks = _TOK.findall(" ".join(chunks).lower())
    if len(toks) < 30:
        return None
    sh = {zlib.crc32((toks[i] + " " + toks[i + 1]).encode("utf-8")) for i in range(len(toks) - 1)}
    if len(sh) < 30:
        return None
    import heapq
    small = sorted(heapq.nsmallest(SK_SIZE, sh))
    return b"".join(x.to_bytes(4, "little") for x in small)


def _sk_vals(b):
    return list(struct.unpack("<%dI" % (len(b) // 4), b[:len(b) // 4 * 4]))


def sketch_sim(a, b):
    """두 지문의 겹침 정도(자카드 추정, 0~1)"""
    return _set_sim(set(_sk_vals(a)), set(_sk_vals(b)))


def _set_sim(va, vb):
    k = min(SK_SIZE, len(va), len(vb))
    if not k:
        return 0.0
    both = va & vb
    if len(both) < NEAR_DUP * k:  # 겹치는 해시가 이 정도도 안 되면 '거의 같은 문서'일 수 없음 → 정렬 생략
        return len(both) / k
    union_small = sorted(va | vb)[:k]
    return sum(1 for x in union_small if x in va and x in vb) / k


def _clean(t):
    return t.encode("utf-8", "replace").decode("utf-8") if t else t


def _work(path, opts=None):
    try:
        st, paras = extract(path, opts)
        chunks = [_clean(x) for x in make_chunks(paras)]
        h = hashlib.sha1("\n\x00".join(chunks).encode("utf-8")).hexdigest() if chunks else None
        meta = extract_meta(paras) if paras else {}
        if chunks:
            meta["sk"] = sketch(chunks)
        return path, st, chunks, _clean(make_title(paras)), meta, h
    except Exception as e:
        return path, "error:%s" % e, [], "", {}, None


def _phrase(t):
    return '"%s"' % t.replace('"', '""')


def _like(t):
    return "%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _z(t):
    return zlib.compress(t.encode("utf-8"), 6)


def _unz(b):
    return zlib.decompress(b).decode("utf-8")


_ASCII_WORD = re.compile(r"[0-9a-z][0-9a-z.\-_+#]*")


def _is_ascii_word(t):
    """arp, tcp/ip 아님, 5g, ipv6 같은 영문·숫자 단어 (띄어쓰기 없는 것)"""
    return bool(_ASCII_WORD.fullmatch(t.lower()))


def _word_re(t):
    """영문 단어가 다른 영문·숫자에 붙지 않고 단독으로 쓰인 경우 (ARP, (ARP), ARP를 → 일치 / sharp, darpa → 아님)"""
    return re.compile(r"(?<![0-9a-z])%s(?![0-9a-z])" % re.escape(t.lower()))


def _kword_re(t):
    """한글 검색어가 단어 첫머리에 온 경우 (앞이 띄어쓰기·기호·줄 시작). 뒤는 조사가 붙어도 됨.
    '수정' → '수정 사항', '(수정)', '수정을' 일치 / '자수정', '협회의(회의)' 같은 단어 속 일치는 아님.
    글자 사이 띄어쓰기는 무시(검색과 같게)"""
    nos = "".join(t.lower().split())
    body = r"\s*".join(re.escape(ch) for ch in nos)
    return re.compile(r"(?<![0-9a-z가-힣])%s" % body)


def schema_version(db_path):
    """색인 파일의 형식 버전 (없으면 None) — 앱 시작 시 재색인 필요 여부 판단용"""
    if not os.path.exists(db_path):
        return None
    try:
        c = sqlite3.connect(db_path, timeout=30)
        try:
            r = c.execute("SELECT v FROM meta WHERE k='ver'").fetchone()
            return int(r[0]) if r else 1
        finally:
            c.close()
    except sqlite3.Error:
        return 0


class SearchStopped(Exception):
    """사용자가 검색을 중지함"""


class Index:
    def __init__(self, db_path, log_path=None, readonly=False):
        """readonly=True: 검색 전용 연결. 색인 중에도 잠금 없이 읽기만 함."""
        self.db_path = db_path
        self.log_path = log_path
        self.pool = None
        self.last_large = []
        # 검색 전용은 자동 커밋: 읽은 뒤 스냅샷을 붙잡지 않아야 최신 색인을 보고, 정리도 막지 않음
        self.con = sqlite3.connect(db_path, timeout=60, check_same_thread=False,
                                   isolation_level=None if readonly else "")
        self.con.executescript("PRAGMA busy_timeout=60000; PRAGMA temp_store=MEMORY; "
                               "PRAGMA cache_size=-65536; PRAGMA mmap_size=268435456;")
        if readonly:
            return
        self.con.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; "
                               "PRAGMA journal_size_limit=67108864;")
        self.con.executescript(SCHEMA)
        if "sk" not in {r[1] for r in self.con.execute("PRAGMA table_info(docs)")}:
            self.con.execute("ALTER TABLE docs ADD COLUMN sk BLOB")  # 내용 지문 (거의 같은 문서 묶기)
            self.con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('sk_todo','1')")
        # 예전 판별에서 '구형 오피스 형식' 오류였던 파일은 새 판별로 다시 처리
        self.con.execute("UPDATE files SET mtime=0 WHERE status='error:구형 오피스 형식(OLE)'")
        if not self.con.execute("SELECT v FROM meta WHERE k='ver'").fetchone():
            self.con.execute("INSERT INTO meta(k,v) VALUES('ver',?)", (str(SCHEMA_VER),))
        self.con.commit()

    # ------------------------------------------------------------ 저장/삭제
    @staticmethod
    def scan(roots, excludes=None, exts=SUPPORTED, stop=None, exclude_paths=()):
        ex = {e.lower() for e in (excludes or DEFAULT_EXCLUDES)}
        exp = {os.path.normcase(os.path.normpath(p)) for p in exclude_paths}
        found, skipped = {}, 0
        stack = [r for r in roots if os.path.normcase(os.path.normpath(r)) not in exp]
        while stack:
            if stop and stop():
                break
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if (e.name.lower() not in ex and not e.name.startswith(".")
                                        and os.path.normcase(e.path) not in exp):
                                    stack.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                n = e.name
                                if n.startswith("~$"):
                                    continue
                                if os.path.splitext(n)[1].lower() in exts:
                                    s = e.stat()
                                    if getattr(s, "st_file_attributes", 0) & CLOUD_ATTRS:
                                        skipped += 1
                                        continue
                                    found[os.path.normpath(e.path)] = (s.st_size, s.st_mtime)
                        except OSError:
                            pass
            except OSError:
                pass
        return found, skipped

    def _drop_doc(self, doc_id):
        c = self.con
        for cid, z in c.execute("SELECT id, z FROM chunks WHERE doc_id=?", (doc_id,)).fetchall():
            c.execute("INSERT INTO fts(fts, rowid, content) VALUES('delete', ?, ?)", (cid, _unz(z) + "\n"))
        c.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        c.execute("DELETE FROM docs WHERE id=?", (doc_id,))

    def _remove(self, fid):
        c = self.con
        row = c.execute("SELECT doc_id FROM files WHERE id=?", (fid,)).fetchone()
        c.execute("DELETE FROM files WHERE id=?", (fid,))
        if row and row[0]:
            d = row[0]
            c.execute("UPDATE docs SET refs=refs-1 WHERE id=?", (d,))
            r = c.execute("SELECT refs FROM docs WHERE id=?", (d,)).fetchone()
            if r and r[0] <= 0:
                self._drop_doc(d)

    def _store(self, path, size, mtime, status, chunks, title="", meta=None, h=None):
        """반환: 새로 만든 doc의 단락 수 (기존 내용을 공유했으면 0)"""
        c = self.con
        meta = meta or {}
        row = c.execute("SELECT id FROM files WHERE path=?", (path,)).fetchone()
        if row:
            self._remove(row[0])
        doc_id, new_chunks = None, 0
        if chunks and h:
            r = c.execute("SELECT id FROM docs WHERE hash=?", (h,)).fetchone()
            if r:  # 같은 내용이 이미 있음 → 공유
                doc_id = r[0]
                c.execute("UPDATE docs SET refs=refs+1 WHERE id=?", (doc_id,))
            else:
                sk = meta.get("sk", False)
                if sk is False:
                    sk = sketch(chunks)
                doc_id = c.execute("INSERT INTO docs(hash,nchunks,refs,sk) VALUES(?,?,1,?)",
                                   (h, len(chunks), sk if sk is not None else b"")).lastrowid
                for i, t in enumerate(chunks):
                    cid = c.execute("INSERT INTO chunks(doc_id,seq,z) VALUES(?,?,?)", (doc_id, i, _z(t))).lastrowid
                    # 끝 줄바꿈: 단락 끝의 2글자 단어도 3글자 조각에 걸리게
                    c.execute("INSERT INTO fts(rowid,content) VALUES(?,?)", (cid, t + "\n"))
                new_chunks = len(chunks)
        c.execute("INSERT INTO files(path,name,ext,size,mtime,status,indexed_at,title,doc_id,docno,sdate,recv,people) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (path, os.path.basename(path), os.path.splitext(path)[1].lower(), size, mtime, status,
                   time.time(), title, doc_id, meta.get("docno", ""), meta.get("sdate", ""),
                   meta.get("recv", ""), meta.get("people", "")))
        return new_chunks

    def _log(self, msg):
        if not self.log_path:
            return
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
        except OSError:
            pass

    def terminate(self):
        """앱 종료 시 작업 프로세스 강제 종료"""
        p = self.pool
        if p is not None:
            try:
                p.terminate()
            except Exception:
                pass

    def mark_names_only(self, paths, status):
        """본문 없이 파일명·제목만 남김 (대용량 제외 'excluded', PDF 미색인 'skipped_pdf')"""
        c = self.con
        for p in paths:
            r = c.execute("SELECT size, mtime, title FROM files WHERE path=?", (p,)).fetchone()
            if r is None:
                try:
                    s = os.stat(p)
                    r = (s.st_size, s.st_mtime, "")
                except OSError:
                    continue
            self._store(p, r[0], r[1], status, [], r[2] or "")
        c.commit()

    def reinclude(self, paths):
        """제외했던 파일을 다음 색인 때 다시 처리하도록 표시"""
        self.con.executemany("UPDATE files SET mtime=0 WHERE path=?", ((p,) for p in paths))
        self.con.commit()

    def fill_sketches(self, progress=None, stop=None):
        """이전에 색인한 문서의 내용 지문을 저장된 본문으로 계산 (처음 한 번)"""
        c = self.con
        todo = [r[0] for r in c.execute("SELECT id FROM docs WHERE sk IS NULL")]
        last = 0.0
        for n, d in enumerate(todo, 1):
            if stop and stop():
                c.commit()
                return
            texts = [_unz(z) for (z,) in c.execute("SELECT z FROM chunks WHERE doc_id=? ORDER BY seq", (d,))]
            c.execute("UPDATE docs SET sk=? WHERE id=?", (sketch(texts) or b"", d))  # b"" = 짧아서 지문 없음
            now = time.time()
            if now - last > 0.5:
                c.commit()
                progress and progress(n, len(todo), "내용 지문 만드는 중 (처음 한 번)")
                last = now
        c.execute("DELETE FROM meta WHERE k='sk_todo'")
        c.commit()

    def update(self, roots, progress=None, stop=None, workers=None, exts=SUPPORTED,
               timeout=FILE_TIMEOUT, exclude_paths=(), excluded_files=(), ask_pdf=None,
               title_only=TITLE_ONLY_EXTS, zip_pdf=False, only=None, on_scan=None, zip_excel=False):
        """roots 아래를 스캔해 바뀐 파일만 다시 색인. progress(done,total,msg).
        excluded_files: 사용자가 뺀 대용량 문서(파일명만 유지)
        ask_pdf(n, bytes): 새로 색인할 PDF가 있을 때 포함 여부를 물음 (True/False)"""
        stop = stop or (lambda: False)
        self.last_large = []
        t0 = time.time()
        if self.con.execute("SELECT 1 FROM docs WHERE sk IS NULL LIMIT 1").fetchone():
            self.fill_sketches(progress, stop)
        if only is not None:
            # 실시간 반영: 바뀐 파일만 (폴더 전체를 훑지 않음)
            progress and progress(0, 0, "바뀐 파일 %d개 반영 중…" % len(only))
            found, cloud = {}, 0
            only = {os.path.normpath(p) for p in only}
            for p in only:
                try:
                    st_ = os.stat(p)
                except OSError:
                    continue
                if os.path.isfile(p) and os.path.splitext(p)[1].lower() in exts \
                        and not os.path.basename(p).startswith("~$"):
                    found[p] = (st_.st_size, st_.st_mtime)
        else:
            progress and progress(0, 0, "폴더 스캔 중…")
            found, cloud = self.scan(roots, exts=exts, stop=stop, exclude_paths=exclude_paths)
        if stop():
            return "중지됨"

        known = {}
        for fid, p, s, m, st in self.con.execute("SELECT id,path,size,mtime,status FROM files"):
            known[p] = (fid, s, m, st)
        if on_scan is not None:  # 아직 색인 안 된 파일 → 파일명으로 먼저 찾을 수 있게 알려 줌
            try:
                on_scan({p: v for p, v in found.items() if p not in known})
            except Exception:
                pass
        if only is not None:
            gone = [known[p][0] for p in only if p in known and p not in found]
        else:
            gone = [fid for p, (fid, s, m, st) in known.items() if p not in found]
        removed, last = 0, 0.0
        for fid in gone:  # 사라진 파일 정리 (조금씩 커밋 → 검색이 막히지 않게)
            if stop():
                self.con.commit()
                return "중지됨"
            self._remove(fid); removed += 1
            now = time.time()
            if now - last > 0.5:
                self.con.commit()
                progress and progress(removed, len(gone), "삭제·제외된 파일 정리 중")
                last = now
        self.con.commit()

        excl = set(excluded_files)

        def changed(p):
            s, m = found[p]
            k = known.get(p)
            return k is None or k[1] != s or abs((k[2] or 0) - m) > 1e-3

        # 대용량 제외 문서: 파일명만 유지
        for p in [p for p in found if p in excl and (changed(p) or known[p][3] != "excluded")]:
            s, m = found[p]
            self._store(p, s, m, "excluded", [], "")
        # 엑셀 등: 본문 없이 파일명만 (예전에 본문까지 색인했던 것도 본문을 지움)
        tonly = {p for p in found if p not in excl and os.path.splitext(p)[1].lower() in title_only}
        n_t = 0
        for p in tonly:
            if changed(p) or known[p][3] != "titleonly":
                if stop():
                    self.con.commit()
                    return "중지됨"
                s, m = found[p]
                self._store(p, s, m, "titleonly", [], "")
                n_t += 1
                if n_t % 500 == 0:
                    self.con.commit()
                    progress and progress(0, 0, "엑셀 파일명 색인 중 %d개" % n_t)
        self.con.commit()
        # titleonly 로 저장돼 있던 파일이 이제 본문 대상이 됨(엑셀 내용 색인 켜기 등) → 다시 읽음
        todo = [p for p in found if p not in excl and p not in tonly
                and (changed(p) or known.get(p, (0, 0, 0, ""))[3] in ("skipped_pdf", "titleonly"))]
        pdfs = [p for p in todo if p.lower().endswith(".pdf")]
        if pdfs and ask_pdf is not None and not stop():
            if not ask_pdf(len(pdfs), sum(found[p][0] for p in pdfs)):
                todo = [p for p in todo if not p.lower().endswith(".pdf")]
                for p in pdfs:  # 파일명으로는 찾을 수 있게
                    if not (p in known and known[p][3] == "skipped_pdf" and not changed(p)):
                        s, m = found[p]
                        self._store(p, s, m, "skipped_pdf", [], "")
                self.con.commit()
        wopts = {"pdf": bool(zip_pdf), "excel": bool(zip_excel)}  # 압축 안 PDF·엑셀 본문 포함 여부
        todo.sort(key=lambda p: found[p][0])  # 작은 파일부터
        total = len(todo)
        progress and progress(0, total, "변경 %d개 색인 시작 (전체 %d개)" % (total, len(found)))
        self._log("색인 시작: 대상 %d, 변경 %d, 클라우드전용 건너뜀 %d" % (len(found), total, cloud))

        done = errors = timeouts = drm = dup = 0
        pending = deque(todo)
        workers = workers or max(1, min(6, (os.cpu_count() or 2) - 1))
        last_ui = last_commit = 0.0
        ctx = multiprocessing.get_context("spawn") if os.name == "nt" else multiprocessing.get_context()

        def save(path, st, chunks, title="", meta=None, h=None):
            nonlocal done, errors, drm, dup
            s, m = found[path]
            try:
                n_new = self._store(path, s, m, st, chunks, title, meta, h)
                if chunks and not n_new:
                    dup += 1
                if n_new >= LARGE_CHUNKS:
                    self.last_large.append((path, n_new))
            except Exception as e:  # 한 파일 문제로 전체가 멈추지 않게
                st = "error:저장 실패 %s" % e
                try:
                    self._store(path, s, m, st, [], "")
                except Exception:
                    pass
            done += 1
            if st.startswith("error"):
                errors += 1
                self._log("오류 %s | %s" % (st, path))
            elif st.startswith("drm"):
                drm += 1
                self._log("보안문서 %s | %s" % (st, path))

        while pending and not stop():
            pool = ctx.Pool(workers, maxtasksperchild=200)
            self.pool = pool
            inflight = {}
            restart = False
            try:
                while (pending or inflight) and not stop():
                    while pending and len(inflight) < workers:
                        p = pending.popleft()
                        inflight[p] = (pool.apply_async(_work, (p, wopts)), time.time())
                    busy = True
                    now = time.time()
                    for p, (ar, ts) in list(inflight.items()):
                        if ar.ready():
                            del inflight[p]
                            busy = False
                            try:
                                path, st, chunks, title, meta, h = ar.get()
                            except Exception as e:
                                path, st, chunks, title, meta, h = p, "error:%s" % e, [], "", {}, None
                            save(path, st, chunks, title, meta, h)
                            if now - ts > 10:
                                self._log("느림 %.0f초 | %s" % (now - ts, p))
                        elif now - ts > timeout:
                            del inflight[p]
                            timeouts += 1
                            save(p, "error:시간초과(%d초)" % timeout, [])
                            restart = True  # 멈춘 프로세스는 풀째 교체
                    if restart:
                        break
                    if now - last_commit > 2:
                        self.con.commit(); last_commit = now
                    if progress and now - last_ui > 0.25:
                        cur = next(iter(inflight), "")
                        progress(done, total, os.path.basename(cur))
                        last_ui = now
                    if busy:
                        time.sleep(0.01)
            finally:
                if restart or stop() or inflight:
                    pool.terminate()
                    for p in inflight:  # 같이 돌던 파일은 다시 처리
                        pending.appendleft(p)
                else:
                    pool.close()
                pool.join()
                self.pool = None
                self.con.commit()

        try:
            self.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        took = time.time() - t0
        msg = "완료: 신규/변경 %d (같은 내용 공유 %d), 삭제 %d, 전체 %d개 · 보안문서 %d · 오류 %d · %.0f초" % (
            done, dup, removed, len(found), drm, errors, took)
        if n_t:
            msg += " · 엑셀 파일명 %d" % n_t
        if stop():
            msg = "중지됨: %d/%d 처리" % (done, total)
        if cloud:
            msg += " · 클라우드전용 %d개 건너뜀" % cloud
        if only is not None and not stop():
            msg = "완료: 자동 반영 · 바뀐 파일 %d · 지운 파일 %d · %.1f초" % (done + n_t, removed, took)
        self._log(msg)
        progress and progress(done, total, msg)
        return msg

    def stats(self):
        r = self.con.execute("SELECT count(*), sum(status='ok'), sum(status='encrypted'), "
                             "sum(status LIKE 'error%'), sum(status LIKE 'drm%'), sum(status='excluded'), "
                             "sum(status='skipped_pdf'), sum(status='titleonly') FROM files").fetchone()
        return {"files": r[0] or 0, "ok": r[1] or 0, "encrypted": r[2] or 0, "error": r[3] or 0,
                "drm": r[4] or 0, "excluded": r[5] or 0, "skipped_pdf": r[6] or 0, "titleonly": r[7] or 0}

    # ------------------------------------------------------------ 검색어 처리
    @staticmethod
    def parse_query(q):
        """공백=AND, "구문", -제외, ext:hwp, 폴더:, 연도:2024(-2025), 담당:/사람:, 수신:, 번호:, 시행:2024
        고급: 단어? = 선택(없어도 됨, 중요도 0.5) · 단어^0.3 = 선택(중요도 0.3) · 단어^2 = 필수(중요도 2배)
        반환 마지막 wt: {검색어: (필수 여부, 중요도)} — 표시가 붙은 단어만"""
        terms, excl, exts, folders, years = [], [], set(), [], None
        fields, wt = {}, {}

        def mark(t, suf):
            if not suf:
                return
            if suf == "?":
                wt[t] = (False, 0.5)
            else:
                try:
                    w = max(0.05, min(5.0, float(suf[1:])))
                except ValueError:
                    return
                wt[t] = (w >= 1.0, w)
        for m in re.finditer(r'(-?)"([^"]+)"(\?|\^\d+(?:\.\d+)?)?|(\S+)', q):
            neg, phrase, suf, word = m.group(1), m.group(2), m.group(3), m.group(4)
            if phrase is not None:
                (excl if neg else terms).append(phrase)
                if not neg:
                    mark(phrase, suf)
                continue
            if not word.startswith("-"):
                mm = re.fullmatch(r"(.+?)(\?|\^\d+(?:\.\d+)?)", word)
                if mm and ":" not in word:
                    word, suf = mm.group(1), mm.group(2)
                    terms.append(word)
                    mark(word, suf)
                    continue
            key, _, val = word.partition(":")
            k = key.lower()
            if val and k in ("ext", "확장자"):
                for e in val.lower().split(","):
                    if e:
                        exts.add("." + e.lstrip("."))
            elif val and k in ("folder", "폴더"):
                folders.append(val)
            elif val and k in ("year", "연도"):
                ys = re.findall(r"\d{4}", val)
                if ys:
                    years = (int(ys[0]), int(ys[-1]))
            elif val and k in ("담당", "사람", "기안", "결재"):
                fields.setdefault("people", []).append(val)
            elif val and k == "수신":
                fields.setdefault("recv", []).append(val)
            elif val and k in ("번호", "문서번호"):
                fields.setdefault("docno", []).append(val)
            elif val and k in ("시행", "시행일"):
                fields.setdefault("sdate", []).append(val.replace(".", "-"))
            elif word.startswith("-") and len(word) > 1:
                excl.append(word[1:])
            else:
                terms.append(word)
        return terms, excl, exts, folders, years, fields, wt

    @staticmethod
    def strip_josa(t):
        """'와이파이를' → '와이파이' (남는 말 2글자 이상일 때만)"""
        if not _HANGUL.search(t[-1:] or ""):
            return t
        for j in _JOSA:
            if t.endswith(j) and len(t) - len(j) >= 2:
                return t[: -len(j)]
        return t

    @staticmethod
    def variants(term, synonyms=None, josa=True):
        """'업무분장' → {'업무분장','업 무분장','업무 분장','업무분 장'} (+ 조사 뗀 말, 비슷한 말과 그 변형)
        josa=False: 조사를 떼지 않음 (검색어 그대로 우선 찾을 때)"""
        t = " ".join(term.lower().split())
        base = {t}
        stem = Index.strip_josa(t) if josa else t
        if stem != t:
            base.add(stem)
        if synonyms:
            for k in {t.replace(" ", ""), stem.replace(" ", "")}:
                for g in synonyms.get(k, ()):
                    base.add(" ".join(g.lower().split()))
        out = set()
        for v in base:
            nos = v.replace(" ", "")
            out.add(v)
            out.add(nos)
            if _HANGUL.search(nos) and 2 <= len(nos) <= 12:
                for i in range(1, len(nos)):
                    out.add(nos[:i] + " " + nos[i:])
        return {v for v in out if v}

    @staticmethod
    def pattern(terms, synonyms=None, josa_terms=()):
        """미리보기 강조용 정규식 (글자 사이 공백 허용). 조사는 실제로 뗀 검색어만"""
        alts = set()
        for t in terms:
            for v in Index.variants(t, synonyms, josa=t in josa_terms):
                nos = v.replace(" ", "")
                if nos:
                    alts.add(r"\s*".join(re.escape(ch) for ch in nos))
        if not alts:
            return None
        return "|".join(sorted(alts, key=len, reverse=True))

    def _grams_with(self, v):
        """2글자 v로 시작하는 3글자 조각들 / 1글자는 그 글자가 든 조각들"""
        if len(v) == 2:
            q = "SELECT term FROM fts_v WHERE term >= ? AND term < ? LIMIT 3000"
            return [r[0] for r in self.con.execute(q, (v, v + "\U0010ffff"))]
        return [r[0] for r in self.con.execute("SELECT term FROM fts_v WHERE instr(term, ?) > 0 LIMIT 3000", (v,))]

    def _match_expr(self, term, synonyms=None, josa=True):
        """FTS MATCH 식 (변형들을 OR)"""
        parts = set()
        for v in self.variants(term, synonyms, josa):
            if len(v) >= 3:
                parts.add(_phrase(v))
            else:
                parts.update(_phrase(g) for g in self._grams_with(v))
        return " OR ".join(sorted(parts))

    def _term_docs(self, term, synonyms=None, josa=True):
        """검색어가 들어 있는 (단락 id, doc id) 목록"""
        expr = self._match_expr(term, synonyms, josa)
        if not expr:
            return []
        return self.con.execute("SELECT c.id, c.doc_id FROM fts JOIN chunks c ON c.id=fts.rowid "
                                "WHERE fts MATCH ?", (expr,)).fetchall()

    def _name_files(self, term, synonyms=None, josa=True):
        """(파일명에 있는 파일, 제목에 있는 파일) — 띄어쓰기 무시"""
        pats = set()
        for v in self.variants(term, synonyms, josa):
            if _is_ascii_word(v):
                pats.add((v, False))                 # 영문 단어: 띄어쓰기 그대로
            elif v.replace(" ", ""):
                pats.add((v.replace(" ", ""), True))  # 한글 등: 띄어쓰기 무시
        if not pats:
            return set(), set()
        pats = sorted(pats)
        cn = " OR ".join(("replace(lower(name),' ','') LIKE ? ESCAPE '\\'" if strip else
                          "lower(name) LIKE ? ESCAPE '\\'") for _, strip in pats)
        ct = " OR ".join(("replace(lower(coalesce(title,'')),' ','') LIKE ? ESCAPE '\\'" if strip else
                          "lower(coalesce(title,'')) LIKE ? ESCAPE '\\'") for _, strip in pats)
        args = [_like(n) for n, _ in pats]
        in_name, in_title = set(), set()
        for fid, a, b in self.con.execute("SELECT id, (%s), (%s) FROM files WHERE (%s) OR (%s)" % (cn, ct, cn, ct),
                                          args * 4):
            if a:
                in_name.add(fid)
            if b:
                in_title.add(fid)
        return in_name, in_title

    ADJ_TOP = 300        # 가까운 정도를 따져 볼 상위 문서 수
    ADJ_CHUNKS = 4       # 문서당 들여다볼 단락 수

    @staticmethod
    def _min_span(text, regs):
        """모든 검색어가 함께 들어가는 가장 짧은 구간의 길이. 하나라도 없으면 None"""
        spans = []
        for i, rg in enumerate(regs):
            n = 0
            for m in rg.finditer(text):
                spans.append((m.start(), m.end(), i))
                n += 1
                if n >= 300:
                    break
            if not n:
                return None
        spans.sort()
        k = len(regs)
        cnt = [0] * k
        have = 0
        best = None
        left = 0
        for right in range(len(spans)):
            i = spans[right][2]
            cnt[i] += 1
            if cnt[i] == 1:
                have += 1
            while have == k:
                w = spans[right][1] - spans[left][0]
                if best is None or w < best:
                    best = w
                j = spans[left][2]
                cnt[j] -= 1
                if cnt[j] == 0:
                    have -= 1
                left += 1
        return best

    @classmethod
    def _gap(cls, text, regs, ideal):
        """검색어 사이에 끼어 있는 글자 수 (0이면 바로 붙어 있음). 없으면 None"""
        if not text:
            return None
        w = cls._min_span(text.lower(), regs)
        return None if w is None else max(0, w - ideal)

    WORD_CHUNK_CAP = 20000
    KWORD_CHUNK_CAP = 8000   # 한글 단어 첫머리 판정: 단락이 이보다 많으면(아주 흔한 말) 판정 생략 — 속도 유지

    def _word_chunk_docs(self, chunk_ids, wre, cap=None):
        """본문 단락 중 단어가 단독으로 쓰인 단락 수 → {doc_id: 개수}. 너무 많으면 None(판정 생략)"""
        ids = list(chunk_ids)
        if len(ids) > (cap or self.WORD_CHUNK_CAP):
            return None
        out = {}
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            q = "SELECT doc_id, z FROM chunks WHERE id IN (%s)" % ",".join("?" * len(part))
            for d, z in self.con.execute(q, part):
                try:
                    if wre.search(_unz(z).lower()):
                        out[d] = out.get(d, 0) + 1
                except Exception:
                    pass
        return out

    def _word_names(self, fids, wre):
        """파일명·제목에 단어가 단독으로 쓰인 파일 → (파일명 일치, 제목 일치)"""
        wn, wt = set(), set()
        ids = list(fids)
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            q = "SELECT id, lower(name), lower(coalesce(title,'')) FROM files WHERE id IN (%s)" % ",".join("?" * len(part))
            for fid, n, t in self.con.execute(q, part):
                if wre.search(n):
                    wn.add(fid)
                if wre.search(t):
                    wt.add(fid)
        return wn, wt

    # ------------------------------------------------------------ 검색
    def search(self, query, include_name=True, same_para=False, scope=None, since=None,
               synonyms=None, ext_filter=None, exclude=None, history=None, title_only=False, stop=None,
               until=None):
        """관련도 순 전체 결과 (list, 개수).
        관련도 = 본문 일치(드문 단어 가중, 긴 문서 보정) + 파일명·제목 일치 + 단어 근접 + 최신
               + 내가 열어 본 기록(횟수·최근)
        title_only=True: 본문은 보지 않고 파일명·제목만 (엑셀 포함)
        title_only=False: 본문 검색 — 파일명만 색인한 엑셀(titleonly)은 뺌"""
        terms, excl, exts, folders, years, fields, wt = self.parse_query(query)
        required = [t for t in terms if wt.get(t, (True, 1.0))[0]]
        if not terms and not exts and not folders and not years and not fields:
            return [], 0
        if ext_filter is not None:
            exts = (exts & set(ext_filter)) if exts else set(ext_filter)
            if not exts:
                return [], 0
        if exclude:
            excl = excl + [w for w in exclude if w]

        doc_files = {}
        for fid, d in self.con.execute("SELECT id, doc_id FROM files WHERE doc_id IS NOT NULL"):
            doc_files.setdefault(d, []).append(fid)

        per_term = []
        cand = None
        opt_any = None
        josa_used = set()
        stop = stop or (lambda: False)
        for t in terms:
            if stop():
                raise SearchStopped()
            # 1) 검색어 그대로(띄어쓰기 무시 + 비슷한 말) 먼저
            rows = [] if title_only else self._term_docs(t, synonyms, josa=False)
            # 파일명·제목 일치는 순위에는 항상 반영. include_name은 '파일명에만 있는 문서도 결과에 넣을지'만 결정
            in_name, in_title = self._name_files(t, synonyms, josa=False)
            # 2) 그대로는 하나도 없을 때만 조사를 뗀 말로 ('와이파이를' → '와이파이')
            if not rows and not in_name and not in_title and Index.strip_josa(t.lower()) != t.lower():
                josa_used.add(t)
                rows = [] if title_only else self._term_docs(t, synonyms, josa=True)
                in_name, in_title = self._name_files(t, synonyms, josa=True)
            # 검색어와 글자 그대로 같은 일치(비슷한 말·조사 뗀 말 아님) — 순위에서 우선
            plain = bool(synonyms) or t in josa_used
            ex_rows = (self._term_docs(t, None, josa=False) if plain else rows) if not title_only else []
            ex_name, ex_title = self._name_files(t, None, josa=False) if plain else (in_name, in_title)
            cnt_doc, chunks = {}, set()
            for cid, d in rows:
                cnt_doc[d] = cnt_doc.get(d, 0) + 1
                chunks.add(cid)
            ex_doc = {}
            for cid, d in ex_rows:
                ex_doc[d] = ex_doc.get(d, 0) + 1
            cnt, cnt_ex = {}, {}
            for d, n in cnt_doc.items():
                for fid in doc_files.get(d, ()):
                    cnt[fid] = n
            for d, n in ex_doc.items():
                for fid in doc_files.get(d, ()):
                    cnt_ex[fid] = n
            word = None
            if _is_ascii_word(t):
                wre = _word_re(t)
                wd = self._word_chunk_docs([cid for cid, _ in ex_rows], wre)
                if wd is not None:
                    wcnt = {}
                    for d, n in wd.items():
                        for fid in doc_files.get(d, ()):
                            wcnt[fid] = n
                    word = (wcnt,) + self._word_names(ex_name | ex_title, wre)
            kword = None
            if word is None and _HANGUL.search(t) and not title_only:
                # 한글: 단어 첫머리 일치(수정 사항·수정을)는 전부, 단어 속 일치(자수정·협회의)는 반만 점수
                # 순위만 조정하고 결과에서 빼지는 않음 (개인정보보호 속 '보호'처럼 붙여 쓴 복합어도 있으므로)
                kre = _kword_re(t)
                kd = self._word_chunk_docs([cid for cid, _ in ex_rows], kre, self.KWORD_CHUNK_CAP)
                if kd is not None:
                    kcnt = {}
                    for d, n in kd.items():
                        for fid in doc_files.get(d, ()):
                            kcnt[fid] = n
                    kword = (kcnt,) + self._word_names(ex_name | ex_title, kre)
            files = set(cnt) | ((in_name | in_title) if (include_name or title_only) else set())
            if not wt.get(t, (True, 1.0))[0]:  # 선택 단어: 후보를 좁히지 않음 (모두 선택이면 하나라도 있으면 후보)
                opt_any = files if opt_any is None else opt_any | files
                per_term.append((t, cnt, (in_name, in_title, ex_name, ex_title), chunks, cnt_ex, word, kword))
                continue
            cand = files if cand is None else cand & files
            per_term.append((t, cnt, (in_name, in_title, ex_name, ex_title), chunks, cnt_ex, word, kword))
            if not cand:
                return [], 0
        if cand is None:  # 필수 단어가 없음 → 선택 단어 중 하나라도 있는 문서
            cand = opt_any if opt_any is not None else None
            if cand is not None and not cand:
                return [], 0
        co = {}
        near = [pt for pt in per_term if pt[0] in required] if required and len(required) >= 2 else per_term
        if len(near) >= 2:  # 필수 단어(모두 선택이면 전부)가 한 단락에 함께 있는 횟수
            common = set.intersection(*(pt[3] for pt in near))
            if common:
                for d, n in self._chunks_to_docs(common).items():
                    for fid in doc_files.get(d, ()):
                        co[fid] = n
            if same_para and not title_only:
                cand = cand & set(co)
                if not cand:
                    return [], 0
        if excl and cand is not None:
            for t in excl:
                if title_only:  # 제목만: 파일명·제목에 제외어가 있으면 뺌
                    a, b = self._name_files(t, synonyms)
                    cand.difference_update(a | b)
                    continue
                for _, d in self._term_docs(t, synonyms):
                    cand.difference_update(doc_files.get(d, ()))

        sql = ("SELECT f.id,f.path,f.name,f.mtime,f.size,f.status,f.title,f.ext,coalesce(d.nchunks,0),"
               "f.docno,f.sdate,f.recv,f.people,d.sk FROM files f LEFT JOIN docs d ON d.id=f.doc_id")
        if cand is not None:
            if not cand:
                return [], 0
            self.con.execute("CREATE TEMP TABLE IF NOT EXISTS hit(id INTEGER PRIMARY KEY)")
            self.con.execute("DELETE FROM hit")
            self.con.executemany("INSERT INTO hit VALUES(?)", ((i,) for i in cand))
            sql += " WHERE f.id IN (SELECT id FROM hit)"
        rows = self.con.execute(sql).fetchall()

        n_files = max(1, self.con.execute("SELECT count(*) FROM files").fetchone()[0])
        idf = [math.log(1 + n_files / (1 + len(pt[1]))) * wt.get(pt[0], (True, 1.0))[1] for pt in per_term]
        mean_idf = sum(idf) / len(idf) if idf else 1.0
        now = time.time()
        if years:
            y0 = time.mktime((years[0], 1, 1, 0, 0, 0, 0, 0, -1))
            y1 = time.mktime((years[1] + 1, 1, 1, 0, 0, 0, 0, 0, -1))
        scope_n = scope.replace("/", "\\").lower().rstrip("\\") + "\\" if scope else None
        fl = [f.lower() for f in folders]
        pat = self.pattern(terms, synonyms, josa_used)
        # 미리보기에서 검색어마다 다른 색: 검색어별 정규식을 이름 붙은 묶음으로 (t0|t1|…)
        tpat = None
        if len(terms) >= 2:
            parts = []
            for k, t in enumerate(terms):
                pk = self.pattern([t], synonyms, josa_used)
                if pk:
                    parts.append("(?P<t%d>%s)" % (k, pk))
            tpat = "|".join(parts) or None
        # 검색어끼리 가까이 붙어 있는 문서를 더 높이 (정보공개 매뉴얼 > 정보공개…(먼 거리)…매뉴얼)
        adj_terms = [pt[0] for pt in near] if len(near) >= 2 else []
        adj_regs, adj_ideal = [], 0
        for t in adj_terms:
            pk = self.pattern([t], synonyms, josa_used)
            if not pk:
                adj_regs = []
                break
            try:
                adj_regs.append(re.compile(pk))
            except re.error:
                adj_regs = []
                break
            adj_ideal += len(t.replace(" ", ""))
        if len(adj_regs) < 2:
            adj_regs = []
        history = history or {}
        res = []
        if stop():
            raise SearchStopped()
        for n_row, (fid, path, name, mtime, size, st, title, ext, nch, docno, sdate, recv, people, sk) in enumerate(rows):
            if not n_row & 1023 and stop():
                raise SearchStopped()
            if exts and ext not in exts:
                continue
            if not title_only and st == "titleonly":
                continue
            if scope_n and not path.replace("/", "\\").lower().startswith(scope_n):
                continue
            if fl and not all(f in path.lower() for f in fl):
                continue
            m = mtime or 0
            if since and m < since:
                continue
            if until and m >= until:  # 기간 끝(끝일 다음 날 0시) 이후 수정은 뺌
                continue
            if years and not (y0 <= m < y1):
                continue
            if fields:
                vals = {"people": people or "", "recv": recv or "", "docno": docno or "", "sdate": sdate or ""}
                if not all(all(x.lower() in vals[k].lower() for x in xs) for k, xs in fields.items()):
                    continue
            hits = content = name_b = 0.0
            wtier = 0  # 영문 검색어가 단독 단어로 들어 있는 개수 → 이것이 많은 문서가 먼저
            missing = []
            for k, (t, cnt, names, _, cnt_ex, word, kword) in enumerate(per_term):
                c = cnt.get(fid, 0)
                if wt and not c and fid not in names[0] and fid not in names[1]:
                    missing.append(t)
                ce = min(cnt_ex.get(fid, 0), c) if c else cnt_ex.get(fid, 0)
                hits += c
                syn = 0.35 * math.log1p(min(max(c - ce, 0), 30))
                if word is not None:
                    # 영문 단어: 단독으로 쓰인 일치(ARP)는 전부, 다른 단어 속 일치(sharp·darpa)는 25%만
                    wc = min(word[0].get(fid, 0), ce)
                    content += idf[k] * (math.log1p(min(wc, 30)) + 0.15 * math.log1p(min(ce - wc, 30)) + syn)
                elif kword is not None:
                    kc = min(kword[0].get(fid, 0), ce)
                    content += idf[k] * (math.log1p(min(kc, 30)) + 0.5 * math.log1p(min(ce - kc, 30)) + syn)
                else:
                    # 검색어 그대로 일치는 전부, 비슷한 말·조사 뗀 말로만 일치한 부분은 35%만 (반복 효과는 상한)
                    content += idf[k] * (math.log1p(min(ce, 30)) + syn)
                in_name, in_title, ex_name, ex_title = names
                if word is not None:
                    fn = 1.0 if fid in word[1] else 0.15      # 파일명에 단독 단어로 있을 때만 전부
                    ft = 1.0 if fid in word[2] else 0.15
                    if wc or fid in word[1] or fid in word[2]:
                        wtier += 1
                elif kword is not None:
                    fn = 1.0 if fid in kword[1] else 0.6      # 파일명·제목도 단어 첫머리 일치를 더 높게
                    ft = 1.0 if fid in kword[2] else 0.6
                else:
                    fn = ft = 1.0
                if fid in in_name:  # 파일명 일치가 가장 강한 신호
                    w = 4.0 if fid in in_title else 3.0
                    name_b += w * idf[k] * (fn if fid in ex_name else 0.6)  # 비슷한 말로만 일치하면 낮춤
                elif fid in in_title:  # 제목(첫 줄)만 일치
                    name_b += 1.5 * idf[k] * (ft if fid in ex_title else 0.6)
            norm = 1 + 0.5 * math.log1p(nch or 0)  # 긴 문서(로그·설명서 등) 보정
            prox = 1.5 * mean_idf * math.log1p(co.get(fid, 0)) if co else 0
            adj = 0.0
            if adj_regs:  # 검색어가 가장 가까이 붙어 있는 곳 한 군데만 가산 (파일명 > 제목 > 본문)
                g = self._gap(name, adj_regs, adj_ideal)
                if g is not None:
                    adj = 3.0 * mean_idf * math.exp(-g / 18.0)
                g = self._gap(title or "", adj_regs, adj_ideal)
                if g is not None:
                    adj = max(adj, 2.3 * mean_idf * math.exp(-g / 18.0))
            recency = 0.8 * math.exp(-max(0, now - m) / (86400 * 1095)) if m else 0
            hb = 0.0
            hv = history.get(path)
            if hv:  # 다시 찾기: 자주·최근 연 문서 우선
                cnt_open, last_open = hv
                hb = 1.2 * math.log1p(cnt_open) + 1.5 * math.exp(-max(0, now - last_open) / (86400 * 45))
            score = content / norm + name_b + prox + adj + recency + hb
            res.append({"id": fid, "path": path, "name": name, "mtime": mtime, "size": size,
                        "status": st or "", "title": title or "", "terms": terms, "pattern": pat, "tpattern": tpat,
                        "hits": int(hits), "score": score, "opened": bool(hv), "ext": ext,
                        "docno": docno or "", "sdate": sdate or "", "recv": recv or "", "people": people or "",
                        "sk": sk or None, "wtier": wtier, "missing": missing, "adj": adj,
                        # 본문을 읽은 문서(ok)가 먼저, 미색인·보안·암호·대용량 제외 등 파일명으로만 걸린 문서는 뒤로
                        # ('제목만' 검색은 모두 파일명 기준이라 구분 안 함)
                        "body": 1 if (title_only or st == "ok") else 0})
        if adj_regs and common and res:
            self._adj_body(res, common, adj_regs, adj_ideal, mean_idf, stop)
        # 파일명으로만 걸린 문서(PDF 미색인·보안문서 등)도 관련도 순서에 함께 둠
        res.sort(key=lambda r: (r["wtier"], r["score"], r["mtime"] or 0), reverse=True)
        return res, len(res)

    def _adj_body(self, res, common, regs, ideal, mean_idf, stop=None):
        """상위 문서의 본문 단락을 열어 검색어가 얼마나 붙어 있는지 보고 점수에 더함"""
        top = sorted(res, key=lambda r: r["score"], reverse=True)[:self.ADJ_TOP]
        ids = [r["id"] for r in top]
        docs = {}
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            q = "SELECT id, doc_id FROM files WHERE id IN (%s) AND doc_id IS NOT NULL" % ",".join("?" * len(part))
            for fid, d in self.con.execute(q, part):
                docs.setdefault(d, []).append(fid)
        if not docs:
            return
        want = []
        dl = list(docs)
        for i in range(0, len(dl), 400):
            part = dl[i:i + 400]
            q = "SELECT id, doc_id FROM chunks WHERE doc_id IN (%s)" % ",".join("?" * len(part))
            per = {}
            for cid, d in self.con.execute(q, part):
                if cid in common and len(per.setdefault(d, [])) < self.ADJ_CHUNKS:
                    per[d].append(cid)
            for d, cs in per.items():
                want.extend((c, d) for c in cs)
        if not want:
            return
        best = {}
        cmap = dict(want)
        wl = [c for c, _ in want]
        for i in range(0, len(wl), 900):
            if stop is not None and stop():
                return
            part = wl[i:i + 900]
            q = "SELECT id, z FROM chunks WHERE id IN (%s)" % ",".join("?" * len(part))
            for cid, z in self.con.execute(q, part):
                try:
                    g = self._gap(_unz(z), regs, ideal)
                except Exception:
                    g = None
                if g is not None:
                    d = cmap[cid]
                    if d not in best or g < best[d]:
                        best[d] = g
        if not best:
            return
        bonus = {}
        for d, g in best.items():
            b = 2.0 * mean_idf * math.exp(-g / 18.0)
            for fid in docs.get(d, ()):
                bonus[fid] = b
        for r in top:
            b = bonus.get(r["id"], 0.0)
            if b > r["adj"]:          # 파일명·제목보다 본문이 더 가까우면 그쪽으로 (겹쳐 더하지 않음)
                r["score"] += b - r["adj"]
                r["adj"] = b

    def _chunks_to_docs(self, chunk_ids):
        out = {}
        ids = list(chunk_ids)
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            q = "SELECT doc_id, count(*) FROM chunks WHERE id IN (%s) GROUP BY doc_id" % ",".join("?" * len(part))
            for d, n in self.con.execute(q, part):
                out[d] = out.get(d, 0) + n
        return out

    def hits_in_file(self, fid, pattern, max_chunks=300, tpattern=None):
        """파일 안에서 검색어(변형 포함)가 들어간 단락들 (seq, text, [(시작,끝,검색어번호)…])
        tpattern(검색어별 이름 묶음 t0,t1…)이 있으면 어느 검색어와 일치했는지도 알려 줌"""
        rows = self.con.execute("SELECT c.seq, c.z FROM files f JOIN chunks c ON c.doc_id=f.doc_id "
                                "WHERE f.id=? ORDER BY c.seq", (fid,)).fetchall()
        rx = None
        if tpattern:
            try:
                rx = re.compile(tpattern, re.I)
            except re.error:
                rx = None
        if rx is None and pattern:
            rx = re.compile(pattern, re.I)
        out = []
        for seq, z in rows:
            text = _unz(z)
            spans = [m.span() + (int(m.lastgroup[1:]) if m.lastgroup else 0,)
                     for m in rx.finditer(text)] if rx else []
            if not rx or spans:
                out.append((seq, text, spans))
                if len(out) >= max_chunks:
                    break
        return out, len(rows)

    # ------------------------------------------------------------ 오타 제안
    def _gram_ok(self, w):
        """w의 3글자 조각이 모두 색인에 있는지"""
        for i in range(len(w) - 2):
            if not self.con.execute("SELECT 1 FROM fts_v WHERE term=?", (w[i:i + 3],)).fetchone():
                return False
        return True

    def _count(self, w):
        return self.con.execute("SELECT count(*) FROM fts WHERE fts MATCH ?", (_phrase(w),)).fetchone()[0]

    def suggest(self, term, limit=0.6):
        """'와이파아' → '와이파이' (한 글자 바꾸기·넣기·빼기 중 색인에 실제로 가장 많은 것)
        limit초를 넘기면 진행 중인 SQL까지 끊고 포기 — 결과가 적을 때(종류를 좁혔을 때 등) 검색이 느려지지 않게"""
        deadline = time.time() + limit
        self.con.set_progress_handler(lambda: 1 if time.time() > deadline else 0, 2000)
        try:
            return self._suggest(term, deadline)
        except sqlite3.OperationalError as e:
            if "interrupt" in str(e).lower():
                return None
            raise
        finally:
            self.con.set_progress_handler(None, 0)

    def _suggest(self, term, deadline):
        w = term.lower().replace(" ", "")
        if len(w) < 3 or len(w) > 12 or not _HANGUL.search(w) or self._count(w) > 0:
            return None  # 한글 낱말만 (영문 자판 입력 등은 제외)
        cands = set()
        for i in range(len(w) + 1):
            if time.time() > deadline:
                return None
            left = w[max(0, i - 2):i]
            opts = set()
            if len(left) == 2:  # 앞 두 글자 뒤에 실제로 오는 글자들
                opts.update(g[2] for g in self._grams_with(left))
            # (첫 글자 바꾸기는 색인 어휘 110만여 개를 전부 훑어야 해서(3초 이상) 하지 않음)
            for ch in opts:
                if ch.isspace():
                    continue
                cands.add(w[:i] + ch + w[i:])              # 넣기
                if i < len(w) and ch != w[i]:
                    cands.add(w[:i] + ch + w[i + 1:])      # 바꾸기
            if i < len(w) and len(w) > 3:
                cands.add(w[:i] + w[i + 1:])               # 빼기
        scored = []
        for c in cands:
            if time.time() > deadline:
                break
            if len(c) >= 3 and c != w and _HANGUL.search(c) and self._gram_ok(c):
                scored.append(c)
        best, best_n = None, 0
        for c in scored[:80]:
            if time.time() > deadline:
                break
            n = self._count(c)
            if n > best_n:
                best, best_n = c, n
        return best

    # ------------------------------------------------------------ 관리
    def reclaimable_mb(self):
        fl = self.con.execute("PRAGMA freelist_count").fetchone()[0]
        ps = self.con.execute("PRAGMA page_size").fetchone()[0]
        return fl * ps / 1048576

    def compact(self):
        """빈 공간 반납 (색인 중이 아닐 때만)"""
        self.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.con.execute("VACUUM")
        self.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def close(self):
        self.con.close()


# ---------------------------------------------------------------- 버전 묶기
_VER_MARK = re.compile(
    r"\((?:\d{1,2}|안|최종|수정|사본)\)|\[(?:\d{1,2}|최종|수정)\]|최최종|진짜\s*최종|최종본?|수정본?|수정\s*\d*|"
    r"복사본|사본|(?:[_\s\-]안|\(안\))$|final|rev\.?\s*\d*|ver\.?\s*\d+(?:\.\d+)*|v\d+(?:\.\d+)*|"
    r"[_\-\s]?\(?(?:19|20)?\d{6}\)?$", re.I)


def version_key(name):
    """'계획(최종) - 복사본.hwp' / '계획_v2.hwpx' / '계획 (1).pdf' → '계획'"""
    stem = os.path.splitext(name)[0].lower()
    prev = None
    while prev != stem:  # 표식이 여러 개 붙은 경우 반복 제거
        prev = stem
        stem = _VER_MARK.sub("", stem).strip(" _-.")
    key = re.sub(r"[^0-9a-z가-힣]", "", stem)
    return key if len(key) >= 2 else name.lower()


def group_versions(results, near=True):
    """같은 문서의 여러 버전을 묶음.
    1) 파일명이 같은 문서(띄어쓰기·기호·(최종)·복사본·날짜 꼬리 무시)
    2) 내용이 거의 같은 문서(내용 지문 80% 이상 겹침) — 파일명이 달라도
    대표 = 가장 최근 수정본. 그룹 순서 = 가장 높은 관련도."""
    n = len(results)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    first = {}
    for i, r in enumerate(results):
        k = version_key(r["name"])
        if k in first:
            union(first[k], i)
        else:
            first[k] = i
    if near:
        buckets, sets = {}, {}
        for i, r in enumerate(results):
            sk = r.get("sk")
            if sk:
                vals = _sk_vals(sk)  # 한 번만 풀어 둠 (비교 때마다 다시 풀면 느림)
                sets[i] = set(vals)
                for v in vals[:6]:  # 가장 작은 해시 몇 개를 공유하면 후보
                    buckets.setdefault(v, []).append(i)
        checked = set()
        for lst in buckets.values():
            if len(lst) < 2 or len(lst) > 60:
                continue
            for a in range(len(lst)):
                for b in range(a + 1, len(lst)):
                    i, j = lst[a], lst[b]
                    if (i, j) in checked or find(i) == find(j):
                        continue
                    checked.add((i, j))
                    if _set_sim(sets[i], sets[j]) >= NEAR_DUP:
                        union(i, j)
    groups, order = {}, []
    for i, r in enumerate(results):
        g = find(i)
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append(r)
    out = []
    for g in order:
        lst = groups[g]
        lst.sort(key=lambda r: (r["status"] == "ok", r["mtime"] or 0), reverse=True)
        out.append(lst)
    return out
