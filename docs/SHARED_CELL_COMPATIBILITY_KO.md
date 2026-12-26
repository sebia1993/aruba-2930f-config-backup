# 데스크톱과 로컬 웹의 엑셀 셀 처리 호환성

두 앱에서 엑셀 셀 하나의 값과 자료형을 결정하는 함수만 공유한다. 보고서의 시트 구성, 파일 교체, 로그 기록은 각 앱에서 처리한다. 호출자는 기존 이름인 `reporting.neutralize_excel_text`를 그대로 쓴다.

## 비교 범위

기준과 착수 시점은 모두 [9cff97524d20f171becebc0ee4381931bf204893](https://github.com/sebia1993/aruba-2930f-config-backup/tree/9cff97524d20f171becebc0ee4381931bf204893)이다. 두 패키지 바로 아래의 같은 이름을 가진 Python 파일을 바이트 단위로 비교했다. 22쌍 모두 경로를 유지한다. 삭제하거나 이름을 바꾼 파일은 없다.

| 구분 | 기준판 | 셀 처리 변경 후 |
|---|---:|---:|
| 두 앱에서 내용이 같은 파일 | 11쌍 | 10쌍 |
| 두 앱에서 내용이 다른 파일 | 11쌍 | 12쌍 |
| 위 22쌍 중 기준판에서 수정한 파일 | 0개 | 양쪽 `reporting.py` 2개 |

같은 파일이 한 쌍 줄어든 이유는 앱마다 공통 함수를 불러오는 경로가 다르기 때문이다. 셀 변환을 구현하는 함수는 [excel.py](../shared/src/aruba2930f_shared/excel.py)에 한 번만 정의한다.

- **D**는 [데스크톱 패키지](../src/aruba2930f_backup/)로 제품 버전은 0.11.0이다. [gui.py](../src/aruba2930f_backup/gui.py)에서 `write_result_workbook`을 호출한다.
- **W**는 [웹 코어](../local-web/core/aruba2930f_backup/)로 내부 버전은 0.10.1이다. [서버](../local-web/server.py)의 제품 버전은 1.34.0이다. [operations.py](../local-web/localweb/operations.py)에서 같은 이름의 작성 함수를 호출한다.

아래 파일명은 D와 W의 각 패키지에 상대적인 경로다. 기준 해시는 기준판의 SHA-256 앞 9자리이며, 하나만 있으면 양쪽이 같다. 호출부는 직접 가져오는 대표 모듈이고 W에는 [웹 서비스 코드](../local-web/localweb/)도 포함한다. 의존성은 보존 판단에 필요한 항목만 적었다. 담당은 변경을 검토할 기능 영역이다. 시험 링크에는 간접적으로 해당 경로를 사용하는 회귀 시험도 포함한다. **—** 표시는 직접 호출부나 대응하는 개별 시험을 확인하지 못한 경우다.

## 기준판에서 내용이 같았던 11쌍

첫 행의 셀 변환만 분리했다. 나머지 10쌍은 기존 구현을 유지한다. 같은 파일도 각 앱이 가져오는 세션, 자료형, 제어 코드에 따라 결과가 달라질 수 있다.

| 파일 | 기준 해시 | 호출부 D / W | 주요 의존성 | 담당 | 보존 결정 | 관련 시험 D / W |
|---|---|---|---|---|---|---|
| `reporting.py` | `2603af5eb` | `gui` / `operations` | openpyxl | 보고서 | 셀 변환만 공유한다. 시트 작성·임시 파일 교체·로그 가림은 양쪽에 남긴다. | [reporting](../tests/test_reporting.py) / [web_operations](../local-web/tests/test_web_operations.py) |
| `storage.py` | `a84f5a60c` | `gui` / `backup_destination` | 파일 시스템 | 백업 | 저장 경로와 파일명 충돌, UTF-8·CRLF, 실패 시 기존 설정 파일 보존을 각각 확인한다. | [storage](../tests/test_storage.py) / [web_operations](../local-web/tests/test_web_operations.py) |
| `models.py` | `99dae68d3` | `gui` / `operations` | 표준 라이브러리 | 공통 형식 | 동일 프로세스에서 열거형·예외를 두 번 만들지 않도록 각 앱의 기존 자료형을 쓴다. | [collector](../tests/test_collector.py) / [web_jobs](../local-web/tests/test_web_jobs.py) |
| `validation.py` | `7681e8c84` | `collector` / `operations` | models | 백업 | 모델 식별과 빈 응답·잘린 출력의 거절을 보존한다. 저장용 줄바꿈 변환과 분리한다. | [validation](../tests/test_validation.py) / [ping_ssh](../local-web/tests/test_ping_ssh.py) |
| `diagnostics.py` | `b35c2c47c` | `gui` / `operations` | `__init__`, models | 진단 | 앱별 코어 버전을 진단 코드에 기록한다. 각 진입점과 기존 코드 해석을 유지한다. | [diagnostics](../tests/test_diagnostics.py) / [web_operations](../local-web/tests/test_web_operations.py) |
| `hostname_discovery.py` | `6992d6a99` | `poe_query` / `poe_query` | models, validation | 조회 | 시스템 이름·프롬프트·설정의 순서로 확인한다. 취소와 통신 오류를 숨기지 않는다. | [hostname_discovery](../tests/test_hostname_discovery.py) / [port_discovery](../local-web/tests/test_port_discovery.py) |
| `port_power_diagnosis.py` | `8653ebe51` | `poe_query_gui` / `port_tools` | port_control | 조회 | 전력값과 관리 상태를 구분한다. 미관측값을 OFF로 단정하지 않고 앱별 입력을 대조한다. | [port_power_diagnosis](../tests/test_port_power_diagnosis.py) / [port_tools](../local-web/tests/test_port_tools.py) |
| `hostkey_lock.py` | `419a94724` | `hostkeys` / `hostkeys` | models | 신뢰 기록 | 같은 기록 파일의 프로세스 간 잠금과 실패 시 원본 보존을 별도로 검증한다. | [hostkeys](../tests/test_hostkeys.py) / [web_operations](../local-web/tests/test_web_operations.py) |
| `ssh_legacy.py` | `f81dca114` | `manager_gui` / `operations` | models | 세션 | 호환성은 정확한 접속 대상과 현재 세션에만 한정한다. 다른 세션이나 디스크로 넘기지 않는다. | [ssh_legacy](../tests/test_ssh_legacy.py) / [web_operations](../local-web/tests/test_web_operations.py) |
| `collector.py` | `4fd7d5a65` | `gui` / `operations` | ssh, hostkeys, validation | 백업 | 호출하는 세션·신뢰 구현이 다르다. 대상별 결과와 중단·재시도 분류를 각 앱에서 검증한다. | [collector](../tests/test_collector.py) / [web_operations](../local-web/tests/test_web_operations.py) |
| `poe_cycle.py` | `b8ac27b90` | `unified_port_gui` / — | batch_port_control, port_control | 제어 | 웹의 직접 참조를 찾지 못했다. 일괄 제어와 복구 경로가 달라 두 구현을 남긴다. | [poe_cycle](../tests/test_poe_cycle.py) / — |

같은 함수명도 역할이 다르다. `storage.normalize_config_text`는 저장할 줄바꿈을 CRLF로 맞춘다. `validation.normalize_config_text`는 장비 응답이 비었거나 잘렸는지도 확인한다. 수집 시 검사를 저장 시 변환으로 대신하지 않는다.

## 기준판에서 내용이 달랐던 11쌍

모두 기존 경로와 앱별 동작을 유지한다.

| 파일 | 기준 해시 | 호출부 D / W | 주요 의존성 | 담당 | 보존 결정 | 관련 시험 D / W |
|---|---|---|---|---|---|---|
| `__init__.py` | `552ff48f4` / `96d59e0d5` | `__main__` / `diagnostics` | 없음 | 버전 | 데스크톱 제품 버전과 웹 내부 버전을 구분한다. 웹 제품 버전은 별도 서버에서 확인한다. | [entrypoint](../tests/test_entrypoint.py) / — |
| `poe_targets.py` | `8d03a5872` / `ab5128c5b` | `port_paste_dialog` / `operations` | poe_query_models, port_control | 입력 | 데스크톱의 쉼표·탭과 v1, 웹의 탭·전체 포트 선택과 v1·v2 프로필을 보존한다. | [poe_targets](../tests/test_poe_targets.py) / [port_discovery](../local-web/tests/test_port_discovery.py) |
| `poe_query_models.py` | `1ce51c295` / `fc68e3d94` | `poe_query_gui` / `operations` | models, port_control, poe_power | 조회 | 웹의 전체 포트 선택, 별도 관측한 링크와 시각을 유지한다. 누락된 관측을 추정하지 않는다. | [poe_query](../tests/test_poe_query.py) / [web_operations](../local-web/tests/test_web_operations.py) |
| `poe_query.py` | `dc18035f4` / `4d08a970c` | `poe_query_gui` / `operations` | hostname_discovery, port_control_ssh | 조회 | 웹의 포트 발견 이벤트와 누적 포트 상한을 유지한다. 취소·불완전한 표의 동작을 각각 확인한다. | [poe_query](../tests/test_poe_query.py) / [port_discovery](../local-web/tests/test_port_discovery.py) |
| `poe_power.py` | `10377b3d9` / `b16ff0f1c` | `poe_query_gui` / `port_tools` | models, port_control | 조회 | 전력 해석의 입력 검사를 구분한다. 웹에서 조회할 수 있는 포트를 제어 범위로 확대하지 않는다. | [poe_power](../tests/test_poe_power.py) / [port_tools](../local-web/tests/test_port_tools.py) |
| `port_status_mapper.py` | `5c4ddcfd6` / `91cfe628a` | `port_matrix_widget` / `port_tools` | poe_query_models, port_power_diagnosis | 화면 | 데스크톱은 스냅숏, 웹은 독립 링크 관측도 사용한다. 일부 값 누락 시 표시를 확인한다. | [port_matrix_widget](../tests/test_port_matrix_widget.py) / [port_tools](../local-web/tests/test_port_tools.py) |
| `hostkeys.py` | `6b9a04c1e` / `aec10f301` | `collector` / `operations` | hostkey_lock, ssh_legacy | 신뢰 기록 | 웹의 이전 기록 이관·지문 재확인 후 삭제 절차를 보존한다. 기존 기록은 임의로 바꾸지 않는다. | [hostkeys](../tests/test_hostkeys.py) / [web_operations](../local-web/tests/test_web_operations.py) |
| `ssh.py` | `662439ebd` / `f30fc969a` | `collector` / `ping_ssh` | hostkeys, validation | 세션 | 웹은 응답이 중단돼도 이미 확인한 거부를 처리한다. 시간 초과와 거부를 분리한다. | [ssh](../tests/test_ssh.py) / [poe_on_readback](../local-web/tests/test_poe_on_readback.py) |
| `port_control_ssh.py` | `184c12002` / `48506d969` | `port_control` / `controls` | ssh, validation | 제어 | 웹의 프롬프트 확인·별도 상태 읽기와 변경 직전 거절 처리를 유지한다. | [port_control_ssh](../tests/test_port_control_ssh.py) / [poe_on_readback](../local-web/tests/test_poe_on_readback.py) |
| `port_control.py` | `4f99471b4` / `db945f0ee` | `port_control_gui` / `controls` | hostkeys, port_control_ssh | 제어 | 웹의 관리 상태와 물리 링크는 따로 들어올 수 있다. 조회에서 변경 요청이 생기면 안 된다. | [port_control](../tests/test_port_control.py) / [interface_links](../local-web/tests/test_interface_links.py) |
| `batch_port_control.py` | `8dc0c3fff` / `4d6fb2c00` | `unified_port_gui` / `controls` | port_control, storage | 제어 | 요청별 사전 상태, 대상 재확인과 실행 기록을 보존한다. 응답이 끊긴 변경은 재전송하지 않는다. | [batch_port_control](../tests/test_batch_port_control.py) / [web_controls](../local-web/tests/test_web_controls.py) |

## 추가된 실행 코드와 배포 경로

| 추가 파일 | 담당 | 사용처와 확인 기준 |
|---|---|---|
| [shared/src/aruba2930f_shared/\_\_init\_\_.py](../shared/src/aruba2930f_shared/__init__.py) | 패키징 | 공통 패키지의 시작점이다. 데스크톱 패키지 탐색 경로와 웹 ZIP의 `core/aruba2930f_shared/`에서 포함 여부를 확인한다. |
| [shared/src/aruba2930f_shared/excel.py](../shared/src/aruba2930f_shared/excel.py) | 보고서 | 양쪽 작성 함수가 같은 구현을 사용한다. 표준 라이브러리만 사용하고 파일·화면·장비를 다루지 않는다. |
| [local-web/core/aruba2930f_backup/_report_cells.py](../local-web/core/aruba2930f_backup/_report_cells.py) | 웹 패키징 | 개발 시 저장소의 공통 소스를, 배포 시 ZIP 안의 공통 패키지를 사용한다. 다른 설치본으로 누락을 가리면 안 된다. |

데스크톱 전용 [\_\_main\_\_.py](../src/aruba2930f_backup/__main__.py)의 기동 시험은 임시 폴더에서 보고서를 생성하고 다시 읽는다. 이 파일은 기존 데스크톱 전용 파일이므로 22쌍에 포함하지 않는다.

## 시험과 원상 복귀

| 확인 항목 | 검사 방법과 보존 조건 |
|---|---|
| 셀과 로그 | [데스크톱](../tests/test_cell_contract.py)과 [웹](../local-web/tests/test_cell_contract.py)을 별도 프로세스에서 실행한다. 한글·선행 0·공백·제어문자·경로·열거형·날짜와 숫자 음수·문자열 음수를 각각 비교한다. 엑셀의 수식 보호와 로그의 허용 필드·가림·한 줄 처리를 구분한다. |
| 저장과 복구 | 정상·부분 실패의 `result.xlsx`에서 `Summary`, `Devices` 순서, 형식과 필터를 확인한다. 동기화나 교체에 실패해도 기존 파일의 해시와 다른 작업의 임시 파일을 보존한다. 웹 복사 실패 시 원본·경고와 이전 백업 이력을 확인한다. |
| 패키지 | [데스크톱 진입점](../tests/test_entrypoint.py)과 [웹 ZIP 검사](../local-web/tests/test_release_payload.py)를 사용한다. 최종 Windows 배포본은 각각 개발 폴더와 전역 설치본 없이 기동과 보고서 생성을 별도로 확인한다. 웹 ZIP은 공통 파일의 누락·중복·변조도 확인한다. |
| 후속 변경 시 | 가상 장비로 취소와 강제 종료, 미확정 작업의 후속 예약, 이전 설치본 복귀를 대조한다. 보존해야 할 자료는 기존 설정·보고서·로그·장비 신뢰 기록과 작업 이력이다. |

표는 비교 기준과 시험 위치를 안내한다. 최종 Windows 배포본 검증과 현장 동작 확인은 별도로 기록한다. 문제가 발견되면 양쪽 보고서의 가져오기 변경, 공통 패키지와 로더, 관련 기동 시험 및 빌드 설정을 함께 되돌려 각 앱의 기존 셀 변환을 복원한다. 사용자 파일과 다른 기능의 변경은 그대로 둔다.
