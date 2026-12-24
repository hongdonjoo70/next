통합 App Service 플랫폼 (App Portal)

다양한 생성형·실용 애플리케이션 서비스(OpenAI, NVIDIA NIM, 사용자 커스텀 OpenAI 호환 API 지원)를 단일 웹 포털에서 이용할 수 있는 **통합 App Service 웹 플랫폼**입니다.

회원가입 및 로그인을 완료한 사용자에게만 서비스를 개방하며, 서비스별 **클릭 수(이용 빈도)**와 **연결 시간(체류 시간)** 데이터를 수집·분석해 **나의 추천 Top 3(개인별)** 및 **전체 인기 Top 3(전체 사용자)** 서비스를 대시보드 상단에 제공합니다. 전체 서비스는 **그림 · 게임 · 주식 · 일상생활 · 역량강화 · Tools** 카테고리로 다중 분류되어 제공됩니다.

> 상세 아키텍처, DB ERD, REST API 및 설계 명세는 [DESIGN.md](./DESIGN.md)를 참고하세요.

---

## 대상 사용자 및 제공 서비스 (사용자 요구사항)

본 프로젝트는 아래 **4개 대상 사용자 그룹**의 요구사항을 중심으로 서비스를 구성·제공합니다.

| 대상 사용자 그룹                         | 요구사항 / 목적                                                                       | 제공 App                                                                                                                                                                                                          |
| :--------------------------------------- | :------------------------------------------------------------------------------------ | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **취업희망자 · 역량강화**         | 면접·진로 준비, 인지 역량 훈련 및 외국어 실전 회화 연습                              | 기술 면접 모의 코치 (`app-04`), CareerMate (`next-careermate`), 역량 게임 연습장 (`app-12`), 영어·프랑스어·일본어·스페인어 공부 (`app-11`, `app-13`, `app-14`, `app-15`), 독서 토론 (`app-10`) |
| **AI를 통한 편의가 필요한 사용자** | 일상 서류 정리, 일정 관리, 기록·감상·창작 및 여행·야외 활동 지원                   | 생활서류 비서 (`app-17`), 스케줄러 (`app-05`), 그림일기 (`app-09`), 그림해설 (`app-02`), 스토리북 (`app-01`), BuddyTrip (`next-buddytrip`), GreenWays (`next-greenways`)                            |
| **AI를 이용한 특별 서비스 사용자** | 문서·텍스트 일괄 포맷팅, 원격 서버 로그 필터링, 대용량 데이터 탐색 등 전문 도구 활용 | Formeter (`app-18`), SSH 터미널 (`app-19`), EDA Tool (`app-20`), PLANA (`app-16`)                                                                                                                         |
| **심심풀이 / 가벼운 여가 사용자**  | 부담 없이 즐길 수 있는 캐주얼 미니게임·취향 테스트·운세                             | 펭귄 랜드 (`next-penguin-land`), 초원의 개구리 (`app-08`), 오늘의 쉼표 (`app-06`), Pickit 취향 월드컵 (`next-pickit`)                                                                                     |

---

## 1. 제공 서비스 목록 및 카테고리 분류

전체 22개 서비스(`app-01` ~ `app-19`, `next-pickit`, `next-greenways`, `next-buddytrip`)와 대시보드 내 **비서 챗봇**이 등록되어 있습니다. 하나의 서비스는 성격에 따라 **여러 카테고리에 중복 포함**될 수 있습니다.

### 1.1 카테고리별 서비스 한눈에 보기

| :----------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **그림**     | 스토리북 (`app-01`), 그림해설 (`app-02`), 그림일기 (`app-09`)                                                                                                                               |
| **게임**     | 펭귄 랜드 (`next-penguin-land`), 초원의 개구리 (`app-08`), 역량 게임 연습장 (`app-12`), Pickit 취향 월드컵 (`next-pickit`)                                                                  |
| **주식**     | 주식 정보 30초 체크 (`app-03`)                                                                                                                                                                  |
| **일상생활** | 스케줄러 (`app-05`), 오늘의 쉼표 (`app-06`), 그림일기 (`app-09`), GreenWays 둘레길·자전거길 (`next-greenways`), BuddyTrip 반려동물 동반 여행 (`next-buddytrip`) |
| **역량강화** | 기술 면접 모의 코치 (`app-04`), 독서 토론 (`app-10`), 영어 공부 (`app-11`), 역량 게임 연습장 (`app-12`), 프랑스어 공부 (`app-13`), 일본어 공부 (`app-14`), 스페인어 공부 (`app-15`) |
| **Tools**    | 스케줄러 (`app-05`), PLANA (`app-16`), 생활서류 비서 (`app-17`), Formeter (`app-18`), SSH 터미널 (`app-19`)                                                                             |

### 1.2 개별 서비스 상세 내용

|        슬롯        | 서비스명                               | 카테고리       |          독립 DB          | 주요 기능                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| :----------------: | :------------------------------------- | :------------- | :------------------------: | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
|     `app-01`     | **스토리북 스튜디오**            | 그림, 기타     |     `story_tree.db`     | 초안과 지역·시간·참고 정보를 바탕으로 3단계 자동 스토리 확장, 트리/1:1 문장 비교 편집, 영문 프롬프트 번역 및 맞춤 삽화 이미지 생성·로컬 파일 저장 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
|     `app-02`     | **그림·명화 해설 도슨트**       | 그림           |             -             | 세계 명화 10선 갤러리 및 사용자 업로드 그림을 멀티모달 비전(Vision) 모델로 직접 관찰·분석하고 한국어 도슨트 해설로 보강 제공                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
|     `app-03`     | **주식 정보 30초 체크**          | 주식           |     `stock_check.db`     | 리딩방·커뮤니티 주식 정보 글에서 주장을 분리해 DART 공시·주가 데이터와 대조 검증하고 투자 판단 훈련 사례 제공                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
|     `app-04`     | **기술 면접 모의 코치**          | 기타           |   `interview_coach.db`   | 직무별 기술 면접 질문에 답변하면 채점표 기준으로 점수·빠진 핵심 포인트를 분석하고 심화 꼬리질문 생성                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
|     `app-05`     | **스마트 일정 스케줄러**         | 일상생활       |   `smart_scheduler.db`   | 자연어 일정 메모를 LLM으로 분석해 **목표 시각·진행 상태(시작전/진행 중/시작 예정/완료/지연/미완료 종료)·할일**을 자동 추출해 날짜별 스케줄러에 등록하며, 메모 수정 시 스케줄도 자동 업데이트                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
|     `app-06`     | **오늘의 쉼표**                  | 일상생활, 기타 |     `daily_pause.db`     | 별자리·사주 기반 오늘의 운세 및 가벼운 성향테스트로 일상 속 휴식 제공                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `next-penguin-land` | **펭귄 랜드**                          | 게임           |   `next_penguin_land.db`   | 얼음 동굴 속 황금 알을 깨뜨리지 않고 둥지(`GOAL`)까지 옮기는 8스테이지 HD 레트로 퍼즐 액션 게임. HiDPI 캔버스 렌더링, 우측 세로 스테이지 선택, **실패(Fail) 시 더 쉬운 스테이지 / 빠른 클리어 시 더 복잡한 스테이지**를 제안하는 AI 맞춤 스테이지 생성 지원 (폴백 포함)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
|     `app-08`     | **초원의 개구리**                | 게임           |     `aqua_quest.db`     | 20×20 이상 초원 맵에서 개구리가 물길과 3초 유지 임시 물 흔적(최대 10칸 이동 제한)을 활용해 고속 순찰 코브라를 피해 제한시간 내 모든 먹이를 사냥하는 게임. 오프라인 11개 난이도 프리셋 및 AI 다음 스테이지 생성(적 수·장애물 수/크기·먹이 수·Comment 커스터마이징) 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
|     `app-09`     | **그림일기**                     | 그림, 일상생활 | 없음 (접속자 PC 로컬 전용) | 오늘 날짜·실시간 날씨 자동 입력, **메인 화면 데이터 폴더의 `diary/` 하위 폴더**에 브라우저가 직접 저장(폴더 미설정 시 저장 차단, 서버는 임베딩·그림 생성만 담당). **일기별 개별 사용자 암호**(SHA-256 해시 대칭키 + HMAC-SHA256, 브라우저에서 암·복호화)로 `diary/YYYY/MM/*.diary.enc` 암호화 저장 및 **동일 암호 일기만 열람·연관 검색 격리**. 문단별 임베딩 벡터 평문 저장(`*.embeddings.json`)과 작성 중 실시간 코사인 유사도 연관 일기 추천, 저장 시 그림 동시 생성, 오늘 일기 자동 수정 모드, 연관/저장 일기 클릭 시 전용 풀스크린 뷰어, `Test 일기 작성`(5건 시드) 지원                                                                                                                                                                                                                                                                             |
|     `app-10`     | **독서 토론**                    | 일상생활, 기타 | 없음 (접속자 PC 로컬 전용) | **호스트 서버 미저장 · 접속자 PC 로컬 전용**(메인 화면에서 설정한 내 PC 데이터 폴더의 `bookclub/` 하위 폴더에 `book_meta.json`, `chapters/*.txt`, 토론 내역·임베딩 `discussions.json`을 직접 읽기/쓰기). 도서명만 입력 시 AI 지식 기반 토론, `.txt` 업로드 시 파일명 자동 제목 등록 및 순수 Python 파서로 **① 목차(Contents) → ② 본문 챕터 기호(Chapter I./CHAPTER II./제N장/Part 등) → ③ 30KB 이하 문단 단위** 3단계 자동 분리(목차·서문·삽화목록·Gutenberg 라이선스 제외). 챗봇이 4대 토론 관점을 한 번에 1가지씩 대화형으로 질문 후 추가 토론 여부 확인·자동 완료 처리. **스포일러 방지**, 이전 챕터 요약 + 필요 시 내 PC 로컬 원문 발췌 참조로 토큰 절약, **영어 기본 토론**(한국어 자동 영문 번역 전달 + `한국어 번역` 버튼) 및 **동일 도서 내 다른 챕터 토론 임베딩 기억 참조** 지원                                         |
|     `app-11`     | **영어 공부**                    | 역량강화       |    `english_study.db`    | 공항·버스정류장·택시정류장·길 물어보기·관광지·식당·술집·호텔·버스·택시·비행기·놀이동산·영화관·체육관·공원·마트·백화점·병원·약국·렌트카·부동산·사용자 지정 등 **22개 장소**와 각 장소별 **기본 6개 상황(모든 장소 이성친구 데이트 상황 포함, 3열 그리드·마우스 오버 시 상세 설명) + AI 추가 상황 선정 + 사용자 직접 상황 입력** 지원. 대화 시작 시 상단에 **장소·상황 맞춤 장면 그림 배너**(기본 21개 장소 전용 일러스트 + **사용자 지정 장소는 AI 이미지 모델로 자동 생성**, 그림일기와 동일한 기본 이미지 모델) 표시, **대화 중 특별 상황(매진·연속 좌석 없음·품절 등 돌발 변수) 실시간 추가·변경**, **1.5배 확대 대화 글자**, **교정·추천 표현 아이콘 클릭 토글**, **교정·더 자연스러운 표현 자동 저장 및 첫 화면 `복습하기`(최근 7일 랜덤 플래시카드 복습)** 지원(텍스트 기본 모델은 독서 토론과 동일) |
|     `app-12`     | **역량 게임 연습장**             | 게임, 역량강화 |     `brain_check.db`     | 기억 짝 찾기·규칙 찾기·색 글자 집중·도형 회전·원판 옮기기·숫자 순서 기억 6가지 게임으로 작업기억·추론·주의력·공간지각·계획·기억폭을 연습하고 AI 해설을 제공                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
|     `app-13`     | **프랑스어 공부**                | 역량강화       |    `french_study.db`    | 영어 공부와 동일한 22개 장소·상황·장면 그림과 실전 프랑스어 회화 연습·교정·복습 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
|     `app-14`     | **일본어 공부**                  | 역량강화       |   `japanese_study.db`   | 영어 공부와 동일한 22개 장소·상황·장면 그림과 실전 일본어 회화 연습·교정·복습 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
|     `app-15`     | **스페인어 공부**                | 역량강화       |    `spanish_study.db`    | 영어 공부와 동일한 22개 장소·상황·장면 그림과 실전 스페인어 회화 연습·교정·복습 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
|     `app-16`     | **PLANA**                        | Tools          |        `plana.db`        | 회사 업무 기획서 작성·현황 분석·추진 일정·담당자 관리와 AI Tutor·PDF/Word 내보내기 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
|     `app-17`     | **생활서류 비서**                | Tools          | `life_doc/user_{id}.db` | 고지서·안내문 PDF/텍스트 분석으로 기한·금액·필요서류·할 일 체크리스트·D-Day 및 서류 챗봇 제공                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
|     `app-18`     | **Formeter**                     | Tools          |      `formeter.db`      | 수정 전·후 예시로 AI 변환 프롬프트를 생성하고 텍스트 파일을 AI 모델로 일괄 변환·다운로드                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
|     `app-19`     | **SSH 터미널**                   | Tools          |    `ssh_terminal.db`    | 외부 서버 SSH 터미널 접속, IP·ID·비밀번호 기반 AI 자동 접속 스크립트 생성, Logging Enable 시 원격 수신 데이터 실시간 필터링(일치 항목만 화면 표시·나머지는 별도 로그 파일 저장) 지원                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
|  `next-pickit`  | **Pickit 취향 월드컵**           | 게임           |     `next_pickit.db`     | 음식·영화·책·여행 32강 이상형 월드컵으로 내 취향을 분석하고 결과 기록과 이미지를 저장 (비AI, API 비용 없음)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `next-greenways` | **GreenWays 둘레길·자전거길**   | 일상생활       |   `next_greenways.db`   | 전국 코리아둘레길과 자전거길을 지도·사진·날씨로 조회하고, 내 주변 길 찾기·국토종주 목표 관리·완주 기록 저장 지원 (비AI, 공공데이터 키 없이도 예시 둘레길 + 전국 자전거길 CSV로 동작)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `next-buddytrip` | **BuddyTrip 반려동물 동반 여행** | 일상생활       |   `next_buddytrip.db`   | 반려동물 동반 관광지·식당·숙소와 날씨를 조회하고, 여행 코스·준비물·방문 기록을 저장 (비AI, 키가 없으면 예시 장소로 동작)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
|      대시보드      | **비서 챗봇**                    | 포털 공통      |     `user_cache.db`     | 로그인 시 오늘의 날씨·주요 뉴스 브리핑과 자유 대화 제공, 서비스 화면 이용 후 메인 대시보드 복귀 시 당일 대화 내역 유지(날짜 변경 시 자동 초기화)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

### 1.3 서비스별 상세 README 문서 (`documents/`)

각 서비스의 **개요 · 구조 · 필요한 env 및 기타 설정 · 주요 구현내용 · 실행 방법 및 주의할 점**은 아래 개별 문서에서 확인할 수 있습니다.

- `app-01` [스토리북 스튜디오_Readme.md](<./documents/스토리북%20스튜디오_Readme.md>)
- `app-02` [그림·명화 해설 도슨트_Readme.md](<./documents/그림·명화%20해설%20도슨트_Readme.md>)
- `app-03` [주식 정보 30초 체크_Readme.md](<./documents/주식%20정보%2030초%20체크_Readme.md>)
- `app-04` [기술 면접 모의 코치_Readme.md](<./documents/기술%20면접%20모의%20코치_Readme.md>)
- `app-05` [스마트 일정 스케줄러_Readme.md](<./documents/스마트%20일정%20스케줄러_Readme.md>)
- `app-06` [오늘의 쉼표_Readme.md](<./documents/오늘의%20쉼표_Readme.md>)
- `next-penguin-land` [펭귄 랜드_Readme.md](<./documents/펭귄%20랜드_Readme.md>)
- `app-08` [초원의 개구리_Readme.md](<./documents/초원의%20개구리_Readme.md>)
- `app-09` [그림일기_Readme.md](./documents/그림일기_Readme.md)
- `app-10` [독서 토론_Readme.md](<./documents/독서%20토론_Readme.md>)
- `app-11` [영어 공부_Readme.md](<./documents/영어%20공부_Readme.md>)
- `app-12` [역량 게임 연습장_Readme.md](<./documents/역량%20게임%20연습장_Readme.md>)
- `app-13` [프랑스어 공부_Readme.md](<./documents/프랑스어%20공부_Readme.md>)
- `app-14` [일본어 공부_Readme.md](<./documents/일본어%20공부_Readme.md>)
- `app-15` [스페인어 공부_Readme.md](<./documents/스페인어%20공부_Readme.md>)
- `app-16` [PLANA_Readme.md](./documents/PLANA_Readme.md)
- `app-17` [생활서류 비서_Readme.md](<./documents/생활서류%20비서_Readme.md>)
- `app-18` [Formeter_Readme.md](./documents/Formeter_Readme.md)
- `app-19` [SSH 터미널_Readme.md](<./documents/SSH%20터미널_Readme.md>)
- `next-pickit` [README_PICKIT.md](./README_PICKIT.md)
- `next-greenways` [GreenWays_Readme.md](./documents/GreenWays_Readme.md)
- `next-buddytrip` [README_BUDDYTRIP.md](./README_BUDDYTRIP.md)
- `대시보드` [비서 챗봇_Readme.md](<./documents/비서%20챗봇_Readme.md>)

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

- **Backend**: Python 3.12+, FastAPI, SQLAlchemy, **SQLite (로컬·테스트) / Neon PostgreSQL (Render 배포, `psycopg`)**, PyJWT, bcrypt, OpenAI Python SDK
- **Frontend**: React 18, Vite, Tailwind CSS, React Router, Axios, Lucide React
- **Deploy / Cloud DB**: Render (Web Service) + **Neon (Serverless PostgreSQL)**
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
│   │   ├── ai_modules/              # 21개 독립 서비스 패키지 및 registry.py
│   │   │   ├── story_tree/          # app-01 스토리북
│   │   │   ├── art_docent/          # app-02 그림해설
│   │   │   ├── stock_check/         # app-03 주식 정보 30초 체크
│   │   │   ├── interview_coach/     # app-04 기술 면접 모의 코치
│   │   │   ├── smart_scheduler/     # app-05 스케줄러
│   │   │   ├── daily_pause/         # app-06 오늘의 쉼표
│   │   │   ├── aqua_quest/          # app-08 초원의 개구리
│   │   │   ├── penguin_land/        # next-penguin-land 펭귄 랜드
│   │   │   ├── picture_diary/       # app-09 그림일기 (임베딩·그림 생성, 저장은 브라우저)
│   │   │   ├── reading_club/        # app-10 독서 토론 (목차/챕터/30KB 분리·접속자 PC 로컬 전용)
│   │   │   ├── english_study/       # app-11 영어 공부
│   │   │   ├── brain_check/         # app-12 역량 게임 연습장
│   │   │   ├── french_study/        # app-13 프랑스어 공부
│   │   │   ├── japanese_study/      # app-14 일본어 공부
│   │   │   ├── spanish_study/       # app-15 스페인어 공부
│   │   │   ├── plana/               # app-16 PLANA
│   │   │   ├── life_doc/            # app-17 생활서류 비서
│   │   │   ├── formeter/            # app-18 Formeter
│   │   │   ├── ssh_terminal/        # app-19 SSH 터미널
│   │   │   ├── next_pickit/         # next-pickit Pickit 취향 월드컵
│   │   │   ├── next_greenways/      # next-greenways GreenWays 둘레길·자전거길
│   │   │   └── next_buddytrip/      # next-buddytrip BuddyTrip 반려동물 여행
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
│       ├── ai_apps/                 # 21개 독립 서비스 React UI 및 registry.js
│       │   ├── StoryTreeApp/        # app-01 스토리북
│       │   ├── ArtDocentApp/        # app-02 그림해설
│       │   ├── StockCheckApp/       # app-03 주식 정보 30초 체크
│       │   ├── InterviewCoachApp/   # app-04 기술 면접 모의 코치
│       │   ├── SmartSchedulerApp/   # app-05 스케줄러
│       │   ├── DailyPauseApp/       # app-06 오늘의 쉼표
│       │   ├── AquaQuestApp/        # app-08 초원의 개구리
│       │   ├── PenguinLandApp/      # next-penguin-land 펭귄 랜드
│       │   ├── PictureDiaryApp/     # app-09 그림일기
│       │   ├── ReadingClubApp/      # app-10 독서 토론
│       │   ├── EnglishStudyApp/     # app-11 영어 공부
│       │   ├── BrainCheckApp/       # app-12 역량 게임 연습장
│       │   ├── FrenchStudyApp/      # app-13 프랑스어 공부
│       │   ├── JapaneseStudyApp/    # app-14 일본어 공부
│       │   ├── SpanishStudyApp/     # app-15 스페인어 공부
│       │   ├── PlanaApp/            # app-16 PLANA
│       │   ├── LifeDocApp/          # app-17 생활서류 비서
│       │   ├── FormeterApp/         # app-18 Formeter
│       │   ├── SshTerminalApp/      # app-19 SSH 터미널
│       │   ├── PickitApp/           # next-pickit Pickit 취향 월드컵
│       │   ├── GreenWaysApp/        # next-greenways GreenWays 둘레길·자전거길
│       │   └── BuddyTripApp/        # next-buddytrip 반려동물 동반 여행
│       └── pages/                   # LoginPage, RegisterPage, DashboardPage, AdminPage, AppWorkspacePage
└── e2e/
    ├── package.json
    ├── playwright.config.ts         # Backend + Frontend 자동 기동 및 테스트 DB 격리
    ├── fixtures/                    # auth.fixture.ts (.env 참조 및 DB 초기화)
    └── tests/                       # 코어 스펙 및 tests/apps/*.spec.ts 서비스 단독 스펙
```

---

## 4. 사전 준비 및 환경변수 설정

### 4.1 등록해야 하는 API Key 및 필수 시크릿 한눈에 보기 (`backend/.env`)

모든 API Key와 시크릿은 **`backend/.env`에만 등록**합니다(`frontend/.env` 및 Git 저장소에는 절대 넣지 마세요).

| 구분                  | 환경변수명              |   필수 여부   | 사용 서비스                                                    | 발급처 / 주의사항                                                                                                                                                  |
| :-------------------- | :---------------------- | :------------: | :------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **AI 공급자**   | `OPENAI_API_KEY`      | **필수** | 전체 AI 서비스 (`app-01`~`app-19`), 비서 챗봇              | [OpenAI Platform](https://platform.openai.com/) · 플레이스홀더 그대로 두면 서버 기동 차단                                                                          |
| **AI 공급자**   | `NVIDIA_API_KEY`      |      선택      | `Model 설정`에서 NVIDIA 공급자 선택 시                       | [NVIDIA Build (NIM)](https://build.nvidia.com/) · 텍스트·VLM·GenAI 이미지·임베딩 공용                                                                           |
| **AI 공급자**   | `CUSTOM_AI_API_KEY`   |      선택      | `Model 설정`에서 Custom 공급자 선택 시                       | Ollama·vLLM·OpenRouter 등 OpenAI 호환 서버 인증 키 (`CUSTOM_AI_BASE_URL`과 함께 설정)                                                                          |
| **외부 데이터** | `DART_API_KEY`        |      선택      | 주식 정보 30초 체크 (`app-03`)                               | [금융감독원 OpenDART](https://opendart.fss.or.kr/) · 미설정 시 공시 대조 부분 결과, 훈련 신규 사례 미생성                                                          |
| **외부 데이터** | `DATA_GO_KR_API_KEY`  |      선택      | 주식 정보 30초 체크 (`app-03`)                               | [공공데이터포털](https://www.data.go.kr/) (금융위원회 주식시세정보) · 미설정 시 시세 대조 불가                                                                     |
| **외부 데이터** | `PUBLIC_DATA_API_KEY` |      선택      | GreenWays (`next-greenways`), BuddyTrip (`next-buddytrip`) | [공공데이터포털](https://www.data.go.kr/) (두루누비·관광정보·관광사진·반려동물 동반여행·기상청 단기예보) · 미설정 시 예시 데이터로 동작                        |
| **지도·장소**  | `KAKAO_REST_API_KEY`  |      선택      | 스케줄러 (`app-05`)                                          | [카카오 디벨로퍼스](https://developers.kakao.com/console/app) REST API 키 · 예약 매장 전화번호·주소 자동 조회 (**[제품 설정 > 카카오맵 > 활성화 ON]** 필수) |
| **포털 보안**   | `JWT_SECRET_KEY`      | **필수** | 포털 전체 인증                                                 | 임의의 64자 이상 랜덤 비밀 문자열 · 플레이스홀더 불가                                                                                                             |
| **관리자 계정** | `ADMIN_PASSWORD`      | **필수** | 관리자 콘솔 (`/admin`)                                       | 초기 관리자(`ADMIN_USERNAME`) 자동 시딩 비밀번호 · 플레이스홀더 불가                                                                                            |
| 구분                  | 환경변수명              |   필수 여부   | 사용 서비스                                                    | 발급처 / 주의사항                                                                                                                                                  |

> **API Key가 필요 없는 기능**:
>
> - **로컬 TTS (Kokoro)**: `독서 토론(app-10)`, `영어·프랑스어·일본어·스페인어 공부(app-11/13/14/15)`는 API Key 없이 루트의 `download_kokoro.bat`으로 모델 파일 2개만 내려받으면 됩니다.
> - **날씨 · 뉴스 RSS · 네이버 지도/플레이스 링크**: 별도 API Key 없이 동작합니다.
> - **비용 없는 로컬 테스트**: `OPENAI_MOCK_MODE=true`, `EXTERNAL_DATA_MOCK_MODE=true`로 설정하면 외부 API Key를 소비하지 않고 모의 응답으로 테스트할 수 있습니다.

### 4.2 Backend 전체 환경변수 상세 (`backend/.env`)

`backend/.env-example`을 복사해 `backend/.env`를 생성한 뒤 실제 값을 입력합니다.

```powershell
Copy-Item backend\.env-example backend\.env
```

> **중요**: `OPENAI_API_KEY`, `JWT_SECRET_KEY`, `ADMIN_PASSWORD`는 `config.py`에 기본값이 없으며, 비어 있거나 `.env-example`의 예시 문자열(`change-this-...`, `sk-your-openai-api-key-here`)이 그대로 남아 있으면 서버가 기동되지 않습니다.

| 구분                 | 변수명                                                                | 설명                                 | 기본값 / 비고                                        |
| :------------------- | :-------------------------------------------------------------------- | :----------------------------------- | :--------------------------------------------------- |
| **OpenAI**     | `OPENAI_API_KEY`                                                    | OpenAI API 키                        | 필수 (플레이스홀더 불가)                             |
|                      | `OPENAI_DEFAULT_MODEL`, `OPENAI_MODELS`                           | 기본 모델 및 선택 목록               | `gpt-6-luna` / `gpt-6-luna,gpt-6.1-terra`        |
|                      | `OPENAI_IMAGE_MODEL`, `OPENAI_EMBEDDING_MODEL`                    | 이미지·임베딩 기본 모델             | `gpt-image-2.5-flare` / `text-embedding-3-small` |
|                      | `OPENAI_MOCK_MODE`                                                  | API 모킹 모드 (`true`/`false`)   | 로컬 테스트 시 `true` 권장                         |
| **NVIDIA**     | `NVIDIA_API_KEY`, `NVIDIA_BASE_URL`                               | NVIDIA NIM 키 및 엔드포인트          | `https://integrate.api.nvidia.com/v1`              |
|                      | `NVIDIA_DEFAULT_MODEL`, `NVIDIA_VISION_MODEL`                     | 텍스트·비전 기본 모델               | `z-ai/glm-5.3-flash` / `qwen3-v1-32b`            |
|                      | `NVIDIA_IMAGE_MODEL`, `NVIDIA_EMBEDDING_MODEL`                    | 이미지·임베딩 기본 모델             | `Qwen-Image` / `nvidia/nemotron-3.5-embed-8b`    |
| **Custom**     | `CUSTOM_AI_API_KEY`, `CUSTOM_AI_BASE_URL`                         | Ollama/vLLM 등 호환 서버 설정        | `http://localhost:11434/v1`                        |
|                      | `CUSTOM_AI_STORY_MODEL`, `CUSTOM_AI_SCHEDULER_MODEL`              | 스토리북·스케줄러 기본 모델         | `solar-open-100b`                                  |
|                      | `CUSTOM_AI_IMAGE_MODEL`, `CUSTOM_AI_EMBEDDING_MODEL`              | 이미지·임베딩 기본 모델             | `Qwen-Image` / `qwen3-embedding-4b`              |
| **보안·DB**   | `DATABASE_URL`, `SERVICE_DB_DIR`                                  | 메인 DB 및 서비스별 DB 디렉터리      | 로컬 `sqlite:///./app.db` · Render 배포 **Neon PostgreSQL** (`postgresql://...?sslmode=require`, `psycopg` 자동 정규화 · `pool_pre_ping=True`) |
|                      | `JWT_SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`                   | JWT 서명 비밀키 및 만료(분)          | 필수 / `60`                                        |
|                      | `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_EMAIL`               | 초기 관리자 자동 시딩 계정           | `ADMIN_PASSWORD` 필수                              |
| **포털·외부** | `REC_WEIGHT_CLICK`, `REC_WEIGHT_DURATION`                         | 추천 점수 가중치                     | 각 `0.5`                                           |
|                      | `WEATHER_DEFAULT_CITY`, `RSS_FEED_URL`, `RSS_NEWS_LIMIT`        | 날씨 기본 도시 및 뉴스 RSS           | `수원`, Google 뉴스, `5`                         |
|                      | `DART_API_KEY`, `DATA_GO_KR_API_KEY`, `EXTERNAL_DATA_MOCK_MODE` | 주식 정보 30초 체크 외부 API         | 선택 (`false`)                                     |
|                      | `KAKAO_REST_API_KEY`                                                | 스케줄러 매장 전화번호·주소 조회    | 선택 (카카오맵 활성화 필요)                          |
|                      | `PUBLIC_DATA_API_KEY`                                               | GreenWays·BuddyTrip 공공데이터 조회 | 선택 (미설정 시 예시 데이터)                         |

> **Local vs Render 배포 DB 사용 비교 (`DATABASE_URL` 기준 자동 분기)**:
> - **로컬 개발 · 테스트(`pytest` / E2E)**는 `backend/.env`의 `sqlite:///./app.db`로 **SQLite (`NullPool`)**를 사용합니다.
> - **Render 배포**에서는 Render 대시보드 `Environment`에 **Neon PostgreSQL** `DATABASE_URL`을 등록하면, 아래 **메인 DB + 개별 앱 8종**이 별도 환경변수 추가 없이 자동으로 Neon을 사용합니다. (`postgres://` / `postgresql://` → `postgresql+psycopg://` 정규화, `pool_pre_ping=True`, `pool_size=10`, `max_overflow=20`)
>
> | 구분 | 대상 서비스 / 데이터 | Local (개발·테스트) | Render 배포 |
> | :--- | :--- | :--- | :--- |
> | **메인 DB** | 회원가입·로그인(`users`), 차단 이메일, AI 모델 설정, 이용·추천 기록(`service_usage_logs`), 비서 챗봇 이력 | SQLite (`app.db`, `NullPool`) | **Neon PostgreSQL** (영구 유지) |
> | **개별 앱 (Neon 자동 전환, 7종)** | `app-05` 스케줄러(`schedule_memos`), `app-11`·`13`·`14`·`15` 어학공부 4종(`english/french/japanese/spanish_review_notes`), `app-19` SSH 터미널(`ssh_terminal_profiles`), `app-08` 초원의 개구리 | SQLite (`service_dbs/*.db`) | **Neon PostgreSQL** (영구 유지 · 언어별 개별 테이블 격리) |
> | **개별 앱 (SQLite 유지)** | 스토리북(`app-01`), 주식체크(`app-03`), 기술면접(`app-04`), 오늘의 쉼표(`app-06`), 역량게임(`app-12`), PLANA(`app-16`), 생활서류(`app-17`), Formeter(`app-18`), `next-pickit`/`greenways`/`careermate`/`buddytrip`/`penguin-land` 및 임시 캐시(`user_cache.db`) | SQLite (`service_dbs/*.db`) | SQLite (재배포 시 초기화) |
> | **사용자 PC 로컬 / 무상태** | 그림일기(`app-09`, `diary/`), 독서토론(`app-10`, `bookclub/`) / 그림해설(`app-02`), EDA Tool(`app-20`) | PC 로컬 폴더 / DB 미사용 | PC 로컬 폴더 / DB 미사용 (영향 없음) |

### 4.3 Frontend 환경변수 (`frontend/.env`)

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
   - **내 PC 데이터 폴더 설정** 카드에서 그림일기·독서 토론 데이터를 저장할 폴더를 선택합니다.
   - 상단 헤더의 **`Model 설정`** 버튼에서 공급자(OpenAI/NVIDIA/Custom)와 서비스별 모델 슬롯을 언제든 변경할 수 있습니다.
   - **오늘의 날씨**, **비서 챗봇**, **추천 서비스 (개인 Top 3 · 전체 인기 Top 3)**, **오늘의 뉴스 (RSS)**가 표시됩니다.
   - 하단 **전체 서비스**에서 **전체 / 그림 / 게임 / 주식 / 일상생활 / 기타** 카테고리 탭으로 원하는 서비스를 탐색하고 실행합니다.
3. **서비스 이용 (`/apps/:slug`)**:
   - 서비스 아이콘 클릭 시 클릭 수가 기록되고 상단에서 연결 시간이 집계됩니다.
   - **그림일기(`app-09`)**와 **독서 토론(`app-10`)**은 메인 화면의 **`내 PC 데이터 폴더 설정`**에서 고른 폴더 아래 `diary/`, `bookclub/` 하위 폴더에 저장합니다(Chrome·Edge 필요, 폴더는 한 번만 지정하고 브라우저 재시작 후에는 `접근 권한 허용`만 누르면 됩니다).
   - **그림일기(`app-09`)**는 사용자 암호를 입력한 뒤 일기를 작성·저장합니다. 일기마다 서로 다른 암호를 지정할 수 있으며, 입력한 암호와 일치하는 일기만 목록과 연관 일기에 표시됩니다.
4. **관리자 콘솔 (`/admin`)**: 관리자 계정 로그인 시 헤더의 **관리자 설정** 버튼으로 사용자 정보 수정·삭제 및 이메일/도메인 차단 정책을 관리할 수 있습니다.

---

## 7. 테스트 실행 방법 및 의존성 분리

배포용 패키지와 테스트용 패키지를 분리해 운영 배포 이미지에 `pytest-cov` 등이 포함되지 않도록 관리합니다.

- **배포용**: `backend/requirements.txt` (`pytest`, `pytest-asyncio`, `pytest-cov` 제외)
- **테스트용**: `backend/requirements-test.txt` (`-r requirements.txt` + `pytest`, `pytest-asyncio`, `pytest-cov`)

```powershell
# 테스트용 패키지 설치 (최초 1회)
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-test.txt
```

### 7.1 실행 스크립트 (`OPENAI_MOCK_MODE=true` 강제)

```powershell
# 1) Backend 단위·통합 테스트 (pytest)
.\run_pytest.bat
.\run_pytest.bat tests\test_eda_tool.py -v

# 2) Backend 테스트 + 라인 커버리지 측정 (backend\htmlcov\index.html 생성)
.\run_pytest_cov.bat
.\run_pytest_cov.bat tests\test_eda_tool.py

# 3) Web E2E 테스트 (Playwright, 기본 포트 8123 / 5273)
.\run_e2e.bat
.\run_e2e.bat tests/main-dashboard.spec.ts
```

### 7.2 서비스별 필수 요구사항 · API Key · 환경변수 총정리 (24개 App)

> 공통 AI 공급자 키는 **사용하는 공급자 1개 이상**만 `backend/.env`에 설정하면 됩니다 (`OPENAI_API_KEY` / `NVIDIA_API_KEY` / `CUSTOM_AI_API_KEY`).
> 테스트 시에는 `OPENAI_MOCK_MODE=true`, `EXTERNAL_DATA_MOCK_MODE=true`를 사용하여 외부 API Key가 소비되지 않습니다.
> 모든 서비스는 AI 모델 호출 실패 시 상단 전역 알림(`AiErrorAlert`, `role="alert"`)으로 **실패한 서비스 슬롯 · HTTP 상태 코드 · 상세 원인**을 즉시 표시합니다.

|        슬롯        | 서비스명                     | 필수 AI API Key / 슬롯                                   | 추가 API Key / 외부 설정                                   | 추가 패키지 / 로컬 요구사항                                              |
| :-----------------: | :--------------------------- | :------------------------------------------------------- | :--------------------------------------------------------- | :----------------------------------------------------------------------- |
|     `app-01`     | 스토리북                     | 텍스트 + 이미지 (`OPENAI_STORY_MODEL` 등)              | -                                                          | -                                                                        |
|     `app-02`     | 그림해설                     | 비전(`VISION`) + 텍스트 (`OPENAI_DOCENT_TEXT_MODEL`) | -                                                          | 명화 10선 정적 이미지 (`frontend/public/artworks`)                     |
|     `app-03`     | 주식 정보 30초 체크          | 텍스트 (`OPENAI_STOCK_MODEL`)                          | `DART_API_KEY`, `DATA_GO_KR_API_KEY` (선택, Mock 가능) | `EXTERNAL_DATA_MOCK_MODE=true` 테스트 가능                             |
|     `app-04`     | 기술 면접 모의 코치          | 텍스트 (`OPENAI_INTERVIEW_MODEL`)                      | -                                                          | -                                                                        |
|     `app-05`     | 스케줄러                     | 텍스트 (`OPENAI_SCHEDULER_MODEL`)                      | `KAKAO_REST_API_KEY` (선택, 매장 전화·지도 조회)        | 카카오 디벨로퍼스 `[카카오맵/로컬]` 활성화                             |
|     `app-06`     | 오늘의 쉼표                  | 텍스트 (`OPENAI_DEFAULT_MODEL`)                        | -                                                          | -                                                                        |
| `next-penguin-land` | 펭귄 랜드                     | 텍스트 (AI 맞춤 스테이지 생성, 폴백 가능)                | -                                                          | 8스테이지 기본 맵은 오프라인 동작                                        |
|     `app-08`     | 초원의 개구리                | 텍스트 (`OPENAI_GAME_MODEL`)                           | -                                                          | 프리셋 11개는 오프라인 동작                                              |
|     `app-09`     | 그림일기                     | 임베딩(`EMBEDDING`) + 이미지(`IMAGE`)                | -                                                          | **로컬 폴더 설정 필수** (`diary/` 하위 암호화 저장, Chrome/Edge) |
|     `app-10`     | 독서 토론                    | 텍스트 + 임베딩(`EMBEDDING`)                           | -                                                          | **로컬 폴더 설정 필수** (`bookclub/`), Kokoro TTS 모델(선택)     |
|     `app-11`     | 영어 공부                    | 텍스트 + 이미지(커스텀 장소)                             | -                                                          | Kokoro TTS 모델(선택, 미설치 시 브라우저 TTS)                            |
|     `app-12`     | 역량 게임 연습장             | 텍스트 (`OPENAI_GAME_MODEL`)                           | -                                                          | -                                                                        |
|     `app-13`     | 프랑스어 공부                | 텍스트 + 이미지(커스텀 장소)                             | -                                                          | Kokoro TTS 모델(선택)                                                    |
|     `app-14`     | 일본어 공부                  | 텍스트 + 이미지(커스텀 장소)                             | -                                                          | Kokoro TTS(`fugashi`, `unidic-lite`, `jaconv`)                     |
|     `app-15`     | 스페인어 공부                | 텍스트 + 이미지(커스텀 장소)                             | -                                                          | Kokoro TTS 모델(선택)                                                    |
|     `app-16`     | PLANA                        | 텍스트 (`OPENAI_DEFAULT_MODEL`)                        | -                                                          | 전용 REST Router (`plana/router.py`)                                   |
|     `app-17`     | 생활서류 비서                | 텍스트 (`OPENAI_DEFAULT_MODEL`)                        | -                                                          | `pypdf` (PDF 텍스트 추출), 전용 Router (`life_doc/router.py`)        |
|     `app-18`     | Formeter                     | 텍스트 (`OPENAI_DEFAULT_MODEL`)                        | -                                                          | -                                                                        |
|     `app-19`     | SSH 터미널                   | 텍스트 (AI 로그 필터 생성 시)                            | 외부 SSH 접속 정보(호스트·계정·비밀번호)                 | `paramiko`, **로컬 폴더(`sshlog/`)** 1MB 분할 저장             |
|     `app-20`     | EDA Tool                     | 텍스트 (Time 감지 · AI Python 검색 · AI CSV 분리)      | -                                                          | `openpyxl` (Excel `.xlsx` 지원)                                      |
|   `next-pickit`   | Pickit 취향 월드컵           | 없음 (비AI)                                              | -                                                          | API 비용 없음                                                            |
| `next-greenways` | GreenWays 둘레길·자전거길   | 없음 (비AI)                                              | `GREENWAYS_DATA_KEY` (선택)                              | 미설정 시 예시 데이터로 동작                                             |
| `next-careermate` | CareerMate 직업 흥미 검사    | 없음 (비AI)                                              | -                                                          | API 비용 없음                                                            |
| `next-buddytrip` | BuddyTrip 반려동물 동반 여행 | 없음 (비AI)                                              | `BUDDYTRIP_DATA_KEY` 또는 `GREENWAYS_DATA_KEY` (선택)  | 미설정 시 예시 데이터로 동작                                             |
|      대시보드      | 비서 챗봇                    | 텍스트 (`OPENAI_ASSISTANT_MODEL`)                      | `WEATHER_DEFAULT_CITY`, `RSS_FEED_URL` (선택)          | -                                                                        |

### 7.3 수동 테스트 명령어 (참고)

```powershell
# Backend
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -v

# Web E2E
Set-Location e2e
npm install
npx playwright install chromium
npx playwright test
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

---

## 9. 상세 문서 (분리 파일 안내)

가독성과 로딩 속도를 위해 대용량 섹션은 documents/ 하위 문서로 분리했습니다.

| 섹션 | 문서 링크 | 주요 내용 |
| :--- | :--- | :--- |
| **9. 화면 와이어프레임 (UI 구성)** | [documents/README_WIREFRAMES.md](./documents/README_WIREFRAMES.md) | 공통 헤더·대시보드·워크스페이스 및 24개 서비스 화면 와이어프레임 |
| **10. UML 다이어그램** | [documents/README_UML.md](./documents/README_UML.md) | 시스템 아키텍처, 클래스/시퀀스/상태/ER 다이어그램 및 앱별 UML |
| **11. 테스트 케이스 현황 및 커버리지** | [documents/README_TEST_CASES.md](./documents/README_TEST_CASES.md) | `pytest` **1,167개** · Playwright E2E **148개** (총 **1,315개**) 및 커버리지 현황 (**94.06%**, PR #95 기준) |
