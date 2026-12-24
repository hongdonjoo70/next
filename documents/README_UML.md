> ← [메인 README.md로 돌아가기](../README.md)

## 10. UML 다이어그램 (시스템 · 메인 공통)

가독성과 로딩 속도를 위해 **시스템/메인 공통 흐름**은 이 문서에 두고, **개별 앱 UML**은 카테고리별 파일(documents/uml/)로 분리했습니다.

### 목차

#### 시스템 · 메인 공통 (현재 문서)
- [1. 전체 시스템 아키텍처 & Main 화면](#1-전체-시스템-아키텍처--main-화면)
- [2. Portal 공통 실행 흐름 / 상태 / DB 모델](#2-portal-공통-실행-흐름--상태--db-모델)

#### 개별 앱 UML (카테고리별 분리 파일)
| 카테고리 | 파일 | 포함 앱 |
| :--- | :--- | :--- |
| **그림** | [uml/그림.md](./uml/그림.md) | `app-01` 스토리북, `app-02` 그림해설, `app-09` 그림일기 |
| **게임** | [uml/게임.md](./uml/게임.md) | `next-penguin-land` 펭귄 랜드, `app-08` 초원의 개구리, `app-12` 역량 게임 연습장, `next-pickit` |
| **주식** | [uml/주식.md](./uml/주식.md) | `app-03` 주식 정보 30초 체크 |
| **일상생활** | [uml/일상생활.md](./uml/일상생활.md) | `app-05` 스케줄러, `app-06` 오늘의 쉼표, `next-greenways`, `next-buddytrip` |
| **역량강화** | [uml/역량강화.md](./uml/역량강화.md) | `app-04` 기술 면접 모의 코치, `app-10` 독서 토론, `app-11/13/14/15` 외국어 공부, `next-careermate` |
| **Tools** | [uml/Tools.md](./uml/Tools.md) | `app-16` PLANA, `app-17` 생활서류 비서, `app-18` Formeter, `app-19` SSH 터미널, `app-20` EDA Tool |

---

## 1. 전체 시스템 아키텍처 & Main 화면

### 1.1 전체 아키텍처 (`flowchart TB`)

```mermaid
flowchart TB
    subgraph Client["Frontend (React + Vite + Tailwind)"]
        App["App.jsx (BrowserRouter + AuthProvider + DataDirectoryProvider)"]
        Header["Header.jsx (NEXT 로고 · 폴더설정 · 위치설정 · AI모델설정 · 프로필)"]
        Login["LoginPage (/login)"]
        Register["RegisterPage (/register)"]
        Main["DashboardPage (/)<br/>RecommendBanner · Category Tabs · ServiceIconCard(24) · AssistantChatbot"]
        Workspace["AppWorkspacePage (/apps/:slug)<br/>ServiceErrorBoundary · UsageTracker · Lazy Mount"]
        Admin["AdminPage (/admin)"]
        AppReg["ai_apps/registry.js (APP_REGISTRY: 24 Lazy Chunks)"]

        App --> Login
        App --> Register
        App --> Main
        App --> Workspace
        App --> Admin
        Main --> Header
        Workspace --> Header
        Workspace --> AppReg
    end

    subgraph Backend["Backend (FastAPI - backend/app/main.py)"]
        Core["Core Routers: auth / admin / services / usage / ai_settings / assistant / news / weather"]
        AiApps["ai_apps.py (/api/ai-apps/{slug}/run)"]
        Dedicated["Dedicated Routers: plana/router.py · life_doc/router.py"]
        Reg["ai_modules/registry.py (SERVICE_HANDLERS: 24 handlers)"]
        AIWrap["core/openai_client.py (OpenAIClientWrapper)"]
        TTS["core/kokoro_tts.py (로컬 Kokoro TTS)"]
        DB["SQLite (app.db) + Per-Service DBs (backend/service_dbs/)"]
        SPA["SPA Fallback (frontend/dist)"]

        AiApps --> Reg
        Reg --> AIWrap
        Reg --> TTS
        Core --> DB
    end

    subgraph Ext["External APIs"]
        LLM["OpenAI / NVIDIA / Custom API"]
        Kakao["Kakao Local API"]
        Pub["공공데이터 API (관광/둘레길/자전거길)"]
        Dart["DART / 주가 API"]
        SSH["Remote SSH Server"]
    end

    Main -->|"HTTP /api/*"| Core
    AppReg -->|"POST /api/ai-apps/{slug}/run"| AiApps
    AppReg -->|"전용 REST"| Dedicated
    AIWrap --> LLM
    Reg --> Kakao
    Reg --> Pub
    Reg --> Dart
    Reg --> SSH
```

### 1.2 Main 화면 및 공통 라우팅 클래스 (`classDiagram`)

```mermaid
classDiagram
    class App {
        +AuthProvider
        +DataDirectoryProvider
        +BrowserRouter
    }
    class DashboardPage {
        +dashboard: personal_top3, global_top3, all_services, category_order
        +readinessMap: dict
        +prereqWarning: object
        +selectedCategory: string
        +fetchDashboard()
        +fetchReadiness()
        +isApiKeyBlockedWarning(warning)
        +handleSelectService(service)
        +proceedOpenService(service)
    }
    class Header {
        +NextBrandIcon
        +apiKeyMissing: boolean
        +DataDirectorySettings
        +LocationSettingsModal
        +AiModelSettingsModal
        +ProfileModal
    }
    class HomeWidgets {
        +HomePotCard (app-06 오늘의 쉼표)
    }
    class RecommendBanner {
        +personal_top3: Service[]
        +global_top3: Service[]
    }
    class ServiceIconCard {
        +service: Service
        +hasWarning: boolean
        +getServiceImageUrl(slug)
    }
    class AssistantChatbot {
        +뉴스/날씨/추천 Q&A
    }
    class AppWorkspacePage {
        +slug: string
        +isTerminalPopup: boolean
        +useUsageTracker(slug, sessionId)
    }
    class ServiceErrorBoundary {
        +slug: string
        +onReset()
    }
    App --> DashboardPage : "/"
    App --> AppWorkspacePage : "/apps/:slug"
    DashboardPage --> Header
    DashboardPage --> RecommendBanner
    DashboardPage --> ServiceIconCard
    DashboardPage --> AssistantChatbot
    DashboardPage --> HomeWidgets
    AppWorkspacePage --> Header
    AppWorkspacePage --> ServiceErrorBoundary
```

---

## 2. Portal 공통 실행 흐름 / 상태 / DB 모델

### 2.1 로그인 → Main 로드 → 사전 점검 → App 진입 (`sequenceDiagram`)

```mermaid
sequenceDiagram
    actor User as 사용자
    participant Main as DashboardPage
    participant API as FastAPI Core
    participant WS as AppWorkspacePage
    participant App as Lazy App

    User->>Main: 로그인 후 "/" 진입
    par 초기화
        Main->>API: GET /api/services/dashboard
        API-->>Main: personal_top3, global_top3, all_services
    and 준비 상태 점검
        Main->>API: GET /api/services/readiness
        API-->>Main: 서비스별 누락 API Key / 설정 목록
    end
    User->>Main: 서비스 카드 클릭
    Main->>Main: readinessMap + LOCAL_FOLDER_REQUIRED_SLUGS(app-09, app-10) 확인
    alt app-01/02/09 필수 API Key 누락
        Main-->>User: 진입 차단 경고 모달 (Main 화면으로 돌아가기만 표시)
    else 기타 설정/로컬 폴더 누락
        Main-->>User: 사전 설정 안내 모달 (닫기 / 그래도 열기)
    else 정상 실행 가능
        Main->>API: POST /api/usage/start {service_id}
        API-->>Main: session_id
        Main->>WS: navigate("/apps/{slug}?session={session_id}")
        WS->>App: resolveAppComponent(slug) Lazy Mount
        App->>API: POST /api/ai-apps/{slug}/run {action, ...}
        API-->>App: {status: "ok", slug, result}
        User->>WS: 상단 NEXT 로고 클릭 ("/")
        WS->>API: POST /api/usage/end {session_id} (언마운트 keepalive 포함)
    end
```

### 2.2 Portal 상태 전이 (`stateDiagram-v2`)

```mermaid
stateDiagram-v2
    [*] --> Unauthenticated
    Unauthenticated --> Authenticated : 로그인 성공
    Unauthenticated --> Registering : 회원가입
    Registering --> Unauthenticated : 가입 완료
    state Authenticated {
        [*] --> MainDashboard
        MainDashboard --> CategoryFiltered : 카테고리 탭 전환
        CategoryFiltered --> MainDashboard : 전체 선택
        MainDashboard --> PrereqModal : API Key/폴더 누락 (app-01/02/09 키 누락 시 차단)
        PrereqModal --> MainDashboard : 닫기 / Main 화면으로 돌아가기
        MainDashboard --> AppWorkspace : App 클릭
        MainDashboard --> AdminPanel : 관리자 메뉴
        AppWorkspace --> SshPopup : app-19 ?mode=terminal
        AppWorkspace --> MainDashboard : 헤더 NEXT 로고 클릭
        AdminPanel --> MainDashboard : 복귀
    }
    Authenticated --> Unauthenticated : 로그아웃 / 401 인증 만료
```

### 2.3 공통 DB ER 다이어그램 (`erDiagram`)

```mermaid
erDiagram
    USERS ||--o{ USAGE_SESSIONS : "이용"
    AI_SERVICES ||--o{ USAGE_SESSIONS : "대상"
    USERS ||--o| USER_AI_SETTINGS : "개인 AI 설정"
    USERS ||--o{ ASSISTANT_CHATS : "챗봇 이력"

    USERS {
        int id PK
        string username UK
        string name
        string email UK
        string role "ADMIN | USER"
        string name_en
        string gender
    }
    AI_SERVICES {
        int id PK
        string slug UK
        string name
        string route_path
        bool is_active
        int default_order
    }
    USAGE_SESSIONS {
        int id PK
        int user_id FK
        int service_id FK
        datetime started_at
        datetime ended_at
        int duration_seconds
    }
    USER_AI_SETTINGS {
        int id PK
        int user_id FK
        string provider
        string api_key_encrypted
        string default_model
        text service_models_json
    }
    ASSISTANT_CHATS {
        int id PK
        int user_id FK
        string role
        text content
    }
```

---
