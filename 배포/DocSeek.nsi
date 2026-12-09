Unicode true
ManifestDPIAware true
SetCompressor /SOLID lzma
!include "MUI2.nsh"

; 버전 규칙: 수정한 날 단위로 0.01씩 올림 (같은 날 여러 번 고쳐도 한 번만)
!define APP "DocSeek"
!define VER "0.09"
!define VERNUM "0.0.9.0"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\DocSeek"
!define MENUTXT "DocSeek으로 열기"

Name "${APP}"
OutFile "DocSeek_Setup_v${VER}.exe"  ; GitHub 는 파일 이름의 한글을 지우므로 영문 이름
; 모든 사용자용: C:\Program Files\DocSeek (관리자 권한 필요)
; 색인·설정(data)은 사용자마다 %LOCALAPPDATA%\DocSeek\data 에 따로 저장됨
InstallDir "$PROGRAMFILES64\DocSeek"
InstallDirRegKey HKLM "${UNKEY}" "InstallLocation"
RequestExecutionLevel admin
BrandingText "DocSeek · Made by reizel"
VIProductVersion "${VERNUM}"
VIAddVersionKey "ProductName" "DocSeek"
VIAddVersionKey "FileDescription" "DocSeek 설치 - 문서 본문 검색"
VIAddVersionKey "FileVersion" "${VER}"
VIAddVersionKey "LegalCopyright" "Copyright (C) 2026 reizel · MIT License"
VIAddVersionKey "CompanyName" "reizel"
VIAddVersionKey "ProductVersion" "${VER}"

!define MUI_ICON "DocSeek\_internal\assets\docseek.ico"
!define MUI_UNICON "DocSeek\_internal\assets\docseek.ico"
!define MUI_WELCOMEPAGE_TITLE "DocSeek 설치 (v${VER})"
!define MUI_WELCOMEPAGE_TEXT "한글(hwp·hwpx)·PDF·워드·파워포인트·압축(zip) 문서를 본문 내용으로 빠르게 찾는 프로그램입니다. 엑셀은 파일명으로 찾습니다(제목만 검색).$\r$\n$\r$\nC:\Program Files\DocSeek 에 설치되며(관리자 권한 필요), 바탕화면·시작 메뉴 아이콘과 탐색기 폴더 우클릭 '${MENUTXT}' 메뉴가 만들어집니다. 이미 설치되어 있으면 지우지 않고 그대로 새 버전으로 바뀌며, 색인과 설정은 유지됩니다. 문서는 이 PC 안에서만 처리합니다.$\r$\n$\r$\n본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다."
!define MUI_FINISHPAGE_RUN "$INSTDIR\DocSeek.exe"
!define MUI_FINISHPAGE_RUN_TEXT "DocSeek 바로 실행"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Korean"

!macro MENU_ADD ROOT
  WriteRegStr HKLM "Software\Classes\${ROOT}\shell\DocSeek" "" "${MENUTXT}"
  WriteRegStr HKLM "Software\Classes\${ROOT}\shell\DocSeek" "Icon" "$INSTDIR\DocSeek.exe"
  WriteRegStr HKLM "Software\Classes\${ROOT}\shell\DocSeek\command" "" '"$INSTDIR\DocSeek.exe" --scope "%V"'
!macroend

Function .onInit
  SetRegView 64
FunctionEnd

Function un.onInit
  SetRegView 64
FunctionEnd

Section "DocSeek" SEC
  ; 켜져 있으면 정상 종료 요청(파일 잠김 방지)
  nsExec::Exec 'taskkill /IM DocSeek.exe'
  Sleep 2000

  ; 예전 버전(v0.03 이하, 사용자 폴더 AppData\Local\Programs\DocSeek에 설치)은 프로그램만 정리.
  ; 그 안의 data(색인·설정)는 남겨 두면 새 버전이 처음 켤 때 %LOCALAPPDATA%\DocSeek\data로 옮김
  SetShellVarContext current
  ReadRegStr $0 HKCU "${UNKEY}" "InstallLocation"
  StrCmp $0 "" old_done
  StrCmp $0 "$INSTDIR" old_done
    RMDir /r "$0\_internal"
    Delete "$0\DocSeek.exe"
    Delete "$0\README.md"
    Delete "$0\uninstall.exe"
    RMDir "$0"
    Delete "$DESKTOP\DocSeek.lnk"
    Delete "$SMPROGRAMS\DocSeek.lnk"
    DeleteRegKey HKCU "${UNKEY}"
  old_done:

  SetShellVarContext all
  SetOutPath "$INSTDIR"
  SetOverwrite on
  RMDir /r "$INSTDIR\_internal"
  File /r "DocSeek\*.*"
  File "..\LICENSE"
  File "..\THIRD_PARTY_NOTICES.md"

  CreateShortCut "$DESKTOP\DocSeek.lnk" "$INSTDIR\DocSeek.exe" "" "$INSTDIR\DocSeek.exe" 0 SW_SHOWNORMAL "" "DocSeek - 문서 본문 검색"
  CreateShortCut "$SMPROGRAMS\DocSeek.lnk" "$INSTDIR\DocSeek.exe" "" "$INSTDIR\DocSeek.exe" 0 SW_SHOWNORMAL "" "DocSeek - 문서 본문 검색"

  ; 탐색기 우클릭: 폴더 / 폴더 빈 곳 / 드라이브 → 'DocSeek으로 열기' (그 폴더 안에서 검색)
  !insertmacro MENU_ADD "Directory"
  !insertmacro MENU_ADD "Directory\Background"
  !insertmacro MENU_ADD "Drive"

  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKLM "${UNKEY}" "DisplayName" "DocSeek (문서 본문 검색)"
  WriteRegStr HKLM "${UNKEY}" "DisplayVersion" "${VER}"
  WriteRegStr HKLM "${UNKEY}" "Publisher" "reizel"
  WriteRegStr HKLM "${UNKEY}" "DisplayIcon" "$INSTDIR\DocSeek.exe"
  WriteRegStr HKLM "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKLM "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNKEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /IM DocSeek.exe'
  Sleep 1500
  SetShellVarContext all
  Delete "$DESKTOP\DocSeek.lnk"
  Delete "$SMPROGRAMS\DocSeek.lnk"
  DeleteRegKey HKLM "Software\Classes\Directory\shell\DocSeek"
  DeleteRegKey HKLM "Software\Classes\Directory\Background\shell\DocSeek"
  DeleteRegKey HKLM "Software\Classes\Drive\shell\DocSeek"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\DocSeek.exe"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\THIRD_PARTY_NOTICES.md"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${UNKEY}"
  SetShellVarContext current
  MessageBox MB_YESNO|MB_ICONQUESTION "검색 색인과 설정도 지울까요?$\r$\n($LOCALAPPDATA\DocSeek)$\r$\n색인은 용량이 클 수 있습니다. 다시 설치해 계속 쓰려면 '아니요'를 누르세요." IDNO keep
  RMDir /r "$LOCALAPPDATA\DocSeek"
  keep:
SectionEnd
