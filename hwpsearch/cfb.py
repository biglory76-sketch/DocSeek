# DocSeek — Copyright (c) 2026 reizel — MIT License (LICENSE 파일 참고)
# 본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""최소 OLE(Compound File Binary) 리더 — 외부 라이브러리 없이 hwp 스트림을 읽기 위함."""
import struct

FREESECT = 0xFFFFFFFF
ENDOFCHAIN = 0xFFFFFFFE


class CFBError(Exception):
    pass


class CFB:
    def __init__(self, data: bytes):
        if data[:8] != b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1":
            raise CFBError("OLE 파일 아님")
        self.d = data
        hdr = data[:512]
        self.sec_size = 1 << struct.unpack_from("<H", hdr, 30)[0]
        self.mini_size = 1 << struct.unpack_from("<H", hdr, 32)[0]
        n_fat = struct.unpack_from("<I", hdr, 44)[0]
        dir_start = struct.unpack_from("<I", hdr, 48)[0]
        self.mini_cutoff = struct.unpack_from("<I", hdr, 56)[0]
        minifat_start = struct.unpack_from("<I", hdr, 60)[0]
        difat_start = struct.unpack_from("<I", hdr, 68)[0]
        n_difat = struct.unpack_from("<I", hdr, 72)[0]

        difat = list(struct.unpack_from("<109I", hdr, 76))
        s = difat_start
        per = self.sec_size // 4 - 1
        for _ in range(n_difat):
            if s in (FREESECT, ENDOFCHAIN):
                break
            sec = self._sector(s)
            vals = struct.unpack_from("<%dI" % (per + 1), sec)
            difat.extend(vals[:per])
            s = vals[per]
        fat_secs = [x for x in difat if x not in (FREESECT, ENDOFCHAIN)][:n_fat]
        fat = bytearray()
        for fs in fat_secs:
            fat += self._sector(fs)
        self.fat = struct.unpack("<%dI" % (len(fat) // 4), bytes(fat))

        dirdata = self._chain(dir_start)
        self.entries = []
        for i in range(len(dirdata) // 128):
            e = dirdata[i * 128:(i + 1) * 128]
            nlen = struct.unpack_from("<H", e, 64)[0]
            name = e[:max(nlen - 2, 0)].decode("utf-16le", "replace")
            typ = e[66]
            left, right, child = struct.unpack_from("<III", e, 68)
            start = struct.unpack_from("<I", e, 116)[0]
            size = struct.unpack_from("<Q", e, 120)[0]
            if self.sec_size == 512:
                size &= 0xFFFFFFFF
            self.entries.append((name, typ, left, right, child, start, size))

        root = self.entries[0]
        self.ministream = self._chain(root[5])[:root[6]] if root[6] else b""
        mf = self._chain(minifat_start) if minifat_start not in (FREESECT, ENDOFCHAIN) else b""
        self.minifat = struct.unpack("<%dI" % (len(mf) // 4), mf) if mf else ()

        self.paths = {}
        self._seen = set()
        self._walk(root[4], "")

    def _sector(self, n):
        off = (n + 1) * self.sec_size
        return self.d[off:off + self.sec_size]

    def _chain(self, start):
        out = bytearray()
        s = start
        seen = 0
        lim = len(self.fat) + 1
        while s not in (FREESECT, ENDOFCHAIN) and seen < lim:
            out += self._sector(s)
            s = self.fat[s] if s < len(self.fat) else ENDOFCHAIN
            seen += 1
        return bytes(out)

    def _minichain(self, start):
        out = bytearray()
        s = start
        seen = 0
        lim = len(self.minifat) + 1
        while s not in (FREESECT, ENDOFCHAIN) and seen < lim:
            off = s * self.mini_size
            out += self.ministream[off:off + self.mini_size]
            s = self.minifat[s] if s < len(self.minifat) else ENDOFCHAIN
            seen += 1
        return bytes(out)

    def _walk(self, idx, prefix, depth=0):
        stack = [idx]
        while stack:
            i = stack.pop()
            if i == FREESECT or i >= len(self.entries) or i in self._seen:
                continue  # 손상 파일의 순환 참조 방지
            self._seen.add(i)
            name, typ, left, right, child, start, size = self.entries[i]
            stack.append(left)
            stack.append(right)
            path = prefix + name
            if typ == 2:
                self.paths[path] = i
            elif typ == 1 and depth < 8:
                self._walk(child, path + "/", depth + 1)

    def exists(self, path):
        return path in self.paths

    def list(self, prefix=""):
        return [p for p in self.paths if p.startswith(prefix)]

    def read(self, path):
        i = self.paths[path]
        _, _, _, _, _, start, size = self.entries[i]
        if size < self.mini_cutoff:
            return self._minichain(start)[:size]
        return self._chain(start)[:size]
