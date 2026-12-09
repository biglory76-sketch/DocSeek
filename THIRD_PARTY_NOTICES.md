# 제3자 구성요소 고지 (Third-party notices)

DocSeek 소스 코드는 MIT 라이선스입니다(`LICENSE`). 설치본(exe)에는 아래 구성요소가 함께 들어가며,
각 라이선스 원문은 설치 폴더 `_internal` 안의 `*.dist-info/licenses`, `_tk_data/license.terms` 등에 들어 있습니다.

| 구성요소 | 쓰임 | 라이선스 |
|---|---|---|
| Python 3 런타임·표준 라이브러리 | 프로그램 전체 | PSF License Agreement |
| SQLite (FTS5) | 검색 색인 | Public Domain |
| Tcl/Tk (tkinter) | 화면 | Tcl/Tk License (BSD 계열) |
| zlib, bzip2, liblzma, libffi, expat | Python 내장 모듈 | 각 zlib / BSD / Public Domain / MIT 계열 |
| OpenSSL (libcrypto, libssl) | Python 내장 ssl·hashlib | Apache License 2.0 |
| pypdfium2 / PDFium | PDF 본문 읽기 | Apache-2.0 · BSD-3-Clause (PDFium 및 하위 구성요소 목록은 `pypdfium2-*.dist-info/licenses`) |
| cryptography | 배포용 hwp 문서 AES 복호화(있으면 사용) | Apache-2.0 또는 BSD-3-Clause |
| PyInstaller 실행부(bootloader) | exe 묶기 | GPL-2.0 + 실행부 예외 조항(묶인 프로그램에는 GPL 의무 없음) |
| NSIS | 설치 파일 | zlib/libpng License |

## 한글과컴퓨터 HWP 공개 문서
본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
(공개 문서 이용 조건에 따라 제품 화면·설명서·도움말·소스에 이 문구를 적습니다.)

## 상표
"한글", "한/글", "HWP"는 한글과컴퓨터의, "Windows", "Word", "PowerPoint", "Excel"은 Microsoft의,
"PDF"는 Adobe의 상표입니다. 지원하는 파일 형식을 가리키기 위해서만 씁니다.
