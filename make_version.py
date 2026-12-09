# DocSeek — Copyright (c) 2026 reizel — MIT License (LICENSE 파일 참고)
# 본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""app.py의 APP_VER를 읽어 PyInstaller 버전 정보 파일(version_info.txt)을 만듦.
exe만들기.bat이 빌드 전에 자동으로 실행 → 버전은 app.py 한 곳만 고치면 됨 (설치파일 버전은 DocSeek.nsi)"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
ver = re.search(r'^APP_VER\s*=\s*"([\d.]+)"', src, re.M).group(1)
nums = [int(x) for x in ver.split(".")]
# 0.04 → (0, 0, 4, 0)
major, minor = nums[0], nums[1] if len(nums) > 1 else 0
tup = (major, minor // 100, minor % 100, 0)

info = """# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=%(tup)s,
    prodvers=%(tup)s,
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '041204B0',
        [StringStruct('CompanyName', 'reizel'),
         StringStruct('FileDescription', 'DocSeek - 문서 본문 검색'),
         StringStruct('FileVersion', '%(ver)s'),
         StringStruct('InternalName', 'DocSeek'),
         StringStruct('LegalCopyright', 'Copyright (C) 2026 reizel'),
         StringStruct('OriginalFilename', 'DocSeek.exe'),
         StringStruct('ProductName', 'DocSeek'),
         StringStruct('ProductVersion', '%(ver)s'),
         StringStruct('Comments', '한글·PDF·워드 문서 본문 검색 프로그램. 문서는 이 PC 안에서만 처리합니다.')])
    ]),
    VarFileInfo([VarStruct('Translation', [0x0412, 1200])])
  ]
)
""" % {"tup": repr(tup), "ver": ver}
with open(os.path.join(HERE, "version_info.txt"), "w", encoding="utf-8") as f:
    f.write(info)
print("version_info.txt: DocSeek", ver, tup)
