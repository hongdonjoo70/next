import re

from sqlalchemy.orm import Session

from app.ai_modules.registry import SERVICE_HANDLERS
from app.core.config import get_settings
from app.core.security import hash_password, verify_password
from app.models.service import AIService
from app.models.user import User

_SERVICE_NUMBER_PREFIX_RE = re.compile(r"^AI\s*Service\s*\d+\s*[·:\-]\s*", re.IGNORECASE)
_LEADING_AI_PREFIX_RE = re.compile(r"^AI\s+", re.IGNORECASE)

BASE_SERVICE_CATEGORIES: list[str] = ["그림", "게임", "주식", "일상생활", "역량강화"]
SERVICE_CATEGORIES: list[str] = [*BASE_SERVICE_CATEGORIES, "기타"]

SERVICE_CATEGORY_MAP: dict[str, list[str]] = {
    "app-01": ["그림"],
    "app-02": ["그림"],
    "app-03": ["주식"],
    "app-04": ["역량강화"],
    "app-05": ["일상생활"],
    "app-06": ["일상생활"],
    "app-07": ["게임"],
    "app-08": ["게임"],
    "app-09": ["그림", "일상생활"],
    "app-10": ["역량강화"],
    "app-11": ["역량강화"],
    "app-12": ["게임", "역량강화"],
    "app-13": ["역량강화"],
    "app-14": ["역량강화"],
    "app-15": ["역량강화"],
}


def get_service_categories(slug: str) -> list[str]:
    """Return ordered category list for a service slug (supports multi-category membership)."""
    cats = SERVICE_CATEGORY_MAP.get(slug)
    return list(cats) if cats else ["기타"]


def build_visible_category_order(services_categories: list[list[str]]) -> list[str]:
    """Return ordered categories, appending '기타' only if a service has no other category."""
    order = list(BASE_SERVICE_CATEGORIES)
    has_uncategorized = any(
        not any(cat != "기타" and cat in BASE_SERVICE_CATEGORIES for cat in (cats or []))
        for cats in services_categories
    )
    if has_uncategorized:
        order.append("기타")
    return order


def format_service_display_name(slug: str, name: str) -> str:
    """Strip 'AI Service NN · ' and leading 'AI ' prefixes from registered service names."""
    cleaned = (name or "").strip()
    if slug in SERVICE_HANDLERS:
        stripped = _SERVICE_NUMBER_PREFIX_RE.sub("", cleaned).strip()
        stripped = _LEADING_AI_PREFIX_RE.sub("", stripped).strip()
        if stripped:
            return stripped
    return cleaned


DEFAULT_SERVICES = [
    {
        "slug": "app-01",
        "name": "스토리북 스튜디오",
        "description": "초안과 지역·시간·관련 정보로 3단계 자동 스토리 확장과 맞춤 삽화를 생성·저장합니다",
        "icon_key": "BookOpen",
        "badge_color": "violet",
        "route_path": "/apps/app-01",
        "is_active": True,
        "default_order": 1,
    },
    {
        "slug": "app-02",
        "name": "그림·명화 해설 도슨트",
        "description": "세계 명화 10선 갤러리 또는 직접 올린 그림을 비전 모델이 상세히 해설해 드립니다",
        "icon_key": "Image",
        "badge_color": "indigo",
        "route_path": "/apps/app-02",
        "is_active": True,
        "default_order": 2,
    },
    {
        "slug": "app-03",
        "name": "주식 정보 30초 체크",
        "description": "리딩방·커뮤니티 주식 정보를 주장별로 DART·주가와 대조하고 판단을 훈련합니다",
        "icon_key": "BarChart",
        "badge_color": "rose",
        "route_path": "/apps/app-03",
        "is_active": True,
        "default_order": 3,
    },
    {
        "slug": "app-04",
        "name": "기술 면접 모의 코치",
        "description": "직무별 기술 면접 질문에 답하면 채점표 기준으로 빠진 포인트와 꼬리질문을 돌려줍니다",
        "icon_key": "Bot",
        "badge_color": "emerald",
        "route_path": "/apps/app-04",
        "is_active": True,
        "default_order": 4,
    },
    {
        "slug": "app-05",
        "name": "스마트 일정 스케줄러",
        "description": "일정 메모를 분석해 목표 시각·진행 상태·할일을 자동 추출하고 날짜별 스케줄러에 등록합니다",
        "icon_key": "Calendar",
        "badge_color": "cyan",
        "route_path": "/apps/app-05",
        "is_active": True,
        "default_order": 5,
    },
    {
        "slug": "app-06",
        "name": "오늘의 쉼표",
        "description": "별자리·사주 오늘의 운세와 가벼운 성향테스트로 잠깐 쉬어 가기",
        "icon_key": "Sparkles",
        "badge_color": "violet",
        "route_path": "/apps/app-06",
        "is_active": True,
        "default_order": 6,
    },
    {
        "slug": "app-07",
        "name": "몬스터 디펜스",
        "description": "총병·경화병·중화병·포병 스쿼드로 진격하는 몬스터 군단과 장애물을 막아내고 다음 웨이브를 설계하는 전투 디펜스 게임",
        "icon_key": "Layers",
        "badge_color": "rose",
        "route_path": "/apps/app-07",
        "is_active": True,
        "default_order": 7,
    },
    {
        "slug": "app-08",
        "name": "초원의 개구리",
        "description": "개구리가 초원의 물길과 3초 임시 물길을 활용해 고속 순찰 코브라를 피해 모든 먹이를 사냥하고 다음 스테이지를 생성하는 게임",
        "icon_key": "Sparkles",
        "badge_color": "cyan",
        "route_path": "/apps/app-08",
        "is_active": True,
        "default_order": 8,
    },
    {
        "slug": "app-09",
        "name": "그림일기",
        "description": "오늘의 날짜·날씨를 자동 입력하고, 문단별 임베딩으로 과거 유사 일기를 실시간 추천하며 암호화 로컬 저장 및 그림을 생성합니다",
        "icon_key": "BookOpen",
        "badge_color": "amber",
        "route_path": "/apps/app-09",
        "is_active": True,
        "default_order": 9,
    },
    {
        "slug": "app-10",
        "name": "독서 토론",
        "description": "도서명 또는 txt 파일을 목차·30KB 문단 단위로 자동 분류해 챕터별 스포일러 방지 독서 토론(영어 기본·한국어 번역)과 동일 도서 임베딩 기억을 제공합니다",
        "icon_key": "BookOpen",
        "badge_color": "teal",
        "route_path": "/apps/app-10",
        "is_active": True,
        "default_order": 10,
    },
    {
        "slug": "app-11",
        "name": "영어 공부",
        "description": "공항·식당·호텔·놀이동산 등 13개 장소와 상황별(기본 5개·AI 추가 선정·직접 입력) 실전 영어 회화를 연습하고 부자연스러운 영어 문장은 자연스러운 예시문으로 교정해 드립니다",
        "icon_key": "Languages",
        "badge_color": "blue",
        "route_path": "/apps/app-11",
        "is_active": True,
        "default_order": 11,
    },
    {
        "slug": "app-12",
        "name": "역량 게임 연습장",
        "description": "기억 짝 찾기(N-back 1~6단계)·규칙 찾기·색 글자 집중·도형 회전 판단으로 작업기억·추론·주의력·공간지각을 연습하고 AI 해설을 받아요",
        "icon_key": "Brain",
        "badge_color": "indigo",
        "route_path": "/apps/app-12",
        "is_active": True,
        "default_order": 12,
    },
    {
        "slug": "app-13",
        "name": "프랑스어 공부",
        "description": "영어 공부와 같은 공항·식당·호텔 등 장소와 상황·장면 그림으로 실전 프랑스어 회화를 연습하고 부자연스러운 프랑스어 문장은 자연스러운 예시문으로 교정해 드립니다",
        "icon_key": "Languages",
        "badge_color": "indigo",
        "route_path": "/apps/app-13",
        "is_active": True,
        "default_order": 13,
    },
    {
        "slug": "app-14",
        "name": "일본어 공부",
        "description": "영어 공부와 같은 공항·식당·호텔 등 장소와 상황·장면 그림으로 실전 일본어 회화를 연습하고 부자연스러운 일본어 문장은 자연스러운 예시문으로 교정해 드립니다",
        "icon_key": "Languages",
        "badge_color": "rose",
        "route_path": "/apps/app-14",
        "is_active": True,
        "default_order": 14,
    },
    {
        "slug": "app-15",
        "name": "스페인어 공부",
        "description": "영어 공부와 같은 공항·식당·호텔 등 장소와 상황·장면 그림으로 실전 스페인어 회화를 연습하고 부자연스러운 스페인어 문장은 자연스러운 예시문으로 교정해 드립니다",
        "icon_key": "Languages",
        "badge_color": "amber",
        "route_path": "/apps/app-15",
        "is_active": True,
        "default_order": 15,
    },
]


def seed_initial_data(db: Session) -> None:
    settings = get_settings()

    admin_username = settings.ADMIN_USERNAME.strip()
    admin_email = settings.ADMIN_EMAIL.strip().lower()
    admin = db.query(User).filter(User.username == admin_username).first()

    if admin is None:
        admin = User(
            username=admin_username,
            name=settings.ADMIN_NAME.strip(),
            email=admin_email,
            password_hash=hash_password(settings.ADMIN_PASSWORD),
            role="ADMIN",
        )
        db.add(admin)
    else:
        changed = False
        if admin.role != "ADMIN":
            admin.role = "ADMIN"
            changed = True
        if not verify_password(settings.ADMIN_PASSWORD, admin.password_hash):
            admin.password_hash = hash_password(settings.ADMIN_PASSWORD)
            changed = True
        if admin.email != admin_email:
            admin.email = admin_email
            changed = True
        if admin.name != settings.ADMIN_NAME.strip():
            admin.name = settings.ADMIN_NAME.strip()
            changed = True
        if changed:
            db.add(admin)

    for svc_data in DEFAULT_SERVICES:
        existing = db.query(AIService).filter(AIService.slug == svc_data["slug"]).first()
        if existing is None:
            db.add(AIService(**svc_data))
        elif svc_data["slug"] == "app-01" and (
            existing.icon_key in ("Layers", "GitBranch")
            or existing.name in (
                "AI Service 01",
                "AI Service 01 · 스토리 트리",
                "AI Service 01 · AI 스토리북 스튜디오",
                "AI 스토리북 스튜디오",
            )
        ):
            # Upgrade previously seeded app-01 to 스토리북 스튜디오
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)
        elif svc_data["slug"] == "app-02" and (
            existing.icon_key == "Bot"
            or existing.name in (
                "AI Service 02",
                "AI Service 02 · AI 그림·명화 해설 도슨트",
                "AI 그림·명화 해설 도슨트",
            )
        ):
            # Upgrade previously seeded placeholder slot 02 to 그림·명화 해설 도슨트
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)
        elif svc_data["slug"] == "app-03" and (
            existing.icon_key == "FileText"
            or existing.name in ("AI Service 03", "AI Service 03 · 주식 정보 30초 체크")
        ):
            # Upgrade previously seeded placeholder slot 03 to 주식 정보 30초 체크 (stock-check)
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)
        elif svc_data["slug"] == "app-04" and (
            existing.icon_key in ("Code", "Calendar")
            or existing.name in (
                "AI Service 04",
                "AI Service 04 · 기술 면접 모의 코치",
                "AI Service 04 · AI 스마트 일정 스케줄러",
                "AI 스마트 일정 스케줄러",
            )
        ):
            # Upgrade slot 04 (placeholder or former scheduler) to 기술 면접 모의 코치 (interview-coach)
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)
        elif svc_data["slug"] == "app-05" and (
            existing.icon_key == "Sparkles"
            or existing.name in (
                "AI Service 05",
                "AI Service 05 · AI 스마트 일정 스케줄러",
                "AI 스마트 일정 스케줄러",
            )
        ):
            # Upgrade placeholder slot 05 to 스마트 일정 스케줄러
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)
        elif svc_data["slug"] == "app-06" and (
            existing.icon_key == "Languages"
            or existing.name in ("AI Service 06", "AI Service 06 · 오늘의 쉼표")
        ):
            # Upgrade placeholder slot 06 to 오늘의 쉼표 (daily-pause)
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)
        elif svc_data["slug"] == "app-07" and (
            existing.icon_key == "Image"
            or existing.name in (
                "AI Service 07",
                "AI Service 07 · 스쿼드 방어전",
                "스쿼드 방어전",
                "몬스터 러시 디펜스",
            )
        ):
            # Upgrade placeholder or previous title on slot 07 to 몬스터 디펜스 (squad-defense)
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)            
        elif svc_data["slug"] == "app-08" and (
            existing.icon_key == "BarChart"
            or existing.name in (
                "AI Service 08",
                "AI Service 08 · 아쿠아 보물 헌터",
                "아쿠아 보물 헌터",
                "개구리 연못 대모험",
                "개구리 초원 헌터",
            )
        ):
            # Upgrade placeholder or previous title on slot 08 to 초원의 개구리 (aqua-quest)
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)
            
        elif svc_data["slug"] == "app-09" and existing.name in (
            "AI Service 09",
            "AI Service 09 · AI 그림일기",
            "AI 그림일기",
        ):
            existing.name = svc_data["name"]
            existing.description = svc_data["description"]
            existing.icon_key = svc_data["icon_key"]
            existing.badge_color = svc_data["badge_color"]
            db.add(existing)
        elif svc_data["slug"] in SERVICE_HANDLERS:
            cleaned_name = format_service_display_name(existing.slug, existing.name)
            if cleaned_name != existing.name:
                existing.name = cleaned_name
                db.add(existing)

    # Remove deprecated standalone story-tree slot if it existed in a prior local DB
    old_story_slot = db.query(AIService).filter(AIService.slug == "story-tree").first()
    if old_story_slot is not None:
        db.delete(old_story_slot)

    db.commit()
