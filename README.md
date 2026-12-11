# 통합 App Service 플랫폼 (App Portal)

다양한 생성형·실용 애플리케이션 서비스(OpenAI, NVIDIA NIM, 사용자 커스텀 OpenAI 호환 API 지원)를 단일 웹 포털에서 이용할 수 있는 **통합 App Service 웹 플랫폼**입니다.

회원가입 및 로그인을 완료한 사용자에게만 서비스를 개방하며, 서비스별 **클릭 수(이용 빈도)**와 **연결 시간(체류 시간)** 데이터를 수집·분석해 **나의 추천 Top 3(개인별)** 및 **전체 인기 Top 3(전체 사용자)** 서비스를 대시보드 상단에 제공합니다. 전체 서비스는 **그림 · 게임 · 주식 · 일상생활 · 기타** 5개 카테고리로 다중 분류되어 제공됩니다.

> 상세 아키텍처, DB ERD, REST API 및 설계 명세는 [DESIGN.md](./DESIGN.md)를 참고하세요.

---

## 1. 제공 서비스 목록 및 카테고리 분류

전체 11개 서비스(`app-01` ~ `app-11`)와 대시보드 내 **비서 챗봇**이 등록되어 있습니다. 하나의 서비스는 성격에 따라 **여러 카테고리에 중복 포함**될 수 있습니다.

### 1.1 카테고리별 서비스 한눈에 보기

| 카테고리           | 포함 서비스                                                                                                        |
| :----------------- | :----------------------------------------------------------------------------------------------------------------- |
| **그림**     | 스토리북 스튜디오 (`app-01`), 그림·명화 해설 도슨트 (`app-02`), 그림일기 (`app-09`)                         |
| **게임**     | 몬스터 디펜스 (`app-07`), 초원의 개구리 (`app-08`)                                                             |
| **주식**     | 주식 정보 30초 체크 (`app-03`)                                                                                   |
| **일상생활** | 스마트 일정 스케줄러 (`app-05`), 오늘의 쉼표 (`app-06`), 그림일기 (`app-09`), 독서 토론 (`app-10`), 영어 공부 (`app-11`) |
| **기타**     | 기술 면접 모의 코치 (`app-04`), 스토리북 스튜디오 (`app-01`), 오늘의 쉼표 (`app-06`), 독서 토론 (`app-10`), 영어 공부 (`app-11`) |

### 1.2 개별 서비스 상세 내용

|    슬롯    | 서비스명                         | 카테고리       |          독립 DB          | 주요 기능                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| :--------: | :------------------------------- | :------------- | :------------------------: | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `app-01` | **스토리북 스튜디오**      | 그림, 기타     |     `story_tree.db`     | 초안과 지역·시간·참고 정보를 바탕으로 3단계 자동 스토리 확장, 트리/1:1 문장 비교 편집, 영문 프롬프트 번역 및 맞춤 삽화 이미지 생성·로컬 파일 저장 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `app-02` | **그림·명화 해설 도슨트** | 그림           |             -             | 세계 명화 10선 갤러리 및 사용자 업로드 그림을 멀티모달 비전(Vision) 모델로 직접 관찰·분석하고 한국어 도슨트 해설로 보강 제공                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `app-03` | **주식 정보 30초 체크**    | 주식           |     `stock_check.db`     | 리딩방·커뮤니티 주식 정보 글에서 주장을 분리해 DART 공시·주가 데이터와 대조 검증하고 투자 판단 훈련 사례 제공                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `app-04` | **기술 면접 모의 코치**    | 기타           |   `interview_coach.db`   | 직무별 기술 면접 질문에 답변하면 채점표 기준으로 점수·빠진 핵심 포인트를 분석하고 심화 꼬리질문 생성                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `app-05` | **스마트 일정 스케줄러**   | 일상생활       |   `smart_scheduler.db`   | 자연어 일정 메모를 LLM으로 분석해 **목표 시각·진행 상태(시작전/진행 중/시작 예정/완료/지연/미완료 종료)·할일**을 자동 추출해 날짜별 스케줄러에 등록하며, 메모 수정 시 스케줄도 자동 업데이트                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `app-06` | **오늘의 쉼표**            | 일상생활, 기타 |     `daily_pause.db`     | 별자리·사주 기반 오늘의 운세 및 가벼운 성향테스트로 일상 속 휴식 제공                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `app-07` | **몬스터 디펜스**          | 게임           |    `squad_defense.db`    | 총병·경화병·중화병·포병 삼각 대형 스쿼드로 진격하는 몬스터 군단과 파괴 가능한 장애물(바위·통나무)·물웅덩이·보물 상자를 상대하는 웨이브 전투 게임. 보물 상자 타격으로 아군 수 증감 변환 및 무기 즉시 적용 지원, AI 다음 스테이지 생성 시 적 수·레벨·아이템 옵션과 Comment 커스터마이징 가능                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `app-08` | **초원의 개구리**          | 게임           |     `aqua_quest.db`     | 20×20 이상 초원 맵에서 개구리가 물길과 3초 유지 임시 물 흔적(최대 10칸 이동 제한)을 활용해 고속 순찰 코브라를 피해 제한시간 내 모든 먹이를 사냥하는 게임. 오프라인 11개 난이도 프리셋 및 AI 다음 스테이지 생성(적 수·장애물 수/크기·먹이 수·Comment 커스터마이징) 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `app-09` | **그림일기**               | 그림, 일상생활 |    `picture_diary.db`    | 오늘 날짜·실시간 날씨 자동 입력, **파일 탐색창**(Windows 기본 파일 탐색창 + 웹 내장 폴더 탐색창)으로 로컬 저장 위치 설정(미설정 시 저장 차단). **일기별 개별 사용자 암호**(SHA-256 해시 대칭키 + HMAC-SHA256)로 `YYYY/MM/*.diary.enc` 암호화 저장 및 **동일 암호 일기만 열람·연관 검색 격리**. 문단별 임베딩 벡터 평문 저장(`*.embeddings.json`)과 작성 중 실시간 코사인 유사도 연관 일기 추천, 저장 시 그림 동시 생성, 오늘 일기 자동 수정 모드, 연관/저장 일기 클릭 시 전용 풀스크린 뷰어, `Test 일기 작성`(5건 시드) 지원                                                                                                                                                                                                                                                                                          |
| `app-10` | **독서 토론**              | 일상생활, 기타 | 없음 (접속자 PC 로컬 전용) | **호스트 서버 미저장 · 접속자 PC 로컬 전용**(브라우저 파일 탐색창 `showDirectoryPicker`로 선택한 내 PC 폴더에 `book_meta.json`, `chapters/*.txt`, 토론 내역·임베딩 `discussions.json`을 직접 읽기/쓰기). 도서명만 입력 시 AI 지식 기반 토론, `.txt` 업로드 시 파일명 자동 제목 등록 및 순수 Python 파서로 **① 목차(Contents) → ② 본문 챕터 기호(Chapter I./CHAPTER II./제N장/Part 등) → ③ 30KB 이하 문단 단위** 3단계 자동 분리(목차·서문·삽화목록·Gutenberg 라이선스 제외). 챗봇이 4대 토론 관점을 한 번에 1가지씩 대화형으로 질문 후 추가 토론 여부 확인·자동 완료 처리. **스포일러 방지**, 이전 챕터 요약 + 필요 시 내 PC 로컬 원문 발췌 참조로 토큰 절약, **영어 기본 토론**(한국어 자동 영문 번역 전달 + `한국어 번역` 버튼) 및 **동일 도서 내 다른 챕터 토론 임베딩 기억 참조** 지원 |
| `app-11` | **영어 공부**              | 일상생활, 기타 |    `english_study.db`    | 공항·버스정류장·택시정류장·길 물어보기·관광지·식당·술집·호텔·버스·택시·비행기·놀이동산·영화관·체육관·공원·마트·백화점·병원·약국·렌트카·부동산·사용자 지정 등 **22개 장소**와 각 장소별 **기본 6개 상황(모든 장소 이성친구 데이트 상황 포함, 3열 그리드·마우스 오버 시 상세 설명) + AI 추가 상황 선정 + 사용자 직접 상황 입력** 지원. 대화 시작 시 상단에 **장소·상황 맞춤 장면 그림 배너**(기본 21개 장소 전용 일러스트 + **사용자 지정 장소는 AI 이미지 모델로 자동 생성**, 그림일기와 동일한 기본 이미지 모델) 표시, **대화 중 특별 상황(매진·연속 좌석 없음·품절 등 돌발 변수) 실시간 추가·변경**, **1.5배 확대 대화 글자**, **교정·추천 표현 아이콘 클릭 토글**, **교정·더 자연스러운 표현 자동 저장 및 첫 화면 `복습하기`(최근 7일 랜덤 플래시카드 복습)** 지원(텍스트 기본 모델은 독서 토론과 동일) |
|  대시보드  | **비서 챗봇**              | 포털 공통      |     `user_cache.db`     | 로그인 시 오늘의 날씨·주요 뉴스 브리핑과 자유 대화 제공, 서비스 화면 이용 후 메인 대시보드 복귀 시 기존 대화 내역 유지                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

---

## 2. 포털 주요 기능

- **회원가입 · 로그인 및 비로그인 접근 차단**
  - 회원가입 시 **사용자 ID(`username`), 이름(`name`), E-mail(`email`), 비밀번호(`password`)**를 입력받으며, E-mail은 소문자 정규화(`strip().lower()`) 후 DB `UNIQUE` 제약으로 **중복 가입을 차단(`409 Conflict`)**합니다.
  - Frontend(`ProtectedRoute`)와 Backend(`get_current_user` JWT 검증 + DB 실존 확인) 이중 가드로 비로그인 접근을 전면 차단합니다.
- **관리자(Admin) 콘솔 (`/admin`)**
  - 서버 시작 시 `backend/.env`의 `ADMIN_USERNAME`, `ADMIN_PASSWORD` 설정으로 관리자 계정을 자동 생성·동기화합니다.
  - 등록된 사용자의 **이름, E-mail, 권한(`USER`/`ADMIN`), 비밀번호** 변경 및 삭제(삭제 시 이용 로그 `ON DELETE CASCADE`), 특정 E-mail(`EXACT`) 또는 도메인(`DOMAIN`) **가입 차단 등록·해제(`403 Forbidden`)**를 지원합니다.
- **대시보드 · 추천 · 카테고리 분류 (`/`)**
  - **오늘의 날씨 배너**, **비서 챗봇**, **추천 서비스**(나의 추천 Top 3 / 전체 인기 Top 3), **오늘의 뉴스(RSS)**, **전체 서비스(카테고리 탭 및 섹션)**를 한 화면에서 제공합니다.
  - 서비스 아이콘 클릭 시 세션 시작(`POST /api/usage/start`), 주기적 `heartbeat`, 이탈/종료 시 `end`(`keepalive: true`)로 클릭 수와 체류 시간을 집계해 추천 순위에 반영합니다.
- **상단 헤더 `Model 설정` 모달 (공급자 · 서비스별 다중 모델 독립 설정)**
  - 헤더의 **`Model 설정`** 버튼에서 전역 공급자(`OpenAI`, `NVIDIA`, `Custom`)를 선택하고, 각 서비스의 **텍스트·이미지·비전·임베딩** 등 1개 또는 2개 이상 모델 슬롯을 서비스별로 독립 설정할 수 있습니다.
  - **공급자별 주요 기본 모델**:
    - **OpenAI**: 텍스트 `gpt-6-luna` (선택 `gpt-6.1-terra`), 이미지 `gpt-image-2.5-flare`, 임베딩 `text-embedding-3-small`
    - **NVIDIA**: 텍스트 `z-ai/glm-5.3-flash`, 비전 `qwen3-v1-32b`, 이미지 `Qwen-Image`, 임베딩 `nvidia/nemotron-3.5-embed-8b`
    - **Custom**: 스토리북·스케줄러 텍스트 `solar-open-100b`, 비전 `qwen3-vl-32b`, 이미지 `Qwen-Image`, 임베딩 `qwen3-embedding-4b`
  - **그림일기(`app-09`)**의 이미지 생성 기본 모델은 **스토리북 스튜디오(`app-01`)**와 동일하게 시작하지만, 설정 변경 시 서로 동기화되지 않고 각각 독립적으로 변경할 수 있습니다.
- **서비스 간 무영향(Zero Cross-Impact) 격리 구조**
  - Backend(`backend/app/ai_modules/{slug}/`, `registry.py`)와 Frontend(`frontend/src/ai_apps/{AppName}/`, `registry.js`)를 서비스별 독립 폴더 및 독립 SQLite DB로 분리하며, `ServiceErrorBoundary`와 `/api/ai-apps/{slug}/run` 예외 격리 래퍼로 특정 서비스 장애가 다른 서비스에 전파되지 않습니다.

---

## 3. 기술 스택 및 디렉토리 구조

- **Backend**: Python 3.12+, FastAPI, SQLAlchemy, SQLite, PyJWT, bcrypt, OpenAI Python SDK
- **Frontend**: React 18, Vite, Tailwind CSS, React Router, Axios, Lucide React
- **E2E Verification**: Playwright (`@playwright/test`)

```text
next/
├── DESIGN.md                        # 전체 시스템 설계서
├── README.md                        # 프로젝트 소개, 서비스 목록 및 실행 가이드
├── .gitignore                       # .venv, .env, *.db, node_modules 등 제외
├── .venv/                           # Python 가상환경 (워크스페이스 루트 또는 backend/.venv)
├── backend/
│   ├── .env-example                 # 백엔드 환경변수 템플릿
│   ├── .env                         # 실제 환경변수 (Git 제외)
│   ├── requirements.txt             # 백엔드 패키지 목록
│   ├── app/
│   │   ├── main.py                  # FastAPI 엔트리포인트 및 lifespan 시딩
│   │   ├── core/                    # config.py, security.py, openai_client.py, service_model_specs.py
│   │   ├── db/                      # database.py, seed.py (서비스/카테고리 정의), user_cache_db.py
│   │   ├── models/                  # user, blocked_email, service, usage, ai_setting
│   │   ├── schemas/                 # Pydantic 요청/응답 스키마
│   │   ├── services/                # email_policy, tracker, recommendation, weather, rss_news, assistant
│   │   ├── ai_modules/              # 11개 독립 서비스 패키지 및 registry.py
│   │   │   ├── story_tree/          # app-01 스토리북 스튜디오
│   │   │   ├── art_docent/          # app-02 그림·명화 해설 도슨트
│   │   │   ├── stock_check/         # app-03 주식 정보 30초 체크
│   │   │   ├── interview_coach/     # app-04 기술 면접 모의 코치
│   │   │   ├── smart_scheduler/     # app-05 스마트 일정 스케줄러
│   │   │   ├── daily_pause/         # app-06 오늘의 쉼표
│   │   │   ├── squad_defense/       # app-07 몬스터 디펜스
│   │   │   ├── aqua_quest/          # app-08 초원의 개구리
│   │   │   ├── picture_diary/       # app-09 그림일기 (암호화·임베딩·파일 탐색창)
│   │   │   ├── reading_club/        # app-10 독서 토론 (목차/챕터/30KB 분리·접속자 PC 로컬 전용)
│   │   │   └── english_study/       # app-11 영어 공부 (13개 장소·상황별 실전 회화·예시문 교정)
│   │   └── routers/                 # auth, admin, services, usage, ai_settings, assistant, news, weather, ai_apps
│   └── tests/                       # pytest 단위/통합 테스트
├── frontend/
│   ├── .env-example                 # 프론트엔드 환경변수 템플릿
│   ├── .env                         # 프론트엔드 로컬 설정 (Git 제외)
│   ├── package.json
│   ├── public/                      # 서비스 아이콘(/service-icons), 게임 스프라이트, 명화 이미지
│   └── src/
│       ├── api/                     # Axios 클라이언트 (JWT 자동 첨부)
│       ├── context/                 # AuthContext.jsx
│       ├── components/              # Header, AiModelSettingsModal, AssistantChatbot, RecommendBanner, ServiceIconCard 등
│       ├── hooks/                   # useUsageTracker.js
│       ├── ai_apps/                 # 11개 독립 서비스 React UI 및 registry.js
│       │   ├── StoryTreeApp/        # app-01 스토리북 스튜디오
│       │   ├── ArtDocentApp/        # app-02 그림·명화 해설 도슨트
│       │   ├── StockCheckApp/       # app-03 주식 정보 30초 체크
│       │   ├── InterviewCoachApp/   # app-04 기술 면접 모의 코치
│       │   ├── SmartSchedulerApp/   # app-05 스마트 일정 스케줄러
│       │   ├── DailyPauseApp/       # app-06 오늘의 쉼표
│       │   ├── SquadDefenseApp/     # app-07 몬스터 디펜스
│       │   ├── AquaQuestApp/        # app-08 초원의 개구리
│       │   ├── PictureDiaryApp/     # app-09 그림일기
│       │   ├── ReadingClubApp/      # app-10 독서 토론
│       │   └── EnglishStudyApp/     # app-11 영어 공부
│       └── pages/                   # LoginPage, RegisterPage, DashboardPage, AdminPage, AppWorkspacePage
└── e2e/
    ├── package.json
    ├── playwright.config.ts         # Backend + Frontend 자동 기동 및 테스트 DB 격리
    ├── fixtures/                    # auth.fixture.ts (.env 참조 및 DB 초기화)
    └── tests/                       # 코어 스펙 및 tests/apps/*.spec.ts 서비스 단독 스펙
```

---

## 4. 사전 준비 및 환경변수 설정

### 4.1 Backend 환경변수 (`backend/.env`)

`backend/.env-example`을 복사해 `backend/.env`를 생성한 뒤 실제 값을 입력합니다.

```powershell
Copy-Item backend\.env-example backend\.env
```

> **중요**: `OPENAI_API_KEY`, `JWT_SECRET_KEY`, `ADMIN_PASSWORD`는 `config.py`에 기본값이 없으며, 비어 있거나 `.env-example`의 예시 문자열(`change-this-...`, `sk-your-openai-api-key-here`)이 그대로 남아 있으면 서버가 기동되지 않습니다.

| 구분                 | 변수명                                                                | 설명                               | 기본값 / 비고                                        |
| :------------------- | :-------------------------------------------------------------------- | :--------------------------------- | :--------------------------------------------------- |
| **OpenAI**     | `OPENAI_API_KEY`                                                    | OpenAI API 키                      | 필수 (플레이스홀더 불가)                             |
|                      | `OPENAI_DEFAULT_MODEL`, `OPENAI_MODELS`                           | 기본 모델 및 선택 목록             | `gpt-6-luna` / `gpt-6-luna,gpt-6.1-terra`        |
|                      | `OPENAI_IMAGE_MODEL`, `OPENAI_EMBEDDING_MODEL`                    | 이미지·임베딩 기본 모델           | `gpt-image-2.5-flare` / `text-embedding-3-small` |
|                      | `OPENAI_MOCK_MODE`                                                  | API 모킹 모드 (`true`/`false`) | 로컬 테스트 시 `true` 권장                         |
| **NVIDIA**     | `NVIDIA_API_KEY`, `NVIDIA_BASE_URL`                               | NVIDIA NIM 키 및 엔드포인트        | `https://integrate.api.nvidia.com/v1`              |
|                      | `NVIDIA_DEFAULT_MODEL`, `NVIDIA_VISION_MODEL`                     | 텍스트·비전 기본 모델             | `z-ai/glm-5.3-flash` / `qwen3-v1-32b`            |
|                      | `NVIDIA_IMAGE_MODEL`, `NVIDIA_EMBEDDING_MODEL`                    | 이미지·임베딩 기본 모델           | `Qwen-Image` / `nvidia/nemotron-3.5-embed-8b`    |
| **Custom**     | `CUSTOM_AI_API_KEY`, `CUSTOM_AI_BASE_URL`                         | Ollama/vLLM 등 호환 서버 설정      | `http://localhost:11434/v1`                        |
|                      | `CUSTOM_AI_STORY_MODEL`, `CUSTOM_AI_SCHEDULER_MODEL`              | 스토리북·스케줄러 기본 모델       | `solar-open-100b`                                  |
|                      | `CUSTOM_AI_IMAGE_MODEL`, `CUSTOM_AI_EMBEDDING_MODEL`              | 이미지·임베딩 기본 모델           | `Qwen-Image` / `qwen3-embedding-4b`              |
| **보안·DB**   | `DATABASE_URL`, `SERVICE_DB_DIR`                                  | 메인 DB 및 서비스별 DB 디렉터리    | `sqlite:///./app.db`                               |
|                      | `JWT_SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`                   | JWT 서명 비밀키 및 만료(분)        | 필수 / `60`                                        |
|                      | `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_EMAIL`               | 초기 관리자 자동 시딩 계정         | `ADMIN_PASSWORD` 필수                              |
| **포털·외부** | `REC_WEIGHT_CLICK`, `REC_WEIGHT_DURATION`                         | 추천 점수 가중치                   | 각 `0.5`                                           |
|                      | `WEATHER_DEFAULT_CITY`, `RSS_FEED_URL`, `RSS_NEWS_LIMIT`        | 날씨 기본 도시 및 뉴스 RSS         | `수원`, Google 뉴스, `5`                         |
|                      | `DART_API_KEY`, `DATA_GO_KR_API_KEY`, `EXTERNAL_DATA_MOCK_MODE` | 주식 정보 30초 체크 외부 API       | 선택 (`false`)                                     |

### 4.2 Frontend 환경변수 (`frontend/.env`)

```powershell
Copy-Item frontend\.env-example frontend\.env
```

- `VITE_API_BASE_URL=http://localhost:8000`
- `VITE_HEARTBEAT_INTERVAL_MS=15000`
- 주의: `OPENAI_API_KEY`나 `ADMIN_PASSWORD` 같은 시크릿은 절대 `frontend/.env`에 넣지 마세요.

---

## 5. 설치 및 실행 방법 (Windows PowerShell 기준)

### 5.1 Backend 가상환경 구축 및 실행

```powershell
# 가상환경 생성 및 패키지 설치
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# FastAPI 서버 실행 (http://localhost:8000)
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

- API Swagger 문서: `http://localhost:8000/docs`
- 헬스 체크: `GET http://localhost:8000/api/health`

### 5.2 Frontend 설치 및 실행

새 터미널을 열어 프론트엔드 개발 서버를 실행합니다.

```powershell
Set-Location frontend
npm install
npm run dev
```

- 웹 포털 접속 주소: `http://localhost:5173`

---

## 6. 기본 사용 흐름

1. **로그인 · 회원가입 (`/login`, `/register`)**: 비로그인 상태로 접속 시 `/login`으로 이동하며, 가입 후 로그인해 대시보드에 진입합니다.
2. **메인 대시보드 (`/`)**:
   - 상단 헤더의 **`Model 설정`** 버튼에서 공급자(OpenAI/NVIDIA/Custom)와 서비스별 모델 슬롯을 언제든 변경할 수 있습니다.
   - **오늘의 날씨**, **비서 챗봇**, **추천 서비스 (개인 Top 3 · 전체 인기 Top 3)**, **오늘의 뉴스 (RSS)**가 표시됩니다.
   - 하단 **전체 서비스**에서 **전체 / 그림 / 게임 / 주식 / 일상생활 / 기타** 카테고리 탭으로 원하는 서비스를 탐색하고 실행합니다.
3. **서비스 이용 (`/apps/:slug`)**:
   - 서비스 아이콘 클릭 시 클릭 수가 기록되고 상단에서 연결 시간이 집계됩니다.
   - **그림일기(`app-09`)**는 먼저 **`파일 탐색창`**(또는 **`폴더 탐색`**)으로 로컬 저장 폴더를 지정하고 사용자 암호를 입력한 뒤 일기를 작성·저장합니다. 일기마다 서로 다른 암호를 지정할 수 있으며, 입력한 암호와 일치하는 일기만 목록과 연관 일기에 표시됩니다.
4. **관리자 콘솔 (`/admin`)**: 관리자 계정 로그인 시 헤더의 **관리자 설정** 버튼으로 사용자 정보 수정·삭제 및 이메일/도메인 차단 정책을 관리할 수 있습니다.

---

## 7. 테스트 실행 방법

### 7.1 Backend 단위·통합 테스트 (`pytest`)

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -v

# 특정 서비스 테스트만 실행 (예: 그림일기)
..\.venv\Scripts\python.exe -m pytest tests/test_picture_diary.py -v
```

### 7.2 Web E2E 테스트 (`Playwright`)

```powershell
Set-Location e2e
npm install
npx playwright install chromium

# 전체 E2E 테스트 실행
npx playwright test

# 개별 서비스 스펙 단독 실행 (예: 그림일기)
npx playwright test tests/apps/picture-diary.spec.ts
```

---

## 8. 신규 서비스 추가 방법 (격리 개발 가이드)

새로운 서비스(`{slug}`)를 추가할 때 기존 포털 코어나 다른 서비스 코드를 수정하지 않고 독립적으로 확장할 수 있습니다.

1. **서비스·카테고리·모델 스펙 등록**:
   - `backend/app/db/seed.py`: `DEFAULT_SERVICES` 및 `SERVICE_CATEGORY_MAP`에 신규 서비스 메타데이터와 소속 카테고리(복수 지정 가능) 등록
   - `backend/app/core/service_model_specs.py`: `SERVICE_MODEL_SPECS`에 서비스별 모델 슬롯 등록
2. **Backend 구현**:
   - `backend/app/ai_modules/{slug}/` 폴더에 스키마·DB·핸들러 작성 (`app/core/openai_client.py` 사용)
   - `backend/app/ai_modules/registry.py`의 `SERVICE_HANDLERS["{slug}"]`에 등록
   - `backend/tests/test_{slug}.py` 단독 테스트 작성
3. **Frontend 구현**:
   - `frontend/src/ai_apps/{AppName}/index.jsx` 작성 및 아이콘 이미지(`frontend/public/service-icons/{slug}.*`) 추가
   - `frontend/src/ai_apps/registry.js` 및 `frontend/src/components/ServiceIconCard.jsx`의 `SERVICE_IMAGE_MAP`에 등록
4. **E2E 검증**:
   - `e2e/tests/apps/{slug}.spec.ts` 단독 스펙 및 전체 회귀 테스트 실행
