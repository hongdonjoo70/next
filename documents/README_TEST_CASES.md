> ← [메인 README.md로 돌아가기](../README.md)

## 11. 테스트 케이스 현황 및 코드 커버리지 (App별 / Main 공통)

전체 자동화 테스트 케이스는 **총 1,315개**입니다 (`pytest --collect-only` 및 `npx playwright test --list` 실측 기준, `2026-12-24`).

- **Backend UT (`pytest`) 수집 수**: **1,167개 (61개 파일)**
- **Frontend E2E (`Playwright`) 실행 케이스 수**: **148개 (46개 파일)**
- **전체 코드 커버리지 (`app/`, PR #95 `e473f0b` 기준)**: **94.06%** (직전 `2026-12-21` 측정: 73.1%)
- 상세 HTML 리포트: `backend/htmlcov/index.html` (`pytest tests --cov=app --cov-report=html`로 재생성)

| 구분                              |      Backend UT (`pytest`) | Frontend E2E (`Playwright`) |            합계 |
| :-------------------------------- | ---------------------------: | ----------------------------: | --------------: |
| **개별 Application (24개)** |          1,008개 (35개 파일) |             108개 (28개 파일) | **1,116개** |
| **Main / 공통 기능**        |            159개 (26개 파일) |              40개 (18개 파일) |   **199개** |
| **전체 합계**               | **1,167개 (61개 파일)** |   **148개 (46개 파일)** | **1,315개** |

### 11.1 Application별 테스트 케이스 수

|        슬롯        | 서비스명            | UT (`pytest`) |                          E2E (`Playwright`) | 비고                                                    |
| :-----------------: | :------------------ | --------------: | --------------------------------------------: | :------------------------------------------------------ |
|     `app-01`     | 스토리북            |               9 |           3 (`app-01` 1 + `story-tree` 2) | 단일 플로우 UI(`저장 (html)`) 검증 반영                 |
|     `app-02`     | 그림해설            |               3 |                                             1 |                                                         |
|     `app-03`     | 주식 정보 30초 체크 |              98 |                                             9 | `stock_check`(88) + `providers`(10)                     |
|     `app-04`     | 기술 면접 모의 코치 |             114 |                                            25 |                                                         |
|     `app-05`     | 스케줄러            |               8 |                                             1 |                                                         |
|     `app-06`     | 오늘의 쉼표         |             327 |                                            22 | 화분/장식/달력/계정별 생일 기억 테스트 확장             |
| `next-penguin-land` | 펭귄 랜드        |               9 |                                             2 | 기존 `app-07` 몬스터 디펜스 대체                        |
|     `app-08`     | 초원의 개구리       |               8 |           3 (`aqua-quest` 1 + `result` 2) |                                                         |
|     `app-09`     | 그림일기            |              19 |                                             1 | `test_diary_image_size.py`(11) 공통 별도                |
|     `app-10`     | 독서 토론           |              21 |          2 (`reading-club` 1 + `multi` 1) | 토론자 성향 설정 UT/E2E 반영                            |
|     `app-11`     | 영어 공부           |              13 |      1 (+ `language-custom-scene` 4 공용) |                                                         |
|     `app-12`     | 역량 게임 연습장    |             134 |                                            22 |                                                         |
|     `app-13`     | 프랑스어 공부       |            15\* |      1 (+ `language-custom-scene` 4 공용) | 래퍼 모듈 (공용 엔진 검증)                              |
|     `app-14`     | 일본어 공부         |            15\* |      1 (+ `language-custom-scene` 4 공용) | 래퍼 모듈 (공용 엔진 검증)                              |
|     `app-15`     | 스페인어 공부       |            15\* |      1 (+ `language-custom-scene` 4 공용) | 래퍼 모듈 (공용 엔진 검증)                              |
|     `app-16`     | PLANA               |              55 |                                             1 | `plana`(14)+`tutor`(22)+`analysis`(8)+`rag`(6)+`env`(5) |
|     `app-17`     | 생활서류 비서       |             112 |                                             1 | `money_plan`(65)+`chat`(14)+`rules`(8+2)+`ai`(7)+기타   |
|     `app-18`     | Formeter            |               3 |                                             1 |                                                         |
|     `app-19`     | SSH 터미널          |               9 |                                             1 |                                                         |
|     `app-20`     | EDA Tool            |               6 |                                             1 |                                                         |
|   `next-pickit`   | Pickit 취향 월드컵  |               6 |                                             1 |                                                         |
| `next-greenways` | GreenWays           |              26 |                                             1 | `greenways`(10) + `public_api`(16)                      |
| `next-careermate` | CareerMate          |               4 |                                             1 |                                                         |
| `next-buddytrip` | BuddyTrip           |               9 |                                             1 |                                                         |

> \* `app-13` / `app-14` / `app-15`는 `test_language_study.py`(총 15개)를 공유하며, 위 합계(`1,008`)에서는 중복 없이 1회만 집계했습니다. 또한 `language-custom-scene.spec.ts`(4개)는 `app-11`/`13`/`14`/`15` 공용으로 E2E 합계(`108`)에서 1회만 집계했습니다.

### 11.2 Main / 공통 기능 테스트 케이스 수

#### Backend UT (`pytest`, 159개 · 26개 파일)

| 파일                                | 케이스 수 | 대상 모듈 / 설명                                         |
| :---------------------------------- | --------: | :------------------------------------------------------- |
| `test_all_apps_contract.py`       |        26 | 전체 앱 공통 계약(Contract) 검증                         |
| `test_kokoro_tts.py`              |        20 | Kokoro TTS (일본어 `pyopenjtalk-plus` G2P 호환 포함)     |
| `test_user_profile_language.py`   |        12 | 사용자 영어 이름·성별 프로필                             |
| `test_diary_image_size.py`        |        11 | 이미지 크기/생성 공용                                    |
| `test_nvidia_vision.py`           |         9 | NVIDIA 비전 모델 공용                                    |
| `test_three_way_conversation.py`  |         8 | 3자 대화 공용 (언어 공부 4종)                            |
| `test_nvidia_image.py`            |         7 | NVIDIA 이미지 생성 공용                                  |
| `test_env_example.py`             |         7 | `.env-example` 환경변수 정합성 검증                      |
| `test_weather.py`                 |         6 | `app/services/weather.py`                                |
| `test_assistant.py`               |         6 | `app/services/assistant.py`                              |
| `test_portal_core.py`             |         6 | `app/routers`, `app/main.py`                             |
| `test_usage_summary.py`           |         6 | `app/services/tracker.py`                                |
| `test_text_extractor.py`          |         5 | 공용 텍스트 추출 유틸                                    |
| `test_news_rss.py`                |         5 | `app/services/news_rss.py`                               |
| `test_concurrency_load.py`        |         4 | 동시성·부하 검증 (회원가입 중복 `409 Conflict` 포함)     |
| `test_portal_routers_security.py` |         3 | 포털 라우터 보안 검증                                    |
| `test_openai_client.py`           |         3 | `OpenAIClientWrapper` 공통 검증                          |
| `test_dependency_health.py`       |         2 | 외부 API · 모델 · DB 실시간 상태 점검                    |
| `test_announcements.py`           |         2 | 공지사항 CRUD · 관리자 사용자 추가                       |
| `test_news_rss_coverage.py`       |         2 | RSS 피드 예외/폴백 커버리지 보강                         |
| `test_ai_settings.py`             |         2 | AI 모델 전역 설정                                        |
| `test_ai_settings_per_service.py` |         2 | 서비스별 다중 모델 설정                                  |
| `test_db_seed_and_cache.py`       |         2 | `app/db` 시드 및 캐시                                    |
| `test_ai_error_alert.py`          |         1 | 전역 AI 실패 Alert                                       |
| `test_services_readiness.py`      |         1 | 사전 설정 누락 검사 (NVIDIA `CUSTOM_AI_API_KEY` 포함)    |
| `apps/test_isolation.py`          |         1 | 서비스 간 격리 검증                                      |

#### Frontend E2E (`Playwright`, 40개 · 18개 파일)

| 파일                                                                                                                                                                                                                                                                   | 케이스 수 | 비고                                                    |
| :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------: | :------------------------------------------------------ |
| `model-api-fail-alerts.spec.ts`                                                                                                                                                                                                                                        |        10 | AI 서비스 실패 Alert 검증                               |
| `api-key-warning.spec.ts`                                                                                                                                                                                                                                              |         7 | `app-01`/`02`/`09` API Key 누락 차단 · 헤더 경고 배지   |
| `assistant-chatbot.spec.ts`                                                                                                                                                                                                                                            |         3 |                                                         |
| `auth-guard.spec.ts`                                                                                                                                                                                                                                                   |         2 |                                                         |
| `auto-logout.spec.ts`                                                                                                                                                                                                                                                  |         2 |                                                         |
| `profile-english-name.spec.ts`                                                                                                                                                                                                                                         |         2 | 통합 `설정` 모달 기준 갱신                              |
| `recommendation.spec.ts`                                                                                                                                                                                                                                               |         2 |                                                         |
| `weather.spec.ts`                                                                                                                                                                                                                                                      |         2 |                                                         |
| `announcements-and-admin.spec.ts`                                                                                                                                                                                                                                      |         1 | 관리자 전용 화면·공지·로그인 안내 팝업                  |
| `mobile-viewport.spec.ts`                                                                                                                                                                                                                                              |         1 | **신규** Pixel 7 모바일 뷰포트 스모크 테스트            |
| `admin-management.spec.ts`, `ai-apps-routing.spec.ts`, `ai-error-alert.spec.ts`, `ai-model-settings.spec.ts`, `main-dashboard.spec.ts`, `news-rss.spec.ts`, `service-isolation.spec.ts`, `usage-tracking.spec.ts` (각 1개)                                              |         8 |                                                         |
