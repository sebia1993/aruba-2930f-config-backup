# Windows 11 x64 단일 EXE 설치·실행 정책

작성 기준: 2026-11-30. 적용 제품: **Aruba 2930F 네트워크 통합 관리, 로컬 웹 1.35.0**.

## 1. 사용자가 실행하는 파일

기본 다운로드는 **`Aruba2930F.exe` 하나**다. 파일을 더블클릭하면 현재 사용자의
설치 상태를 확인하고 필요한 경우 내장 설치 프로그램을 실행한 다음 앱을 연다.
같거나 더 높은 버전이 정상 설치되어 있으면 설치를 생략한다. 시작 메뉴 바로가기는
설치된 `Aruba2930F.App.exe`를 실행한다.

Python 설치, 개발 도구, 환경 변수, 터미널 명령은 사용자 준비 사항이 아니다.
EXE 안에 CPython·의존 라이브러리·웹 화면·설치 프로그램을 포함한다. 앱 화면은
Windows 11의 Microsoft Edge를 전용 프로필의 앱 창으로 열며, 같은 앱을 다시
실행하면 기존 창을 복원한다. Windows의 전경 활성화 제한이 있을 때는 해당 창을
알려 사용자가 선택할 수 있게 한다. 실제 Windows 11 화면 복원 여부는 아래 사용자
PC 확인 항목으로도 검증한다.

기본 설치는 현재 사용자 권한이다. 관리자 권한으로 실행하면 일반 실행을 안내하며
중단한다. 관리자 계정으로 사용자 쓰기 가능 경로의 앱을 실행하는 예외는 제공하지
않는다. 자동 시작, Windows 서비스, 방화벽 규칙 자동 생성은 설치 과정에 포함하지
않는다. 기존의 네트워크 공유와 방화벽 설정은 운영자가 명시적으로 선택하는 기능이다.

## 2. 기존 구조를 확인하고 적용한 범위

| 확인 항목 | 적용 전 상태 | 이번 적용 |
|---|---|---|
| 현재 주 배포 | 로컬 웹 1.34.0, Windows x64 ZIP | 로컬 웹 1.35.0의 기본 배포를 통합 EXE로 추가 |
| 기존 시작점 | `Start-Local-Web.cmd` → 내장 `runtime/pythonw.exe` → `server.py` | 설치된 C# 앱 진입점에서 같은 Python 서버를 실행 |
| 런타임 | CPython 3.14.3 x64 임베디드, 고정 의존성 | 검증된 기존 ZIP을 그대로 설치 페이로드로 사용 |
| 웹 빌드 | `local-web/tools/build_release.py` | 기존 내용 검사 후 통합 EXE 빌드 단계 추가 |
| 데이터 | `%LOCALAPPDATA%\Aruba2930FLocalWeb\data` | 같은 경로 유지 |
| 중복 실행 | 데이터 폴더의 파일 잠금과 서버 상태 확인 | 파일 잠금 유지, 설치용 mutex와 기존 앱 창 복원 추가 |
| Windows 서비스 | 없음 | 추가하지 않음 |
| Qt 데스크톱 | 별도 0.11.0, PyInstaller onedir ZIP | 독립 호환 배포 유지 |

현재 로컬 웹은 마지막 앱 창이 닫히면 유예 시간 후 서버를 종료하고, 실행 중인
장비 작업은 기존 규칙에 따라 마무리한다. SSH 계정은 메모리에만 유지한다. 따라서
AWQM의 서비스 관리·서비스 업데이트 구성은 이 제품으로 복사하지 않았다.

## 3. 경로와 제품 식별자

제품별 값의 원본은 `packaging/windows-product.json`이다.
`tools/windows_product.py`가 C# 상수, Inno 정의, 설치된 `product.json`을 생성한다.

| 구분 | 값 |
|---|---|
| 제품 ID | `Aruba2930FLocalWeb` |
| 사용자 배포 EXE | `Aruba2930F.exe` |
| 설치된 앱 EXE | `Aruba2930F.App.exe` |
| 고정 AppId | `{A9E790CB-610A-4CE9-8DDA-9802E576BEB0}` |
| 프로그램 | `%LOCALAPPDATA%\Programs\Aruba2930FLocalWeb` |
| 설정·DB·이력 | `%LOCALAPPDATA%\Aruba2930FLocalWeb\data` |
| 실행·설치 진단 로그 | 데이터 폴더의 `logs` 하위 |
| 브라우저 프로필 | `%LOCALAPPDATA%\Aruba2930FLocalWeb\browser-profile` |
| 앱 mutex | `Local\Aruba2930FLocalWeb.App` |
| 설치·실행 판단 mutex | `Local\Aruba2930FLocalWeb.Download.<사용자 SID>` |
| 설치 등록 | HKCU의 Windows Uninstall 키, 고정 AppId 사용 |
| 업데이트 안내 | `https://github.com/sebia1993/aruba-2930f-config-backup/releases` |

AppId, 데이터 경로와 중복 실행 식별자는 일반 버전 업데이트에서 바꾸지 않는다.
다른 제품으로 재사용할 때는 JSON에서 모든 식별자를 새 제품용으로 지정한다.
업데이트 URL은 안내 주소이며 실행할 때 자동으로 다운로드하는 주소가 아니다.
받아 둔 EXE는 인터넷 연결 없이 설치할 수 있다.

## 4. 버전 판단과 불완전 설치

버전은 `major.minor.patch` 세 숫자로 비교한다. 파일 버전에 맞춰 각 숫자는
0~65535 범위다. 문자열 사전순 비교를 사용하지 않으므로 1.10.0이 1.9.0보다 높다.

설치 상태 판단에는 `VERSION.txt`, 설치 파일 목록과 SHA-256을 담은
`install-manifest.json`, Windows 설치 등록 정보, 미완료 표시 `INSTALLING.txt`를
사용한다. 실제 실행 파일, Python DLL·ZIP·실행 파일, 서버·화면·제품 설정을 포함한
목록 전체의 파일 해시를 확인한다. 경로 이탈·중복 경로·연결 폴더와 읽기 실패도
정상 설치로 취급하지 않는다.

| 발견한 상태 | 받은 EXE와의 관계 | 처리 |
|---|---|---|
| 프로그램·설치 등록 없음 | 해당 없음 | 내장 설치 → 재검증 → 앱 실행 |
| 정상 설치 | 설치 버전 = 받은 버전 | 설치 생략 → 기존 앱 실행 |
| 정상 설치 | 설치 버전 > 받은 버전 | 설치 생략 → 더 높은 기존 앱 실행 |
| 정상 설치 | 설치 버전 < 받은 버전 | 실행 종료 확인 → 업데이트 → 재검증 → 앱 실행 |
| 파일 누락·변조·설치 중단, 버전 확인 가능 | 설치 버전 ≤ 받은 버전 | 데이터 보존, 같은 버전 복구 또는 업데이트 |
| 불완전 설치 | 설치 버전 > 받은 버전 | 중단, 같은 버전 이상 EXE 필요 안내 |
| 설치 흔적은 있으나 신뢰할 수 있는 버전 없음 | 판단 불가 | 파일 보존 후 중단, 설치 상태 확인 안내 |

`INSTALLING.txt`는 파일 교체 **전에** 목표 버전을 기록하고 정상 완료 때만 제거한다.
설치가 중단돼도 목표 버전이 버전 하한으로 남는다. 예전 EXE가 중단된 새 설치를
구버전으로 덮어쓰는 동작을 허용하지 않는다. 버전 정보가 없다는 이유로 기존 폴더를
미설치로 처리하거나 삭제하지 않는다.

외부 런처와 내장 Inno Setup 모두 버전을 검사한다. 명시적인 설치·복구 옵션도 이
검사를 통과해야 한다. 설치 경로 변경과 전체 사용자 설치 옵션은 지원하지 않는다.
시작 메뉴의 앱 진입점도 미완료 표시를 확인하고 복구를 안내한다. 손상된 앱 EXE나
누락된 제거 로그는 다른 버전 기록으로 버전 하한을 확인할 수 있을 때 복구한다.

## 5. 실행 중인 앱과 중복 실행

공개 EXE는 사용자별 mutex로 설치 판단을 직렬화한다. 설치된 앱 진입점도 시작할
때 이 경계와 조정하여 업데이트와 앱 시작이 엇갈리지 않게 한다. 실제 서버는 기존
데이터 폴더의 `instance.lock`을 유지하며, `server-info.json`의 서비스 식별자와
실행별 난수 값을 `/health`로 대조한다.

설치·제거는 `appMutex + ".Maintenance"`를 실제로 소유한 상태에서 앱/데이터 잠금을
확인하고 종료까지 유지한다. 앱 시작은 같은 잠금 안에서 상태를 확인하고 앱 수명
mutex를 확보한다. 따라서 Windows 설정에서 직접 시작한 제거도 새 앱 시작과
겹치지 않는다. 부모 런처는 자식 설치·제거 프로그램을 기다리기 전에 이 잠금을
풀어 교착을 피하며, 사용자별 다운로드 잠금은 유지한다.

같은 버전을 다시 실행하면 실행 중인 서버를 재사용하고, 해당 앱의 전용 Edge
프로필과 창 제목을 확인한 뒤 기존 창을 복원한다. 일반 브라우저의 제목만 우연히
같은 창을 앱으로 간주하지 않는다. 포터블 실행에는 기존 브라우저 동작을 유지한다.

업데이트·복구·제거 전에는 앱 mutex와 데이터 파일 잠금을 모두 확인한다. 이 때문에
기존 ZIP에서 시작한 앱도 같은 데이터 경로로 실행 중이면 교체가 차단된다. 사용자에게
작업을 마친 뒤 화면에서 **서버 종료**를 선택하도록 안내한다. 프로세스 강제 종료,
진행 중인 PoE 작업 재실행, SSH 신뢰 정책 우회는 하지 않는다.

## 6. 데이터 보존과 제거

다음 파일을 프로그램 파일과 분리하여 그대로 유지한다.

- SSH 지문: `host_keys.json` 및 관련 잠금 파일.
- SQLite: `web-history.sqlite`, `power-history.sqlite`, `ping-history.sqlite`와
  SQLite가 관리하는 WAL/SHM 파일.
- 백업: `outputs/`와 운영자가 지정한 외부 백업 위치.
- 작업 이력: `port-control/`, `receipt-diagnostics.jsonl` 및 순환 로그.
- 사용자별 브라우저 프로필과 화면 설정.

업데이트와 복구는 프로그램 폴더만 교체한다. 데이터 폴더를 옮기지 않으므로
기존 이력의 경로 참조도 유지된다. 실행 중인 DB를 임의 복사하지 않는다.

새 파일 목록에 없는 이전 모듈이나 프로그램 폴더의 추가 파일은
`data/repair-backups/시각/` 아래에 원래 상대 경로로 보관한 뒤 프로그램 폴더에서
분리한다. 이를 통해 제거된 옛 Python 코드가 업데이트 후 계속 로드되는 일을
막고, 알 수 없는 추가 파일도 영구 삭제하지 않는다. 보관에 실패하면 설치를 중단한다.
이전 제거 EXE·로그도 `.bak` 확장자로 보관하고 제거 기록을 재생성한다. 재생성된
로그에 모든 프로그램 하위 폴더의 소유권을 기록하므로 복구 후 제거·재설치도 가능하다.

Windows **설치된 앱** 또는 런처의 제거 옵션으로 프로그램·시작 메뉴·설치 등록을
제거할 수 있다. 기본 제거는 데이터와 브라우저 프로필을 삭제하지 않는다. 다시
설치하면 보존된 데이터를 사용한다. 데이터 완전 삭제는 이 설치 프로그램의 자동
동작에 포함하지 않는다.

## 7. 설치 옵션과 앱 옵션

일반 사용자는 옵션 없이 실행한다. 다음 표는 자동 검증·배포 운영자를 위한 규약이다.

| 명령 형태 | 의미 |
|---|---|
| `Aruba2930F.exe` | 상태 판단 → 필요한 설치/업데이트/복구 → 실행 |
| `Aruba2930F.exe --help` | 설치나 실행 없이 도움말 |
| `Aruba2930F.exe --install --silent --no-launch` | 무인 설치/업데이트, 실행 생략; 버전 검사 유지 |
| `Aruba2930F.exe --repair --silent --no-launch` | 같은 버전 복구; 구버전 EXE로 새 버전 복구 금지 |
| `Aruba2930F.exe --uninstall --silent` | 실행 중 여부 확인 후 무인 제거, 데이터 보존 |
| `Aruba2930F.exe -- --version` | `--` 뒤 옵션은 실제 설치된 앱으로 전달 |
| `Aruba2930F.exe -- --no-browser` | 브라우저 없이 기존 서버 옵션으로 실행 |

앱 옵션은 기존 `--version`, `--smoke-test`, `--no-browser`, `--port`, `--data-dir`
중 허용한 값만 사용한다. `--data-dir`는 개발·시험용 격리 데이터 사용을 위한 고급
옵션이며 일반 사용 경로는 바꾸지 않는다. `/DIR`, `/ALLUSERS`, 임의 Inno 인수나
앱 옵션에 섞인 설치 옵션은 거부한다. 설치·실행 오류는 비정상 종료 코드와 사용자
안내로 전달한다. 암호, 명령 인수, 인증 토큰, 실제 장비 출력은 시작 오류 로그에
기록하지 않는다.

상대 `--data-dir`는 호출한 위치에서 절대 경로로 확정한다. 프로그램 폴더 안이나
연결 폴더를 경유하는 데이터 경로는 양쪽 EXE에서 거부한다. 진단 옵션
`-- --version`과 `-- --smoke-test`는 실제 앱 종료까지 기다려 stdout/stderr와
종료 코드를 전달한다. 일반 앱 실행은 시작 확인 뒤 다운로드 런처가 종료한다.
이 확인은 Python 프로세스 생성만으로 완료되지 않는다. 새 인스턴스는 브라우저
열기 요청이 성공하고 HTTP 처리 루프에 들어간 뒤, 재실행은 기존 서버 식별자·
health 확인과 창 복원이 끝난 뒤 신호를 보낸다. 신호는 현재 사용자 SID와 제품의
다운로드 잠금 접두사에 속한 기존 임의 이벤트로만 전달한다. 준비 전에 런타임이
실패하면 공개 런처가 오류를 표시하고 실패 종료하며 자식의 추가 오류 창은 열지
않는다. 시작 메뉴에서 직접 실행한 경우에는 앱 자체의 오류 안내를 유지한다.

창의 소유 프로세스 조회와 진단 출력은 콘솔 창이 없는 실행을 지원한다. 조회할
가시적인 Edge 계열 창이 없으면 불필요한 프로세스 조회를 생략하고, 창이 있으면
실행 파일·전용 프로필·제목 검사를 모두 유지한다. 조회 스크립트는 고정 인코딩
명령과 UTF-8 파이프를 사용하며 입력 콘솔·콘솔 코드 페이지에 의존하지 않는다.
오류 로그에는 조회 단계·제한 시간·허용한 원인 종류·숫자 오류 코드만 추가한다.
명령줄과 프로세스 조회의 원문 출력은 저장하지 않는다.

## 8. 오프라인 구성과 파일 무결성

기존 ZIP 빌더가 검증한 CPython 3.14.3 x64 임베디드, SQLite, Netmiko, Paramiko,
OpenPyXL 및 고정 의존성, SSH 파서, 웹 정적 리소스와 라이선스를 포함한다. 실행할
때 pip·Python 설치나 외부 CDN 연결을 하지 않는다. Windows 11에 제공되는 .NET
Framework와 Microsoft Edge를 사용하며 별도 WebView2 다운로드를 추가하지 않는다.
Edge가 제거된 PC에서는 임의로 인터넷에서 설치하지 않고 복구 안내를 제공한다.

이 제품에는 AI 모델을 포함하지 않으며 별도 대용량 모델 공급 파일도 없다. 향후
추가하면 모델 버전·크기·라이선스·SHA-256·오프라인 복사 위치·미설치 동작을 이
문서에 먼저 명시해야 한다.

내장 설치 파일은 임시 경로에 추출 후 SHA-256을 확인하고 실행 중 읽기 잠금을
유지한다. 이것은 추출 무결성 확인이다. 게시자 인증을 대신하지 않는다. 현재
Authenticode 서명은 별도 구성되어 있지 않으며 `distribution-info.json`에 실제
서명 여부를 기록한다. 배포 EXE의 SHA-256 사이드카도 게시한다.

## 9. 빌드와 GitHub Actions

1. 기존 소스/내용 검사로 호환 ZIP을 생성하고 SHA-256을 검증한다.
2. `tools/windows_product.py`로 제품 상수와 버전 정의를 생성한다.
3. C# 정책 테스트를 실제 런처 소스와 함께 컴파일·실행한다.
4. 설치될 앱 진입점을 컴파일하고 내장 Python의 `--smoke-test`를 실행한다.
5. 전체 파일 목록·해시를 생성한 후 Inno Setup으로 내부 설치 파일을 만든다.
6. 내부 설치 파일을 리소스로 포함해 공개 EXE를 컴파일한다.
7. 최종 EXE의 해시·소스 커밋·버전·원본 ZIP 해시를 기록한다.
8. 실제 최종 EXE를 일회용 표준 사용자 계정으로 설치·실행·업데이트·제거한다.

`.github/workflows/ci.yml`의 Windows 배포 작업이 이를 수행한다. 기존 데스크톱
검증 작업은 병렬 실행한다. Windows 빌드 도구는 빌드 호스트에만 필요하다.
Inno Setup 6.7.4 설치 파일은 지정 SHA-256을 대조한다.

일반 브랜치/PR 빌드는 검토용 Actions 산출물만 만든다. 기존 `[web-release]`
main 커밋으로 릴리스를 요청한 경우에만 두 검증 작업이 통과한 뒤 게시한다.
게시 단계는 main HEAD, EXE 해시, 버전, 소스 커밋과 성공한 검증 기록을 다시
대조한다. EXE가 기본 다운로드이며 ZIP은 호환용이다. 이 변경 자체는 main 병합이나
즉시 릴리스 발행을 뜻하지 않는다. 2026-11-30 사용자가 적용한 공통 개발 지침
v2.7에 따라 정확한 최종 후보의 필수 검증과 병합 정책을 충족한 뒤 공식 릴리스와
완료 안내를 수행한다. 게시된 파일의 해시·크기·접근 가능 여부를 다시 확인하고,
메일은 기존 발송 기록을 대조하여 한 번만 보낸다. 공개 기록에는 개인정보를 넣지 않는다.

## 10. 검증 범위와 증거

| 검증 | 구현된 검증 방법 | 증거의 의미 |
|---|---|---|
| 제품별 설정·버전·파일 목록 | `tests/test_windows_product.py` | 실제 생성 결과와 해시 검사 |
| 상태·인수·다운그레이드 | `tools/download-launcher-tests.cs` | 실제 C# 정책 코드 실행 |
| 창 복원·프로필·잠금 | `local-web/tests/test_windows_shell.py` | 의존 경계를 분리한 동작 검사 |
| 최종 설치·실행·재실행·제거 | `tools/installed_distribution_validation.py` | 실제 배포 EXE를 구동한 결과 |
| 현재 사용자 권한 | `tools/hosted_standard_user_validation.ps1` | 새 표준 사용자 토큰·프로필 경로 일치 검사 |
| 업데이트·구버전·손상 복구 | 다른 버전으로 만든 최종 EXE 시험 파일 | 패키징 전환 규칙 검사; 과거 릴리스 전체 회귀와 구분 |
| 데이터 보존 | 시험 SQLite·파일 해시·이력 표식 | 시험 데이터가 설치 전후 동일함을 검사 |
| 운영 장비와 사용자 PC | 아래 수동 확인 | 사용자 실제 환경의 결과를 별도로 기록 |

최종 보고의 `ok`, `installer_sha256`, 단계별 결과, Windows 빌드·제품 종류,
표준 사용자 여부를 보관한다. 실패한 검증도 결과 파일을 남기고 게시를 차단한다.
Windows Server 2025 기반 CI는 실제 Windows 11 클라이언트 시험을 대신하지 않는다.

호스트의 기존 데스크톱에서 새 표준 계정을 실행하는 CI는 해당 시험 계정 SID와
실제로 생성한 자식 프로세스의 로그온 SID에만 GUI 및 세션 이름 공간 접근을
임시로 준비한다. 계정 SID와 로그온 세션의 SID는 같지 않다. 자식을 일시 중단
상태로 생성하고 반환된 프로세스 핸들에서 실제 토큰을 읽는다. 예상 계정,
비관리자 토큰, 프로세스/토큰의 같은 양수 세션과 단일 로그온 SID를 검증한 뒤에만
이미 확보한 GUI 객체와 이름 공간에 그 로그온 SID의 비상속 ACE를 추가한다.
별도의 로그온으로 얻은 다른 SID나 PID만 보고 추측한 신원은 사용하지 않는다.
그 뒤 주 스레드의 중단 횟수가 정확히 1인 것을 확인하면서 실행을 재개한다.
준비 실패 때 아직 시작되지 않은 시험 프로세스만 회수하며 제품 프로세스를
강제 종료하지 않는다. 본 시험과 실패 후 진단 로그온의 신원 증거도 분리한다.

세션 이름 공간은 기존의
`\Sessions\<현재 세션>\BaseNamedObjects`만 사용하며 조회·탐색·객체 및 하위
디렉터리 생성의 네 가지 디렉터리 권한 `0xF`만 부여한다. 이는 보안 변경·소유권
변경·삭제 권한을 포함하는 `DIRECTORY_ALL_ACCESS`가 아니다. 전체 시스템 이름
공간이나 제품 잠금 객체의 ACL은 변경하지
않고 관리자 권한 토큰으로 앱을 실행하지 않는다. 같은 시험 토큰에서 임의 이름의
mutex 생성·열기·닫기·소멸과 기존 제품 mutex 부재를 먼저 확인한다. 준비 실패나
원래 GUI/이름 공간 DACL의 복원 검증 실패는 배포 검증 실패다. 이 처리는 CI 시험
환경에만 있으며 사용자 설치 프로그램에는 포함하지 않는다. 브라우저의 sandbox를
끄거나 앱을 관리자 권한으로 시작하여 시험 환경 문제를 우회하지 않는다.

참고: [Windows 클라이언트 로그온 SID의 GUI 접근](https://learn.microsoft.com/en-us/windows/win32/secauthz/processes-in-the-client-security-context),
[CreateProcessWithLogonW의 반환 프로세스와 토큰 조회](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-createprocesswithlogonw).

이 변경 전의 실제 시험에서는 `0x7` 준비 후에도 Win32의 첫 이름 조회가 거부됐다.
Win32 호환 구현은 이름 공간을 열 때 하위 디렉터리 생성 비트도 요구한다. 이것은
Windows 내부 구현을 확인한 증거로 취급하지 않는다. 실제 시험 계정에서 정확한
경로를 `0x7`과 `0xF`로 각각 여는 네이티브 상태 코드를 기록하고, 두 조회와 기존
Win32 mutex 동작이 모두 성공해야 환경 준비를 통과시킨다. 실패를 부재나 성공으로
바꾸거나 추가 이름 공간으로 전환하지 않는다.

참고: [Windows 객체 디렉터리 접근 권한](https://learn.microsoft.com/en-us/windows/win32/devnotes/ntopendirectoryobject),
[커널 객체 보안 정보 읽기](https://learn.microsoft.com/en-us/windows/win32/api/securitybaseapi/nf-securitybaseapi-getkernelobjectsecurity),
[커널 객체 보안 정보 설정](https://learn.microsoft.com/en-us/windows/win32/api/securitybaseapi/nf-securitybaseapi-setkernelobjectsecurity).
접근 비트 가설의 참고 구현:
[ReactOS BaseGetNamedObjectDirectory](https://doxygen.reactos.org/db/d2b/dll_2win32_2kernel32_2client_2utils_8c_source.html).

런처는 데이터 폴더의 `logs`에 단계·설치 상태·검증된 버전·종료 코드와 예외
종류/HResult를 남긴다. 명령줄 인수·장비 인증 정보·브라우저 실행 토큰은 기록하지
않는다. 내장 설치 프로그램의 로그도 같은 폴더에 저장한다. 런처 로그 쓰기 실패는
실행을 중단하지 않고, 설치 로그 경로 준비에 실패하면 해당 로그 옵션을 생략한다.
런처 로그는 64 KiB, 완료된 설치 로그는 마지막 4 MiB로 제한하고 각각 최신 8개를
보관한다. 설치 중 발생한 파일 I/O 실패는 기존 설치 실패 정책을 따른다.
최종 EXE 시험은 실패한 프로세스 ID와 소유 오류 창, 설치 상태와 이 로그의 제한된
진단을 receipt에 보존한다. 해당 시험 EXE의 단일 확인 오류 창을 닫아 수집한
실제 오류 종료 코드는 실패로 처리하며 설치 성공으로 바꾸지 않는다.

설치된 서버는 `lifecycle.jsonl`에 고정된 시작·응답·브라우저 연결·종료 이벤트를
기록한다. 허용된 경로 분류와 HTTP 상태, 연결 수, 종료 사유만 포함하며 실제 요청
경로·쿼리·쿠키·인증 토큰·창 제목·장비 출력은 기록하지 않는다. 일반 이벤트는 서버
프로세스당 최대 128건이고 자동 종료·사용자 종료·최종 종료는 각각 1건을 별도로
확보한다. 파일은 512 KiB 전에 회전하고 이전 파일 1개만 보관한다. 기록 실패는
앱 동작을 변경하지 않으며 브라우저 상태 잠금 밖에서 쓴다. 공개 EXE의 준비 신호는
진단 쓰기보다 먼저 전달한다. 응답 상태는 헤더 전달의 관측이며 화면 렌더링 성공과
구분한다. launch_redirect는 인증 리다이렉트 헤더 처리 완료, document_body_written은
서버의 HTML 본문 쓰기 반환, document_body_failed는 본문 쓰기의 I/O 예외를 뜻한다.
본문의 고정 route 값으로 인증된 index/matrix와 인증되지 않은 안내 페이지를 구분한다.
이 이벤트는 브라우저 수신·렌더링이나 자산 요청 성공을 의미하지 않으며 I/O 예외를
숨기지 않는다. 원문 URL·본문·쿠키·예외 메시지는 수집하지 않는다.
페이지 연결 대기 20초와 마지막 연결 종료 유예 5초는 그대로 유지한다.

최종 EXE 시험의 창 대기는 시작 직후와 제한된 간격에 서버 health, 실제 소유 창의
제목 분류·실행 파일·전용 프로필·실행 인수 일치 여부를 나눠 관측한다. 원문 명령줄과
인증 URL은 비교에만 사용하고 receipt에는 불리언·고정 분류만 남긴다. Edge 자식
프로세스 종류도 정해진 분류로만 기록한다. 이 진단은 실제 창 판정이나 health 조건을
대체하지 않고 별도 브라우저 연결을 만들어 앱을 인위적으로 유지하지 않는다.

이름 공간의 추가 관측은 시험 계정의 별도 보조 프로세스에서 현재 토큰의 로그온
SID만 제한 SID 목록으로 지정한 합성 제한 토큰을 사용한다. 기존 세션의 정확한
`BaseNamedObjects`를 `0xF` 접근으로 여는 권한 검사만 수행하며 ACL·객체를 변경하지 않는다.
원래 스레드 신원 복원을 확인한 후 결과를 반환한다. 이 접근 결과는 진단 자료이며
실제 Edge의 토큰·무결성 수준·AppContainer 정책을 재현했다는 증거가 아니다.
접근 거부를 실제 EXE 검사의 통과나 생략으로 바꾸지 않는다.
참고: [Windows 제한 토큰의 두 접근 검사](https://learn.microsoft.com/en-us/windows/win32/secauthz/restricted-tokens),
[Chromium 제한 토큰 구성](https://github.com/chromium/chromium/blob/main/sandbox/win/src/restricted_token_utils.cc).

최초 앱 창 검사 실패 후 서버의 정상 종료가 확인되면 같은 시험 오케스트레이터
토큰/데스크톱에서 제품과 독립된 합성 loopback 페이지를 새 Edge 프로필로 최대
20초 동안 열어 본문 전송과 JavaScript callback을 분리한다. 실제 앱의 인증,
데이터, 자산, 연결 유지 코드는 사용하지 않는다. 기존 앱 모드 시작 인수를 유지하며 합성 시험에만
브라우저 진단 로깅 인수를 추가한다. sandbox/보안 정책을 변경하지 않는다. 원래 앱의 오류 창이 남아 있어도
합성 프로필을 구분한다. 진단은 성공한 lifecycle 검증에 추가하지 않으며 실패한
검증을 통과로 바꾸지 않는다. 기록은 고정된 성공 여부, 런처 종료 코드, 관측된
소유 프로세스/창 수 및 오류 종류만 포함한다. 원문 URL, 페이지, 명령줄과 제목은
기록하지 않는다. 정확한 시험 SID·합성 프로필·실행 파일·app 인수가 일치한
창에만 현재 HWND/PID와 실행 파일을 재확인하여 WM_CLOSE를 전달한다. 닫지
못한 합성 프로세스는 기존 일회용 시험 계정의 teardown 정책을 유지하며 강제
종료하지 않는다. 합성 페이지까지 실패하면 제품 코드와 독립된 브라우저/시험
환경의 문제 가능성이 높아지나 Windows 11 실제 환경의 정상/실패를 단정하지 않는다.
CI637에서 독립 합성 페이지의 본문 쓰기는 성공했으나 JavaScript callback과 renderer
관측은 실패했다. 제품 서버 수정 대신 이 합성 프로필에서만 `--enable-logging`과
명시적인 로그 경로를 사용한다. 로그 끝 최대 64 KiB의 완전한 줄 중 고정 소스 파일명,
오류 종류 및 알려진 숫자 launch result만 요약하며 원문 로그는 receipt나 artifact에
포함하지 않는다. 누락/읽기 거부는 진단 부재로 기록한다. 로그 파일은 일회용 합성
프로필 안에만 존재하며 기존 시험 환경 teardown을 따른다. 로깅이 브라우저 실행에
영향을 줄 수 있으므로 이 진단은 실제 제품 검증을 대체하지 않는다.
참고: [Chromium Windows 자식 프로세스 로깅](https://chromium.googlesource.com/chromium/src/+/main/content/browser/child_process_launcher_helper_win.cc),
[Chromium sandbox launch result](https://chromium.googlesource.com/chromium/src/sandbox/+/974cb223bd024249acc0b79c738ef358ccab71a5/policy/win/sandbox_win.cc).

CI638에서도 합성 HTML 본문은 전송됐지만 JavaScript callback은 없었고 브라우저 로그의
인식된 오류는 0건이었다. 로그 분류 결과만으로 자식 프로세스 시작 실패나 원인을
확정하지 않는다. 다음 진단은 실제 표준 사용자 시험 시작 전에 호스트에서 WMI
Win32_ProcessStartTrace / Win32_ProcessStopTrace를 구독한다. msedge.exe 및
해당 세션으로 범위를 좁히고, receipt에는 정확한 일회용 시험 SID를 검증한
이벤트의 PID, 부모 PID, UTC 시각, 종료 상태만 종류별 최대 256건 남긴다.
원문 이벤트, 명령줄, URL 및 다른 사용자의 데이터는 보존하지 않는다.
구독 실패·관측 누락은 진단 한계로 기록하며, 이벤트 부재를 renderer 미생성으로
단정하지 않는다. 실제 제품, 보안, 권한 및 필수 lifecycle 합격 조건은 변경하지 않는다.
참고: [Microsoft Win32_ProcessStartTrace](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/krnlprov/win32-processstarttrace),
[Win32_ProcessStopTrace](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/krnlprov/win32-processstoptrace).

CI639의 실제 증거에서는 시작 이벤트 53건, 종료 이벤트 0건이 보존됐다.
양쪽 구독은 성공했지만 종료 이벤트 자체가 전달되지 않은 것인지, 신원이나 필드
검증에서 제외된 것인지 알 수 없다. 시작/종료별 고정된 결과 종류의 집계만 추가한다.
거부된 이벤트의 SID, PID, 원문 또는 다른 사용자의 식별 정보는 절대 보존하지 않는다.
누락된 SID를 이전 PID와 추측으로 연결하지 않으며 기존의 정확한 SID 검증은 유지한다.
이 집계는 진단 자료일 뿐 합격 조건이 아니다.

독립 합성 페이지도 실패하고 같은 호스트의 권한 준비가 통과한 상태이므로, 호스트
내에서 동일한 진단 수정만 반복하지 않는다. 별도의 폐기 가능한 Windows 11 VM에서
실제 대화형 로그온을 완료한 새 비관리자 계정으로 동일 후보의 3개 EXE와 기존
`installed_distribution_validation.py`를 실행하는 독립 비교 검증이 필요하다.
이 경로는 현재 호스트의 보조 로그온이나 계정 간 GUI 권한 준비 없이 재현 여부를
구분할 수 있다. 기존 앱/데이터/등록이 있는 프로필에서는 사용하지 않는다.
검증기에 `--fixture-account`, 실제 계정명, 실제 세션 ID, `WinSta0\Default`,
세 EXE와 제품 설정 및 receipt 경로를 지정한다. 모든 16단계와 정확한 SHA-256,
비관리자 토큰, 프로필 및 데이터 보존 검사 결과를 확인한다. 이 별도 결과로
기존 필수 CI 실패를 통과 처리하거나 릴리스 정책을 변경하지 않는다.
이 환경이 확보되지 않으면 해당 비교는 미실행으로 명시한다.

CI652에서도 독립 페이지의 JavaScript callback 실패가 재현되었다. WMI 시작
51건은 보존되었지만 종료 이벤트 집계 자체가 비어 있어 추가 필터 보완으로
원인이 밝혀지지 않았다. 같은 호스트의 진단 반복 대신 실패 시 정확한 세 EXE의
독립 비교 검증 자료를 보존한다. 기존 실패 artifact에는 현재 EXE만 포함되므로
이전/다음 합성 fixture를 같은 빌드로 비교하기 어려웠다.

lifecycle 실패 뒤에만 별도 Actions artifact
`Aruba2930F-independent-comparison-unverified`를 생성한다. 세 빌드의 소스 SHA,
공통 원본 ZIP 해시, 제품 ID, 버전 순서, fixture 표시 및 EXE/sidecar SHA-256을
대조하고, 각 EXE와 메타데이터, 검증기와 제품 설정을 별도 폴더에 복사한다.
`comparison-manifest.json`에는 11개 파일의 SHA-256을 기록한다.
이 자료는 공식 릴리스나 성공 receipt가 아니며 게시 작업의 입력에 포함되지 않는다.
검증 실패를 성공으로 변경하지 않으며 기존 lifecycle/게시 게이트를 유지한다.

독립 시험 시 실제 Actions archive SHA-256과 manifest의 소스 SHA 및 각 파일의
해시를 먼저 대조한다. 별도 폐기 가능한 Windows 11 x64 VM에서 이름이
`A2930Fixture` 뒤에 8자리 소문자 16진수가 붙은 새 로컬 비관리자 계정으로
직접 로그인한다. 검증 도구용 Python 3.14 x64만 준비한다(사용자 제품 설치에는
Python이 필요하지 않다). 압축을 푼 폴더에서 일반 권한 PowerShell로 실행한다.

```powershell
$manifest = Get-Content -LiteralPath comparison-manifest.json -Raw | ConvertFrom-Json
foreach ($entry in $manifest.files.PSObject.Properties) {
    if ((Get-FileHash -LiteralPath $entry.Name -Algorithm SHA256).Hash -ine $entry.Value) {
        throw 'Comparison evidence checksum mismatch.'
    }
}
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
py -3.14 installed_distribution_validation.py --fixture-account --expected-user $env:USERNAME --expected-session $session --expected-desktop 'WinSta0\Default' --installer current/Aruba2930F.exe --previous previous/Aruba2930F.exe --newer newer/Aruba2930F.exe --product windows-product.json --output comparison-receipt.json
```

실제 계정/프로필, 제품 종류(Windows 11 client), 세 EXE SHA-256, 단계별 결과를
기록한다. VM의 성공 또는 실패는 호스트 CI와 별도 비교 근거일 뿐이며 자동
릴리스 차단을 해제하지 않는다. 실제 운영 PC/장비/데이터에는 이 시험을 수행하지 않는다.

### 추가 OS 비교 진단 (PR 전용)

기존 Windows Server 2025 필수 검증은 변경하지 않는다. 해당 작업이 실패하고
같은 실행의 비교 artifact 업로드가 성공한 경우에만, 이 작업 브랜치의 동일 저장소 PR에서
별도 Windows Server 2022 x64 호스트의 진단 작업을 시작한다. 같은 checkout SHA와
세 EXE/메타데이터/검증기/제품 설정의 manifest를 다시 생성하여 원본 SHA-256과
대조한 뒤 기존 표준 사용자 검증기를 그대로 실행한다. 새 EXE를 빌드하지 않는다.
두 환경의 OS build, Edge 실행 및 단계별 receipt를 비교할 수 있다.

CI의 첫 2022 비교는 기존 검증기의 build 22000 하한에 의해 실제 EXE 실행 전
preflight에서 실패했다. 비교 job에서만 `-Server2022Comparison`을 명시하여
검증기가 build 20348, Server product type 3, AMD64 64-bit인 경우에만 같은
16단계 시험을 실행하도록 한다. 기존 2025/Windows 11 기본 경로는 이전 하한을
그대로 유지한다. 비교 receipt는 `server_2022_comparison: true`로 구분하고
모든 시험과 host 검증이 성공할 때만 `comparison_passed: true`를 기록한다.
비교 결과의 `ok` 및 `passed`는 성공 시에도 false로 유지하여 정식 합격 증거와
혼동하지 않는다. 실제 Windows 11 사용자 검증은 여전히 별도 미수행이다.

CI 46512467545에서 실제 Server 2022의 EXE를 실행했으나 내부 Inno Setup의
`MinVersion=10.0.22000` 제한으로 설치가 종료 코드 1(외부 런처 7)로 거부되었다.
제품 지원 OS 하한은 변경하지 않는다. 이 환경의 제품 설치 성공은 기대하지 않으며,
최초 EXE 실행 실패 및 정리 완료 후에만 기존 독립 합성 Edge 렌더링 검사를 추가로
수행하여 2025의 HTML/JavaScript 콜백 진단과 비교한다. 합성 페이지가 성공해도
원래 EXE 실패와 릴리스 차단은 유지한다. 실행 전 실패 또는 정리 미완료 시에는
합성 검사도 실행하지 않는다.

2022 진단 결과는 실제 Windows 11 client 검증이나 Windows Server 2025 필수 게이트의
대체가 아니다. 별도 진단 artifact는 릴리스 입력에 연결하지 않는다. 성공하더라도
기존 실패를 통과로 변경하지 않는다. 실패 시 동일 환경을 반복 실행하지 않고 차이를 분석한다.

### 사용자 Windows 11 PC에서 확인할 항목

1. Python이 없는 표준 사용자 계정에서 EXE 더블클릭으로 설치·앱 열기.
2. 창을 최소화한 뒤 같은 EXE를 다시 열었을 때 기존 창과 작업 상태 복원.
3. 기존 포터블 데이터를 가진 PC에서 신뢰한 SSH 지문·백업·Ping·전력 이력 유지.
4. 새 버전 업데이트 후에도 위 데이터와 외부 백업 폴더 연결 유지.
5. 예전 EXE 재실행 시 현재 버전 유지.
6. 진행 중인 실제 장비 작업이 있을 때 업데이트가 작업을 중단하지 않는지 확인.
7. Windows 설치된 앱에서 제거 후 프로그램·바로가기 제거 및 사용자 데이터 보존.
8. 사내 보안 프로그램·SmartScreen·한글 사용자 경로·Edge 정책 환경에서 실행.

이 목록의 실제 완료 여부는 사용자 확인 결과로 기록한다. 코드 구현이나 CI 통과로
현장 검증까지 완료했다고 표시하지 않는다.

## 11. 참고 구현과 차이

AWQM `feature/unified-launcher`의 관찰 커밋
`5c04e35ba40c5dc629076e41534cca16ed4b2f56`을 기준으로 설치와 실행 분리, 내장
설치 파일 검증, 사용자별 직렬화, 기존 창 복원 개념을 적용했다.

- [AWQM 다운로드 런처](https://github.com/sebia1993/Aruba-Wireless-Quality-Monitor/blob/5c04e35ba40c5dc629076e41534cca16ed4b2f56/tools/download-launcher.cs)
- [AWQM 설치 구성](https://github.com/sebia1993/Aruba-Wireless-Quality-Monitor/blob/5c04e35ba40c5dc629076e41534cca16ed4b2f56/tools/windows-installer.iss)
- [Inno Setup 사용자 권한](https://jrsoftware.org/ishelp/topic_setup_privilegesrequired.htm)
- [Inno Setup 버전 비교](https://jrsoftware.org/ishelp/topic_isxfunc_comparepackedversion.htm)

AWQM의 명시적 설치 인수 우회는 적용하지 않았다. 이 제품은 모든 지원 옵션에
공통 버전 검사를 적용하고, 파일 목록과 미완료 표시를 사용해 복구와 차단을 구분한다.
서비스용 전체 사용자 설치·후보 버전 보관은 현재 앱의 실행 모델에 필요하지 않다.

## 12. 요구사항별 완료 근거

작업 ID는 **WIN-DIST-001**이다. 아래 검증 코드가 존재한다는 사실과 그 코드가
최종 EXE에서 통과했다는 사실을 구분한다. 최신 후보 SHA, 실제 실행 결과와 링크는
기존 `DEVELOPMENT_LOG.md`와 해당 PR을 사용한다.

| 요구사항 | 구현 위치 | 필수 증거 |
|---|---|---|
| 1. 기본 EXE 하나 | `build-installer.ps1`, CI 게시 단계 | 실제 Release Asset 이름·크기·SHA-256 |
| 2. 최초 설치 후 실행 | `download-launcher.cs` | 표준 사용자 first-install 자동 실행 |
| 3. 동일/상위 설치 재사용 | 버전 정책과 전체 manifest 검사 | PID/HWND 재사용, 프로그램 해시·mtime 불변 |
| 4. 구버전 업데이트/데이터 유지 | Inno, 기존 데이터 경로 | 이전 버전 fixture→현재, SQLite/파일 해시 불변 |
| 5. 자동 다운그레이드 금지 | 외부/내부 버전 하한 검사 | 새 정상 설치 재사용, 새 불완전 설치 거부 |
| 6. 현재 사용자 설치 | manifest, Inno lowest | 실제 비관리자 토큰과 HKCU/프로필 경로 |
| 7. 사용자 개발 환경 불필요 | CPython·의존성 포함 | 설치된 private Python 경로에서 실행 |
| 8. 기존 창 복원 | `windows_shell.py` | 같은 소유 Edge 창 최소화→같은 HWND 복원 |
| 9. 프로그램/데이터 분리 | 제품 설정, C# 인수 검사 | 경로 분리·상대 경로 정규화·프로그램 내부 경로 거부 |
| 10. 불완전 설치 처리 | manifest, INSTALLING, 제거 로그 재생성 | 파일 누락·EXE 손상·제거 로그 누락·중단 표식 검사 |
| 11. 옵션 분리 | 공유 인수 파서 | 잘못된 옵션 거부, 진단 출력/종료 코드 전달 |
| 12. 필요한 서비스만 | 서비스 미사용 결정 | 기존 실행 모델 확인; 서비스 생성 코드 없음 |
| 13. 제품별 설정 | JSON→C#/Inno/제품 정보/창 제목 | 제품 구성 생성과 독립 mutex/데이터 경로 검사 |
| 14. 오프라인 런타임 | 기존 검증 ZIP 재사용 | 패키지 내용·내장 Python smoke; 모델 N/A |
| 15. 최종 EXE 검증 | 표준 사용자 검증기 | 설치·재실행·업데이트·복구·직접 제거·재설치 receipt |
| 16. Actions 연결 | `.github/workflows/ci.yml` | 해당 SHA의 두 필수 작업 및 게시 해시 대조 |

## 13. 안정성 12개 영역과 품질 게이트

공통 지침 v2.7은 2026-11-30 적용했다. 개발자 자동 검증은 임시 데이터·모의 장비와
일회용 Windows 표준 사용자만 사용한다. 아래 **Q01–Q12 모두 적용**한다. 사용자
담당 항목은 §10에 별도로 기록하며 개발자 자동 검증 완료로 대신하지 않는다.
필수 게이트에 실패·미실행이 있으면 정식 릴리스는 보류한다.

| ID / 영역 | 필수 검증 및 합격 기준 | 환경 / 담당 / 증거 |
|---|---|---|
| Q01 예외 처리 | 잘못된 인수·접근 실패·손상 파일·런타임 누락을 성공으로 표시하지 않음. 진단 child의 실제 출력/종료 코드 전달 | Python 경계 검사 + C# 실제 소스 검사 / 개발자 / CI 로그 |
| Q02 안전한 복구 | 버전 확인 가능한 손상만 복구, 더 높은/미확인 버전은 보존·중단. 복구 실패 때 실행 금지 | C# 정책 + 최종 EXE 장애 주입 / 개발자 / lifecycle JSON |
| Q03 데이터 무결성 | 시험 SQLite·신뢰 파일·백업·이력의 바이트 해시가 업데이트·제거 전후 동일 | 일회용 프로필 / 개발자 / lifecycle JSON |
| Q04 회귀 | 기존 desktop/web 단위·통합·브라우저·ZIP smoke와 새 테스트가 모두 통과 | 기존 Windows CI / 개발자 / 두 필수 작업 |
| Q05 장애 주입 | CSS 삭제, App EXE 손상, 제거 로그 누락, INSTALLING, 버전 불명·새 버전 부분 설치에 정책대로 대응 | C# fixture + 실제 EXE / 개발자 / CI와 lifecycle JSON |
| Q06 동시성 | 다운로드/설치/제거 직렬화, 앱 실행 중 변경 거부, 같은 서버·창 재사용, 직접 제거와 시작의 잠금 배제 | Windows mutex·파일 잠금·프로세스 / 개발자 / C# 검사와 lifecycle JSON |
| Q07 성능·리소스 | 각 실행이 검증기 제한 시간 안에 종료/시작, 반복 실행 뒤 PID/HWND와 프로그램 파일 유지. 단계별 경과 시간·파일 크기 기록 | 동일 Windows 시험 프로필 / 개발자 / lifecycle JSON. 새 배포 경로의 최초 기준이며 과거 버전 성능 개선 주장은 하지 않음 |
| Q08 로그·관측 | 시작 오류는 제한된 순환 로그와 진단 코드, 비밀번호·인수·실행 토큰은 배제. 실패 단계도 receipt 보존 | Python 회귀 + 실패 receipt / 개발자 / CI 로그·JSON |
| Q09 설치·업데이트·복구 | 최종 EXE 최초 설치→자동 실행→재사용→업데이트→복구→제거→재설치와 보존 데이터 확인. 자동 다운그레이드 금지 | 일회용 비관리자 Windows 계정 / 개발자 / lifecycle JSON |
| Q10 코드 품질 | 기존 Ruff·포맷·Mypy·커버리지 기준 유지, 독립 리뷰의 높은 위험 결함 해소 | 기존 validate.ps1 / 개발자·리뷰 담당 / CI와 PR |
| Q11 보안·의존성 | 기존 고정 버전·비밀 검사·의존성 감사 예외 정책 유지, 경로 이탈/연결 폴더 거부, 내장 설치/빌드 도구 해시 대조 | 기존 감사 + C# + 빌드 / 개발자 / CI 로그 |
| Q12 릴리스 품질 | 정확한 후보 SHA의 필수 CI 통과·manifest/EXE/receipt 일치, 같은 바이트 게시 후 실제 Asset 다운로드 해시 대조 | Actions·GitHub Release / 개발자 / run·Release·PR 링크 |

기존 기능의 기준 소스는 `9cff97524d20f171becebc0ee4381931bf204893`이다.
네트워크 작업 알고리즘·DB 스키마 변경은 없으며 기존 회귀를 유지한다. 새 설치 경로의
최초 측정값을 기준으로 남긴다. 실제 장시간 운전·기업 Edge 정책·SmartScreen 및
운영 장비 성능은 사용자 검증이며 단축·모의 검사 결과로 통과 처리하지 않는다.
현재 제품의 서비스 복구와 대용량 모델 전송은 해당 기능이 없어 N/A이다.

### 수동 복구와 롤백 제한

앱 화면에서 서버를 종료하고 모든 장비 작업이 끝난 뒤 같은 버전 또는 더 높은
공식 EXE의 복구 기능을 사용한다. 버전을 확인할 수 없는 설치는 자동으로 지우지
않는다. 운영자는 프로그램/데이터 경로와 `VERSION.txt`, `INSTALLING.txt`, 설치
등록 버전을 확인하여 알려진 정상 설치 파일을 선택해야 한다. 데이터 백업은 서버가
완전히 종료된 뒤 SQLite 관련 파일을 함께 보존하며 실행 중 파일을 임의 복사하지 않는다.
프로그램 버전 롤백과 데이터 스키마 롤백은 자동 제공하지 않는다. 이전 EXE로 강제
덮어쓰거나 버전 표식을 지워 차단을 우회하지 않는다.

### 진행률과 재개 기록

구현 가중치는 최초 범위에 고정한다: 구조 조사 5, 런타임/창 복원 25, 런처 정책 25,
설치·제품 설정 20, CI/릴리스 연결 15, 문서 10(합계 100). 구현 완료 여부는 코드와
리뷰 근거로 판단하며 검증 완료율은 Q01–Q12의 실제 통과 수/12로 별도 계산한다.
완료 이메일과 게시 후 다운로드 확인도 실제 성공 여부를 따로 기록한다. 이전 수치가
없으면 증감은 비교 기준 없음으로 표시한다. 같은 후보의 CI가 진행 중일 때는 추가
수정·중복 빌드를 시작하지 않는다. 기록만 바뀔 때는 PR 갱신을 우선한다.

현재 진행률은 GitHub에 기록된 구현 및 검증 근거를 기반으로 한 추정치입니다.
실제 현장 검증 및 사용자 직접 확인 항목은 별도 상태로 관리됩니다.
