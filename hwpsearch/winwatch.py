# DocSeek — Copyright (c) 2026 reizel — MIT License (LICENSE 파일 참고)
# 본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""폴더 실시간 감시 (윈도우 ReadDirectoryChangesW, 외부 라이브러리 없음).
색인 폴더마다 감시 스레드 하나. 파일이 생기거나 바뀌거나 지워지면 callback(root, [경로…])
감시 버퍼가 넘치면(한꺼번에 아주 많이 바뀜) callback(root, None) → 그 폴더를 다시 훑으면 됨"""
import ctypes
import os
import struct
import sys
import threading
from ctypes import wintypes

FILE_LIST_DIRECTORY = 0x0001
SHARE_ALL = 0x7
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
# 파일 이름(생성·삭제·이름 바꾸기) · 폴더 이름 · 크기 · 마지막 수정 시각
NOTIFY = 0x1 | 0x2 | 0x8 | 0x10
BUF = 64 * 1024  # 네트워크 드라이브 한도


class Watcher:
    def __init__(self, roots, callback):
        self.roots = list(roots)
        self.cb = callback
        self._handles = []
        self._stop = False
        self._k32 = None

    def start(self):
        if sys.platform != "win32":
            return False
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k.ReadDirectoryChangesW.restype = wintypes.BOOL
        k.ReadDirectoryChangesW.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, wintypes.BOOL,
                                            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
                                            wintypes.LPVOID]
        k.CancelIoEx.argtypes = [wintypes.HANDLE, wintypes.LPVOID]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        self._k32 = k
        for r in self.roots:
            threading.Thread(target=self._run, args=(r,), daemon=True, name="watch").start()
        return True

    def _run(self, root):
        k = self._k32
        h = k.CreateFileW(root, FILE_LIST_DIRECTORY, SHARE_ALL, None, OPEN_EXISTING,
                          FILE_FLAG_BACKUP_SEMANTICS, None)
        if not h or h == wintypes.HANDLE(-1).value:
            return  # 없는 폴더·권한 없음 → 감시 안 함 (수동 색인 갱신은 그대로 됨)
        self._handles.append(h)
        buf = ctypes.create_string_buffer(BUF)
        n = wintypes.DWORD()
        try:
            while not self._stop:
                if not k.ReadDirectoryChangesW(h, buf, BUF, True, NOTIFY, ctypes.byref(n), None, None):
                    break  # 폴더가 사라졌거나 감시를 멈춤
                if self._stop:
                    break
                if n.value == 0:  # 버퍼 넘침 → 폴더 전체를 다시 훑도록
                    self.cb(root, None)
                    continue
                raw = buf.raw[:n.value]
                paths, off = [], 0
                while off + 12 <= len(raw):
                    nxt, action, ln = struct.unpack_from("<III", raw, off)
                    name = raw[off + 12:off + 12 + ln].decode("utf-16-le", "replace")
                    paths.append(os.path.join(root, name))
                    if not nxt:
                        break
                    off += nxt
                if paths:
                    self.cb(root, paths)
        except Exception:
            pass
        finally:
            try:
                k.CloseHandle(h)
            except Exception:
                pass

    def stop(self):
        self._stop = True
        k = self._k32
        if not k:
            return
        for h in self._handles:
            try:
                k.CancelIoEx(h, None)  # 기다리던 감시를 깨워 스레드가 끝나게
            except Exception:
                pass
        self._handles = []
