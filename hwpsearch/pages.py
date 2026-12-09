# DocSeek — Copyright (c) 2026 reizel — MIT License (LICENSE 파일 참고)
# 본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""미리보기 쪽 번호: 문서를 다시 읽어 단락마다 몇 쪽인지 알아냄 (색인은 바꾸지 않음).
- PDF  : 쪽 그대로
- HWP  : 문단 레이아웃(PARA_LINE_SEG)의 '쪽의 첫 줄' 표시를 셈
- HWPX : hp:lineseg 의 flags 같은 표시를 셈
한글 문서는 한/글이 저장할 때 남긴 줄 배치 정보를 쓰므로, 다른 프로그램이 만든 파일은 쪽 정보가 없을 수 있음.
반환: [(단락 글자, 쪽)] 순서대로. 쪽 정보를 못 얻으면 None."""
import os
import re
import struct
import zipfile
from xml.etree.ElementTree import iterparse

from . import extractors as ex
from .cfb import CFB
from .aes import aes128_ecb_decrypt

TAG_PARA_HEADER = 66
TAG_PARA_TEXT = 67
TAG_PARA_LINE_SEG = 69
PAGE_FIRST = 0x1  # 줄 배치 표시: 이 줄이 쪽의 첫 줄


def _records_lv(data):
    p, n = 0, len(data)
    while p + 4 <= n:
        h = struct.unpack_from("<I", data, p)[0]
        p += 4
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, (h >> 20) & 0xFFF
        if size == 0xFFF:
            if p + 4 > n:
                break
            size = struct.unpack_from("<I", data, p)[0]
            p += 4
        yield tag, level, data[p:p + size]
        p += size


def _seg_flags(body):
    return [struct.unpack_from("<I", body, i + 32)[0] for i in range(0, len(body) - 35, 36)]


def hwp_pages(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:2] == b"PK":
        return hwpx_pages(path)
    ole = CFB(data)
    hdr = ole.read("FileHeader")
    if not hdr.startswith(b"HWP Document File"):
        return None
    flags = struct.unpack_from("<I", hdr, 36)[0]
    if flags & 2:
        return None
    compressed, distribution = bool(flags & 1), bool(flags & 4)
    names = ole.list()
    secs = ex._sections(names, "ViewText" if distribution else "BodyText")
    out, pg, seen_flag = [], 0, False
    for s in secs:
        raw = ole.read(s)
        if distribution:
            recs = ex._records(raw)
            first = next(recs, None)
            if not first or first[0] != ex.TAG_DISTRIBUTE_DOC_DATA:
                continue
            key = ex._distribution_key(first[1])
            raw = aes128_ecb_decrypt(key, raw[4 + len(first[1]):])
        if compressed:
            raw = ex._inflate(raw)
        top_start = None  # 지금 맨 바깥 문단이 시작될 때의 단락 위치
        for tag, level, body in _records_lv(raw):
            if tag == TAG_PARA_HEADER and level == 0:
                top_start = len(out)
            elif tag == TAG_PARA_TEXT:
                t = ex._para_text(body).strip()
                if t:
                    out.append([t, pg])
            elif tag == TAG_PARA_LINE_SEG and level == 1 and top_start is not None:
                fl = _seg_flags(body)
                if fl and fl[0] & PAGE_FIRST:
                    pg += 1
                    seen_flag = True
                    for item in out[top_start:]:
                        item[1] = pg
                extra = sum(1 for f in fl[1:] if f & PAGE_FIRST)
                if extra:
                    pg += extra
                    seen_flag = True
    if not seen_flag or not out:
        return None
    return [(t, max(1, p)) for t, p in out]


def hwpx_pages(path):
    with zipfile.ZipFile(path) as z:
        names = sorted([n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n, re.I)],
                       key=ex._num_key)
        out, pg, seen_flag = [], 0, False
        for n in names:
            with z.open(n) as fp:
                cur, stack = [], []  # stack: 열려 있는 p 마다 [시작 단락 위치, 첫 줄 쪽]
                for ev, el in iterparse(fp, events=("start", "end")):
                    tag = el.tag.rsplit("}", 1)[-1]
                    if ev == "start":
                        if tag == "p":
                            stack.append([len(out), None])
                        continue
                    if tag == "t":
                        if el.text:
                            cur.append(el.text)
                    elif tag == "tab":
                        cur.append("\t")
                    elif tag == "lineseg" and len(stack) == 1:  # 맨 바깥 문단의 줄 배치
                        try:
                            f = int(el.get("flags", "0"))
                        except ValueError:
                            f = 0
                        if f & PAGE_FIRST:
                            pg += 1
                            seen_flag = True
                            if stack[0][1] is None:  # 문단 첫 줄이 새 쪽
                                stack[0][1] = pg
                                for item in out[stack[0][0]:]:
                                    item[1] = pg
                        if stack[0][1] is None:
                            stack[0][1] = pg
                    elif tag == "p":
                        start, first = stack.pop() if stack else (len(out), None)
                        t = "".join(cur).strip()
                        if t:
                            out.append([t, first if (first is not None and not stack) else pg])
                        cur = []
                        el.clear()
                t = "".join(cur).strip()
                if t:
                    out.append([t, pg])
    if not seen_flag or not out:
        return None
    return [(t, max(1, p)) for t, p in out]


def pdf_pages(path):
    be = ex.pdf_backend()
    if be != "pypdfium2":
        return None
    import pypdfium2 as pdfium
    out = []
    pdf = pdfium.PdfDocument(path)
    try:
        for i in range(min(len(pdf), ex.MAX_PDF_PAGES)):
            page = pdf[i]
            tp = page.get_textpage()
            t = tp.get_text_range()
            tp.close()
            page.close()
            t = ex._PDF_NUM_SP.sub("", t)
            out += [(x.strip(), i + 1) for x in t.replace("\r", "\n").split("\n") if x.strip()]
    finally:
        pdf.close()
    return out or None


def para_pages(path):
    """[(단락, 쪽)] 또는 None"""
    e = os.path.splitext(path)[1].lower()
    try:
        if e in (".hwp", ".hwt"):
            return hwp_pages(path)
        if e in (".hwpx", ".hwtx"):
            return hwpx_pages(path)
        if e == ".pdf":
            return pdf_pages(path)
    except Exception:
        return None
    return None


def chunk_pages(pp, make_chunks, clean):
    """색인과 똑같이 단락을 묶은 뒤 묶음마다 첫 쪽 → {묶음 글자: 쪽}, [쪽 순서대로]"""
    paras = [t for t, _ in pp]
    pages = [p for _, p in pp]
    texts = make_chunks(paras)
    # make_chunks와 같은 규칙으로 따라가며 묶음별 첫 단락의 쪽을 구함
    limit = make_chunks.__defaults__[0]
    seq, cur_first, n, has = [], None, 0, False
    for p, pg in zip(paras, pages):
        while len(p) > limit * 2:
            if has:
                seq.append(cur_first)
                has, n = False, 0
            seq.append(pg)
            p = p[limit:]
        if n + len(p) > limit and has:
            seq.append(cur_first)
            has, n = False, 0
        if not has:
            cur_first, has = pg, True
        n += len(p) + 1
    if has:
        seq.append(cur_first)
    if len(seq) != len(texts):
        seq = [None] * len(texts)
    by_text = {}
    for t, pg in zip(texts, seq):
        by_text.setdefault(clean(t), pg)
    return by_text, seq
