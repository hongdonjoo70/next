> ← [메인 README.md로 돌아가기](../README.md)

## 11. 테스트 케이스 현황 및 코드 커버리지 (App별 / Main 공통)

전체 자동화 테스트 케이스는 **총 1,030개**입니다 (`pytest --collect-only` 및 Playwright 스펙 집계 기준, 코드 커버리지 수치는 `2026-12-21` 전체 실행 리포트 기준).

- **Backend UT (`pytest`) 수집 수**: **893개 (42개 파일)**
- **Frontend E2E (`Playwright`) 실행 케이스 수**: **137개 (43개 파일, `for` 루프 확장 포함)**
- **전체 코드 커버리지 (`app/`, 직전 측정 기준)**: **73.1%** (`27,409` stmts / `7,373` miss)
- 상세 HTML 리포트: `backend/htmlcov/index.html`

| 구분                              |     Backend UT (`pytest`) | Frontend E2E (`Playwright`) |            합계 |
| :-------------------------------- | --------------------------: | ----------------------------: | --------------: |
| **개별 Application (24개)** |           785개 (23개 파일) |              97개 (26개 파일) | **882개** |
| **Main / 공통 기능**        |           108개 (19개 파일) |              40개 (17개 파일) | **148개** |
| **전체 합계**               | **893개 (42개 파일)** |   **137개 (43개 파일)** | **1,030개** |

### 11.1 Application별 테스트 케이스 수 및 커버리지

|        슬롯        | 서비스명            | UT (`pytest`) |                          E2E (`Playwright`) | Backend Coverage (직전 측정) | 비고                                       |
| :-----------------: | :------------------ | --------------: | --------------------------------------------: | ---------------: | :----------------------------------------- |
|     `app-01`     | 스토리북            |               7 |           3 (`app-01` 1 + `story-tree` 2) |  **82.2%** | 단일 플로우 UI(`저장 (html)`) 검증 반영   |
|     `app-02`     | 그림해설            |               3 |                                             1 |  **97.4%** |                                            |
|     `app-03`     | 주식 정보 30초 체크 |              87 |                                             8 |  **91.1%** | 보조지표 차트 테스트 반영                  |
|     `app-04`     | 기술 면접 모의 코치 |             114 |                                            25 |  **97.2%** |                                            |
|     `app-05`     | 스케줄러            |               8 |                                             1 |  **84.9%** |                                            |
|     `app-06`     | 오늘의 쉼표         |             307 |                                            16 |  **97.5%** | 홈 화분 카드 E2E 3개 추가                  |
| `next-penguin-land` | 펭귄 랜드        |               9 |                                             2 |  **-**     | 기존 `app-07` 몬스터 디펜스 대체          |
|     `app-08`     | 초원의 개구리       |               3 |           3 (`aqua-quest` 1 + `result` 2) |  **81.7%** |                                            |
|     `app-09`     | 그림일기            |              18 |                                             1 |  **84.1%** | `test_diary_image_size.py`(11) 공통 별도 |
|     `app-10`     | 독서 토론           |              18 |          2 (`reading-club` 1 + `multi` 1) |  **74.5%** | 토론자 성향 설정 UT/E2E 반영               |
|     `app-11`     | 영어 공부           |              12 |      1 (+ `language-custom-scene` 1 공용) |  **76.6%** |                                            |
|     `app-12`     | 역량 게임 연습장    |             134 |                                            17 |  **97.7%** |                                            |
|     `app-13`     | 프랑스어 공부       |            15\* |      1 (+ `language-custom-scene` 1 공용) | **100.0%** | 래퍼 모듈 (공용 엔진 검증)                 |
|     `app-14`     | 일본어 공부         |            15\* |      1 (+ `language-custom-scene` 1 공용) | **100.0%** | 래퍼 모듈 (공용 엔진 검증)                 |
|     `app-15`     | 스페인어 공부       |            15\* |      1 (+ `language-custom-scene` 1 공용) | **100.0%** | 래퍼 모듈 (공용 엔진 검증)                 |
|     `app-16`     | PLANA               |               6 |                                             0 |  **48.9%** | `test_plana.py`(1) + `env_keys`(5)       |
|     `app-17`     | 생활서류 비서       |               1 |                                             0 |  **24.3%** |                                            |
|     `app-18`     | Formeter            |               3 |                                             1 |  **98.3%** |                                            |
|     `app-19`     | SSH 터미널          |               8 |                                             1 |  **94.8%** |                                            |
|     `app-20`     | EDA Tool            |               5 |                                             1 |  **85.6%** |                                            |
|   `next-pickit`   | Pickit 취향 월드컵  |               6 |                                             1 |  **93.0%** |                                            |
| `next-greenways` | GreenWays           |               9 |                                             1 |  **48.9%** |                                            |
| `next-careermate` | CareerMate          |               4 |                                             1 |  **94.7%** |                                            |
| `next-buddytrip` | BuddyTrip           |               8 |                                             1 |  **80.1%** |                                            |

> \* `app-13` / `app-14` / `app-15`는 `test_language_study.py`(총 15개)를 공유하며, 위 합계(`731`)에서는 중복 없이 1회만 집계했습니다. 또한 `language-custom-scene.spec.ts`(1개)는 `app-11`/`13`/`14`/`15` 공용으로 E2E 합계(`92`)에서 1회만 집계했습니다.

### 11.2 Main / 공통 기능 테스트 케이스 수 및 커버리지

#### Backend UT (`pytest`, 108개)

| 파일                                | 케이스 수 | 대상 모듈 / 직전 측정 Coverage                                       |
| :---------------------------------- | --------: | :------------------------------------------------------------------- |
| `test_kokoro_tts.py`              |        19 | Kokoro TTS (일본어 `pyopenjtalk-plus` G2P 호환 수정 완료)          |
| `test_user_profile_language.py`   |        12 | 사용자 영어 이름·성별 프로필                                        |
| `test_diary_image_size.py`        |        11 | 이미지 크기/생성 공용                                                |
| `test_nvidia_vision.py`           |         9 | `app/core` (**84.9%**)                                       |
| `test_three_way_conversation.py`  |         8 | 3자 대화 공용 (언어 공부 4종)                                        |
| `test_nvidia_image.py`            |         7 | NVIDIA 이미지 생성 공용                                              |
| `test_weather.py`                 |         6 | `app/services/weather.py` (**93.1%**)                        |
| `test_assistant.py`               |         6 | `app/services/assistant.py` (**100.0%**)                     |
| `test_portal_core.py`             |         6 | `app/routers` (**87.4%**), `app/main.py` (**80.5%**) |
| `test_usage_summary.py`           |         6 | `app/services/tracker.py` (**92.2%**)                        |
| `test_news_rss.py`                |         5 | `app/services/news_rss.py` (**88.0%**)                       |
| `test_dependency_health.py`       |         2 | **신규** 외부 API · 모델 · DB 실시간 상태 점검                      |
| `test_announcements.py`           |         2 | **신규** 공지사항 CRUD · 관리자 사용자 추가                          |
| `test_ai_settings.py`             |         2 | AI 모델 전역 설정                                                    |
| `test_ai_settings_per_service.py` |         2 | 서비스별 다중 모델 설정                                              |
| `test_db_seed_and_cache.py`       |         2 | `app/db` (**98.5%**)                                         |
| `test_ai_error_alert.py`          |         1 | 전역 AI 실패 Alert                                                   |
| `test_services_readiness.py`      |         1 | 사전 설정 누락 검사 (NVIDIA `CUSTOM_AI_API_KEY` 점검 포함)         |
| `apps/test_isolation.py`          |         1 | 서비스 간 격리 검증                                                  |

#### Frontend E2E (`Playwright`, 40개)

| 파일                                                                                                                                                                                                                                       | 케이스 수 | 비고                                                    |
| :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------: | :------------------------------------------------------ |
| `model-api-fail-alerts.spec.ts`                                                                                                                                                                                                          |        11 | 11개 AI 서비스 실패 Alert 검증                          |
| `api-key-warning.spec.ts`                                                                                                                                                                                                                |         7 | `app-01`/`02`/`09` API Key 누락 차단 · 헤더 경고 배지   |
| `assistant-chatbot.spec.ts`                                                                                                                                                                                                              |         3 |                                                         |
| `auth-guard.spec.ts`                                                                                                                                                                                                                     |         2 |                                                         |
| `auto-logout.spec.ts`                                                                                                                                                                                                                    |         2 |                                                         |
| `profile-english-name.spec.ts`                                                                                                                                                                                                           |         2 | 통합 `설정` 모달 기준 갱신                              |
| `recommendation.spec.ts`                                                                                                                                                                                                                 |         2 |                                                         |
| `weather.spec.ts`                                                                                                                                                                                                                        |         2 |                                                         |
| `announcements-and-admin.spec.ts`                                                                                                                                                                                                        |         1 | **신규** 관리자 전용 화면·공지·로그인 안내 팝업         |
| `admin-management.spec.ts`, `ai-apps-routing.spec.ts`, `ai-error-alert.spec.ts`, `ai-model-settings.spec.ts`, `main-dashboard.spec.ts`, `news-rss.spec.ts`, `service-isolation.spec.ts`, `usage-tracking.spec.ts` (각 1개) |         8 |                                                         |
