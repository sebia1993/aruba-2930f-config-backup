# Aruba 2930F 제조사 자료 기반 구성도 검증 작업지시서

기준은 web-v1.39.0, 2707780이다. 실장비 로그를 요청하지 않고 공개된 HPE 문서의 명령 형식으로 시험 데이터를 만들고, 실제 앱의 수집기와 LLDP 결합기, 화면 및 보고서에 적용한다.

## 문제와 범위

- 장비가 모델명만 알려 주거나 지원 매체 일부만 표시하면 제조사 표의 매체와 파장을 따로 확인해야 했다. 특히 1G LX의 제품명에 적힌 SMF만으로 설치된 광섬유를 판단할 수 없다.
- 모델 전체가 일치하는 경우에만 양쪽 포트에 HPE 모델 사양을 별도로 표시한다. 실측값과 단방향 관측, 장비가 제공한 지원 거리 및 기존 LLDP·필터 판정은 유지한다. 제원만으로 연결·설치 등급·거리·광세기·현재 장애를 만들지 않는다.
- 실장비·고객 데이터와 외부 통신은 필요 없다. 초기 검증 단계에서는 기준 버전을 유지했다. 이후 v1.40.0 정식 배포 요청에 따라 버전을 올리고 Windows 검증을 진행한다. 실제 연결 검증과 제조사 형식 재현을 구분한다.

## 근거와 적용 범위

| HPE 공식 자료 | 적용한 내용 |
|---|---|
| [2930F/2930M AOS-S 16.11 관리 안내서](https://arubanetworking.hpe.com/techdocs/AOS-Switch/16.11/Aruba%202930%20M%26F%20Management%20and%20Configuration%20Guide%20for%20AOS-S%2016.11.pdf#page=225) 225~227쪽, [458~464쪽](https://arubanetworking.hpe.com/techdocs/AOS-Switch/16.11/Aruba%202930%20M%26F%20Management%20and%20Configuration%20Guide%20for%20AOS-S%2016.11.pdf#page=462) | 로컬·원격 LLDP, 광모듈 표와 상세, 채널 파장 및 DOM, RJ45 SFP의 VCT 표기. 문서 예시의 포트·모델을 실제 설치나 호환성 근거로 사용하지 않는다. |
| [HPE Transceiver Guide 26판](https://arubanetworking.hpe.com/techdocs/Switches/xcvrs/PDF/AOS-S%20and%20AOS-CX%20Transceiver%20Guide.pdf#page=173) SFP+ 173~175·179쪽, [SFP](https://arubanetworking.hpe.com/techdocs/Switches/xcvrs/PDF/AOS-S%20and%20AOS-CX%20Transceiver%20Guide.pdf#page=234) 234~235·237·250~251쪽 | 10G SR·LR·ER, 1G SX·LX·LH, 구리선 T의 제품번호별 표준·커넥터·공칭 파장·지원 매체. 2930F 중 SFP+가 있는 모델에서만 10G 사용 가능. |
| [2930F 설치 안내서 6장](https://arubanetworking.hpe.com/techdocs/hardware/switches/2930/IGSG/Aruba_2930_IGSG.pdf#page=73) | LX의 MMF 연결에는 광섬유 조건에 따라 모드 조정 패치코드가 필요할 수 있다. 단일 거리 또는 단일 매체로 확정하지 않는다. |

## 순서와 합격 기준

1. local-web/tests/hpe_topology_samples.py에서 52·28포트 장비에 대한 가상 응답을 만든다. 시험 자료를 앱 또는 설치 파일에 포함하지 않는다.
2. test_topology_hpe.py에서 재생 도구로 80포트, 광링크 4개, 포트별 모델, 0과 미수집, 측정치가 없는 부분 응답, 등록되지 않은 모델 및 불일치를 확인한다. 동일 스위치 사이의 병렬 경로를 합치지 않는다.
3. localweb/topology_optics.py, topology_collect.py, topology_graph.py에서 정확한 모델만 대조한다. 추가 SSH 명령과 네트워크 연결을 발생시키지 않는다.
4. static/topology.js, topology.css, topology-export.js와 localweb/topology_export.py에서 직접 관측과 제조사 사양을 구분한다. 기존 비교 표와 Excel·인쇄를 사용한다. 별도 엔진이나 CDN을 추가하지 않는다.
5. 회귀 시험과 오프라인 브라우저, 화면 폭 변경, 파일 재판독 및 기존 Windows 워크플로 범위를 확인한다. 공개 저장소에 변경본을 올리지 않고 현지 시험과 미실행 항목을 구분한다.

## 대조하는 제품번호 16종

| 제품번호 | 규격 | 커넥터 | 공칭 파장 | 지원 매체 |
|---|---|---|---|---|
| J4858C, J4858D | 1G-SX | LC | 850 nm | MMF |
| J4859C, J4859D | 1G-LX | LC | 1310 nm | SMF, 조건부 MMF |
| J4860C, J4860D | 1G-LH | LC | 1550 nm | SMF |
| J9150A, J9150D | 10G-SR | LC | 850 nm | MMF |
| J9151A, J9151D, J9151E | 10G-LR | LC | 1310 nm | SMF |
| J9153A, J9153D | 10G-ER | LC | 1550 nm | SMF |
| J8177C, J8177D, J8177E | 1G-T | RJ45 | 해당 없음 | 구리선 |

- 이 표는 위 HPE 자료에서 선별한 모델의 사양이다. 2930F 전체 제품과 펌웨어의 호환성 목록이 아니다. 대소문자와 양 끝 공백을 제외한 제품번호가 일치해야 한다. 미등록·부분 일치·다른 접미사에는 적용하지 않는다.
- 장비가 직접 표시한 값과 별개로 사양을 제공한다. 예를 들어 J4859D의 SMF 10 km와 특정 MMF 550 m는 매체에 따른 지원 한도다. 한쪽만 응답하더라도 실제 포설 매체로 확정하지 않는다. 제품번호만으로 상대 포트나 파장 측정값을 채우지 않는다.
- 표준 규격, 커넥터, 단일 공칭 파장(850·1310·1550 nm)과 단일 지원 매체가 명확히 충돌하는 경우 그 포트에 주의를 표시한다. 복수 파장이나 미확인 값으로는 경고하지 않는다. 장비가 표시한 광세기와 장비 자체의 진단 기준은 별개로 유지한다.

## 검증 기록 · 2026-12-30 10:22 KST

| 구분 | 결과 | 근거 |
|---|---|---|
| 동일 자료 전후 비교 | 통과 | JL254A 52포트와 JL253A 28포트를 가정한 가상 텍스트를 기준 버전과 수정본에서 재생했다. 두 버전 모두 49↔25 SR, 50↔26 LR, 51↔27 LX, 52↔28 SX가 양쪽 일치했다. 각 스위치에서 9개 명령 응답, 포트별 재조회 0건이다. |
| 수집과 판정 회귀 | 통과 | 기존 112건과 새 시험 8건을 합한 120건 통과. 1000T-sfp와 1000LH, 목록 식별값이 빈 상세 값으로 덮이는 경우, 1310.0 nm와 SM 표기의 사양 충돌을 재현하고 수정했다. HPE 불일치가 LLDP 양쪽 일치 판정을 바꾸지 않는다. |
| 화면과 내보내기 | 통과 | 브라우저에서 양쪽 모델과 한쪽 조회 실패를 확인했다. Excel 포트 시트의 HPE 열과 SW1/50 수신 0 dBm, SW2/26 수신 미확인을 재판독했다. PNG 다운로드와 인쇄 표, PDF 생성을 확인했다. |
| 브라우저와 배치 | 통과 | 실제 로컬 웹과 모의 장비를 사용했다. 검색, 재조회, 목록 전환, 재진입, 화면 폭 변경, 터치, WebGL 사용 불가 및 컨텍스트 손실, 500대와 병렬 연결 시험을 통과했다. 동일한 1536×1140 화면으로 네 링크의 전후 캡처를 남겼다. |
| 오프라인 비교 자료 | 통과 | 375·1440px에서 외부 요청 없이 네 연결, 전후 화면 8장, 확대, 제품번호 표와 ZIP 무결성을 확인했다. 보고서와 샘플은 로컬 artifacts/2930f-hpe-reference 아래에만 보관한다. |
| 패키지 구성과 JS | 통과 | test_release_payload.py 5건, Node 26건 통과. 시험 데이터와 개발용 재생 도구를 운영용 패키지에 넣지 않는다. |
| macOS 전체 웹 시험 | 실패 | 총 499건 중 491건 통과, 3건 건너뜀, 5건 오류. msvcrt 부재 3건, os.startfile 및 SYSTEMROOT 부재 각 1건이다. 이전 버전의 491건 실행 기록과 오류 5건의 시험 이름이 같다. |
| Windows CI와 실제 환경 | 미실행 | 기존 .github/workflows/ci.yml은 원격 소스가 필요하다. 로컬 변경만 유지했다. Windows 11 사용자 PC, 실제 2930F의 펌웨어별 응답, 실물 배선과 광세기는 검증 범위에 포함되지 않았다. |

### 재현

Python 3.14와 기존 개발 의존성을 사용한다. local-web 디렉터리에서 아래 명령을 실행한다. 가상 응답은 tests/hpe_topology_samples.py에서 생성하며 장비 접속이나 고객 자료가 필요 없다.

```sh
export PYTHONPATH=core
python -m unittest discover -s tests -p 'test_topology*.py'
python -m unittest discover -s tests -p 'test_release_payload.py'
node --test tests/test_power_matrix.cjs tests/test_manual_queue_ui.cjs tests/test_topology_insights.cjs
python tests/browser_topology.py
python tests/browser_topology_layout.py
python -m unittest discover -s tests
```
