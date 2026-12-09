# DocSeek — Copyright (c) 2026 reizel — MIT License (LICENSE 파일 참고)
# 본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""문서 본문 추출. 반환: (상태, 문단 리스트). 상태: ok / encrypted / empty / error:<메시지>"""
import os
import re
import struct
import tempfile
import time
import zipfile
import zlib
from xml.etree.ElementTree import iterparse

from .cfb import CFB
from .aes import aes128_ecb_decrypt

# 본문까지 읽는 형식 + 파일명으로만 찾는 구형 형식(NAME_ONLY)
NAME_ONLY = {".doc", ".xls", ".ppt"}
SUPPORTED = {".hwp", ".hwpx", ".hwt", ".hwtx", ".hml",
             ".docx", ".docm", ".dotx", ".pptx", ".pptm", ".ppsx", ".xlsx", ".xlsm",
             ".txt", ".md", ".csv", ".pdf", ".zip"} | NAME_ONLY

# ---------------------------------------------------------------- HWP 5.x
TAG_PARA_TEXT = 67
TAG_DISTRIBUTE_DOC_DATA = 28
# 확장/인라인 컨트롤(8 wchar = 16바이트 차지)
_EXT_CTRL = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def _records(data):
    p, n = 0, len(data)
    while p + 4 <= n:
        h = struct.unpack_from("<I", data, p)[0]
        p += 4
        tag = h & 0x3FF
        size = (h >> 20) & 0xFFF
        if size == 0xFFF:
            if p + 4 > n:
                break
            size = struct.unpack_from("<I", data, p)[0]
            p += 4
        yield tag, data[p:p + size]
        p += size


def _para_text(b):
    out = []
    i, n = 0, len(b) // 2
    while i < n:
        c = b[i * 2] | (b[i * 2 + 1] << 8)
        if c < 32:
            if c in _EXT_CTRL:
                if c == 9:
                    out.append("\t")
                i += 8
                continue
            if c in (10, 13):
                out.append("\n")
            elif c == 24:
                out.append("-")
            elif c in (30, 31):
                out.append(" ")
            i += 1
            continue
        out.append(chr(c))
        i += 1
    # 서로게이트 쌍(이모지·확장한자 등)을 올바른 문자로 합치고, 짝 없는 것은 대체문자로
    return "".join(out).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _msvc_rand(seed):
    state = seed & 0xFFFFFFFF
    while True:
        state = (state * 214013 + 2531011) & 0xFFFFFFFF
        yield (state >> 16) & 0x7FFF


def _distribution_key(rec):
    """배포용 문서 DISTRIBUTE_DOC_DATA(256바이트)에서 AES 키 16바이트를 구함."""
    data = bytearray(rec[:256])
    seed = struct.unpack_from("<I", data, 0)[0]
    rnd = _msvc_rand(seed)
    mask = bytearray()
    while len(mask) < 256:
        a = next(rnd) & 0xFF
        cnt = (next(rnd) & 0x0F) + 1
        mask += bytes([a]) * cnt
    for i in range(4, 256):
        data[i] ^= mask[i]
    off = 4 + (seed & 0x0F)
    return bytes(data[off:off + 16])


def _inflate(b):
    try:
        return zlib.decompress(b, -15)
    except zlib.error:
        d = zlib.decompressobj(-15)
        return d.decompress(b)


def _sections(names, prefix):
    secs = [p for p in names if p.startswith(prefix + "/Section")]

    def num(s):
        m = re.search(r"(\d+)$", s)
        return int(m.group(1)) if m else 0
    return sorted(secs, key=num)


def extract_hwp(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:2] == b"PK":  # 확장자만 hwp인 hwpx
        return extract_hwpx(path)
    if data[:20].startswith(b"HWP Document File V") and not data[:8].startswith(b"\xD0\xCF"):
        return "old", []  # HWP 3.x 이하 구형 형식
    ole = CFB(data)
    hdr = ole.read("FileHeader")
    if not hdr.startswith(b"HWP Document File"):
        return "error:HWP 헤더 아님", []
    flags = struct.unpack_from("<I", hdr, 36)[0]
    compressed = bool(flags & 1)
    if flags & 2:
        return "encrypted", []
    distribution = bool(flags & 4)

    names = ole.list()
    paras = []
    if distribution:
        secs = _sections(names, "ViewText")
    else:
        secs = _sections(names, "BodyText")
    for s in secs:
        raw = ole.read(s)
        if distribution:
            recs = _records(raw)
            first = next(recs, None)
            if not first or first[0] != TAG_DISTRIBUTE_DOC_DATA:
                continue
            key = _distribution_key(first[1])
            hlen = 4 + len(first[1])
            raw = aes128_ecb_decrypt(key, raw[hlen:])
        if compressed:
            raw = _inflate(raw)
        for tag, body in _records(raw):
            if tag == TAG_PARA_TEXT:
                t = _para_text(body).strip()
                if t:
                    paras.append(t)
    if not paras and ole.exists("PrvText"):
        t = ole.read("PrvText").decode("utf-16le", "ignore")
        paras = [x.strip() for x in t.splitlines() if x.strip()]
    return ("ok" if paras else "empty"), paras


# ---------------------------------------------------------------- XML(zip) 계열
def _xml_paras(fp, para_tags, text_tags):
    paras, cur = [], []
    for ev, el in iterparse(fp, events=("end",)):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in text_tags:
            if el.text:
                cur.append(el.text)
        elif tag == "tab":
            cur.append("\t")
        elif tag in para_tags:
            t = "".join(cur).strip()
            if t:
                paras.append(t)
            cur = []
            el.clear()
    t = "".join(cur).strip()
    if t:
        paras.append(t)
    return paras


def _num_key(s):
    m = re.findall(r"\d+", s)
    return int(m[-1]) if m else 0


def extract_hwpx(path):
    with zipfile.ZipFile(path) as z:
        names = sorted([n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n, re.I)], key=_num_key)
        paras = []
        for n in names:
            with z.open(n) as fp:
                paras += _xml_paras(fp, {"p"}, {"t"})
        if not paras and "Preview/PrvText.txt" in z.namelist():
            t = z.read("Preview/PrvText.txt").decode("utf-8", "ignore")
            paras = [x.strip() for x in t.splitlines() if x.strip()]
    return ("ok" if paras else "empty"), paras


def extract_docx(path):
    with zipfile.ZipFile(path) as z:
        with z.open("word/document.xml") as fp:
            paras = _xml_paras(fp, {"p"}, {"t"})
    return ("ok" if paras else "empty"), paras


def extract_pptx(path):
    with zipfile.ZipFile(path) as z:
        names = sorted([n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)], key=_num_key)
        paras = []
        for n in names:
            with z.open(n) as fp:
                paras += _xml_paras(fp, {"p"}, {"t"})
    return ("ok" if paras else "empty"), paras


def extract_xlsx(path):
    with zipfile.ZipFile(path) as z:
        paras = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as fp:
                paras += _xml_paras(fp, {"si"}, {"t"})
        for n in sorted([n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)], key=_num_key):
            with z.open(n) as fp:
                paras += _xml_paras(fp, {"row"}, {"t"})  # inlineStr
    return ("ok" if paras else "empty"), paras


def extract_txt(path):
    with open(path, "rb") as f:
        b = f.read(20 * 1024 * 1024)
    for enc in ("utf-8-sig", "cp949", "utf-16"):
        try:
            t = b.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        t = b.decode("utf-8", "ignore")
    paras = [x.strip() for x in t.splitlines() if x.strip()]
    return ("ok" if paras else "empty"), paras


# ---------------------------------------------------------------- PDF
MAX_PDF_PAGES = 1000
_PDF_NUM_SP = re.compile(r"(?<=\d) (?=[가-힣])")


def pdf_backend():
    """사용 가능한 PDF 모듈 이름 (없으면 None)"""
    try:
        import pypdfium2  # noqa: F401
        return "pypdfium2"
    except Exception:
        pass
    try:
        import pypdf  # noqa: F401
        return "pypdf"
    except Exception:
        return None


def extract_pdf(path):
    """글자 정보가 있는 PDF만. 스캔(그림) PDF는 본문없음."""
    be = pdf_backend()
    if be is None:
        return "error:PDF 모듈 없음", []
    paras = []
    if be == "pypdfium2":
        import pypdfium2 as pdfium
        try:
            pdf = pdfium.PdfDocument(path)
        except Exception as e:
            if "password" in str(e).lower():
                return "encrypted", []
            raise
        try:
            for i in range(min(len(pdf), MAX_PDF_PAGES)):
                page = pdf[i]
                tp = page.get_textpage()
                t = tp.get_text_range()
                tp.close()
                page.close()
                t = _PDF_NUM_SP.sub("", t)  # PDF의 '2025 년' → '2025년'
                paras += [x.strip() for x in t.replace("\r", "\n").split("\n") if x.strip()]
        finally:
            pdf.close()
    else:
        from pypdf import PdfReader
        r = PdfReader(path)
        if r.is_encrypted:
            try:
                r.decrypt("")
            except Exception:
                return "encrypted", []
        for i, page in enumerate(r.pages):
            if i >= MAX_PDF_PAGES:
                break
            t = _PDF_NUM_SP.sub("", page.extract_text() or "")
            paras += [x.strip() for x in t.splitlines() if x.strip()]
    return ("ok" if paras else "empty"), paras


def extract_hml(path):
    """한글 XML(HWPML) 문서"""
    with open(path, "rb") as fp:
        paras = _xml_paras(fp, {"P"}, {"CHAR"})
    return ("ok" if paras else "empty"), paras


_MAP = {
    ".hwp": extract_hwp, ".hwt": extract_hwp, ".hwpx": extract_hwpx, ".hwtx": extract_hwpx, ".hml": extract_hml,
    ".docx": extract_docx, ".docm": extract_docx, ".dotx": extract_docx,
    ".pptx": extract_pptx, ".pptm": extract_pptx, ".ppsx": extract_pptx,
    ".xlsx": extract_xlsx, ".xlsm": extract_xlsx,
    ".txt": extract_txt, ".md": extract_txt, ".csv": extract_txt, ".pdf": extract_pdf,
}


# ---------------------------------------------------------------- 압축(zip)
ZIP_TITLE_ONLY = {".xlsx", ".xlsm", ".csv"}   # 엑셀은 압축 밖과 같이 파일명만
ZIP_MAX_MEMBERS = 1000          # 압축 안 파일 수 상한
ZIP_MAX_MEMBER = 100 * 1024 * 1024   # 압축 안 파일 하나 (풀었을 때) 상한
ZIP_MAX_TOTAL = 300 * 1024 * 1024    # 압축 안 문서 전체 (풀었을 때) 상한
ZIP_TIME = 45                   # 한 압축파일에 쓰는 시간 상한(초) — 색인 시간초과(60초)보다 짧게


def _zip_name(info):
    """한국 압축 프로그램은 파일명을 CP949로 저장하는 경우가 많음 → 깨진 이름 복원"""
    n = info.filename
    if not info.flag_bits & 0x800:
        try:
            n = n.encode("cp437").decode("cp949")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return n


def extract_zip(path, opts=None, depth=0):
    """암호 없는 zip 안의 문서 본문을 모아 한 문서로. 단락 앞에 '[압축 안: 파일명]' 머리줄.
    파일 목록 전체도 넣어 압축 안 파일명으로도 찾을 수 있게. 압축 속 압축은 한 단계까지."""
    opts = opts or {}
    t0 = time.time()
    paras, names, enc, total, note = [], [], 0, 0, ""
    with zipfile.ZipFile(path) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        for info in infos[:ZIP_MAX_MEMBERS]:
            name = _zip_name(info)
            names.append(name)
            ext = os.path.splitext(name)[1].lower()
            if info.flag_bits & 0x1:
                enc += 1
                continue
            if ext in NAME_ONLY:
                continue
            if ext in ZIP_TITLE_ONLY and not opts.get("excel"):
                continue
            if ext not in _MAP and ext != ".zip":
                continue
            if ext == ".pdf" and not opts.get("pdf"):
                continue
            if ext == ".zip" and depth >= 1:
                continue
            if info.file_size > ZIP_MAX_MEMBER or total + info.file_size > ZIP_MAX_TOTAL:
                note = "일부 큰 파일은 파일명만"
                continue
            if time.time() - t0 > ZIP_TIME:
                note = "시간 초과로 일부 파일은 파일명만"
                continue
            total += info.file_size
            fd, tmp = tempfile.mkstemp(suffix=ext, prefix="docseek_")
            try:
                with os.fdopen(fd, "wb") as out, z.open(info) as src:
                    while True:
                        b = src.read(1 << 20)
                        if not b:
                            break
                        out.write(b)
                if ext == ".zip":
                    st, sub = extract_zip(tmp, opts, depth + 1)
                else:
                    st, sub = extract(tmp, opts)
            except Exception:
                st, sub = "error", []
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            if st == "ok" and sub:
                paras.append("[압축 안: %s]" % name)
                paras += sub
    if len(infos) > ZIP_MAX_MEMBERS:
        note = "파일이 많아 앞 %d개만" % ZIP_MAX_MEMBERS
    if not names:
        return "empty", []
    if enc and enc == len(names):
        return "encrypted", []
    docs = [n for n in names if os.path.splitext(n)[1].lower() in SUPPORTED]
    head = "압축파일 · 문서 %d개: %s" % (len(docs), ", ".join(os.path.basename(n) for n in docs[:5]))
    if len(docs) > 5:
        head += " 외 %d개" % (len(docs) - 5)
    out = [head]
    out += paras
    # 파일 목록(압축 안 파일명으로도 검색되게) — 한 줄에 몇 개씩
    out.append("[압축 안 파일 목록]%s" % (" (%s)" % note if note else ""))
    for i in range(0, len(names), 10):
        out.append(" · ".join(names[i:i + 10]))
    return "ok", out


MAX_BYTES = 300 * 1024 * 1024
_BINARY = {".hwp", ".hwt", ".hwpx", ".hwtx", ".docx", ".docm", ".dotx", ".pptx", ".pptm", ".ppsx",
           ".xlsx", ".xlsm", ".pdf", ".zip"}
_ZIP_FN = {".hwp": extract_hwpx, ".hwt": extract_hwpx}
# 문서보안(DRM) 제품 헤더 표식 — 표시용으로만 사용(복호화하지 않음)
_DRM_MARKS = [(b"SCDSA", "SoftCamp"), (b"Fasoo", "Fasoo"), (b"FSCD", "Fasoo"), (b"DRMONE", "Fasoo"),
              (b"MarkAny", "MarkAny"), (b"MADRM", "MarkAny"), (b"DSDRM", "DRM"), (b"<DRM", "DRM")]


def sniff(head):
    """파일 앞부분으로 실제 형식 판별: zip / ole / hwp3 / empty / 그 외(보안문서 추정, 표식 문자열)"""
    if not head:
        return "empty"
    if head[:4] == b"PK\x03\x04":
        return "zip"
    if head[:8] == b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1":
        return "ole"
    if head.startswith(b"HWP Document File V"):
        return "hwp3"
    if b"%PDF-" in head[:1024]:
        return "pdf"
    for mark, name in _DRM_MARKS:
        if mark in head:
            return name
    sig = "".join(chr(b) if 32 <= b < 127 else "." for b in head[:16])
    return "unknown[%s]" % sig


def extract(path, opts=None):
    ext = os.path.splitext(path)[1].lower()
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return "error:300MB 초과", []
    except OSError as e:
        return "error:%s" % e, []
    if ext in NAME_ONLY:
        return "nameonly", []  # 구형 오피스(doc·xls·ppt): 본문은 못 읽고 파일명으로만
    fn = _MAP.get(ext) or (extract_zip if ext == ".zip" else None)
    if not fn:
        return "error:미지원", []
    try:
        if ext in _BINARY:
            with open(path, "rb") as f:
                head = f.read(1024)
            kind = sniff(head)
            if kind == "zip":
                if ext == ".zip":
                    return extract_zip(path, opts)
                fn = _ZIP_FN.get(ext, fn)
            elif kind == "ole":
                if ext not in (".hwp", ".hwt"):
                    # 확장자만 다른 hwp(5.0)일 수 있음 → hwp로 읽어 보고, 아니면 보안문서(DRM 포장)로 분류
                    try:
                        st, paras = extract_hwp(path)
                        if st in ("ok", "encrypted", "empty"):
                            return st, paras
                    except Exception:
                        pass
                    return "drm:OLE", []
            elif kind == "pdf":
                if ext != ".pdf":
                    return "error:PDF를 다른 확장자로 저장한 파일", []
            elif kind == "hwp3":
                return "old", []
            elif kind == "empty":
                return "empty", []
            else:
                return "drm:" + kind, []
        return fn(path)
    except Exception as e:  # 손상 파일 등
        return "error:%s" % (str(e)[:200] or type(e).__name__), []
