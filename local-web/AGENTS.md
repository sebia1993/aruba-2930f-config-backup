# 로컬 웹 배포

이 폴더의 코드는 Windows에서 로컬 웹 서버로 실행한다. 운영 화면은 사용자가 열거나 스위치에서 수집한 실제 데이터만 표시한다. 테스트용 장비와 데이터는 tests에 둔다.

설치·실행 정책은 `../docs/WINDOWS_DISTRIBUTION.md`를 따른다. 기본 배포 파일은 `Aruba2930F.exe` 하나이며, 현재 사용자 설치·실행·업데이트·복구를 담당한다. 기존 ZIP 빌더는 오프라인 설치 페이로드 검증 입력으로만 사용한다. 설치 파일은 `%LOCALAPPDATA%\Programs\Aruba2930FLocalWeb`, 기존 설정·DB·이력은 `%LOCALAPPDATA%\Aruba2930FLocalWeb\data`로 분리하고 데이터 경로를 변경하지 않는다.

변경과 최종 EXE의 설치·재실행·업데이트·제거 및 데이터 보존을 검증한 다음, 승인된 릴리스 절차에 따라 main에 병합하고 병합된 커밋에 web-v버전 태그를 붙인다. 해당 소스에서 빌드한 `Aruba2930F.exe`, `Aruba2930F.exe.sha256`, CycloneDX SBOM만 공식 GitHub Release 자산으로 게시한다. 설치 검증 기록(`distribution-info.json`, `windows-distribution-evidence.json`)은 Actions 산출물과 게시 전 대조 게이트에서 검증한다. 게시 후 자산 해시를 확인한다. 메일 발송이 별도로 승인된 경우에만 지정된 수신자에게 해당 버전의 공식 릴리스 페이지를 안내하고, 보낸편지함에서 링크를 확인해 중복과 누락을 방지한다.

소스 테스트와 설치 검증, Windows 11 사용자 PC 확인 및 실제 장비 검증을 구분한다. Windows Server 기반 CI 결과를 Windows 11 실사용 검증으로 기재하지 않는다. 실행 중인 장비 작업을 강제로 종료하여 업데이트하지 않는다. 현재 제품에는 Windows 서비스를 추가하지 않는다.

배포 ZIP에는 가상의 장비·사업장·포트·전력값과 생성 코드를 포함하지 않는다. 의존 라이브러리의 테스트 자료도 배포에서 제외한다. 사용자가 저장한 원본 파일과 로그를 보존한다.
