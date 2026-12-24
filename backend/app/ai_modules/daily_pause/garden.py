"""쉼 화분 규칙 (설계서 §13). DB를 모르는 순수 계산만 둔다 → 규칙을 따로 테스트하기 쉽다.

판정은 전부 코드가 한다: 몇 방울이면 어느 단계인지, 무작위 씨앗이 무슨 꽃인지, 어떤 뱃지를 받는지.
AI는 쓰지 않는다(한마디도 미리 써 둔 문구 표에서 고른다).
"""

import hashlib
import os
from dataclasses import dataclass
from datetime import date
from typing import Optional

# 물은 기다려서 충전하지 않고 '기본 물 + 미션으로 받은 물'로 얻는다 (§13-11, 2026-12-10 합의).
BASE_WATER = 3  # 미션 없이도 매일 받는 물: 미션이 숙제가 되지 않게, 화분만 쓰는 사람도 꽃을 피울 수 있게
DAILY_LIMIT = 10  # 하루(한국 날짜) 최대 10번 = 기본 3 + 미션 최대 7

# 테스트 모드: 꽃이 자라는 모습을 직접 눌러 보며 확인할 때만 켠다 (미리보기 서버 전용, 기본 꺼짐).
# 켜면 '하루 최대'와 '남은 물' 제한만 건너뛴다. 나머지 규칙(화분 없음·만개 뒤 물 주기 금지·중복 클릭 차단)은 그대로다.
# 설정 파일이 아니라 환경 변수로 둔 이유: 배포 설정(.env 예시)에 섞여 실수로 켜지는 일을 막고, 켜려면 실행할 때 일부러 넣어야 하게.
TEST_MODE_ENV = "DAILY_PAUSE_GARDEN_TEST_MODE"
TEST_WATER_LEFT = 99  # 테스트 모드에서 화면에 보여 줄 '남은 물' (사실상 무제한)


def water_test_mode() -> bool:
    return os.environ.get(TEST_MODE_ENV, "").strip().lower() == "true"
BLOOM_DROPS = 30  # 30방울이면 만개
WELCOME_BACK_DAYS = 3  # 이만큼 안 왔으면 "기다렸어요" 인사

# (이 방울 수부터, 단계 이름)
STAGES: tuple[tuple[int, str], ...] = (
    (0, "씨앗"),
    (3, "발아"),
    (7, "새싹"),
    (12, "줄기"),
    (18, "꽃몽우리"),
    (24, "꽃"),
    (BLOOM_DROPS, "만개"),
)
BLOOM_STAGE = len(STAGES) - 1


@dataclass(frozen=True)
class Flower:
    id: str
    name: str
    group: str  # "random"(무작위 씨앗에서만 나옴) / "chosen"(직접 골라 심음)
    meaning: str  # 전해 오는 꽃말 (위로가 되는 꽃말의 색을 정해 그 색으로 그린다)
    line: str  # 만개 때 꽃말과 함께 건네는 한 줄


# 고르는 기준: 화분에서 키우는 꽃 + 마음을 달래 주는 꽃말 (설계서 §13-3).
# 순서를 바꾸면 무작위 씨앗 결과가 바뀌므로 뒤에만 더한다. 그림(꽃잎 모양·색)은 화면이 id로 정한다.
RANDOM_FLOWERS: tuple[Flower, ...] = tuple(
    Flower(i, n, "random", m, l)
    for i, n, m, l in [
        ("phalaenopsis", "호접란", "행복이 날아온다", "곧 행복이 날아올 거예요."),
        ("lily_of_the_valley", "은방울꽃", "다시 찾은 행복", "잃어버린 행복은 다시 찾아와요."),
        ("kalanchoe", "칼랑코에", "설렘, 행복을 알림", "작은 설렘이 행복을 알려 줄 거예요."),
        ("cornflower", "수레국화", "행복감", "오늘의 작은 행복을 느껴 보세요."),
        ("babys_breath", "안개꽃", "맑은 마음", "당신의 마음은 여전히 맑아요."),
        ("campanula", "캄파눌라", "감사, 성실", "성실히 걸어온 당신에게 고마워요."),
        ("daffodil", "수선화", "자기 사랑", "오늘은 나를 조금 더 아껴 주세요."),
        ("statice", "스타티스", "변치 않는 마음", "당신을 응원하는 마음은 변하지 않아요."),
        ("rosemary", "로즈마리", "기억, 추억", "좋았던 순간을 기억해요."),
        ("iris", "아이리스", "좋은 소식", "좋은 소식이 오고 있어요."),
    ]
)
CHOSEN_FLOWERS: tuple[Flower, ...] = tuple(
    Flower(i, n, "chosen", m, l)
    for i, n, m, l in [
        ("marigold", "메리골드", "반드시 오고야 말 행복", "행복은 반드시 와요."),
        ("petunia", "페튜니아", "당신과 함께라면 마음이 편안해요", "당신 곁에서 마음이 편안해져요."),
        ("freesia", "프리지아", "새로운 시작을 응원해요", "당신의 새로운 시작을 응원해요."),
        ("daisy", "데이지", "희망, 평화", "희망은 늘 가까이 있어요."),
        ("gerbera", "거베라", "희망, 도전", "다시 도전하는 당신은 멋져요."),
        ("geranium", "제라늄", "그대가 있어 행복해요", "당신이 있어 행복해요."),
        ("sunflower", "해바라기", "기다림, 동경", "빛을 향해 천천히 자라요."),
        ("tulip", "분홍 튤립", "배려, 애정", "오늘도 누군가를 배려한 당신, 수고했어요."),
        ("carnation", "분홍 카네이션", "감사", "오늘 하루를 버틴 나에게 고마워요."),
        ("lavender", "라벤더", "기대", "내일을 기대해도 좋아요."),
    ]
)
FLOWERS: dict[str, Flower] = {f.id: f for f in RANDOM_FLOWERS + CHOSEN_FLOWERS}
CHOSEN_IDS: tuple[str, ...] = tuple(f.id for f in CHOSEN_FLOWERS)

GRAND_BADGE_ID = "grand:random"
GRAND_BADGE_NAME = "무작위 정원사"


def _hash_int(*parts: object) -> int:
    # 파이썬 hash()는 실행할 때마다 값이 바뀌므로, 늘 같은 값을 주는 sha256을 쓴다.
    return int(hashlib.sha256("|".join(map(str, parts)).encode("utf-8")).hexdigest(), 16)


@dataclass(frozen=True)
class Stage:
    index: int
    name: str
    next_at: Optional[int]  # 다음 단계가 되는 누적 방울 수. 만개면 None


def stage_of(drops: int) -> Stage:
    index = 0
    for i, (start, _) in enumerate(STAGES):
        if drops >= start:
            index = i
    next_at = STAGES[index + 1][0] if index + 1 < len(STAGES) else None
    return Stage(index, STAGES[index][1], next_at)


def pick_random_flower(user_id: int, pot_no: int, collected: set[str]) -> str:
    """무작위 씨앗의 꽃. 같은 사용자·같은 화분 번호면 늘 같다 (심을 때 한 번 정해 저장한다).

    완전 무작위면 10종을 다 모으는 데 평균 29번이 걸려 지치기 쉽다 → 아직 도감에 없는 꽃 중에서 고른다.
    10종을 다 모은 뒤에는 10종 전체에서 고른다.
    """
    missing = [f.id for f in RANDOM_FLOWERS if f.id not in collected]
    pool = missing or [f.id for f in RANDOM_FLOWERS]
    return pool[_hash_int("garden", user_id, pot_no) % len(pool)]


@dataclass(frozen=True)
class Badge:
    id: str
    kind: str  # "flower"(새 꽃마다) / "grand"(무작위 10종 완성)
    flower: Optional[str]
    name: str
    earned_on: date


# 뱃지 통계(§13-12): 화분을 심어 본 사람이 이보다 적으면 %를 숨긴다 (1~2명일 때 0%·100%처럼 극단적으로 보이지 않게).
BADGE_PERCENT_MIN_GARDENERS = 5


def badges_for(first_bloomed: dict[str, date]) -> list[Badge]:
    """도감 기록(꽃 → 처음 피운 날)으로 뱃지를 계산한다. 뱃지를 따로 저장하지 않아 기록과 어긋날 일이 없다."""
    out = [
        Badge(f"flower:{fid}", "flower", fid, f"{FLOWERS[fid].name} 뱃지", day)
        for fid, day in sorted(first_bloomed.items(), key=lambda kv: (kv[1], kv[0]))
        if fid in FLOWERS
    ]
    random_days = [first_bloomed.get(f.id) for f in RANDOM_FLOWERS]
    if all(random_days):
        # 마지막 한 종을 피운 날이 큰 뱃지를 받은 날이다.
        out.append(Badge(GRAND_BADGE_ID, "grand", None, GRAND_BADGE_NAME, max(random_days)))
    return out


# ---------- 화분 꾸미기 (§13-13) ----------
@dataclass(frozen=True)
class PotStyle:
    id: str
    kind: str  # "milestone"(모은 꽃 뱃지 수) / "flower"(그 꽃 뱃지)
    name: str
    need: int = 0  # milestone: 필요한 꽃 뱃지 수 (큰 뱃지는 세지 않음)
    flower: Optional[str] = None  # flower: 이 꽃 뱃지를 받으면 열림
    grand: bool = False  # 큰 뱃지(무작위 10종 완성)로 열림


DEFAULT_POT_STYLE = "basic"
_FLOWER_POT_NAMES: dict[str, str] = {
    "phalaenopsis": "나비 도자기 화분",
    "lily_of_the_valley": "방울 단지",
    "kalanchoe": "설렘 지그재그 토분",
    "cornflower": "코발트 별꽃 화분",
    "babys_breath": "물방울 유리 화분",
    "campanula": "종 모양 화분",
    "daffodil": "햇살 물결 화분",
    "statice": "라탄 바구니",
    "rosemary": "허브 라벨 토분",
    "iris": "남보라 금테 화분",
    "marigold": "해님 화분",
    "petunia": "도트 법랑 양동이",
    "freesia": "새봄 줄무늬 화분",
    "daisy": "피크닉 체크 화분",
    "gerbera": "도전 원색 화분",
    "geranium": "지중해 창가 화분",
    "sunflower": "나무 들판 상자",
    "tulip": "델프트 블루 화분",
    "carnation": "리본 선물 화분",
    "lavender": "프로방스 석회 화분",
}
POT_STYLES: tuple[PotStyle, ...] = (
    PotStyle("basic", "milestone", "기본 토분"),
    PotStyle("glaze", "milestone", "하늘색 유약 화분", need=3),
    PotStyle("stripe", "milestone", "줄무늬 도자기", need=6),
    PotStyle("crate", "milestone", "나무 상자", need=10),
    PotStyle("gold", "milestone", "황금 화분", grand=True),
) + tuple(PotStyle(f"flower:{f.id}", "flower", _FLOWER_POT_NAMES[f.id], flower=f.id) for f in RANDOM_FLOWERS + CHOSEN_FLOWERS)
POT_STYLE_IDS: tuple[str, ...] = tuple(p.id for p in POT_STYLES)
POT_STYLE_BY_ID: dict[str, PotStyle] = {p.id: p for p in POT_STYLES}


def pot_style_unlocked(style: PotStyle, badges: list[Badge]) -> bool:
    """열렸는지는 뱃지(=도감 기록)로 계산한다. 따로 저장하지 않아 기록과 어긋날 일이 없다."""
    if style.grand:
        return any(b.kind == "grand" for b in badges)
    if style.flower:
        return any(b.flower == style.flower for b in badges)
    return sum(1 for b in badges if b.kind == "flower") >= style.need


def pot_unlock_text(style: PotStyle, badges: list[Badge]) -> str:
    if pot_style_unlocked(style, badges):
        return "열렸어요"
    if style.grand:
        return "무작위 꽃 10종을 모두 피우면 열려요"
    if style.flower:
        return f"{FLOWERS[style.flower].name}{'을' if _has_final(FLOWERS[style.flower].name) else '를'} 피우면 열려요"
    have = sum(1 for b in badges if b.kind == "flower")
    return f"꽃 뱃지 {style.need}개 모으면 열려요(지금 {have}개)"


def _has_final(word: str) -> bool:
    last = word[-1]
    return "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 != 0


def subject(word: str) -> str:
    """받침이 있으면 '이', 없으면 '가'를 붙인다 (수국이 / 라벤더가)."""
    last = word[-1]
    if "가" <= last <= "힣":
        return word + ("이" if (ord(last) - 0xAC00) % 28 else "가")
    return word + "이(가)"


# 상황별 한마디. 같은 날 같은 상황이면 같은 문장(날짜 해시)이라 화면을 새로 열어도 말이 바뀌지 않는다.
MESSAGES: dict[str, tuple[str, ...]] = {
    "no_pot": ("어떤 씨앗을 심어 볼까요?", "새 화분이 기다리고 있어요. 씨앗을 골라 주세요."),
    "welcome_back": ("기다렸어요. 하나도 시들지 않았어요.", "오랜만이에요. 화분은 그대로 잘 있었어요."),
    "first_today": ("오늘도 들러 줘서 고마워요.", "반가워요. 오늘도 물 한 모금 줄까요?"),
    "no_water": ("물조리개가 비었어요. 오늘의 미션으로 물을 받아 볼까요?", "물을 다 줬어요. 미션을 하나 하면 물을 더 받을 수 있어요."),
    "claimed": ("물을 한 번 받았어요. 화분에 부어 줄까요?", "물조리개에 물이 찼어요. 한 모금 줄까요?"),
    "daily_limit": ("오늘 물은 충분해요. 푹 쉬어요.", "오늘 몫의 물을 다 줬어요. 내일 또 만나요."),
    "kept": ("오늘도 곁에 활짝 피어 있어요.", "같이 보내는 하루가 하나 더 늘었어요.", "이 꽃은 여기 그대로 있을 거예요."),
    "growing": ("조금씩 자라는 중이에요.", "천천히 자라도 괜찮아요.", "오늘도 한 뼘 가까워졌어요."),
}
STAGE_UP: dict[int, str] = {
    1: "씨앗이 눈을 떴어요. 발아했어요!",
    2: "새싹이 올라왔어요!",
    3: "줄기가 쑥 자랐어요!",
    4: "꽃몽우리가 맺혔어요!",
    5: "꽃이 피기 시작했어요!",
}


# 화분 아래 응원 글귀 (§13-5-1). 직접 쓴 문장만 쓴다: 훈계·의학적 효과 표현 없이, 곁에서 건네는 말투로.
STAGE_CHEERS: dict[int, str] = {
    0: "시작은 늘 작아요. 그래도 충분해요.",
    1: "보이지 않던 곳에서 이미 자라고 있었어요.",
    2: "천천히 가도 괜찮아요. 멈추지만 않으면 돼요.",
    3: "흔들려도 꺾이지 않았어요. 잘 버텼어요.",
    4: "곧이에요. 지금까지 정말 잘해 왔어요.",
    5: "애쓴 만큼 피어나고 있어요.",
}
CHEERS: tuple[str, ...] = (
    "오늘 여기까지 온 것만으로도 충분해요.",
    "잠깐 숨을 고르는 것도 앞으로 가는 일이에요.",
    "모든 날이 좋을 수는 없지만, 좋은 순간은 꼭 와요.",
    "느려도 괜찮아요. 꽃도 자기 속도로 피어요.",
    "당신의 하루에도 햇볕이 들 거예요.",
    "애쓰고 있다는 걸, 화분은 알고 있어요.",
    "잘하지 못한 날도 자라는 날이에요.",
    "지금 이 쉼표가 다음 문장을 더 좋게 만들어요.",
    "오늘의 나에게 물 한 모금 준다는 마음으로요.",
    "작은 방울이 모여 꽃이 돼요. 오늘도 그래요.",
    "누가 몰라줘도, 당신은 오늘도 잘 해냈어요.",
    "힘든 마음도 지나가요. 비가 그치듯이요.",
    "괜찮지 않아도 괜찮아요.",
    "어제보다 한 뼘, 그걸로 충분해요.",
    "당신이 쉬어 가는 동안에도 뿌리는 자라요.",
    "조급해하지 않아도 돼요. 때가 되면 피어요.",
    "오늘 하루, 버텨 준 나에게 고마워요.",
    "가끔은 멈춰야 더 멀리 갈 수 있어요.",
    "당신의 노력은 흙 속에서도 자라고 있어요.",
    "마음에도 물을 주는 시간이에요.",
    "완벽하지 않아도 충분히 아름다워요.",
    "지친 날엔 조금 덜 해도 괜찮아요.",
    "당신 곁에도 작은 초록이 있어요.",
    "오늘의 한숨은 내일의 숨이 될 거예요.",
    "작게 웃은 순간도 오늘의 꽃이에요.",
    "흐린 날에도 식물은 빛을 찾아 자라요.",
    "당신이 있어서 이 화분도 자라요.",
    "천천히, 그러나 분명히 나아가고 있어요.",
    "잘 쉬는 것도 잘하는 일이에요.",
    "마음이 무거운 날엔 가볍게 물 한 방울만.",
    "오늘의 수고에 작은 박수를 보내요.",
    "다 괜찮아질 거예요. 꽃이 피듯이요.",
    "남과 비교하지 않아도 돼요. 이 꽃은 당신만의 꽃이에요.",
    "숨 한 번 크게 쉬어 볼까요?",
    "지금도 충분히 잘하고 있어요.",
    "내일의 당신도 응원할게요.",
)


def cheer_for(user_id: int, pot_no: int, drops: int) -> str:
    """지금 방울 수에 맞는 응원 글귀. 단계가 막 오른 방울엔 단계 글귀, 그 밖엔 일반 글귀.

    일반 글귀는 화분마다 다른 시작 위치에서 방울마다 한 칸씩 넘어가므로 같은 글귀가 연달아 나오지 않는다.
    """
    for index, (start, _) in enumerate(STAGES):
        if drops == start and index in STAGE_CHEERS:
            return STAGE_CHEERS[index]
    offset = _hash_int("garden-cheer", user_id, pot_no)
    return CHEERS[(offset + drops) % len(CHEERS)]


def pick_message(today: date, situation: str) -> str:
    options = MESSAGES[situation]
    return options[_hash_int("garden-msg", today.isoformat(), situation) % len(options)]


def bloom_message(flower_name: str) -> str:
    return f"{subject(flower_name)} 활짝 피었어요! 도감에 담아 두었어요."


# ---------- 오늘의 미션 (§13-11-2) ----------
EXPLORE_MIN_SEC = 180  # 다른 서비스를 '써 봤다'로 치는 그날 이용 시간 합계: 열었다 바로 닫기로는 받을 수 없게


@dataclass(frozen=True)
class Mission:
    id: str
    title: str
    per_day: int  # 하루에 받을 수 있는 횟수
    source: str  # "own"(쉼표 안 기록으로 판정) / "portal"(포털 이용 기록으로 판정)
    tab: Optional[str] = None  # 쉼표 안 미션이면 그 일을 하는 탭 (화면 이동용)


MISSIONS: tuple[Mission, ...] = (
    Mission("fortune", "오늘의 운세 보기", 1, "own", "zodiac"),
    Mission("tarot", "오늘의 카드 뽑기", 1, "own", "tarot"),
    Mission("test", "일하는 스타일 테스트 끝내기", 1, "own", "test"),
    Mission("explore", "다른 AI 서비스 3분 이상 써 보기", 3, "portal"),
    Mission("first_visit", "처음 써 보는 AI 서비스 열어 보기", 1, "portal"),
)
MISSION_IDS: tuple[str, ...] = tuple(m.id for m in MISSIONS)
MISSION_BY_ID: dict[str, Mission] = {m.id: m for m in MISSIONS}
