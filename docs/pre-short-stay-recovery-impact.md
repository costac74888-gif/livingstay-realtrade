# 단기임대 개발 이전 복구 영향 목록

상태: 읽기 전용 조사 결과 / 실행 승인 전
조사일: 2026-11-09

## 1. 비교 기준과 해석

- 복구 후보: `8285754f85ef33e6f442229b177a3e4cb3674710`
- 비교 대상 개발본: `066585cacd3f4fbeb9fa656b69b36adbf22fcffb`
- 비교 방향: 후보 → 개발본의 변경을 조사하고, 이를 되돌릴 때의 영향을 기술한다.
- 기능 의미는 정적 diff 조사 결과다. 앱·테스트·외부 공급자·DB를 실행 검증하지 않았다.
- 이후 복구계획서·메모리·Library 메타데이터 변경은 아래 집계에서 제외했다.
- 큰 파일 수가 곧 기능 수는 아니다. 개발 문서·검사·글꼴·사진·목업도 포함돼 있다.

Git 기본 rename 인식 기준:

| 종류 | 수 | 원상복구 시 의미 |
|---|---:|---|
| 기존 파일 수정 | 71 | 과거 내용으로 돌아감 |
| 새 파일 | 500 | 원본 작업공간에서 제외됨 |
| 삭제된 과거 파일 | 14 | 과거 파일이 다시 나타남 |
| 경로 이동 | 1 | 원래 경로로 돌아감 |
| 합계 | 586 | 기능·설정·문서·검사·자산 합계 |

경로 이동은 `artifacts/mockup-sandbox/dist/logo-email.png` →
`artifacts/mockup-sandbox/public/images/hs2-unified/brand-logo.png`이며 동일 blob이다.
이동을 별개 삭제/추가로 세면 71 수정 + 501 추가 + 15 삭제 = 587개 경로가 된다.
이는 서로 다른 조사 결과가 아니라 집계 방식 차이다.

## 2. 단기임대 전용 개발에서 제외될 범위

다음 16개 루트 디렉터리의 153개 파일은 후보에는 없고 개발본에 추가됐다.

| 경로 | 파일 수 | 제외되는 개발 범위 |
|---|---:|---|
| `hs2_admin/` | 10 | 단기임대 관리자 |
| `hs2_booking/` | 10 | 예약 및 상태 관리 |
| `hs2_calendar/` | 10 | 가격·캘린더 |
| `hs2_consumer/` | 9 | 소비자 진입·검색 기반 |
| `hs2_dashboard/` | 8 | 운영자 대시보드 |
| `hs2_data/` | 4 | 확장 데이터 모델·마이그레이션 정의 |
| `hs2_design/` | 4 | 설계 계약 |
| `hs2_details/` | 10 | 숙소 상세·견적 |
| `hs2_finance/` | 11 | 결제 기반·금융 원장 검토 |
| `hs2_harness/` | 12 | 격리 개발·검사 실행기 |
| `hs2_help/` | 7 | 도움말·정책 |
| `hs2_listings/` | 15 | 단기임대 매물 |
| `hs2_modes/` | 8 | 소비자·사업자 모드 |
| `hs2_registration/` | 11 | 등록 기반 |
| `hs2_supermap/` | 15 | 별도 지도·검색 |
| `hs2_workspace/` | 9 | 사용자 작업공간 |

이 모듈들을 원본에서 제외해도 실제 DB의 확장 테이블이나 App Storage 객체가 삭제되는 것은 아니다.
등록·예약·결제 코드의 존재를 운영 활성화나 실제 결제 완료의 증거로 해석하지 않는다.

관련 추가 경로:

- `scripts/hs2_*`, `scripts/verify_hs2_*`: Preview 실행기, 성수동 가상 자료, 지도·요금·디자인 자산, 생성·검증 스크립트.
- `docs/home_stay_2/`: 지시서·명세·단계별 증빙. `docs/` 전체 신규 파일은 83개이며 기존 서비스 검사 문서도 포함한다.
- `home_stay_audit_2026_10/`: 기존 서비스 분석 자료 33개. 복구하면 원본에서 제외되므로 보관본에 보존한다.
- `artifacts/mockup-sandbox/`: 신규 목업·이미지·등록 정보가 제외되고 기존 플러그인·패키지 설정이 과거로 돌아간다.
- 과거에 Git에 있던 `dist/` 빌드 결과 14개가 다시 나타난다. 이를 새로 빌드하거나 Preview를 실행하지 않는다.

## 3. 기존 서비스에서 함께 빠지는 후속 수정

중요: 아래 항목은 단기임대 전용 기능이 아니다. 과거 버전으로 정확히 복원하면 함께 빠진다.
“확인된 운영 기능”과 “미배포 개발본에서 추가된 개선”을 혼동하지 않는다.
사용자 재확인에 따라 이번 복구에서는 후속 수정을 남기거나 다시 적용하지 않는다.
아래 목록은 선택적 보존 요청이 아니라 과거 시점 복구의 영향을 알리는 자료다.

### 3.1 로그인·공매·지도·멤버십

| 파일 | 개발본에 추가된 수정 | 원상복구 시 영향 |
|---|---|---|
| `static/js/auth.js` | 인증 요청 세대 비교 | 늦은 과거 응답이 최신 로그인 상태를 되돌리는 것을 막는 보호가 빠짐 |
| 같은 파일 | 일반회원 모달 로그인 후 현재 화면 유지 | `/mypage` 이동을 억제하던 후속 수정이 빠짐 |
| `static/js/header.js` | 공매 메뉴를 `/auctions`로 연결 | 과거 `/listings?channel=auction` 링크로 돌아감 |
| `static/js/main.js` | 첫 인증 알림의 건물 상세 중복 갱신 방지 | 공매 딥링크 상세 탭 초기화 방지 수정이 빠짐 |
| 같은 파일 | Kakao SDK 로드 뒤 microtask로 지도 초기화 | 동기 콜백 시 초기화 순서 충돌 방지 수정이 빠짐 |
| 같은 파일 | 최근 건물 표시 상한을 함수 내부 5개로 분리 | 초기화 순서에 의존하지 않는 상한 처리가 빠짐 |
| 같은 파일 | 포함 확인 신청의 건물 ID 대체값 | 건물 ID 필드가 다른 응답의 신청 연결 보강이 빠짐 |
| 같은 파일 | 상세 진입 때 지도 위치 강조 해제 | 비동기 상세 응답이 선택 마커를 다시 강조하지 않게 하는 수정이 빠짐 |
| `static/js/membership.js` | 실제 계정·역할 변경 여부를 구분 | 동일 계정의 인증 갱신만으로 신청창을 닫지 않는 보호가 빠짐 |

### 3.2 기존 DataLab·통계

| 파일 | 빠지는 후속 수정 | 주의 |
|---|---|---|
| `static/js/main.js` | 관광 하위행 렌더링 위치 조정 | 화면 표시 수정이며 원장 복구가 아님 |
| 같은 파일 | 외국인관광 도시민박업과 Airbnb 숙소 수가 다르다는 설명 | 원상복구 시 해당 추가 안내가 사라짐 |
| 같은 파일 | 건물수/시설수 헤더와 설명 조정 | 캠핑 시설과 건물의 의미 구분 안내가 과거로 돌아감 |
| 같은 파일 | `loadDataLab()` 내부 `DATA_LAB_LODGING_RANK_KEY` 정의 | 초기화 순서 보강이 빠지므로 해당 경로 회귀 확인 필요 |
| `app.py` | 관리자 공매 참조행의 통계 필드 계약 보강 | `units`, 신고율·객실수 등 기본 필드 보강이 빠짐 |

기존 운영의 `status:warming` 및 신고업체/객실수 0 표시 문제는 이 변경과 별개의 기존 진단이다.
이번에 운영 API·DB를 재조회하지 않았으며, 복구로 문제가 해결된다고 주장하지 않는다.

### 3.3 분석 슬라이더

| 파일 | 빠지는 후속 수정 | 예상 위험 |
|---|---|---|
| `static/js/slider-utils.js` | 버튼 밖 pointer/touch 해제·취소, 화면 이탈, 숨김 때 반복 중단 | 길게 누른 숫자의 반복이 멈추지 않는 문제가 재발할 수 있음 |
| 같은 파일 | 분리되거나 숨겨진 컨트롤의 반복 중단 | DOM 교체 뒤 옛 타이머가 살아남는 보호가 빠짐 |
| 같은 파일 | 터치 호환 클릭의 추가 증가 차단 | 터치 후 중복 증가 방지가 빠짐 |
| `static/js/operation-analysis.js` | 건물 변경·조건 재렌더·탭 변경·초기화 때 반복 중단 | 분석 상태 전환 경계 보호가 빠짐 |

### 3.4 건물사진 — 기준 시점 코드로 함께 복구

`static/lodging_operator_manage.html`에는 사진 앞으로/뒤로 이동 버튼과
`PUT /api/lodging-operator/photos/reorder` 호출, 실패 시 원복 처리가 추가됐다.
후보로 복구하면 이 UI와 처리가 빠진다.

사용자가 개발 시작 전으로 완전 복구한다고 재확인했으므로, 이후 추가된 사진 순서변경 UI도
남기지 않는다. 과거 기능을 선택적으로 남기는 제안은 철회한다.
이는 사진 원본 파일 삭제와는 다르며, 사진·App Storage 데이터는 복구 삭제 대상이 아니다.

## 4. 로그 개인정보 보호·수집 작업에서 빠지는 수정

| 파일 | 빠지는 수정 및 영향 |
|---|---|
| `privacy_logging.py` (신규) | 연락처 마스킹·비공개 보고서 유틸리티가 원본에서 제외됨 |
| `app.py` | 신청·승인 이메일 실패 로그의 주소·예외 마스킹이 과거로 돌아감 |
| `weekly_digest.py` | 수신자 대신 내부 ID 기록, 관리자 결과·예외 마스킹 수정이 빠짐 |
| `deal_alert_digest.py` | 수신자 이메일 대신 ID 기록, 실패 메시지 마스킹이 빠짐 |
| `sync_batch.py` | 실거래 메일 실패 로그의 연락처 마스킹이 빠짐 |
| `sync_brokers.py` | 영업상태 진단 로그 마스킹이 빠짐 |
| `sync_lodgings.py` | 객실 만료·신고 변경 메일 실패 로그 및 예외 마스킹이 빠짐 |
| `sync_rural_hanok.py` | 실패 사업장명·예외 마스킹이 빠짐 |
| `geocode_brokers.py`, `geocode_buildings.py` | 공통 `redact_exception`을 쓰는 보강 대신 과거 단순 키 치환으로 돌아감 |
| `report_authority_match.py` | 기본 콘솔 연락처 숨김과 명시적 비공개 보고서 옵션이 빠짐 |
| `seed_house_agent.py` | 로그인 이메일 숨김이 빠짐. 이 스크립트는 검증용으로 실행하지 않음 |
| `backfill_building_details.py` | 연속 실행의 세 API 실패 시 대기·커서 재시도 보강이 빠짐 |
| `backfill_tourapi_images.py` | 단독 실행 `--claim-run`의 원자적 소유권 획득 및 실패 안내가 빠짐 |

로그 보호 수정 일부만 남기면서 `privacy_logging.py`를 삭제하면 import 오류가 날 수 있다.
안전 보강을 다시 적용하는 경우에는 호출부와 의존 파일을 한 단위로 검토해야 한다.

## 5. 실행·빌드·검사 설정 영향

### 가장 큰 위험: 과거 Project 실행 묶음

후보 `.replit`의 `Project`는 parallel 모드로 다음을 호출한다.

1. `Start application`
2. `smoke`
3. `api`
4. `Backfill Retry`
5. `Fill PK`
6. `Fast Sync`

뒤의 세 명령은 `DATABASE_URL`을 `PROD_DATABASE_URL`로 바꿔 실행하도록 작성돼 있다.
따라서 복구 후 Run을 누르거나 자동 재시작이 발생하면 운영 수집으로 이어질 위험이 있다.
**이 위험을 차단할 수 없으면 체크포인트 복구 자체를 진행하지 않는다.**
과거 설정의 존재를 이번 작업의 실행 승인으로 해석하면 안 된다.

| 파일/범위 | 복구 시 변화 |
|---|---|
| `.replit` | 앱 시작이 격리 `hs2_dev_preview.py`에서 과거 gunicorn `app:app`으로 돌아감. HS2/GitHub 검사 워크플로·8000 포트 정의가 빠짐 |
| 같은 파일 | 병합 후처리 제한시간이 240초에서 120초로 돌아감. TourAPI 명령의 `--claim-run`도 빠짐 |
| `scripts/build_frontend.py` | HS2 운영 연결 경계 preflight와 프로젝트 루트 경로 보강이 빠짐. 기존 사진 선택 preflight는 diff상 삭제 대상 아님 |
| `scripts/post-merge.sh` | 임시 DB/HTTP 소유 격리 실행 대신 과거 frontend/mobile 검사 명령으로 돌아감 |
| `scripts/post_merge_checks.py` (신규) | 격리 병합 후 검사 실행기가 제외됨 |
| `package.json`, `package-lock.json` | HS2 스크립트, WebKit 검사 스크립트, Chart.js 라벨 플러그인·WebKit 호환·한글 캡처 글꼴 추가분이 빠짐 |
| `.gitignore`, `.replitignore` | 개발 검사 결과·비공개 보고서·생성 산출물 제외 규칙 일부가 빠짐. 기존 비추적 자료가 체크포인트에 섞이지 않도록 주의 |
| `scripts/github_backup_*` (신규) | 재개 가능한 GitHub 백업 도구와 관련 검사 제외. 원격 저장소 자체 삭제가 아님 |
| `scripts/build_public_facility_snapshot.py` (신규) | 공개 시설 snapshot 생성 도구 제외. 이미 있는 데이터의 삭제가 아님 |
| `scripts/check_*`, `cleanup_test_artifacts.py`, `scheduled_artifact_cleanup.py`, `verify_analysis_captures.py` (신규 해당분) | 개발 경계·키 형식·결과 용량·정리·캡처 검증 도구 제외 |
| `artifacts/mockup-sandbox/mockupPreviewPlugin.ts`, `package.json`, `package-lock.json`, `src/.generated/mockup-components.ts` | 목업 Preview 설정·등록·의존성 후속 변경이 과거로 돌아감 |

루트 `scripts/`는 기존 2개 수정 + 신규 77개이며, `tests/`는 기존 29개 수정 + 신규 99개다.
이 숫자는 위 표의 항목 수와 달리 파일 수다.

신규 검사에는 인증 응답 경합·공매 비신뢰 값·SDK 초기화 순서·분석 WebKit·슬라이더 해제·
로그 마스킹·백필 제어·검사 전송 격리·산출물 보존·HS2 단계별 검사 등이 포함된다.
후보로 복구하면 이 추가 검사가 사라지고 수정된 기존 검사도 과거 내용으로 돌아간다.
과거 검사 통과가 현재 운영 연결 안전성을 보장하지 않는다.

## 6. 변경되지 않은 기존 핵심 소스

고정 비교 범위에서 다음 파일에는 Git diff가 없었다.

- `db.py`
- `requirements.txt`
- `stats_cache.py`
- `secret_redaction.py`
- `scripts/start-prod.sh`
- `gunicorn.conf.py`
- `replit.md`
- `static/index.html`
- `static/css/main.css`

특히 `app.py`의 고정 범위 diff는 신청·승인 메일 실패 로그와 관리자 공매 참조행 계약 보강이다.
단기임대 경로를 기존 `app.py`에 대량 삽입한 diff는 확인되지 않았다.
실제 개발 Preview는 별도 `scripts/hs2_dev_preview.py`에서 HS2 fixture 앱을 구성한다.

단, 파일이 같다는 사실은 현재 DB·프로세스·의존성 설치 상태까지 같다는 뜻이 아니다.
후보의 `scripts/start-prod.sh`는 운영 DB를 지정하고 gunicorn을 실행하므로 이번 검증에 사용하지 않는다.

## 7. 원본·데이터·보관본에 대한 처리 권고

1. **복구 기준 권고:** 최신 성공 배포 ID와 대응하는 `8285754`를 기준으로 한다.
2. **즉시 실행 금지:** 보관본 보존 확인과 파일 외부에서의 과거 Run 자동수집 차단이 선행돼야 한다.
3. **DB 보존:** 개발·운영 DB, 확장 테이블, 원장·사진 객체를 코드와 함께 롤백하거나 삭제하지 않는다.
4. **예외 없는 파일 복원:** `.replit`을 포함한 기준 시점의 추적 파일 집합·내용을 정확히 맞춘다. 후속 개선이나 안전 예외 설정을 원본 파일에 남기지 않는다.
5. **후속 수정 재적용 없음:** 인증·지도·슬라이더 보호, 사진 관리, 로그 마스킹도 과거 기준으로 복구한다. 검증은 별도 격리 환경에서 하고 원본 소스를 고치지 않는다.
6. **DataLab 분리:** 원상복구 뒤 별도 원인 분석·수정으로 다룬다. 재배포 금지는 계속 유지한다.

## 8. 조사 재현 방법과 한계

읽기 전용으로 사용한 근거:

- GitHub API GET: 저장소 브랜치 목록, 후보·개발 tip의 Git commit 객체, Deployments 목록.
- Replit: `getDeploymentInfo()`, `listDeploymentBuilds({limit:100})`,
  `getDeploymentBuild({buildId, skipLogs:true})`.
- 로컬 Git: 후보·개발 tree/부모, 조상 여부, 이름/상태/통계 및 내용 diff.

재현용 로컬 비교 범위:

```text
git diff --name-status 8285754f85ef33e6f442229b177a3e4cb3674710 066585cacd3f4fbeb9fa656b69b36adbf22fcffb
git diff --no-renames --name-status 8285754f85ef33e6f442229b177a3e4cb3674710 066585cacd3f4fbeb9fa656b69b36adbf22fcffb
```

실제 복구 전에는 HEAD가 이동해도 위 고정 범위의 결과와 복구 직전 추가 변경을 따로 비교해야 한다.
이번 조사에서는 앱·검사 실행, 워크플로 변경, DB 접속, 외부 수집·발송·결제,
GitHub 쓰기, 체크포인트 복구, 배포를 수행하지 않았다.

원격 객체·배포 식별정보 일치는 확인했지만, 실제 배포 컨테이너 파일 해시,
보관본 비추적 파일과 전체 객체, DB 내용·호환성은 검증하지 않았다.
