# 개발 기록

## 2027-01-02 22:09 KST · 로컬 웹 v1.41.2 정식 배포 준비

- 감사 결함 일괄 수정 후보 `ea20adebcea06f877941b550b3f5fa0a5dc47306`의 [PR #145](https://github.com/sebia1993/aruba-2930f-config-backup/pull/145)에서 Windows Server CI([Run 52852669431](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/52852669431): `Windows single EXE installation and lifecycle` 12m24s, `Windows x64 validation and package` attempt 2 9m11s)와 CodeQL([Run 52852662291](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/52852662291)) 전체 통과를 확인했다.
- 사용자 승인에 따라 로컬 웹 서버·페이로드 빌더·안내 문서·변경 기록을 `1.41.2`(`web-v1.41.2`)로 맞추고, 기존 `[web-release]` 정식 릴리스 게이트를 통해 `main` 병합 후 자동 검증·표준 사용자 설치 시험·GitHub Release 게시 및 자산 SHA-256 대조를 진행한다. Windows Server CI와 실제 Windows 11 사용자 PC·실장비 현장 검증은 구분해 기록한다.

## 2026-12-31 07:24 KST · 감사 후속 결함(중간·낮음) 추가 수정 (개발 브랜치)

- 선행 커밋 `059a5e0`의 [PR #145](https://github.com/sebia1993/aruba-2930f-config-backup/pull/145) Windows Server CI([Run 52717142542](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/52717142542): `Windows x64 validation and package`, `Windows single EXE installation and lifecycle` 16단계)와 CodeQL([Run 52717136025](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/52717136025)) 전체 통과를 확인한 뒤, 남은 감사 항목을 일괄 보완했다. 배포 버전과 정식 릴리스는 변경하지 않았다.
- **PoE·SSH·호스트 키 및 데스크톱 코어 동기화:** 양쪽 `port_control.py`/`poe_power.py`에서 `PSE Allocated Power`/`PD Requested Power`/`PSE Actual Power` 단축 라벨 충돌 방지, 2열 분리 및 `mW`→`W` 변환을 추가했다. 양쪽 `ssh.py`의 `_prepare_aruba_login()`이 `Press any key to continue` 이전 배너의 `#`/`>` 문자에서 조기 종료되지 않도록 끝단 프롬프트 패턴으로 좁혔다. 양쪽 `hostkeys.py`의 원자적 교체에 Windows 일시 잠금(`PermissionError`) 재시도를 추가하고, 데스크톱 `src/`에 `JL320A` 미확인 호스트명 지원(`batch_port_control.py`), `-Trk<N>` 포트 행(`port_control.py`), `remove_reviewed`/`expected_fingerprint`(`hostkeys.py`), 정확 일치 `up`/`down` 판정(`port_status_mapper.py`)을 반영했다.
- **백업 이력·Ping 인벤토리·설치 빌드·UI:** `backup_history.py`가 손상된 `.xlsx`의 `zlib.error`/`InvalidFileException`/`EOFError`/`TypeError`를 파일 단위로 건너뛰도록 보강하고, `ping_inventory_import.py`의 수식 접두사 차단을 공백/탭 뒤 `=`, `+`, `-`, `@`까지 확장했다. `tools/build-installer.ps1`은 추적 중인 작업 트리에 미커밋 변경이 있으면 기본 거부(`-AllowDirty` 선택)하고 `distribution-info.json`에 `sourceTreeDirty`를 기록한다. 프런트엔드는 `backup.run` 실패/재연결 시 `#backupDeviceProgress` 숨김(`backup-tools.js`, `app.js`), 호스트 키 일괄 검토·제거 버튼 `dataset.job` 및 초기 비활성화(`app.js`), `matrix.html` 단일 포트 재조회 버튼의 `retryBusy` 분리 잠금, `cable-tools.js`의 `groups` 미포함 직접/원문 대상 `matchesResumedScope` 판정을 수정했다.
- **Linux 자동 검증 결과 (Python 3.14.10):** `tools/check_version.py`, `tools/check_no_secrets.py`, `ruff check .`, `ruff format --check .`(294개), `mypy src shared/src`(39개), `node --check static/*.js`, `node --test tests/*.cjs`(39/39 통과), 데스크톱 `pytest --cov`(1,314 통과, Linux PowerShell 1건 건너뜀, 분기 커버리지 87.84%), 로컬 웹 `unittest`(539건 중 기존 Windows 전용 오류 6건·건너뜀 3건 제외 530건 통과). 최종 커밋의 Windows Server CI 결과는 PR #145에 기록하며, 실제 Windows 11 PC와 실장비 검증은 별도 현장 확인 범위다.

## 2026-12-30 18:01 KST · 감사 우선순위 결함 일괄 수정 (개발 브랜치)

- web-v1.41.1 `79875e7` 기준으로 우선순위가 높은 결함(높음 9건 전체 및 주요 중간 결함)을 수정하고 회귀 테스트를 추가했다. 배포 버전과 정식 릴리스는 변경하지 않았다.
- **Windows 실행·패키징·CI:** `Enable-LAN-Firewall.ps1`에서 설치형 런처의 따옴표 인자(`"-B" "-X" "utf8"`)를 허용하고, `LocalServer`/`LanListener`에 `allow_reuse_address = False` 및 `SO_EXCLUSIVEADDRUSE`를 적용했다. `windows-installer.iss`의 `VersionGate`에 `install-manifest.json` 검증을, `AcquireDataLock`/`InitializeUninstall`에 재분석 지점 검사를 추가했다. `download-launcher.cs`의 `--uninstall` 정리 대기와 `download-setup-*.log` 지연 생성, `ci.yml`의 `main` 중도 취소 방지를 반영했다.
- **SSH·포트 제어·작업 큐·UI:** `ParamikoHostKeyProbe.probe()`의 전역 `session_legacy_ssh.revoke()` 동시성 경쟁을 해소하고, `banner exec` 경계 처리와 `PortControlSSHSession._exchange()` 명령 에코 검증을 양쪽 SSH 코어에 반영했다. `Jobs.claim_shutdown()`의 활성 작업 우선 검사, `ping.trace` 이벤트 결과 정리(`body.clear()` 이전 캡처), `_start_worker()` 롤백, `controls.py` 사후 `ControlOutcomeUnknown` 추적, 프런트엔드 취소·오류 노출·`control.apply` 정리·`ports.refresh` 복구·`browser-presence.js` 재연결을 수정했다.
- **Ping·네트워크 구성도:** 장시간 Ping의 WAL `prune()` 커밋 순서와 `maxMb` 정리, `_storage_failed()`의 활성 슬롯/잠금 소유권 보호, `show ip`의 `Disabled`/`DHCP/Bootp` 무주소 `Proxy ARP` 열, traceroute의 `<1 ms`/`* Request Timed Out`, Ping 부동소수점 RTT·unreachable 요약·엑셀 제어문자 제거 및 `export_book()` 정리·`web-history.sqlite` WAL을 반영했다. 구성도는 `-Trk<N>` 로컬/개별 LLDP, 여러 줄 `System Descr`, `OOBM` 무시, 4열 지빅 시리얼 절단 방지, 빈 Down 슬롯 및 HPE `SFP+DA*` DAC 분류, 그래프 자가 루프/실패 스위치 충돌 검사를 보완했다.
- **Linux 자동 검증 결과 (Python 3.14.10):** `tools/check_version.py`, `tools/check_no_secrets.py`, `ruff check .`, `ruff format --check .`(294개), `mypy src shared/src`(39개), `node --check static/*.js`, `node --test tests/*.cjs`(37/37 통과), 데스크톱 `pytest --cov`(1,304 통과, Linux PowerShell 1건 건너뜀, 분기 커버리지 87.81%), 로컬 웹 `unittest`(538건 중 기존 Windows 전용 오류 6건·건너뜀 3건 제외 529건 통과). Windows CI(C#·Inno Setup·브라우저·표준 사용자 설치 16단계)는 기능 PR에서 검증하며, 실제 Windows 11 PC와 실장비 검증은 별도 현장 확인 범위다.

## 2026-12-30 16:26 KST · 로컬 웹 v1.41.1 광링크 및 지빅 자산 13건 수정

- web-v1.41.0 `ca2604130ad8a9e6677ece6f5928f4d9979f3fa7`의 점검 결과를 [작업지시서와 항목별 회귀 기록](docs/superpowers/plans/2026-12-30-2930f-optic-stability.md)에 연결했다. 송수신 우선순위·LLDP 충돌·실패 구간·자산 중복 등 13건에 대한 모의 시험을 추가했다.
- local-web에서 `PYTHONPATH=core python -m unittest discover -s tests -p 'test_topology*.py'` 144건, Node 37건, 배포 구성 5건, `tests/browser_topology.py`와 `tests/browser_topology_layout.py` 통과. macOS 웹 전체 523건 중 기존 Windows 전용 오류 5건과 건너뜀 3건을 확인했다.
- 후보·병합 소스, Windows CI 실행과 설치 파일 검증 및 정식 게시 결과는 기능 PR에 기록한다. 모의 응답 시험만으로 장비별 실제 응답 형식이나 Windows 11 사용자 PC 동작을 확인할 수 없다.

## 2026-12-30 12:38 KST · 로컬 웹 v1.41.0 광링크 점검 및 지빅 자산

- web-v1.40.0 `6da20c1f17ec10374c6069366466282cad35905a`에서 시작했다. [작업지시서와 항목별 결과](docs/superpowers/plans/2026-12-30-2930f-optic-diagnostics.md)에 점검 우선순위, 방향별 수신 기준, 사양 근거, 수동 수신 추이와 자산 목록의 합격 조건을 기록했다.
- local-web에서 `PYTHONPATH=core python -m unittest discover -s tests`로 509건 중 기존 macOS 오류 5건, 건너뜀 3건을 확인했다. 구성도 130건, Node 34건, 패키지 구성 5건과 `tests/browser_topology.py`, `tests/browser_topology_layout.py`는 통과했다. 작은 화면에서 첫 연결 행이 잘리는 문제와 미확인 모델 분류를 수정한 뒤 재검증했다.
- Windows 검증과 게시 결과는 후보 및 main SHA, CI 실행 기록, 설치 파일 해시와 함께 기능 PR에 남긴다. 실장비나 Windows 11 사용자 PC는 별도 확인 대상이다.

## 2026-12-30 10:56 KST · 로컬 웹 v1.40.0 정식 배포 준비

- web-v1.39.0 `27077802c9c8a6c7966bc9da7e11240b6d3bc574`을 기준으로 서버와 설치 페이로드, 다운로드 안내 및 변경 기록의 버전을 맞췄다. [제조사 사양 대조 작업지시서](docs/superpowers/plans/2026-12-30-2930f-hpe-reference.md)에 기존 모의 장비 검증과 한계를 기록했다.
- 후보와 병합 후 main의 소스 SHA, Windows 자동 검증, 설치 시험 기록과 공개 EXE 대조 결과는 해당 PR과 CI 실행 기록에 남긴다. 실제 Windows 11 사용자 PC와 2930F 실장비의 연결은 현장 검증 범위다.

## 2026-12-30 10:22 KST · 2930F 제조사 사양 대조 및 가상 응답 검증

- web-v1.39.0 `27077802c9c8a6c7966bc9da7e11240b6d3bc574`에서 출발했다. [작업지시서와 HPE 공식 자료](docs/superpowers/plans/2026-12-30-2930f-hpe-reference.md)에 16개 제품번호, 구분 기준과 시험 결과를 정리했다. 스위치별 일괄 조회와 필요한 포트만 다시 읽는 기존 동작을 유지했다.
- 모의 장비 2대의 물리 포트 80개에서 병렬 광링크 4개가 양쪽 포트에 일치했다. 장비가 일부 항목을 비워도 확인된 모델 정보를 유지한다. HPE 모델 사양을 연결 상세와 Excel·PNG·인쇄에 구분해 표시한다.
- macOS에서 구성도 120건, Node 26건, 패키지 구성 5건 및 Chromium 시험을 통과했다. 로컬 웹 전체 499건 중 기존 Windows 전용 오류 5건, 건너뜀 3건을 확인했다. 실제 스위치·Windows CI·Windows 11 PC는 미실행이다. 이 변경은 로컬 개발본에만 적용했다.

## 2026-12-30 08:36 KST · PR #141 구성도 패널 참조 제한

첫 후보 `a5175b853ee5acf816ff48f90c1c350166b5e19e`의 [CI 52635674744](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/52635674744)에서 Windows 두 작업과 표준 사용자 설치 검증 16개가 통과했다. 별도 CodeQL 검사에서 도구의 aria-controls 값을 받는 $ 호출에 경고가 발생했다. 기존 함수는 ID 조회만 수행한다. 직접 getElementById를 사용하고 구성도 내부의 패널만 열도록 제한했다. 잘못된 대상이 요약 영역을 숨기지 않는지 브라우저 시험에 추가했다. 새 후보를 다시 검증한다.

## 2026-12-30 08:18 KST · 로컬 웹 v1.39.0 구성도 회귀 수정과 배포 준비

- web-v1.38.0의 `bb81c40411f174e22ba47ca65cbc7a5abcb3fafb`에서 이어 온 구성도 진단·이력·경로·배치·내보내기에 [12개 회귀 조건과 검증 결과](docs/superpowers/plans/2026-12-30-2930f-regressions.md)를 추가했다. 기존 수동 수집, 장비 접속 범위와 설치 정책을 유지했다.
- 로컬 웹의 `PYTHONPATH=core python -m unittest discover -s tests -p 'test_topology*.py'` 112건, Node 26건, `tests/browser_topology.py`와 `tests/browser_topology_layout.py`가 통과했다. 전체 웹 시험은 기존 macOS 제약으로 5건 오류와 3건 건너뜀이 남았다. 장비와 Windows 11 사용자 PC는 확인하지 않았다.
- 배포 후보와 시험 병합본, 병합 후 main의 소스 SHA, Windows 검증 및 공개 파일 대조는 해당 PR과 CI의 실제 기록을 따른다. 일반 배포 파일은 기존 단일 EXE 형식을 유지한다.

## 2026-12-30 07:43 KST · 구성도 장애 분석과 탐색 개발본

로컬 웹 v1.38.0 `bb81c40411f174e22ba47ca65cbc7a5abcb3fafb`에서 수동 조회와 기존 SSH 절차를 유지했다. 점검 단서, 직전 수동 조회 비교, 경로·영향 추정, 장비 중심 보기, 위치 그룹·배치, 내보내기를 추가했다. 익명 CLI 자료를 기존 판정기로 재현하는 개발용 도구를 추가했다.

- [작업지시서와 검증 근거](docs/superpowers/plans/2026-12-30-2930f-diagnostics.md)에 시험 방법과 실패·보완 결과를 기록했다. 구성도 Python 96건, Node 26건과 패키지 구성 시험 5건이 통과했다. macOS의 전체 웹 시험은 원본과 동일한 Windows 전용 오류 5건과 건너뜀 3건이 있다.
- 브라우저 통합 시험과 합성 대규모 장면을 확인했다. Windows CI·실장비·사용자 PC는 미실행이며 배포 버전 및 정식 릴리스는 변경하지 않았다.

## 2026-12-30 06:32 KST · 로컬 웹 v1.38.0 구성도 연결 탐색과 양단 비교

기준 커밋 `3a1c0ccce992f4a36a64abbf4b50dd93ee95099e`의 구성도에서 스위치 간 LLDP와 AP·단말을 포함한 연결을 구분했다. 현재 스냅샷의 검색과 비교만 변경하고 사용자 요청에 의한 수집 및 기존 SSH 제어는 유지했다.

- macOS에서 Python 3.14 구성도 시험 69건과 패키지 구성 시험 5건, Node 시험 22건을 통과했다. 실제 로컬 웹 서버와 합성 장비를 사용해 조회 2회에 수집 함수가 8회 호출되고, 검색·보기 전환에서는 추가로 호출되지 않음을 확인했다.
- [작업지시서](docs/superpowers/plans/2026-12-30-2930f-topology-explorer.md)에 브라우저 검증과 macOS 제약을 기록했다. 정식 배포는 해당 PR과 병합된 main에서 Windows 검사를 통과한 뒤 main의 설치 시험 기록과 배포 파일 해시를 대조해 진행한다. 실제 Windows 11 PC와 현장 스위치는 별도 검증 대상이다.

## 2026-12-29 23:37 KST · 로컬 웹 v1.37.0 지빅·LLDP 일괄 조회

기능 커밋 `26ef94e84a0fea9b179cb338969fdae858d133f7`의 [Windows CI](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/52537506139)는 Ping 프로필 저장 대기 시간 초과 후 실패한 작업을 같은 커밋에서 다시 실행해 통과했다.

- 52포트, 지빅 4개, LLDP 이웃 1대인 모의 SSH 장비에서 v1.36.0과 포트별 결과를 대조했다. 일괄 조회에 성공하면 상세 명령은 56회에서 2회로, 전체 show 명령은 62회에서 9회로 줄었다.
- 일괄 응답이 누락되면 확인할 수 없는 항목만 개별 조회한다. 두 일괄 명령을 모두 거부하면 전체 show 명령은 64회다. 실제 2930F의 펌웨어별 응답과 조회 시간, Windows 11 사용자 PC 동작은 현장 검증 범위다.

## 2026-12-29 22:18 KST · 로컬 웹 v1.36.0 네트워크 구성도

기능 커밋 `fbd1f21489fbad327873c48af2836f07489fc542`의 [Windows CI](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/52526412383)에서 로컬 웹 테스트 434개와 JavaScript 테스트 22개, 모의 장비 브라우저 검사 및 일반 사용자 EXE 설치 검증 16개가 통과했다. 데스크톱 검사에서는 1,297개 통과, 1개 건너뜀을 확인했다. 해당 빌드는 버전 변경 전 개발용이다.

v1.36.0은 LLDP와 지빅을 수동 조회하고 결과를 오프라인 Three.js 구성도와 목록으로 표시한다. 실제 스위치, 포설된 광케이블, Windows 11 사용자 PC는 현장 검증 범위다. 정식 배포에는 병합된 main의 Windows 검증과 해시 대조를 적용한다.

## 2026-12-26 21:23 KST · #137 모니터링 복원과 Ping 프로필 검사

기준 커밋 `509b42f4e322dafd5318af129da9884eccd4cd23`의 [Windows 첫 검사](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/51945230659/attempts/1)에서 수동 작업 체크박스 선택 시간이 초과됐다. 별도 모의 Chromium 시험에서 동일 장비를 복원한 뒤 첫 모니터 응답이 늦게 도착하면 선택한 목록이 매트릭스로 돌아가는 현상을 2회 재현했다. Windows 실패 원인이 같았는지는 확인되지 않았다.

- 같은 장비의 활성 포트가 복원된 경우에 한해 화면 선택을 유지한다. 최초 조회와 다른 대상은 매트릭스를 연다. 이전 커밋의 Ping 프로필 저장 시험은 요청 성공, 이름, 목록 선택과 안내 문구를 모두 확인한다.
- `local-web`에서 `node --check static/monitoring.js`와 `node --test tests/test_power_matrix.cjs tests/test_manual_queue_ui.cjs`를 실행했다. 회귀 시험 추가 후 수정 전에는 복원 경로가 실패했고, 수정 후 22건이 통과했다. 모의 Chromium의 `tests/browser_manual_queue.py` 전체 흐름과 지연 응답 2회도 통과했다.
- 최종 커밋의 Windows Server 자동 검사와 설치 검증은 [PR #137](https://github.com/sebia1993/aruba-2930f-config-backup/pull/137)과 병합 후 main 실행 기록을 참조한다. Windows 11 사용자 PC와 실장비 확인은 별도다.

## 2026-12-01 11:55 KST · WIN-DIST-001 Windows 표준 사용자 전체 라이프사이클 통과 및 진단 코드 정리

브랜치 `feature/local-web-unified-launcher`의 후보 `f85ac55`에 대해 실행한
[CI Run 46562010154](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46562010154)에서
두 Windows 필수 작업이 모두 100% 통과했다.

- `Windows x64 validation and package` 통과 (7m7s): 기존 desktop/local-web 검증,
  내장 런타임 `--smoke-test`, C# 정책 테스트, 제품 상수 생성, Inno Setup 6.7.4 빌드,
  공개 EXE 및 CycloneDX 1.6 SBOM(20개 컴포넌트) 생성 통과.
- `Windows single EXE installation and lifecycle` 통과 (13m45s):
  실제 산출물 `Aruba2930F-windows-distribution-ci`를 내려받아
  `Aruba2930F.exe`, `Aruba2930F.exe.sha256`, `windows-distribution-evidence.json`의
  SHA-256이 `2a51b5c9ef82408e5f5642362aba1631c6da939e9268f822ee47355bfcaf7d3e`로
  정확히 일치함을 확인했다.
- `windows-distribution-evidence.json` 확인 결과: `ok=true`, `passed=true`,
  `phase=complete`, `identity.token_elevated=false`(Windows Server 2025 build 26100,
  `product_type=3`, `is_windows_11_client=false`), 미해결/잔여 시험 프로세스 0건,
  호스트 DACL 5종 모두 바이트 단위 복원 검증 통과.
- 16개 라이프사이클 단계 전체 통과:
  `first_install`, `repeat_launch`, `running_app_blocks_update_and_uninstall`,
  `start_menu_relaunch`, `uninstall_preserves_user_state`, `older_fixture_install`,
  `upgrade_preserves_user_state`, `same_version_partial_repair`,
  `corrupt_application_executable_repair`, `missing_uninstall_log_repair`,
  `registered_uninstall_and_reinstall`, `interrupted_installation_blocks_shortcut`,
  `newer_fixture_install`, `older_download_preserves_newer`,
  `older_download_refuses_newer_partial`, `final_uninstall_preserves_user_state`.

이번 사이클에서 확정·해결한 3가지 핵심 원인:

1. **보조 로그온(`CreateProcessWithLogonW`)의 Edge AppContainer 샌드박스 차단**:
   `CreateAppContainerToken`/`BasepCreateLowBoxObjectDirectories`가
   `\Device\NamedPipe\Sessions\<N>\AppContainerNamedObjects\<AppContainerSid>` 생성 시
   `STATUS_ACCESS_DENIED`를 반환했다. CI 하네스에 `NtOpenFile(..., FILE_SHARE_READ|FILE_SHARE_WRITE, FILE_DIRECTORY_FILE)`로
   해당 NPFS 디렉터리 DACL을 일회용 계정 SID와 자식 로그온 SID에만 임시 부여하고
   `finally`에서 바이트 단위 복원하도록 추가하여 Edge의 기본 AppContainer 샌드박스를
   그대로 유지한 채 정상 렌더링을 확인했다.
2. **영문 Windows Server의 한글 `.lnk` 검사 손상**:
   `tools/installed_distribution_validation.py`의 시작 메뉴 바로가기 조회를
   `WScript.Shell.CreateShortcut`에서 유니코드 COM(`IShellLinkW` + `IPersistFile::Load`)으로
   교체해 한글 바로가기 파일명(`Aruba 2930F 네트워크 통합 관리.lnk`)의 대상 경로를
   정확히 읽도록 수정했다.
3. **실제 제품 버그(`tools/windows-installer.iss`)**:
   업그레이드/복구 시 `ArchiveFile`에서 `GetDateTimeString('yyyymmdd-hhnnss', '', '')`가
   `Char` 매개변수에 빈 문자열을 넘겨 Inno Setup 6.7.4 런타임 `Type Mismatch`를 유발하던
   결함을 `GetDateTimeString('yyyymmdd-hhnnss', #0, #0)`으로 수정했다.

이번 최종 후보 커밋에서는 조사에 사용했던 임시 진단 코드(`lowbox_probe`,
미사용 세션 디렉터리 lease 3종, `NamespaceLease` 미사용 진단 헬퍼)를 제거해
검증된 최소 5개 DACL lease와 영구 진단만 남기고, `docs/WINDOWS_DISTRIBUTION.md` §10과
이 로그를 최신 구현에 맞춰 함께 갱신한다.
GitHub-hosted Windows Server 2025 자동 검증은 실제 Windows 11 클라이언트 PC 및
실장비(Aruba 2930F/2930M) 현장 검증을 대신하지 않으며, `main` 병합·태그·공개
GitHub Release 게시·완료 메일 발송은 별도 릴리스 승인 절차에 따라 진행한다.

## 2026-11-30 14:56 KST · WIN-DIST-001 시험 로그온 세션 권한 보완

후보 `6c78c2b8c3aece4428b1db989c4274bedbe83d41`의
[CI 634](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46361164330)가
모두 종료됐다. 실제 checkout/sourceCommit은
`ecc7f8a7c64ae278f64b80e3bdffb0547bbe37fc`다.

- desktop 1,286개 통과·1개 건너뜀, 커버리지 87.82%, 기존 감사·문서 화면·
  PyInstaller 패키징 성공. web 382개, Node 19개, 기존 브라우저 흐름·ZIP smoke·
  C# 190개 assertion/각 빌드와 Inno 세 버전 빌드도 성공했다.
- 실제 무인수 EXE는 7.624613초에 설치·전체 manifest 확인·서버 준비를 마쳤다.
  Edge 실행 파일·전용 프로필·app URL 비교는 모두 일치했지만 다섯 관측 시점에
  renderer 프로세스가 없고 앱 제목도 일치하지 않았다. 인증 문서의 200 헤더 이후
  정적 자산·presence 요청이 없었고 20초 연결 대기 만료로 서버가 종료됐다.
  전체 최초 실행과 이후 lifecycle은 미통과다.
- 같은 표준 계정의 일반 토큰은 세션 이름 공간 0xF 접근을 통과했으나 로그온 SID만
  제한 SID로 둔 합성 토큰은 WinError 5였다. 이는 실제 Edge의 전체 제한 정책을
  재현한 증거가 아니다. 호스트 세션을 공유하는 보조 로그온의 계정 SID와 실제
  로그온 SID가 다르다는 점에 맞춰 CI 계정의 임시 접근 준비를 보완한다.
- 공개 EXE는 17,174,528바이트, SHA-256
  `aea3f7f48f0b31db850c529175ec1bfae55b9fe8a199f352630ab721b3b77127`.
  [실패 artifact](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46361164330/artifacts/15350492376)를
  실제 내려받아 archive SHA-256
  `d33b88b77aabc3a4929fa5d47dcff6bf7c7e45c50acd705851e4070c59e1f762`를 확인했다.
  원래 GUI와 이름 공간 DACL 복원은 성공했다.
- 독립 확인에서 실제 서버의 인증 리다이렉트·완전한 HTML 본문과 초기 19개
  CSS/JS의 본문·길이·MIME 전달을 확인했다. CI의 200 로그만으로 Windows에서
  본문 전달까지 성공했다고 주장하지 않는다. 이번 수정은 시험 환경에 한정하고
  제품 토큰·브라우저 보안·창/health 판정·종료 유예·기존 필수 게이트를 유지한다.

실제 자식 프로세스를 일시 중단 상태로 생성하고 그 토큰의 계정·비관리자 여부·
세션·로그온 SID를 검증한 뒤 해당 로그온 세션에 필요한 GUI/이름 공간 접근만
준비하도록 변경했다. 모든 원래 DACL을 네이티브 바이트로 대조하고 본 시험과
진단용 보조 로그온의 증거를 구분한다. 독립 검토에서 찾은 시험 프로세스 대기 API
실패 시 회수 문제도 보완했다. 소스 검토상 남은 차단 결함은 없으며 Ruff·248개
포맷·비밀 검사·diff 검사를 통과했다. 실제 네이티브 동작의 성공은 다음 정확한
후보의 Windows CI로 판정한다. 정식 릴리스·완료 안내와 실제 Windows 11/운영
장비 검증은 아직 미완료다.

## 2026-11-30 14:32 KST · WIN-DIST-001 화면 연결과 창 판정 진단

후보 `f05feef846375df2dd3d26d2ae5a169731b71f76`의
[CI 633](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46357412552)가
모두 종료된 뒤 다음 변경을 준비했다. 실제 PR checkout/sourceCommit은
`9a7f8fd140d1fdbed2c4f0a4424f01dc305d9e2d`다.

- desktop 필수 작업 성공: 1,258개 통과·1개 건너뜀, 커버리지 87.80%, 기존 감사
  예외 정책과 문서·실제 패키지 검증 통과. web 373개, Node 19개, 브라우저 흐름,
  ZIP smoke, C# 190개 assertion/각 빌드와 Inno 3개 버전 빌드도 통과했다.
- 표준 계정의 무인수 공개 EXE는 설치와 실제 서버 준비를 마친 뒤 8.431934초에
  0으로 종료했다. 설치된 private Python의 health도 통과했으나 전용 앱 창을
  60초 내 확인하지 못해 전체 첫 실행은 실패했다. 실패 시 같은 계정의 가시 Edge
  창은 있었고 서버/Python/App mutex는 사라졌다. 원문 제목을 수집하지 않아
  제목·프로필 조건 중 어느 것이 실패했는지 아직 확정하지 않는다.
- 실제 EXE는 17,167,872바이트, SHA-256
  `3ae3645d5cf6984ea655b1570f8bfb966265ae2323a31e591470bfddf5c34ba5`다.
  [실패 receipt artifact](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46357412552/artifacts/15349326571)를
  실제 내려받아 archive 해시
  `b8f3ed792c10474ac00cb23f8d135867f969e8fa82dde616083f6d242332f953`를 대조했다.
- 제품 설정·UTF-8 제목·19개 초기 자산·기본 프로필 경로의 소스 일치를 확인했다.
  준비 신호는 서버 처리 루프와 Edge 생성 요청 성공을 뜻하며 화면 렌더링 성공은
  별도의 실제 창 검사로 판단한다. 기존 로그만으로 실패 원인을 단정하지 않는다.
- 설치된 서버에 고정 이벤트·응답 분류·연결 수·종료 사유만 남기는 제한된 로그를
  추가한다. 브라우저 상태 잠금 밖에서 기록하고 준비 신호를 앞세우며 종료 사유용
  기록을 별도 확보한다. URL·토큰·원문 제목·장비 출력은 저장하지 않는다.
- 시험 도구는 초기 및 제한된 간격의 health/창 조건·프로필/인수 일치 여부와
  Edge 프로세스 종류를 분리한다. 별도 보조 프로세스의 합성 제한 토큰 조회는
  로그온 SID 접근의 진단이며 실제 Edge 정책 재현이나 추가 권한 부여가 아니다.
  제품 ACL·브라우저 보안·창 판정·종료 유예·모든 필수 게이트는 유지한다.

새 이벤트 검사에서 기록 누락을 먼저 확인했고 구현 후 관련 앱 검사 52개 중
51개 통과·Windows 전용 1개 건너뜀, Ruff와 diff 검사를 통과했다. 동일 테스트
프로세스에서 desktop 패키지가 먼저 import되지 않도록 AGENTS의 `PYTHONPATH=core`와
Linux 시험용 Windows API 어댑터를 적용했다. 최종 fixture 검사·독립 리뷰와 새
Windows 후보 결과는 PR에 이어 기록한다. 정식 릴리스·완료 안내 및 실제 Windows
11/운영 장비 확인은 미완료다.

## 2026-11-30 13:54 KST · WIN-DIST-001 콘솔 없는 실행과 실제 준비 확인

후보 `bbc1a9fedb3de5dc2a15a15aae20b98413c438bf`의
[CI 632](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46353573905)가
모두 종료된 뒤 다음 제품 수정 묶음을 준비했다. desktop 1,258개 통과·1개 건너뜀,
커버리지 87.77%, 기존 감사·패키지 검증과 웹·브라우저·C#·Inno 빌드는 성공했다.

- 새 표준 계정에서 네이티브 디렉터리 0x7/0xF 열기·닫기와 GUID mutex 수명 검사가
  모두 통과했다. 원래 GUI/이름 공간 DACL 복원도 확인했다.
- 무인수 EXE가 10.459초 만에 내장 설치·HKCU 등록·시작 메뉴·전체 manifest
  확인을 마쳤다. 그러나 Python의 Edge 소유 프로세스 조회에서
  `ShellError/window_query_failed`가 발생해 첫 실행 전체는 실패했다.
- 콘솔 없는 프로세스의 UTF-8 Console.OutputEncoding 설정이 콘솔 코드 페이지
  변경 API에 의존하는 결함을 공식 Framework 소스로 확인했다. 기존 로그에는
  구체적인 하위 예외가 없어 그 후보의 정확한 예외 종류는 단정하지 않는다.
  고정 EncodedCommand, DEVNULL 입력, 명시적 UTF-8 파이프 출력과 제한된
  원인 코드로 교체한다. 같은 문제가 있는 C# 진단 출력도 함께 수정한다.
- 실제 가시 창이 없을 때만 소유 프로세스 조회를 생략한다. 창이 있으면 실행 파일·
  전용 프로필·제목을 검증하며 확인 실패를 다른 창 복원이나 새 중복 창으로 바꾸지 않는다.
- public EXE의 성공 신호가 Python 생성 직후 전달되는 결함도 확인했다. 같은
  시작 이벤트를 런타임으로 넘겨 새 서버는 브라우저 시작 후 HTTP 처리 루프 진입,
  재실행은 live health와 기존 창 복원 완료 후에만 신호를 보낸다. 종료 요청과
  준비 신호는 같은 잠금 안에서 조정한다. 준비 전 예외는 비정상 종료로 전파한다.
- 검증된 부모 handoff에서만 공개 런처가 단일 오류 창을 담당하고, 시작 메뉴의
  직접 실행은 기존 앱 오류 창을 유지한다. 장비 작업 강제 종료는 추가하지 않는다.

수정 전 새 준비 확인 검사에서 3개 오류와 1개 실패를 재현했다. 수정 후 Linux의
앱 시작·창·브라우저 종료 관련 검사 43개 중 42개 통과, Windows 전용 1개 건너뜀.
제품·워크플로 pytest 31개 통과, PowerShell 부재 1개 건너뜀. Ruff·247개 포맷·
비밀 검사·diff 검사를 통과했고 독립 리뷰의 종료/신호 경합과 창 재사용 문제도
보완했다. Windows 네이티브 C#·pythonw 실행 및 전체 검증은 다음 정확한 후보의
CI로 확인한다. 실제 lifecycle, 공식 릴리스, 완료 안내와 사용자 현장 확인은 미완료다.

## 2026-11-30 13:25 KST · WIN-DIST-001 이름 공간 접근 원인 분리

후보 `36c2e915b3ffe690a4c5f3151c24bc009c21add2`의
[CI 631](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46351651335)이
모두 종료됐다. desktop 1,258개 통과·1개 건너뜀, 커버리지 87.77%, 기존 감사와
패키지 검증이 다시 성공했다. 웹·브라우저·내장 런타임·C#·Inno 빌드도 통과했다.

- 새 표준 계정의 SID·프로필·비관리자 토큰·프로세스/토큰 세션이 일치하고,
  시험 환경의 GUI/이름 공간 DACL 복원도 확인됐다. 그러나 첫 GUID Local mutex
  부재 조회가 WinError 5로 실패해 실제 공개 EXE는 실행되지 않았다.
- ctypes 원형과 오류 보존을 독립 검토했고 잘못된 오류 판정 근거는 없었다.
  ReactOS의 Win32 호환 구현은 이름 공간을 `0xF`로 연다. 이전 준비 권한 `0x7`에
  없는 `DIRECTORY_CREATE_SUBDIRECTORY`가 원인일 가능성을 다음 시험에서 확인한다.
  이 코드가 Windows Server 내부 구현을 증명한다고 주장하지 않는다.
- 시험 SID의 단일 비상속 ACE를 네 가지 디렉터리 권한 `0xF`로 변경한다.
  보안/소유권 변경·삭제 권한, Global 이름 공간, 제품 mutex ACL과 앱의 관리자
  실행 거부 정책은 그대로다. 원래 DACL의 네이티브 바이트 복원 검증도 유지한다.
- 같은 시험 토큰에서 정확한 세션 경로에 대한 `0x7`/`0xF` 열기의 NTSTATUS와
  Win32 오류 코드를 먼저 남긴다. 두 직접 조회와 GUID mutex의 전체 수명 검사가
  모두 통과해야 최종 EXE 시험에 진입한다. 접근 거부를 부재로 해석하지 않는다.

변경은 시험 환경과 해당 정책 문서에 한정한다. 설치·업데이트·제거 통과 및 정식
릴리스 여부는 다음 정확한 후보의 실제 결과로 결정한다. 필수 게이트를 줄이거나
동일 후보를 단순 재실행하지 않는다. 사용자 Windows 11/현장 검증은 별도 미수행이다.

## 2026-11-30 13:04 KST · WIN-DIST-001 표준 계정의 세션 접근 수정

후보 `7c951371052251f9eff092925fa5b7e34801b1cc`의
[CI 630](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46349430906)이
모두 종료된 뒤 시험 환경 수정에 착수했다.

- desktop 필수 작업 성공: 1,258개 통과, 1개 Windows의 POSIX chmod 검사 건너뜀,
  커버리지 87.77%. 기존 예외 정책을 유지한 의존성 감사, 문서 화면 생성,
  PyInstaller 패키징과 실제 패키지 검증도 성공했다.
- 웹/브라우저/ZIP 및 C#·Inno 빌드는 통과했으나 최초 통합 EXE는 설치 전에 실패했다.
  새 진단 로그는 Download mutex 생성 전 `UnauthorizedAccessException`,
  `0x80070005`를 기록했다. 시험 계정에서 App/Maintenance/Download 세 이름에
  대한 최소 권한 열기도 모두 WinError 5였다. 설치 파일·등록·추출된 설치 EXE가
  없었고, 종료 정리 오류도 App mutex 접근 단계의 같은 오류로 확인했다.
- 호스트의 기존 세션에서 별도 계정으로 실행한 시험에 필요한 이름 공간 접근을
  보완한다. 현재 양수 세션의 기존 객체 디렉터리만 열어 새 시험 SID에 `0x7`
  접근을 임시 부여하고 원래 DACL을 복원·대조한다. 제품 mutex ACL, 관리자 권한
  거부 정책, 실제 표준 계정·프로필 검증과 무인수 EXE 실행은 유지한다.
- 같은 시험 토큰의 GUID mutex 생성/열기/닫기/소멸과 제품 mutex 부재를 필수
  사전 검사로 추가한다. 이 검사가 통과해야 실제 설치에 들어간다.
- 관측된 단일 확인 대화상자의 컨트롤 ID는 2였다. 반환 값 상수 1을 가정하는
  대신 소유 창과 완전한 단일 확인 버튼을 재검증한 후 실제 컨트롤 ID를 사용한다.
  오류 대화상자 수집은 계속 실패 판정을 유지한다.

이 수정은 CI 시험 환경에 한정한다. 네이티브 설치·업데이트·제거 통과와 정식
릴리스는 다음 후보의 실제 결과가 나오기 전까지 보류하며 사용자 Windows 11
검증 상태도 바꾸지 않는다.

## 2026-11-30 12:40 KST · WIN-DIST-001 Windows 후보 검증과 진단 보강

[PR #131](https://github.com/sebia1993/aruba-2930f-config-backup/pull/131)의
`777d48376b7da55c411c1182269c5410179190e0` 후보에 대한
[Windows CI](https://github.com/sebia1993/aruba-2930f-config-backup/actions/runs/46346321741)가
완료된 뒤 다음 수정 묶음을 준비했다. main은 여전히
`9cff97524d20f171becebc0ee4381931bf204893`이며 릴리스 판정은 보류다.

- CPython 3.14 Windows용 lxml 6.2.1은 공식 GitHub 릴리스의 동일 버전 wheel을
  SHA-256으로 고정했다. 해당 후보의 Windows 의존성 설치가 통과했으며 버전을
  낮추거나 감사 예외를 추가하지 않았다.
- Windows 웹 검사 353개, 기존 브라우저 흐름, ZIP 내장 런타임 smoke, C# 정책
  171개 assertion, 현재/이전/다음 버전 최종 EXE 세 개의 실제 컴파일이 통과했다.
- desktop 검사에서 1,256개 통과·1개 건너뜀·2개 실패, 커버리지 87.77%였다.
  실패한 두 워크플로 계약 검사를 새 병렬 작업 구조에 맞추면서 Actions 고정,
  두 필수 작업, 같은 산출물 전달, EXE/ZIP 해시·소스·lifecycle 증거 및 정확한
  여섯 릴리스 파일을 모두 확인하도록 강화했다. 로컬 관련 검사 31개 통과,
  기존 PowerShell 검사 1개는 Linux 호스트에 PowerShell이 없어 건너뛰었다.
- 실제 새 표준 사용자 토큰·프로필·GUI 접근 검사는 통과했지만 첫 무인수 EXE
  실행이 150초 안에 완료되지 않았다. 최초 설치부터 이후 lifecycle은 통과로
  기록하지 않았다. 시험 후 원래 GUI DACL 복원은 확인했다.
- 기존 증거에는 최초 실행의 오류 대화상자와 설치 단계가 없어 원인을 단정할 수
  없다. 같은 무인수 동작을 유지하면서 런처 단계/설치 로그와 소유 프로세스의
  실패 진단을 보강한다. 대화상자 확인은 오류 종료 코드를 수집하기 위한 것으로
  성공 판정이나 진행 중 앱의 강제 종료로 대체하지 않는다.

다음 후보의 SHA와 실제 결과는 PR 체크포인트를 갱신한다. 이 기록은 설치 성공
증거가 아니며 Windows 11 사용자 PC 또는 실제 장비 검증도 아직 수행하지 않았다.

## 2026-11-30 12:00 KST · WIN-DIST-001 단일 EXE 설치·실행 통합 후보

대상은 현재 주 배포인 로컬 웹 **1.35.0**이다. 기준 main은
`9cff97524d20f171becebc0ee4381931bf204893`, 작업 브랜치는
`feature/windows-unified-launcher`다. 제품·경로·런타임 조사와
[설치 정책 및 요구사항/품질 게이트](docs/WINDOWS_DISTRIBUTION.md)를 기준으로
구현했다. 실제 후보 SHA, PR/CI 링크와 이후 결과는 해당 PR 본문을 갱신하여
관리한다. 기록만의 추가 커밋으로 빌드를 반복하지 않는다.

### 변경과 검토

- `Aruba2930F.exe` 안에 설치 파일과 기존 오프라인 Python 배포를 포함하고,
  설치된 `Aruba2930F.App.exe`가 로컬 웹 서버를 시작한다.
- JSON 제품 설정, 사용자별 프로그램/데이터 경로 분리, 숫자 버전 비교,
  전체 manifest, 중단 표식, 복구 및 자동 다운그레이드 방지를 추가했다.
- 데이터 잠금·앱 수명 mutex·설치/제거 mutex를 연계하고, 해당 제품의 Edge
  프로필과 실제 소유 창을 확인하여 기존 창을 복원한다. 서비스는 추가하지 않는다.
- 독립 리뷰에서 발견한 제거 후 잔여 폴더, 손상 EXE/제거 로그 복구, 직접 제거와
  실행의 경합, 중단 설치의 바로가기 실행, 상대 데이터 경로, 진단 결과 전달,
  표준 사용자 GUI 권한을 보완했다. 제거 기록은 전체 폴더 소유권과 함께 재생성하고
  이전 파일은 데이터 폴더의 복구 보관소에 `.bak`로 남긴다.
- Actions는 기존 desktop 검증을 유지하면서 웹/최종 EXE 검증을 병렬 작업으로
  연결한다. 일회용 비관리자 계정·원래 GUI ACL 복원·정확한 EXE 해시를 검사한다.
  이전/다음 버전 파일은 현재 소스의 패키징 전환 fixture로 명시한다.
- 사용자가 공통 개발 지침 v2.7을 적용하여 최종 검증된 릴리스와 완료 안내까지
  요청했다. 필수 검증·기존 병합 보호 정책·게시 파일 다운로드 확인 후 진행한다.
  개인 수신자 정보는 공개 저장소에 기록하지 않는다.

### 이 체크포인트에서 실제 수행한 검증

환경: Linux x64, CPython 3.14.10. Windows 네이티브 빌드와 최종 EXE 실행은
이 환경에서 수행할 수 없어 CI 제출 후 해당 후보의 실제 결과를 확인한다.

| 검증 | 실제 결과 |
|---|---|
| 변경 전 desktop 기준선 `QT_QPA_PLATFORM=offscreen python -m pytest --ignore=tests/test_windows_product.py -q` | 1,240 통과, 1 건너뜀(PowerShell 부재). 최종 후보 결과와 구분 |
| `python -m pytest tests/test_windows_product.py -q` | 18 통과; 제품 생성, 버전/경로, 파일 해시, 재생성 제거 로그의 폴더 소유권, 창 제목 |
| `PYTHONPATH=core:local-web python -m unittest local-web/tests/test_windows_shell.py local-web/tests/test_windows_server.py` | 20 통과; Windows API 경계를 모의한 검사 |
| 웹 전체 `unittest discover` | 353 실행: 351 통과, 2 Windows 전용 건너뜀. Linux에서 `msvcrt`, `os.startfile`, `CREATE_NO_WINDOW`와 Windows 환경 경로를 시험 프로세스에만 대체. 네이티브 잠금·GUI 검증은 아님 |
| `node --test local-web/tests/test_power_matrix.cjs local-web/tests/test_manual_queue_ui.cjs` | 19 통과 |
| `ruff check .`, `ruff format --check .`, `mypy src`, `pip check` | 통과; Mypy 37개 소스 파일 |
| `tools/check_version.py`, `tools/check_no_secrets.py`, `git diff --check` | 통과; desktop 0.11.0 고정 유지 |
| C# 정책 컴파일·실행, Inno 빌드, 실제 최종 EXE 설치·업데이트·제거 | 아직 미실행. Windows CI의 필수 게이트 |

기준선 웹 검사를 Linux에서 그대로 실행했을 때 Windows 전용 모듈/환경으로 5개
오류가 발생했다. 시험 어댑터를 적용한 후 공통 코드 검사를 완료했으며 제품 코드나
Windows CI의 검증을 삭제하거나 건너뛰도록 변경하지 않았다.

### 남은 작업과 재개 지점

현재 릴리스 가능 판정은 **보류: 최종 EXE 네이티브 검증 대기**다. 전체 Q01–Q12
통과율은 정확한 후보의 Windows CI 결과가 나온 뒤 산정하며, 구현 코드 존재만으로
검증 통과를 부여하지 않는다. 다음 작업은 현재 main/PR 상태 재확인, 후보 제출,
두 필수 Windows 작업 완료와 로그/receipt 확인이다. 실패하면 원인을 묶어 수정하고
새 후보로 재검증한다. 같은 후보의 실행 중 CI와 병렬로 변경하지 않는다.

실제 Windows 11 PC, 사내 보안/Edge 정책, 기존 운영 데이터, 실제 장비 동작과
장시간 운전은 사용자 확인 대상으로 남긴다. 공식 릴리스 게시와 완료 안내는 아직
수행하지 않았다. 이후 상태는 PR의 정확한 SHA·Actions·Release 증거로 이어서 기록한다.

## 2026-11-27 · 로컬 웹 Ping 테스트 개발

일반 Ping에서 원래 조합을 보존하는 재실행과 Excel 내보내기를 연결했다. 장시간 측정은 스위치별 명령과 전송량을 제한하고 SQLite에 시도와 결과를 기록한다. 장애 이력은 확인된 손실, 미측정 구간, 복구 관측을 구분하며, NMS 파일과 경로 진단을 같은 시각 기준으로 비교할 수 있다.

모의 장비·가상 시계로 조합당 10,000회 기록을 검사했다. 브라우저 시험은 로컬 HTTP 서버와 임시 데이터 폴더에서 프로필, 일시정지·새로고침·재개, 이력 조회와 다운로드를 확인한다. 사내 장비 출력, 운영 NMS 파일과 실제 장시간 부하는 현장 검증 범위다.

| 검증 대상 | 개발 브랜치에서 확인한 내용 |
|---|---|
| 일반 Ping | 300대 × 목적지 10곳에서 3,000개 조합을 확인했다. 스위치별 SSH 세션, 최대 10대 동시 실행, 수동 작업 양보와 선택 재실행을 검사했다. |
| 중단 복구 | 서버 재시작 전 확정한 결과의 순서를 유지한다. 전송을 시작했을 수 있는 명령은 결과 미확인으로, 미실행 조합은 별도로 복구하는 사례를 검사했다. |
| 장시간 Ping | 가상 시계로 단일 조합을 10,000회 실행했다. SQLite의 시도 번호 1~10,000과 무결성을 확인했다. 별도 시험에서 스위치 5대 병렬 실행, 전송 제한, 시간 한도와 디스크 기록 실패를 검사했다. |
| 화면 및 분석 | Chrome에서 새로고침·일시정지·재개, 조회 연결 단절, 프로필과 Excel 저장을 확인했다. 합성 NMS 파일로 열 매핑·미리보기·가져오기·장애 시각 비교와 이력 삭제를 검사했다. |

## 2026-11-17 — 안정성 점검 후 오류 경계 보강

### 점검 결과와 수정

분석에서 재현한 8개 경로를 기존 흐름 안에서 수정했다.

- 설정 배너 안의 정확한 프롬프트 뒤에 수신 공백이 있어도 명령 완료로 처리하지 않는다.
  명령 에코·배너 닫힘·최종 프롬프트를 함께 확인하고, 저장 전에도 불완전한 배너를 거부한다.
- SSH 수신 조각에 걸친 CRLF·ANSI·백스페이스를 함께 정리한다. 동일 응답을 모든
  위치에서 나눠도 반환 내용, 실제 저장 바이트와 SHA-256이 같음을 검사했다.
- 진단 로그의 I/O 오류는 한 번의 안전한 경고로 남기며 TXT와 Excel 처리를 계속한다.
  완료된 수집 묶음은 다음 재시도·지문 작업 전에 저장하고 최종 보고서에서 경로·해시를 유지한다.
  TXT 저장 실패는 즉시 해당 행에 반영하며 후속 치명적 오류가 나도 두 진단을 함께 유지한다.
- 메인 백업 창은 네이티브 스레드 정리와 취소 보조 작업이 끝날 때까지 작업 중 상태를
  유지한다. GUI 타이머가 동작하는 동안 종료를 보류하고, 완료 후의 취소 요청이 결과·경고를 덮어쓰지 못하게 한다.
- SSH 장비 지문 관리의 목록·삭제 오류를 실제 버튼 경로에서 처리한다. 일부 삭제 후
  실패하면 저장된 목록을 다시 읽고, 상태를 확인할 수 없으면 오래된 목록으로 삭제를 계속하지 않는다.
- 지문 승인·삭제 전체를 같은 OS 파일 잠금 안에서 처리한다. 서로 다른 인스턴스와
  실제 자식 프로세스의 동시 작업, 잠금 시간초과, 프로세스 종료 후 복구를 검사했다.
  파일 심볼릭 링크도 잠금·읽기·원자적 교체가 동일한 실제 저장소를 사용한다.
- LLDP 장치 유형의 부분 일치 대신 전체 형식과 원격 PD/PSE 역할을 확인한다.
  잘못된 유형 문자열은 근거를 보존하면서 확인 필요로 처리하며, 정상 협상·부족 판정 기준은 유지한다.
- 표시 이름의 잘못된 Unicode는 공통 대상 모델에서 거부한다. 실제 Qt 불러오기·붙여넣기
  경로에서 기존 입력과 조회 결과가 유지되고, 한글·이모지·보조 평면 문자는 그대로 왕복한다.

구성 배너 안의 페이지 표시가 실제 페이저인지 문자 본문인지 구별할 수 없으면 수집을
실패로 처리한다. no page 이후 실제 페이지 대기가 배너 중간에 남아도 같은 제한이
적용된다. 이는 출력 일부를 지우고 성공으로 기록하는 것을 방지하기 위한 제한이다.

### 검증과 리뷰

Python 3.14.10 / Linux Qt offscreen 통합 검증: **921개 통과, 1개 건너뜀**,
분기 포함 커버리지 **88.58%**. 건너뜀은 기존 Windows PowerShell 전용 검사다.
Ruff·포맷·Mypy·버전/의존성 핀·비밀정보 검사·pip check를 통과했다. 의존성 감사는
기존 CVE-2026-44405 예외를 그대로 적용해 통과했다.

각 변경은 실패 재현 후 수정했으며 독립 리뷰를 받았다. 리뷰에서 발견한 파일 심볼릭
링크의 저장소 분리와 완료 직후 취소에 의한 경고 유실도 회귀 테스트를 추가해 수정하고
재검토했다. 최종 리뷰의 TXT 저장 실패·후속 지문 오류 복합 사례도 실제 서비스·워커·GUI
회귀 테스트로 수정했고, 일반 완료에서 진단이 중복 집계되지 않는지도 확인했다.
새 의존성이나 버전 변경은 없으며 0.3.0은 미출시 개발 버전이다.

Windows의 실제 파일 잠금, PowerShell 검사, EXE 실행과 패키지 출처 검증은 해당
커밋의 [PR #30 Actions](https://github.com/sebia1993/aruba-2930f-config-backup/pull/30/checks)
결과로 확인한다. 실제 스위치·AP 접속과 전원 변경은 수행하지 않았다.

## 2026-11-17 — LLDP와 AP-535 포트 전력 판정 확장

### 요청과 구현

기본 입력을 스위치 IP와 인터페이스 목록 두 열로 줄이고 여러 스위치·포트의 결과를
IP와 실제 호스트네임으로 묶는다. 기존 SSH 포트·별칭과 JSON v1 목록은 유지한다.

- 스위치별 한 SSH 세션에서 지정 포트의 PoE를 먼저 수집·표시하고 LLDP를 추가한다.
  PoE 결과와 LLDP 결과의 상태·시각을 분리해 실패·취소 후에도 이미 얻은 전력을 보존한다.
- 포트별 AP 이름·현재 W·공급 판정을 표시하며 전력 합계는 만들지 않는다. 이름이
  없는 정상 응답과 LLDP 실패를 구분한다. 모든 포트 실패 후에도 확인한 호스트네임은 남는다.
- AP-535 판정은 [HPE 530 Series QuickSpecs V22](https://www.hpe.com/au/en/collaterals/collateral.a00060238enw.html)의
  지원 전원 조건을 기준으로 한다. 실측 W의 정상 하한을 만들지 않고 같은 기준의
  요청/할당, 실제 협상, 모델 확인 경로를 구분한다. AP 내부 IPM·라디오 상태는 판단하지 않는다.
- 두 열 TSV/인용 CSV와 기존 3~4열 입력을 함께 지원한다. 비기본 SSH 설정을 불러오면
  고급 열을 표시하고 같은 IP의 다른 SSH 포트를 합치지 않는다.
- CSV는 기존 열을 유지하고 LLDP·판정·문서 버전·독립 시각을 추가한다. 복수 LLDP
  이웃도 JSON 셀에 보존하므로 포트 전력 행이 중복되지 않는다.

### 검증 기록

리뷰 보완 후 로컬 통합 검사는 Python 3.14.10, 잠금 의존성, Linux Qt offscreen에서
**829개 통과, 1개 건너뜀**, 분기 포함 커버리지 **87.33%**였다. 건너뜀은 PowerShell
부재에 따른 기존 릴리즈 검사다. Ruff·포맷·Mypy·버전/의존성 일치·비밀정보 검사와
기존 Paramiko 예외를 적용한 의존성 감사가 통과했다. Windows 빌드·EXE 실행 결과는
해당 커밋의 Actions 실행에서 별도로 확인한다.

독립 리뷰와 통합 대조에서 다음 경계를 보완하고 재검증했다.

- 충분한 LLDP 근거가 불완전한 PoE 근거에 가려지지 않도록 출처 선택을 보완했다.
- AP 이름·Configured Type의 전력/오류처럼 보이는 문자열은 데이터로만 처리한다.
- 실제 제조사 예제의 LLDP 구역 제목·관리 주소 Type/Address와 두 열 PoE 출력도
  전체 형태의 가상 fixture로 검증한다. 모순된 bt/Type 값과 잘못된 숫자는 정상 근거가 아니다.
- 붙여넣기 헤더와 데이터 행의 열 형식이 다르면 SSH 포트와 인터페이스를 바꿔
  해석하지 않고 전체를 거부한다. 헤더 없는 표도 한 형식으로 통일하며 기존 3~4열의
  선택적 별칭은 유지한다. 거부된 표가 기존 입력을 바꾸지 않는 GUI 회귀 검사도 추가했다.
- 통합 실행에서 기존 단일 포트 제어 창의 스레드 정리 중 네이티브 종료가 발생했다.
  실제 QThread의 정리를 의도적으로 보류한 회귀 검사에서, 이전 코드가 스레드 종료
  완료 전에 대기 상태로 바뀌는 문제를 재현했다. 네이티브 대기 완료 후 참조를 해제하도록
  고쳤고 이후 전체 검사도 통과했다. 포트 변경 명령과 대상 확인 절차는 유지했다.

수집·UI·내보내기와 두 차례의 파서 보완, 네이티브 정리 변경은 각각 독립 검토를
받았다. 전체 PR 검토의 입력 형식 지적도 보완 후 재검토를 통과했다. Windows 검증은
배포 단계에서 해당 커밋의 Actions 결과로 확인한다.

화면은 실제 Qt 위젯에 문서용 가상 데이터를 넣어 렌더링한다. 실제 스위치·AP·컨트롤러
접속은 수행하지 않았다. 최신 사용법과 제조사 출처는 [전력·LLDP 조회 안내](docs/POE_QUERY_KO.md),
현장 확인 항목은 [검증 보고서](docs/VALIDATION_REPORT.md)에 기록한다.

## 2026-11-16 — v0.3.0 다중 스위치·포트 전력 조회 C안

### 요청과 구현

스위치 여러 대에 각각 서로 다른 포트 목록을 입력하고, 결과를 스위치별로 묶어
확인한다. 직접 입력과 표 붙여넣기에 대상 목록 저장·불러오기를 더한 C안을 채택했다.

- 접속 대상은 IPv4와 SSH 포트의 조합이다. 같은 대상의 중복 행은 합치되 다른
  스위치의 포트 목록을 섞지 않는다. 포트별 0 W와 확인되지 않은 값도 구분한다.
- 조회 창에서 전체·선택 스위치·선택 포트를 조회하며, 결과를 도착한 순서대로 표시한다.
  재조회 대상의 이전 값은 먼저 지우고, 다른 결과는 원래 측정 시각과 함께 유지한다.
- 최대 3대 동시 접속, 스위치당 한 세션을 사용한다. 설정 변경 명령이나 자동 재접속은
  추가하지 않았다. 중지 이후 남은 대상도 취소 결과로 남긴다.
- JSON 대상 목록에는 IP, SSH 포트, 인터페이스 목록, 이름만 저장한다. 잘못된 파일은
  전체를 거부하고 저장 오류 시 기존 파일을 보존한다. CSV는 UTF-8 BOM과 UTC 시각을
  사용하고, 누락 전력은 빈 셀로 기록하며 문자열 수식 실행을 방지한다.
- 기존 백업·단일 포트 제어와 겹쳐 실행되지 않도록 연결했다. 새 조회 창을 실제로 여는
  실행 점검을 추가해 Windows 패키지에서도 모듈 누락을 확인하도록 했다.

### 확인한 오류와 수정

1. 동시에 발생한 SSH 지문 승인 요청이 여러 모달 창으로 중첩되는 경로를 합성
   콜백으로 재현했다. 승인 창을 직렬로 표시하고 취소 시 모든 요청의 대기를 해제한다.
2. `QThread.finished` 이후에도 남는 네이티브 정리 작업보다 Python 객체가 먼저
   해제되어 Qt 종료 오류가 발생했다. `wait()` 성공까지 객체와 실행 중 상태를 유지한다.
   정리를 의도적으로 지연하는 회귀 테스트가 수정 전 실패, 수정 후 통과했다.
3. 비밀정보 검사에서 합성 암호가 탐지되어 기존 검사에서 허용한 테스트 전용 문자열로
   바꿨다. 실제 비밀정보가 포함된 사례는 아니며 검사 규칙은 완화하지 않았다.
4. 첫 Windows CI에서 100,001자 붙여넣기 사례의 자동 테스트 이름이 환경변수 길이
   제한을 초과했다. 오류는 테스트 준비·정리 단계에서 발생했으며 나머지 632개는
   통과했다. 해당 사례에 짧은 이름을 부여하고 원래의 큰 입력값과 거부 검증은 유지했다.

### 로컬 자동 검증

- Python 3.14.10, 잠금 의존성, Linux Qt offscreen에서 전체 **632개 통과, 1개 건너뜀**.
- 분기 포함 커버리지 **86.62%**로 저장소 기준 80%를 충족했다.
- 건너뜀은 PowerShell 부재에 따른 기존 릴리즈 스크립트 검사이며 Windows CI에서 실행한다.
- Ruff 검사·포맷, `mypy src`, 버전 0.3.0 일치, 의존성 일관성, 비밀정보 검사 통과.
- 실제 장비에 접속하지 않았다. 화면 예시는 실제 Qt 위젯에 가상 데이터만 넣어 생성한다.

이 수치는 로컬 구현 검증 기록이다. Windows 빌드·EXE 실행, 의존성 취약점 감사,
릴리즈 ZIP·SHA-256·SBOM 및 게시 완료 여부는 해당 버전의 Actions와 배포 자산으로
별도 확인한다. 기존 Paramiko 감사 예외와 보완 통제는 변경하지 않았다.
사용 안내는 [POE_QUERY_KO.md](docs/POE_QUERY_KO.md), 설계와 작업계획은
`docs/superpowers/`에 기록했다.

## 2026-11-16 — SW IP·인터페이스 기반 포트 제어

### 요청

기존 2930F 백업 프로그램에 SW IP와 인터페이스를 입력하여 전원 또는 포트를
끄는 기능을 추가한다. 원상 복구를 위해 켜기/올리기를 함께 제공한다.

### 구현과 선택

- 메인 화면의 `포트 제어…`에서 단일 스위치/포트 제어 창을 연다.
- PoE OFF/ON과 포트 disable/enable을 구분한다. 포트 사용 설정과 물리 링크,
  PoE 사용 설정과 실제 공급 상태도 각각 표시한다.
- 기존 백업용 SSH 허용 목록을 유지하고 별도 서비스/어댑터만 제한된 변경을 수행한다.
- 한 번의 조회는 120초 동안 유효하고, 정확한 대상 문자열 확인 및 실행 직전 재확인을 요구한다.
- 변경 명령은 한 번 전송한다. 전송 뒤 확인 실패는 결과 확인 불가로 남기며 자동 재시도하지 않는다.
- 전원 OFF는 사용자가 ON을 실행할 때까지 유지한다. 자동 재시작·예약·일괄 실행·설정 저장은 범위에 포함하지 않는다.
- 작업 의도를 디스크에 먼저 기록하고 변경 후 결과를 추가한다. 이력에는 장비 식별 정보가 포함되지만 암호는 포함하지 않는다.

### 기능 구현 단계의 검증 근거

- Python 3.14.10, 저장소에 고정된 런타임 의존성, Linux offscreen Qt 환경.
- 전체 자동 테스트 **468개 통과**, **1개 건너뜀**.
- 건너뛴 항목: `tests/test_release_workflow.py`의 PowerShell 실행 테스트. 현재 환경에 PowerShell이 없다.
- 전체 분기 포함 커버리지 **85.59%**; 저장소 기준 80% 이상 충족.
- Ruff 검사/포맷, `mypy src`, 버전 일치 검사, 의존성 일관성 검사, 비밀정보 검사 통과.
- 실제 운영 장비 접속·변경은 수행하지 않았다. Windows 패키지 검증은 GitHub CI에서 별도로 수행한다.

위 수치와 실행 환경은 포트 제어 기능 구현 단계의 기록이다. 이후 v0.2.0 릴리즈
준비 변경까지 검증한 결과와는 구분하며, 릴리즈별 최종 결과는 해당 Actions 실행에서 확인한다.

### 발견과 수정

1. 의존성의 `tests` 패키지가 로컬 테스트 헬퍼를 가리는 문제가 기본 브랜치의
   검증 시작 단계에서 재현되었다. `tests/__init__.py`와 import 정렬로 해결했다.
2. PoE 출력에 잘못된 값/중복 필드가 섞였을 때 변경 전에 거부하도록 회귀 테스트를 추가했다.
3. 독립 코드 리뷰에서 메인 창 종료가 포트 작업의 종료 방지를 우회하는 경로를 재현했다.
   메인 창이 활성 제어 창을 추적하고 작업 완료 전 닫기를 거부하도록 수정했다.
   조회/변경 각각의 부모 창 닫기 테스트가 수정 전 실패, 수정 후 통과했다.

### 검증 범위와 배포 상태

실장비 펌웨어별 출력, 실제 Windows 창 관리자 동작, AP 부팅/서비스 복구,
강제 프로세스 종료 이후 상태는 자동 테스트로 입증하지 않는다.
포트 제어는 v0.2.0 사전릴리즈에 포함되며 기존 v0.1.8 배포 ZIP에는 포함되지 않는다.
설계/작업계획은 `docs/superpowers/`, 사용자 안내는 `docs/PORT_CONTROL_KO.md`에 기록했다.

## 2026-11-16 — v0.2.0 사전릴리즈 준비

- 패키지·앱·Windows 빌드 기본값·CI 패키지 버전을 0.2.0으로 맞추고 CHANGELOG를 확정했다.
- 기존 v0.1.8 릴리즈 노트의 읽기 전용 설명을 유지하면서 0.2.0 이후에는 백업과
  별도 포트 제어의 변경 범위를 구분하도록 릴리즈 노트 생성기를 수정했다.
- 사용자 안내·검증 보고서에서 백업의 무변경 기준과 포트 제어의 설정 변경,
  기존 배포 ZIP과 새 배포 소스의 경계를 명확히 했다.
- RSA/SHA-1 보완 통제는 새 배포 소스에 포함되며 Paramiko 잠금 버전과 감사 예외는 변경하지 않았다.
  Paramiko 업그레이드 검증은 별도 후속 작업으로 유지한다.
- 새 문서 화면을 생성할 때 메타데이터 버전을 실제 앱 버전에서 읽도록 수정했다.
  이전 버전에 생성된 화면 이미지와 그 역사적 출처 기록은 덮어쓰지 않았다.
- 릴리즈 노트의 0.2.0 이상 동작을 검증하는 회귀 테스트가 수정 전 실패한 뒤 통과했다.
  기존 0.1.8 동작을 확인하는 테스트도 유지했다.
- GitHub Actions의 수동 `Prepare release` 경로에서 버전과 검토한 main 커밋을 확인한 뒤
  annotated tag를 만들고 해당 태그로 기존 Release를 실행하도록 보완했다.
  기존 태그는 덮어쓰지 않으며 Windows 빌드와 게시 단계의 출처 검증을 유지한다.
- 독립 검토에서 기존 Release 초안 조회가 누락되는 경로를 발견해 인증된 전체 목록을
  페이지별 확인하도록 수정했다. 첫 페이지와 다음 페이지의 초안을 모두 쓰기 전에 차단한다.
- 릴리즈 발행 경로 추가까지의 로컬 자동 테스트는 **490개 통과, 1개 건너뜀**,
  분기 포함 커버리지는 **85.59%**다.
  건너뜀은 Linux 환경의 PowerShell 부재에 따른 기존 검사이며 Windows CI에서 실행한다.
  Ruff 검사/포맷, `mypy src`, 버전·의존성 일관성, 비밀정보 검사도 통과했다.

이 절은 릴리즈 준비 변경의 기록이다. Windows x64 빌드·패키지 실행·SHA-256·SBOM·출처
검증과 실제 GitHub 사전릴리즈 발행 성공은 해당 릴리즈 Actions 및 게시된 자산으로 확인한다.

## 2026-11-16 — 문서화된 추가 PoE 출력 형식 처리

- PR #29의 자동 리뷰에서 추가 PoE 출력 형식 처리 누락을 지적받아 공식 안내서와 대조했다.
- `Status and Configuration Information for port` 헤더의 `PoE Port Status`와
  `PD Power Draw`를 기존 형식과 구분하여 읽는다. 예약·할당 전력은 실제 소비 전력에 대입하지 않는다.
- 공식 출력 fixture로 실패를 재현하고, 두 형식 모두 네 동작의 조회→변경→재조회를 검증했다.
  다른 대상·중복·형식 혼합·잘못된 값은 계속 거부한다.
- 해당 추가 예제는 공식 2930F/2930M 안내서의 2930M 802.3bt 절에 수록돼 있다.
  이 수정은 출력 파서 보완이며 2930M 지원 추가나 2930F 실장비 호환성 확정을 뜻하지 않는다.
- 독립 재검토에서 추가 Important/Critical 문제 없이 승인됐다. 최종 로컬 결과는
  **516개 통과, 1개 건너뜀**, 분기 포함 커버리지 **85.60%**이며 기존 PowerShell 검사가
  Linux에서만 건너뛰어진다. Ruff·Mypy·버전 일치·비밀정보 검사도 통과했다.
