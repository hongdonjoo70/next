import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from app.ai_modules.english_study.scenarios import (
    ENGLISH_STUDY_LOCATIONS,
    LOCATIONS_BY_ID,
)
from app.core.config import get_settings
from app.core.openai_client import get_openai_client

_HANGUL_RE = re.compile(r"[가-힣]")

DIFFICULTY_LEVELS: list[dict[str, str]] = [
    {
        "id": "beginner",
        "label_ko": "초급 (쉬운 표현)",
        "guide_en": "Use simple, clear everyday English with short sentences and friendly pacing.",
    },
    {
        "id": "intermediate",
        "label_ko": "중급 (실전 회화)",
        "guide_en": "Use natural everyday conversational English at a realistic travel/daily-life pace.",
    },
    {
        "id": "advanced",
        "label_ko": "고급 (원어민 표현)",
        "guide_en": "Use rich, idiomatic native-like English expressions and realistic nuance.",
    },
]
_DIFFICULTY_MAP = {d["id"]: d for d in DIFFICULTY_LEVELS}

# Curated photorealistic scene backgrounds (from project image/ directory, optimized to 1600x900)
_LOCATION_DEFAULT_SCENE_URLS: dict[str, str] = {
    "airport": "/english-scenes/airport_checkin.jpg",
    "bus_stop": "/english-scenes/bus_stop_arrivals.jpg",
    "taxi_stand": "/english-scenes/taxi_stand.jpg",
    "directions": "/english-scenes/directions.jpg",
    "tourist_spot": "/english-scenes/tourist_spot_tickets.jpg",
    "restaurant": "/english-scenes/restaurant_order.jpg",
    "pub_bar": "/english-scenes/pub_bar_order.jpg",
    "hotel": "/english-scenes/hotel_frontdesk.jpg",
    "bus": "/english-scenes/bus_driver.jpg",
    "taxi": "/english-scenes/taxi_ride.jpg",
    "airplane": "/english-scenes/airplane_boarding.jpg",
    "amusement_park": "/english-scenes/amusement_park_info.jpg",
    "movie_theater": "/english-scenes/movie_theater_tickets.jpg",
    "gym": "/english-scenes/gym_frontdesk.jpg",
    "park": "/english-scenes/park_stroll.jpg",
    "supermarket": "/english-scenes/supermarket_aisle.jpg",
    "department_store": "/english-scenes/department_store_fashion.jpg",
}

_SITUATION_SCENE_URLS: dict[str, str] = {
    # Airport (5/5 bespoke scenes)
    "airport_1": "/english-scenes/airport_checkin.jpg",
    "airport_2": "/english-scenes/airport_immigration.jpg",
    "airport_3": "/english-scenes/airport_delay.jpg",
    "airport_4": "/english-scenes/airport_baggage.jpg",
    "airport_5": "/english-scenes/airport_dutyfree.jpg",
    "airport_6": "/english-scenes/airport_date.jpg",
    # Bus Stop
    "bus_stop_1": "/english-scenes/bus_stop_arrivals.jpg",
    "bus_stop_2": "/english-scenes/bus_stop_tickets.jpg",
    "bus_stop_3": "/english-scenes/bus_stop_arrivals.jpg",
    "bus_stop_4": "/english-scenes/bus_stop_arrivals.jpg",
    "bus_stop_5": "/english-scenes/bus_stop_arrivals.jpg",
    "bus_stop_6": "/english-scenes/bus_stop_date.jpg",
    # Taxi Stand & Directions
    "taxi_stand_1": "/english-scenes/taxi_stand.jpg",
    "taxi_stand_2": "/english-scenes/taxi_stand.jpg",
    "taxi_stand_3": "/english-scenes/taxi_stand.jpg",
    "taxi_stand_4": "/english-scenes/taxi_stand.jpg",
    "taxi_stand_5": "/english-scenes/taxi_stand.jpg",
    "taxi_stand_6": "/english-scenes/taxi_stand_date.jpg",
    "directions_1": "/english-scenes/directions.jpg",
    "directions_2": "/english-scenes/directions.jpg",
    "directions_3": "/english-scenes/directions.jpg",
    "directions_4": "/english-scenes/directions.jpg",
    "directions_5": "/english-scenes/directions.jpg",
    "directions_6": "/english-scenes/directions_date.jpg",
    # Tourist Spot
    "tourist_spot_1": "/english-scenes/tourist_spot_tickets.jpg",
    "tourist_spot_2": "/english-scenes/tourist_spot_photo.jpg",
    "tourist_spot_3": "/english-scenes/tourist_spot_tickets.jpg",
    "tourist_spot_4": "/english-scenes/tourist_spot_lockers.jpg",
    "tourist_spot_5": "/english-scenes/tourist_spot_souvenir.jpg",
    "tourist_spot_6": "/english-scenes/tourist_spot_date.jpg",
    # Restaurant
    "restaurant_1": "/english-scenes/restaurant_host.jpg",
    "restaurant_2": "/english-scenes/restaurant_order.jpg",
    "restaurant_3": "/english-scenes/restaurant_service.jpg",
    "restaurant_4": "/english-scenes/restaurant_service.jpg",
    "restaurant_5": "/english-scenes/restaurant_service.jpg",
    "restaurant_6": "/english-scenes/restaurant_date.jpg",
    # Pub / Bar
    "pub_bar_1": "/english-scenes/pub_bar_order.jpg",
    "pub_bar_2": "/english-scenes/pub_bar_order.jpg",
    "pub_bar_3": "/english-scenes/pub_bar_order.jpg",
    "pub_bar_4": "/english-scenes/pub_bar_smalltalk.jpg",
    "pub_bar_5": "/english-scenes/pub_bar_payment.jpg",
    "pub_bar_6": "/english-scenes/pub_bar_smalltalk.jpg",
    # Hotel
    "hotel_1": "/english-scenes/hotel_frontdesk.jpg",
    "hotel_2": "/english-scenes/hotel_roomphone.jpg",
    "hotel_3": "/english-scenes/hotel_roomphone.jpg",
    "hotel_4": "/english-scenes/hotel_concierge.jpg",
    "hotel_5": "/english-scenes/hotel_frontdesk.jpg",
    "hotel_6": "/english-scenes/hotel_date.jpg",
    # On the Bus
    "bus_1": "/english-scenes/bus_driver.jpg",
    "bus_2": "/english-scenes/bus_driver.jpg",
    "bus_3": "/english-scenes/bus_passenger.jpg",
    "bus_4": "/english-scenes/bus_driver.jpg",
    "bus_5": "/english-scenes/bus_passenger.jpg",
    "bus_6": "/english-scenes/bus_passenger.jpg",
    # In a Taxi
    "taxi_1": "/english-scenes/taxi_ride.jpg",
    "taxi_2": "/english-scenes/taxi_ride.jpg",
    "taxi_3": "/english-scenes/taxi_ride.jpg",
    "taxi_4": "/english-scenes/taxi_dropoff.jpg",
    "taxi_5": "/english-scenes/taxi_payment.jpg",
    "taxi_6": "/english-scenes/taxi_date.jpg",
    # On an Airplane
    "airplane_1": "/english-scenes/airplane_boarding.jpg",
    "airplane_2": "/english-scenes/airplane_meal.jpg",
    "airplane_3": "/english-scenes/airplane_blanket.jpg",
    "airplane_4": "/english-scenes/airplane_blanket.jpg",
    "airplane_5": "/english-scenes/airplane_blanket.jpg",
    "airplane_6": "/english-scenes/airplane_date.jpg",
    # Amusement Park
    "amusement_park_1": "/english-scenes/amusement_park_info.jpg",
    "amusement_park_2": "/english-scenes/amusement_park_info.jpg",
    "amusement_park_3": "/english-scenes/amusement_park_info.jpg",
    "amusement_park_4": "/english-scenes/amusement_park_info.jpg",
    "amusement_park_5": "/english-scenes/amusement_park_snacks.jpg",
    "amusement_park_6": "/english-scenes/amusement_park_date.jpg",
    # Movie Theater
    "movie_theater_1": "/english-scenes/movie_theater_tickets.jpg",
    "movie_theater_2": "/english-scenes/movie_theater_snacks.jpg",
    "movie_theater_3": "/english-scenes/movie_theater_tickets.jpg",
    "movie_theater_4": "/english-scenes/movie_theater_auditorium.jpg",
    "movie_theater_5": "/english-scenes/movie_theater_auditorium.jpg",
    "movie_theater_6": "/english-scenes/movie_theater_date.jpg",
    # Gym / Fitness Center
    "gym_1": "/english-scenes/gym_frontdesk.jpg",
    "gym_2": "/english-scenes/gym_workout.jpg",
    "gym_3": "/english-scenes/gym_workout.jpg",
    "gym_4": "/english-scenes/gym_studio.jpg",
    "gym_5": "/english-scenes/gym_frontdesk.jpg",
    "gym_6": "/english-scenes/gym_date.jpg",
    # Park
    "park_1": "/english-scenes/park_stroll.jpg",
    "park_2": "/english-scenes/park_rental.jpg",
    "park_3": "/english-scenes/park_stroll.jpg",
    "park_4": "/english-scenes/park_foodtruck.jpg",
    "park_5": "/english-scenes/park_stroll.jpg",
    "park_6": "/english-scenes/park_date.jpg",
    # Supermarket / Mart
    "supermarket_1": "/english-scenes/supermarket_aisle.jpg",
    "supermarket_2": "/english-scenes/supermarket_produce.jpg",
    "supermarket_3": "/english-scenes/supermarket_aisle.jpg",
    "supermarket_4": "/english-scenes/supermarket_checkout.jpg",
    "supermarket_5": "/english-scenes/supermarket_checkout.jpg",
    "supermarket_6": "/english-scenes/supermarket_date.jpg",
    # Department Store
    "department_store_1": "/english-scenes/department_store_fashion.jpg",
    "department_store_2": "/english-scenes/department_store_lobby.jpg",
    "department_store_3": "/english-scenes/department_store_fashion.jpg",
    "department_store_4": "/english-scenes/department_store_lobby.jpg",
    "department_store_5": "/english-scenes/department_store_lobby.jpg",
    "department_store_6": "/english-scenes/department_store_date.jpg",
}

_DATE_SCENE_BY_LOCATION: dict[str, str] = {
    "airport": "/english-scenes/airport_date.jpg",
    "bus_stop": "/english-scenes/bus_stop_date.jpg",
    "taxi_stand": "/english-scenes/taxi_stand_date.jpg",
    "directions": "/english-scenes/directions_date.jpg",
    "tourist_spot": "/english-scenes/tourist_spot_date.jpg",
    "restaurant": "/english-scenes/restaurant_date.jpg",
    "pub_bar": "/english-scenes/pub_bar_smalltalk.jpg",
    "hotel": "/english-scenes/hotel_date.jpg",
    "bus": "/english-scenes/bus_passenger.jpg",
    "taxi": "/english-scenes/taxi_date.jpg",
    "airplane": "/english-scenes/airplane_date.jpg",
    "amusement_park": "/english-scenes/amusement_park_date.jpg",
    "movie_theater": "/english-scenes/movie_theater_date.jpg",
    "gym": "/english-scenes/gym_date.jpg",
    "park": "/english-scenes/park_date.jpg",
    "supermarket": "/english-scenes/supermarket_date.jpg",
    "department_store": "/english-scenes/department_store_date.jpg",
}
_DATE_KEYWORDS = ("데이트", "이성친구", "커플", "연인", "date partner", "romantic", "couple", "on a date", "dinner date", "movie date", "picnic date")

_LOCATION_KEYWORD_SCENES: dict[str, list[tuple[tuple[str, ...], str]]] = {
    "airport": [
        (("체크인", "수하물 위탁", "check-in", "checking in", "boarding pass"), "/english-scenes/airport_checkin.jpg"),
        (("입국", "심사", "여권 심사", "immigration", "passport control", "customs"), "/english-scenes/airport_immigration.jpg"),
        (("지연", "결항", "바우처", "연결편", "delay", "cancel", "rebook", "voucher", "gate"), "/english-scenes/airport_delay.jpg"),
        (("분실", "수하물 분실", "컨베이어", "lost", "baggage claim", "lost luggage"), "/english-scenes/airport_baggage.jpg"),
        (("면세", "액체", "선물", "할인", "duty", "duty-free", "perfume", "shop"), "/english-scenes/airport_dutyfree.jpg"),
    ],
    "bus_stop": [
        (("카드", "충전", "매표", "티켓", "현금", "요금", "ticket", "card", "fare", "cash", "top-up"), "/english-scenes/bus_stop_tickets.jpg"),
    ],
    "tourist_spot": [
        (("사진", "촬영", "카메라", "photo", "picture", "camera", "selfie"), "/english-scenes/tourist_spot_photo.jpg"),
        (("보관함", "물품", "라커", "백팩", "locker", "storage", "cloakroom"), "/english-scenes/tourist_spot_lockers.jpg"),
        (("기념품", "선물", "포장", "souvenir", "gift", "wrap"), "/english-scenes/tourist_spot_souvenir.jpg"),
    ],
    "restaurant": [
        (("예약", "대기", "워크인", "입구", "창가", "자리", "host", "reservation", "walk-in", "table", "window"), "/english-scenes/restaurant_host.jpg"),
        (("계산", "결제", "더치", "분할", "팁", "잘못", "덜 익", "포장", "check", "bill", "split", "tip", "wrong", "re-cook", "to-go", "leftover"), "/english-scenes/restaurant_service.jpg"),
    ],
    "pub_bar": [
        (("탭", "tab", "계산", "결제", "마감", "카드", "close out", "last call", "pay", "bill", "check"), "/english-scenes/pub_bar_payment.jpg"),
        (("스몰토크", "옆자리", "현지인", "대화", "이야기", "명소", "음악", "small talk", "local", "chat", "friend"), "/english-scenes/pub_bar_smalltalk.jpg"),
    ],
    "hotel": [
        (("객실", "에어컨", "온수", "소음", "수건", "생수", "어댑터", "어메니티", "전화", "room", "noise", "towel", "adapter", "housekeeping"), "/english-scenes/hotel_roomphone.jpg"),
        (("짐", "보관", "셔틀", "택시", "컨시어지", "luggage", "storage", "concierge", "shuttle", "taxi"), "/english-scenes/hotel_concierge.jpg"),
    ],
    "bus": [
        (("승객", "옆자리", "빈자리", "창문", "혼잡", "비켜", "passenger", "seat", "crowded", "excuse"), "/english-scenes/bus_passenger.jpg"),
    ],
    "taxi": [
        (("결제", "요금", "카드", "현금", "거스름돈", "팁", "영수증", "pay", "fare", "card", "cash", "tip", "receipt"), "/english-scenes/taxi_payment.jpg"),
        (("내려", "하차", "입구", "건물 앞", "트렁크", "drop", "exit", "entrance", "corner", "trunk"), "/english-scenes/taxi_dropoff.jpg"),
    ],
    "airplane": [
        (("기내식", "음료", "커피", "식사", "메뉴", "meal", "food", "drink", "beverage", "coffee"), "/english-scenes/airplane_meal.jpg"),
        (("담요", "이어폰", "블라인드", "등받이", "입국신고서", "모니터", "충전", "blanket", "earphone", "recline", "arrival", "screen", "charger"), "/english-scenes/airplane_blanket.jpg"),
    ],
    "amusement_park": [
        (("간식", "부스", "추로스", "팝콘", "음료", "snack", "churro", "popcorn", "drink", "booth"), "/english-scenes/amusement_park_snacks.jpg"),
    ],
    "movie_theater": [
        (("팝콘", "매점", "콤보", "음료", "버터", "카라멜", "나초", "리필", "popcorn", "concession", "combo", "snack", "soda", "drink", "butter"), "/english-scenes/movie_theater_snacks.jpg"),
        (("좌석", "다른 사람", "상영 중", "소음", "관람 후", "감상평", "엔딩", "장면", "배우", "줄거리", "auditorium", "wrong seat", "review", "impression", "favorite scene", "ending"), "/english-scenes/movie_theater_auditorium.jpg"),
    ],
    "gym": [
        (("그룹", "수업", "요가", "필라테스", "스피닝", "체험", "클래스", "스트레칭", "class", "yoga", "pilates", "spinning", "studio", "group"), "/english-scenes/gym_studio.jpg"),
        (("트레이너", "기구", "자세", "웨이트", "세트", "번갈아", "워크인", "무게", "부상", "덤벨", "런닝머신", "trainer", "machine", "form", "weight", "set", "work in", "dumbbell", "treadmill"), "/english-scenes/gym_workout.jpg"),
    ],
    "park": [
        (("자전거", "돗자리", "대여", "반납", "헬멧", "bike", "bicycle", "rent", "rental", "mat", "helmet"), "/english-scenes/park_rental.jpg"),
        (("푸드트럭", "커피", "카페", "간식", "음료", "주문", "food truck", "coffee", "snack", "drink", "order"), "/english-scenes/park_foodtruck.jpg"),
    ],
    "supermarket": [
        (("과일", "정육", "델리", "신선", "무게", "파운드", "그램", "야채", "채소", "produce", "deli", "meat", "fruit", "vegetable", "fresh", "weight"), "/english-scenes/supermarket_produce.jpg"),
        (("계산", "셀프", "봉투", "결제", "영수증", "교환", "환불", "파손", "고객센터", "checkout", "cashier", "bag", "pay", "receipt", "refund", "exchange", "damaged"), "/english-scenes/supermarket_checkout.jpg"),
    ],
    "department_store": [
        (("데이트", "이성친구", "커플", "기념일", "date", "couple", "partner", "romantic"), "/english-scenes/department_store_date.jpg"),
        (("화장품", "향수", "테스터", "샘플", "안내", "층", "택스", "면세", "푸드", "디저트", "보냉", "cosmetic", "perfume", "beauty", "tax refund", "concierge", "directory", "dessert", "food hall"), "/english-scenes/department_store_lobby.jpg"),
    ],
}


def _resolve_preset_scene_url(location_id: str, situation: dict[str, Any]) -> str:
    """Resolve the best matching curated scene photo for a preset location & situation."""
    if location_id == "custom":
        return ""
    sit_id = str(situation.get("id") or "").strip()
    if sit_id in _SITUATION_SCENE_URLS:
        return _SITUATION_SCENE_URLS[sit_id]

    combined = " ".join(
        str(situation.get(k) or "")
        for k in ("title_ko", "title_en", "partner_role", "description_ko")
    ).lower()
    if location_id in _DATE_SCENE_BY_LOCATION and any(kw in combined for kw in _DATE_KEYWORDS):
        return _DATE_SCENE_BY_LOCATION[location_id]

    for keywords, url in _LOCATION_KEYWORD_SCENES.get(location_id, []):
        if any(kw in combined for kw in keywords):
            return url

    return _LOCATION_DEFAULT_SCENE_URLS.get(location_id, f"/english-scenes/{location_id}.svg")

# Deterministic awkward-English patterns for mock mode & fallback evaluation
_AWKWARD_EN_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\bi\s+(?:very|so|much)\s+(?:like|love|want|need|hate)\b", re.IGNORECASE),
        "영어에서는 'I very like / want' 대신 'I really like / would really like'처럼 표현합니다.",
        "I would really like to try that, please.",
    ),
    (
        re.compile(r"\bwant\s+(?:change|sit|go|eat|order|buy|know|check)\b", re.IGNORECASE),
        "'want + 동사원형' 사이에 'to'가 빠졌거나, 실제 회화에서는 'I'd like to ...'가 더 자연스럽고 정중합니다.",
        "I'd like to change my seat if possible, please.",
    ),
    (
        re.compile(r"\b(?:he|she|it)\s+don'?t\b", re.IGNORECASE),
        "3인칭 단수(he/she/it) 뒤에는 'don't' 대신 'doesn't'를 사용해야 자연스럽습니다.",
        "It doesn't seem to be working properly.",
    ),
    (
        re.compile(r"\bi\s+am\s+(?:agree|disagree|like|want|go)\b", re.IGNORECASE),
        "'agree / like / want'는 일반동사이므로 'am' 없이 'I agree / I'd like'로 말해야 자연스럽습니다.",
        "I agree — that sounds great to me.",
    ),
    (
        re.compile(r"\b(?:no|not)\s+understand\b", re.IGNORECASE),
        "'no understand' 대신 'I didn't quite catch that' 또는 'Could you say that again?'이 자연스럽습니다.",
        "Sorry, I didn't quite catch that. Could you repeat it, please?",
    ),
    (
        re.compile(r"\bhow\s+much\s+(?:is\s+it\s+cost|cost\s+this|it\s+cost)\b", re.IGNORECASE),
        "'How much is it?' 또는 'How much does this cost?'로 표현하면 자연스럽습니다.",
        "Excuse me, how much does this cost?",
    ),
    (
        re.compile(r"\b(?:give\s+me|bring\s+me)\b", re.IGNORECASE),
        "'Give me ~'는 다소 명령조로 들릴 수 있어 'Could I have ~, please?'가 훨씬 자연스럽습니다.",
        "Could I have one of those, please?",
    ),
    (
        re.compile(r"\bwhere\s+(?:is\s+go|go\s+to|to\s+go\s+for)\b", re.IGNORECASE),
        "길을 물을 때는 'Could you tell me how to get to ~?' 또는 'Where is ~?'가 자연스럽습니다.",
        "Excuse me, could you tell me how to get to the nearest station?",
    ),
    (
        re.compile(r"\b(?:me|him|her)\s+(?:like|want|need|go|have|no)\b", re.IGNORECASE),
        "주어 자리에는 목적격(me/him/her) 대신 주격(I/he/she)을 사용해야 자연스럽습니다.",
        "I'd like to ask a quick question, please.",
    ),
    (
        re.compile(r"\bdid\s+(?:went|saw|came|made|had|ate|took|bought)\b", re.IGNORECASE),
        "'did' 뒤에는 과거형이 아니라 동사원형을 사용해야 합니다.",
        "I already checked at the front desk earlier.",
    ),
    (
        re.compile(r"\bmore\s+(?:better|worse|easier|cheaper|faster|bigger)\b", re.IGNORECASE),
        "'better/easier' 같은 비교급 앞에 'more'를 중복하지 않고 'much better'처럼 표현합니다.",
        "That would be much better, thank you!",
    ),
    (
        re.compile(r"\b(\w{2,})\s+\1\b", re.IGNORECASE),
        "같은 단어가 중복되었습니다. 한 번만 써서 간결하게 말하면 더 자연스럽습니다.",
        "Could you help me with this, please?",
    ),
]


def _contains_korean(text: str) -> bool:
    return bool(_HANGUL_RE.search(text or ""))


def _is_predominantly_korean(text: str) -> bool:
    s = text or ""
    hangul_count = len(_HANGUL_RE.findall(s))
    if hangul_count == 0:
        return False
    latin_count = len(re.findall(r"[A-Za-z]", s))
    return latin_count < 4 or hangul_count > latin_count * 2


def _model_info_dict(client) -> dict[str, str]:
    return {
        "provider": client.provider,
        "model": client.default_model,
        "image_provider": client.image_provider,
        "image_model": client.image_model,
    }


def _normalize_recommended_expressions(raw_list: Any) -> list[dict[str, str]]:
    """Normalize recommended alternative expressions into [{en, ko, nuance}]."""
    out: list[dict[str, str]] = []
    if not isinstance(raw_list, list):
        return out
    for item in raw_list[:5]:
        if isinstance(item, dict):
            en = str(item.get("en") or item.get("expression") or "").strip()
            ko = str(item.get("ko") or item.get("meaning_ko") or "").strip()
            nuance = str(item.get("nuance") or item.get("tag") or "추천 표현").strip()
            if en:
                out.append({"en": en[:220], "ko": ko[:220], "nuance": nuance[:40]})
        elif isinstance(item, str) and item.strip():
            out.append({"en": item.strip()[:220], "ko": "", "nuance": "추천 표현"})
    return out


def _extract_json_object(raw: str) -> Optional[dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return None
    # Strip markdown code fences if present
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _extract_json_array(raw: str) -> Optional[list[Any]]:
    text = (raw or "").strip()
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
        return parsed if isinstance(parsed, list) else None
    except Exception:
        return None


async def _translate_en_to_ko(client, english_text: str) -> str:
    settings = get_settings()
    if settings.OPENAI_MOCK_MODE:
        return f"[한국어 번역] {english_text}"
    try:
        translated = await client.chat_completion(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Translate the following English conversation text into natural, friendly Korean. "
                        "Preserve any personal names naturally and output ONLY the Korean translation."
                    ),
                },
                {"role": "user", "content": english_text},
            ],
            temperature=0.2,
        )
        cleaned = (translated or "").strip()
        if cleaned and not cleaned.startswith("[Mock:"):
            return cleaned
    except Exception:
        pass
    return f"[한국어 번역] {english_text}"


def _build_mock_generated_situations(
    location_name_ko: str,
    location_name_en: str,
    existing_titles: set[str],
    user_hint: str = "",
) -> list[dict[str, str]]:
    hint_suffix = f" ({user_hint})" if user_hint else ""
    candidates = [
        {
            "title_ko": f"{location_name_ko}에서 예상치 못한 지연·변경 상황 해결하기{hint_suffix}",
            "title_en": f"Handling an unexpected delay or schedule change at {location_name_en}",
            "partner_role": f"{location_name_en} Staff Member",
            "description_ko": f"{location_name_ko}에서 일정이나 이용 조건이 갑자기 바뀌었을 때 대안을 정중히 문의합니다.",
        },
        {
            "title_ko": f"{location_name_ko}에서 분실물 찾고 특징 설명하기{hint_suffix}",
            "title_en": f"Looking for a lost item and describing it at {location_name_en}",
            "partner_role": f"{location_name_en} Lost & Found Staff",
            "description_ko": f"{location_name_ko}에 지갑이나 휴대폰을 두고 왔을 때 색상·모양·위치를 영어로 설명합니다.",
        },
        {
            "title_ko": f"{location_name_ko}에서 현지인에게 숨은 추천 팁 물어보기{hint_suffix}",
            "title_en": f"Asking a local for insider recommendations at {location_name_en}",
            "partner_role": f"Friendly Local at {location_name_en}",
            "description_ko": f"{location_name_ko}에서 처음 방문한 여행객으로서 현지인 추천을 자연스럽게 물어봅니다.",
        },
        {
            "title_ko": f"{location_name_ko}에서 결제 오류·영수증 재발급 문의하기{hint_suffix}",
            "title_en": f"Resolving a payment issue or requesting a receipt at {location_name_en}",
            "partner_role": f"{location_name_en} Cashier / Clerk",
            "description_ko": f"카드 승인이 중복되거나 영수증이 필요할 때 침착하고 정중하게 상황을 설명합니다.",
        },
    ]
    results: list[dict[str, str]] = []
    for item in candidates:
        if item["title_ko"].lower() in existing_titles:
            continue
        results.append(
            {
                "id": f"ai_{uuid.uuid4().hex[:8]}",
                "is_ai_generated": True,
                **item,
            }
        )
        if len(results) >= 3:
            break
    return results


def _evaluate_english_mock(
    user_message: str,
    location_name_en: str,
    situation_en: str,
) -> dict[str, Any]:
    raw = (user_message or "").strip()
    if _contains_korean(raw):
        return {
            "is_natural": False,
            "detected_issue_ko": "한국어 입력 → 자연스러운 영어 회화 예시",
            "natural_examples": [
                f"Excuse me, could you help me with this? ({situation_en[:60]})",
                "Hi there! I'd like to ask a quick question, please.",
            ],
            "explanation_ko": "한국어로 입력해 주셨어요! 위 영어 예시문처럼 정중하게 말문을 열면 현지에서 바로 통합니다.",
            "praise_ko": "",
        }

    for pattern, explanation_ko, example_1 in _AWKWARD_EN_RULES:
        if pattern.search(raw):
            # Build a contextual second natural example cleanly
            cleaned = re.sub(r"\bi\s+very\s+like\b", "I really like", raw, flags=re.IGNORECASE)
            cleaned = re.sub(r"\bi\s+am\s+agree\b", "I agree", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\b(he|she|it)\s+don'?t\b", r"\1 doesn't", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\bwant\s+change\b", "would like to change", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\bno\s+understand\b", "don't quite understand", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\bmore\s+better\b", "much better", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\bgive\s+me\b", "Could I have", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\b(\w{2,})\s+\1\b", r"\1", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            examples = [example_1]
            if cleaned.lower() != raw.lower() and cleaned.lower() != example_1.lower():
                examples.insert(0, cleaned)
            return {
                "is_natural": False,
                "detected_issue_ko": "더 자연스러운 영어 표현 추천",
                "natural_examples": examples[:2],
                "explanation_ko": explanation_ko,
                "praise_ko": "",
            }

    # Check overly telegraphic 1-2 word fragments (unless standard polite short reply like "Thank you!", "Yes, please.")
    words = re.findall(r"[A-Za-z']+", raw)
    polite_short = {"yes", "no", "thanks", "thank", "sure", "okay", "ok", "please", "great", "fine", "hello", "hi"}
    if 1 <= len(words) <= 2 and not any(w.lower() in polite_short for w in words):
        return {
            "is_natural": False,
            "detected_issue_ko": "완전한 문장으로 말해 보기",
            "natural_examples": [
                f"Excuse me, could you help me with {raw.lower()}?",
                f"I'd like to ask about {raw.lower()}, please.",
            ],
            "explanation_ko": "단어만 짧게 말하기보다 'Could you help me with ~?'처럼 완전한 문장으로 말하면 훨씬 자연스럽습니다.",
            "praise_ko": "",
        }

    return {
        "is_natural": True,
        "detected_issue_ko": "",
        "natural_examples": [],
        "explanation_ko": "",
        "praise_ko": f"{location_name_en} 상황에 딱 맞는 자연스러운 영어 문장입니다!",
        "alternative_expressions": [
            {
                "en": "Would it be possible to help me with that, please?",
                "ko": "혹시 그 부분 좀 도와주실 수 있을까요?",
                "nuance": "더 정중한 표현",
            },
            {
                "en": "I'd really appreciate it if you could check that for me.",
                "ko": "확인해 주시면 정말 감사하겠습니다.",
                "nuance": "원어민 회화체",
            },
        ],
    }


def _build_mock_opening(
    location_name_en: str,
    situation_en: str,
    partner_role: str,
    learner_name: str = "",
) -> dict[str, Any]:
    greeting_name = f" {learner_name}" if learner_name else ""
    reply = (
        f"Hello{greeting_name}, welcome! I'm your {partner_role} here at the {location_name_en}. "
        f"How can I help you today?"
    )
    ko = f"안녕하세요{f' {learner_name}님' if learner_name else ''}, 어서 오세요! {location_name_en}의 {partner_role}입니다. 오늘 어떤 도움이 필요하신가요?"
    recommended_expressions = [
        {
            "en": "Hi! Excuse me, could you help me with something?",
            "ko": "안녕하세요! 실례지만 뭐 좀 여쭤봐도 될까요?",
            "nuance": "기본 정중 표현",
        },
        {
            "en": f"Hello, I was wondering if you could help me with {situation_en.lower()[:50]}.",
            "ko": "안녕하세요, 혹시 이 상황 좀 도와주실 수 있는지 여쭤보려고요.",
            "nuance": "부드러운 요청",
        },
        {
            "en": "Hi there! Is this the right place to ask about this?",
            "ko": "안녕하세요! 여기에서 이걸 문의하면 맞나요?",
            "nuance": "원어민 회화체",
        },
        {
            "en": "Sorry to bother you, I have a quick question.",
            "ko": "잠시 죄송한데요, 간단한 질문이 하나 있어요.",
            "nuance": "말문 열기 팁",
        },
    ]
    return {
        "reply": reply,
        "korean_translation": ko,
        "suggested_replies": [e["en"] for e in recommended_expressions[:3]],
        "recommended_expressions": recommended_expressions,
    }


def _build_mock_turn_reply(
    location_name_en: str,
    partner_role: str,
    user_message: str,
    turn_number: int,
) -> dict[str, Any]:
    if turn_number <= 1:
        reply = (
            f"Of course, I'd be happy to help you with that here at the {location_name_en}! "
            "Could you give me just a few more details so I can get everything set up for you?"
        )
        ko = f"물론이죠, {location_name_en}에서 기꺼이 도와드리겠습니다! 원하시는 대로 준비해 드릴 수 있도록 조금만 더 자세히 말씀해 주시겠어요?"
        recommended = [
            {
                "en": "Sure! I'd prefer the quickest option if possible.",
                "ko": "네! 가능하면 가장 빠른 방법으로 부탁드릴게요.",
                "nuance": "선호 표현하기",
            },
            {
                "en": "Yes, could you also let me know how much it would be?",
                "ko": "네, 그리고 비용이 얼마 정도인지도 알려주실 수 있나요?",
                "nuance": "정중한 추가 질문",
            },
            {
                "en": "Could you recommend the best option for me?",
                "ko": "제게 가장 좋은 선택지를 추천해 주실 수 있을까요?",
                "nuance": "추천 요청하기",
            },
            {
                "en": "Sounds great — whatever is easiest for you works for me.",
                "ko": "좋아요, 편하신 대로 해 주시면 됩니다.",
                "nuance": "원어민 회화체",
            },
        ]
    elif turn_number == 2:
        reply = (
            "Got it, thank you for letting me know! That won't be a problem at all. "
            "Would you like anything else while we take care of this?"
        )
        ko = "알겠습니다, 말씀해 주셔서 감사해요! 전혀 문제없습니다. 이 부분을 처리하는 동안 추가로 필요하신 게 있으신가요?"
        recommended = [
            {
                "en": "No, that's everything I needed. Thank you so much!",
                "ko": "아니요, 필요한 건 그게 전부예요. 정말 감사합니다!",
                "nuance": "깔끔한 마무리",
            },
            {
                "en": "Actually, could I also get a receipt, please?",
                "ko": "혹시 영수증도 같이 받을 수 있을까요?",
                "nuance": "추가 요청하기",
            },
            {
                "en": "About how long will it take from here?",
                "ko": "여기서부터 시간이 얼마나 걸릴까요?",
                "nuance": "시간 확인하기",
            },
        ]
    else:
        reply = (
            f"All set! Everything is taken care of for you at the {location_name_en}. "
            "Please let me know if there's anything else I can assist you with today!"
        )
        ko = f"모두 완료되었습니다! {location_name_en}에서 요청하신 사항이 잘 처리되었어요. 오늘 추가로 도와드릴 일이 있으면 언제든 말씀해 주세요!"
        recommended = [
            {
                "en": "Thanks so much for your help! Have a wonderful day.",
                "ko": "도와주셔서 정말 감사합니다! 좋은 하루 보내세요.",
                "nuance": "따뜻한 감사 인사",
            },
            {
                "en": "I really appreciate it — you've been so helpful!",
                "ko": "정말 감사해요, 큰 도움이 되었습니다!",
                "nuance": "원어민 감사 표현",
            },
            {
                "en": "One last quick question before I go — where is the exit?",
                "ko": "가기 전에 마지막으로 하나만 여쭤볼게요, 출구가 어디인가요?",
                "nuance": "마지막 질문",
            },
        ]
    return {
        "reply": reply,
        "korean_translation": ko,
        "suggested_replies": [e["en"] for e in recommended[:3]],
        "recommended_expressions": recommended,
    }


async def run_english_study(payload: dict[str, Any], user_id: int) -> dict[str, Any]:
    """Stateless entrypoint for Service 11 (app-11): Real-Life English Conversation Study App."""
    _ = user_id
    action = str(payload.get("action") or "init").strip().lower()
    learner_name = str(payload.get("learner_name") or "").strip()[:80]
    client = get_openai_client()
    settings = get_settings()

    if action == "init":
        return {
            "action": "init",
            "locations": ENGLISH_STUDY_LOCATIONS,
            "difficulties": DIFFICULTY_LEVELS,
            "learner_name": learner_name,
            **_model_info_dict(client),
        }

    if action == "generate_situations":
        location_id = str(payload.get("location_id") or "custom").strip()
        loc_meta = LOCATIONS_BY_ID.get(location_id) or LOCATIONS_BY_ID["custom"]
        custom_location = str(payload.get("custom_location_name") or "").strip()[:80]
        location_name_ko = (
            custom_location
            if (location_id == "custom" and custom_location)
            else loc_meta["name_ko"]
        )
        location_name_en = (
            custom_location
            if (location_id == "custom" and custom_location)
            else loc_meta["name_en"]
        )
        user_hint = str(payload.get("user_hint") or "").strip()[:120]
        existing_raw = payload.get("existing_titles") or []
        existing_titles = {str(t or "").strip().lower() for t in existing_raw if str(t or "").strip()}

        if settings.OPENAI_MOCK_MODE:
            generated = _build_mock_generated_situations(
                location_name_ko, location_name_en, existing_titles, user_hint
            )
            return {
                "action": "generate_situations",
                "location_id": location_id,
                "location_name_ko": location_name_ko,
                "situations": generated,
                **_model_info_dict(client),
            }

        existing_desc = ", ".join(list(existing_titles)[:12]) or "None"
        hint_line = f"\nUser's special interest/topic hint: {user_hint}" if user_hint else ""
        try:
            raw = await client.chat_completion(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an English conversation curriculum designer. "
                            "Generate 4 fresh, realistic, everyday English speaking situations for the given location. "
                            "Do NOT duplicate any existing situations. "
                            "Return ONLY a valid JSON array of objects, each with keys: "
                            '"title_ko" (concise Korean title), "title_en" (concise English title), '
                            '"partner_role" (English role of the AI conversation partner, e.g. Barista, Hotel Clerk), '
                            '"description_ko" (1 concise Korean sentence describing the scenario).'
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Location: {location_name_ko} ({location_name_en})\n"
                            f"Already existing situations (avoid duplicating): {existing_desc}"
                            f"{hint_line}"
                        ),
                    },
                ],
                temperature=0.75,
            )
            parsed = _extract_json_array(raw)
            generated: list[dict[str, Any]] = []
            if parsed:
                for item in parsed[:5]:
                    if not isinstance(item, dict):
                        continue
                    t_ko = str(item.get("title_ko") or "").strip()[:140]
                    t_en = str(item.get("title_en") or "").strip()[:180]
                    role = str(item.get("partner_role") or loc_meta["default_partner_role"]).strip()[:100]
                    desc_ko = str(item.get("description_ko") or "").strip()[:220]
                    if t_ko and t_ko.lower() not in existing_titles:
                        generated.append(
                            {
                                "id": f"ai_{uuid.uuid4().hex[:8]}",
                                "title_ko": t_ko,
                                "title_en": t_en or t_ko,
                                "partner_role": role,
                                "description_ko": desc_ko or f"{location_name_ko}에서의 실전 영어 회화 상황입니다.",
                                "is_ai_generated": True,
                            }
                        )
            if not generated:
                generated = _build_mock_generated_situations(
                    location_name_ko, location_name_en, existing_titles, user_hint
                )
        except Exception:
            generated = _build_mock_generated_situations(
                location_name_ko, location_name_en, existing_titles, user_hint
            )

        return {
            "action": "generate_situations",
            "location_id": location_id,
            "location_name_ko": location_name_ko,
            "situations": generated,
            **_model_info_dict(client),
        }

    if action == "start_conversation":
        location_id = str(payload.get("location_id") or "airport").strip()
        loc_meta = LOCATIONS_BY_ID.get(location_id) or LOCATIONS_BY_ID["custom"]
        custom_location = str(payload.get("custom_location_name") or "").strip()[:80]
        location_name_ko = (
            custom_location
            if (location_id == "custom" and custom_location)
            else str(payload.get("location_name_ko") or loc_meta["name_ko"]).strip()
        )
        location_name_en = (
            custom_location
            if (location_id == "custom" and custom_location)
            else str(payload.get("location_name_en") or loc_meta["name_en"]).strip()
        )
        situation = payload.get("situation") or {}
        situation_ko = str(situation.get("title_ko") or "").strip()
        situation_en = str(situation.get("title_en") or situation_ko).strip()
        partner_role = str(situation.get("partner_role") or loc_meta["default_partner_role"]).strip()
        description_ko = str(situation.get("description_ko") or "").strip()
        if not situation_ko and not situation_en:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="대화할 상황을 선택하거나 입력해 주세요.",
            )

        diff_id = str(payload.get("difficulty") or "intermediate").strip().lower()
        diff_meta = _DIFFICULTY_MAP.get(diff_id, _DIFFICULTY_MAP["intermediate"])

        if settings.OPENAI_MOCK_MODE:
            opening = _build_mock_opening(
                location_name_en, situation_en, partner_role, learner_name
            )
        else:
            try:
                raw = await client.chat_completion(
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                f"You are roleplaying as a '{partner_role}' at '{location_name_en}' ({location_name_ko}) "
                                "to help a Korean learner practice real-life spoken English.\n"
                                f"Scenario: {situation_en} ({situation_ko}). {description_ko}\n"
                                f"Learner name: {learner_name or 'Guest'}.\n"
                                f"Difficulty level ({diff_meta['id']}): {diff_meta['guide_en']}\n"
                                "Start the roleplay naturally in character with 2-3 short, engaging English sentences "
                                "that invite the learner to respond.\n"
                                "Return ONLY valid JSON with keys:\n"
                                '- "reply": string (your opening English line in character)\n'
                                '- "korean_translation": string (natural Korean translation of your opening line)\n'
                                '- "recommended_expressions": array of 3-4 objects {"en": "useful natural English response the learner can say next", "ko": "natural Korean meaning", "nuance": "short Korean nuance tag like 기본 정중 표현 / 원어민 회화체 / 부드러운 요청"}'
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Begin the roleplay at {location_name_en} for: {situation_en}",
                        },
                    ],
                    temperature=0.7,
                )
                parsed = _extract_json_object(raw)
                if parsed and str(parsed.get("reply") or "").strip():
                    rec_exprs = _normalize_recommended_expressions(
                        parsed.get("recommended_expressions") or parsed.get("suggested_replies")
                    )
                    if not rec_exprs:
                        rec_exprs = _build_mock_opening(
                            location_name_en, situation_en, partner_role, learner_name
                        )["recommended_expressions"]
                    opening = {
                        "reply": str(parsed["reply"]).strip(),
                        "korean_translation": str(parsed.get("korean_translation") or "").strip(),
                        "suggested_replies": [e["en"] for e in rec_exprs[:3]],
                        "recommended_expressions": rec_exprs,
                    }
                elif raw and raw.strip() and not raw.strip().startswith("[Mock:"):
                    fallback_op = _build_mock_opening(
                        location_name_en, situation_en, partner_role, learner_name
                    )
                    opening = {
                        "reply": raw.strip(),
                        "korean_translation": "",
                        "suggested_replies": fallback_op["suggested_replies"],
                        "recommended_expressions": fallback_op["recommended_expressions"],
                    }
                else:
                    opening = _build_mock_opening(
                        location_name_en, situation_en, partner_role, learner_name
                    )
            except Exception:
                opening = _build_mock_opening(
                    location_name_en, situation_en, partner_role, learner_name
                )

        now_iso = datetime.now(timezone.utc).isoformat()
        opening_msg = {
            "message_id": uuid.uuid4().hex[:12],
            "role": "assistant",
            "text": opening["reply"],
            "korean_translation": opening.get("korean_translation") or "",
            "created_at": now_iso,
        }
        is_custom_location = location_id == "custom"
        preset_scene_url = _resolve_preset_scene_url(location_id, situation)
        return {
            "action": "start_conversation",
            "location": {
                "id": location_id,
                "name_ko": location_name_ko,
                "name_en": location_name_en,
                "emoji": loc_meta.get("emoji", "🌍"),
            },
            "situation": {
                "id": str(situation.get("id") or ""),
                "title_ko": situation_ko or situation_en,
                "title_en": situation_en or situation_ko,
                "partner_role": partner_role,
                "description_ko": description_ko,
            },
            "difficulty": diff_meta["id"],
            "preset_scene_url": preset_scene_url,
            "requires_ai_scene_image": is_custom_location,
            "opening_message": opening_msg,
            "suggested_replies": opening.get("suggested_replies") or [],
            "recommended_expressions": opening.get("recommended_expressions") or [],
            **_model_info_dict(client),
        }

    if action == "generate_scene_image":
        location = payload.get("location") or {}
        situation = payload.get("situation") or {}
        loc_ko = str(location.get("name_ko") or payload.get("location_name_ko") or "Custom Place").strip()
        loc_en = str(location.get("name_en") or payload.get("location_name_en") or loc_ko).strip()
        sit_ko = str(situation.get("title_ko") or payload.get("situation_ko") or "").strip()
        sit_en = str(situation.get("title_en") or payload.get("situation_en") or sit_ko).strip()
        partner_role = str(situation.get("partner_role") or "Friendly Local").strip()

        scene_prompt = (
            f"Warm, inviting modern editorial travel illustration of a real-life scene at {loc_en} "
            f"showing a friendly conversation with a {partner_role} during this situation: {sit_en}. "
            "Rich cinematic daylight, vivid storytelling details, clean composition, painterly storybook style, "
            "no text overlays, no watermarks, no speech bubbles."
        )
        img_res = await client.generate_image(
            prompt=scene_prompt,
            size="1024x1024",
            metadata={
                "title": f"{loc_ko} · {sit_ko or sit_en}"[:80],
                "location_info": loc_en[:60],
                "time_info": partner_role[:40],
                "excerpt": (sit_en or sit_ko)[:90],
            },
        )
        return {
            "action": "generate_scene_image",
            "image_url": img_res["image_url"],
            "image_prompt": img_res.get("image_prompt") or scene_prompt,
            "image_provider": img_res.get("provider") or client.image_provider,
            "image_model": img_res.get("image_model") or client.image_model,
            "is_fallback": bool(img_res.get("is_fallback", False)),
            "fallback_notice": img_res.get("fallback_notice"),
            **_model_info_dict(client),
        }

    if action == "send_message":
        user_text = str(payload.get("message") or "").strip()
        if not user_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="영어로 대화할 문장을 입력해 주세요.",
            )

        location = payload.get("location") or {}
        location_name_ko = str(location.get("name_ko") or "지정 장소").strip()
        location_name_en = str(location.get("name_en") or location_name_ko).strip()
        situation = payload.get("situation") or {}
        situation_ko = str(situation.get("title_ko") or "").strip()
        situation_en = str(situation.get("title_en") or situation_ko).strip()
        partner_role = str(situation.get("partner_role") or "Conversation Partner").strip()
        description_ko = str(situation.get("description_ko") or "").strip()
        diff_id = str(payload.get("difficulty") or "intermediate").strip().lower()
        diff_meta = _DIFFICULTY_MAP.get(diff_id, _DIFFICULTY_MAP["intermediate"])
        history = payload.get("history") or []
        user_turns = sum(1 for h in history if isinstance(h, dict) and h.get("role") == "user") + 1

        if settings.OPENAI_MOCK_MODE:
            feedback = _evaluate_english_mock(user_text, location_name_en, situation_en)
            turn_res = _build_mock_turn_reply(location_name_en, partner_role, user_text, user_turns)
        else:
            sys_prompt = (
                f"You are playing TWO synchronized roles for a Korean English learner ({learner_name or 'Guest'}):\n"
                f"1. ROLEPLAY PARTNER: Act naturally in character as '{partner_role}' at '{location_name_en}' ({location_name_ko}) "
                f"for the scenario: {situation_en} ({situation_ko}). {description_ko}\n"
                f"   Difficulty ({diff_meta['id']}): {diff_meta['guide_en']}\n"
                "   Keep your in-character reply concise (2-3 natural English sentences) and keep the conversation flowing.\n"
                "2. ENGLISH EXPRESSION COACH (SEPARATE FEEDBACK FIELDS): Carefully evaluate the learner's latest message.\n"
                "   - If the learner's English sounds unnatural, has grammar/word-order/politeness/vocabulary issues, or was written in Korean:\n"
                '     set "is_natural": false, provide 1-2 super natural idiomatic English example sentences expressing what they meant in "natural_examples", '
                '     a brief Korean label in "detected_issue_ko", and a concise encouraging Korean explanation in "explanation_ko".\n'
                "   - If the learner's English is already natural and appropriate for the situation:\n"
                '     set "is_natural": true, "natural_examples": [], "explanation_ko": "", a brief encouraging Korean praise in "praise_ko", '
                '     AND provide 1-2 alternative natural English expressions meaning the same thing in "alternative_expressions" '
                '     (objects with "en", "ko", "nuance").\n\n'
                "Return ONLY valid JSON with these exact keys:\n"
                "{\n"
                '  "reply": "In-character English reply (2-3 sentences)",\n'
                '  "korean_translation": "Natural Korean translation of reply",\n'
                '  "is_natural": true or false,\n'
                '  "detected_issue_ko": "Short Korean tag when is_natural is false, else empty string",\n'
                '  "natural_examples": ["Natural example sentence 1", "Optional alternative 2"],\n'
                '  "explanation_ko": "Concise Korean tip explaining why the natural examples sound better",\n'
                '  "praise_ko": "Short Korean praise when is_natural is true",\n'
                '  "alternative_expressions": [{"en": "Another natural way to say what the learner said", "ko": "한국어 뜻", "nuance": "더 정중한 표현 / 원어민 표현"}],\n'
                '  "recommended_expressions": [{"en": "Useful natural English reply for the learner\'s next turn", "ko": "한국어 뜻", "nuance": "상황 뉘앙스 태그"}]\n'
                "}"
            )
            llm_messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
            for h in history[-10:]:
                if not isinstance(h, dict):
                    continue
                role = h.get("role")
                txt = str(h.get("text") or h.get("content") or "").strip()
                if role in ("user", "assistant") and txt:
                    llm_messages.append({"role": role, "content": txt[:1200]})
            llm_messages.append({"role": "user", "content": user_text})

            try:
                raw = await client.chat_completion(messages=llm_messages, temperature=0.65)
                parsed = _extract_json_object(raw)
                if parsed and str(parsed.get("reply") or "").strip():
                    is_nat = bool(parsed.get("is_natural", True))
                    nat_examples = [
                        str(e).strip()
                        for e in (parsed.get("natural_examples") or [])
                        if str(e).strip()
                    ][:3]
                    if not is_nat and not nat_examples:
                        fallback_fb = _evaluate_english_mock(user_text, location_name_en, situation_en)
                        nat_examples = fallback_fb["natural_examples"]
                    alt_exprs = _normalize_recommended_expressions(
                        parsed.get("alternative_expressions")
                    )[:2]
                    rec_exprs = _normalize_recommended_expressions(
                        parsed.get("recommended_expressions") or parsed.get("suggested_replies")
                    )[:4]
                    if not rec_exprs:
                        rec_exprs = _build_mock_turn_reply(
                            location_name_en, partner_role, user_text, user_turns
                        )["recommended_expressions"]
                    feedback = {
                        "is_natural": is_nat,
                        "detected_issue_ko": str(parsed.get("detected_issue_ko") or "").strip(),
                        "natural_examples": nat_examples,
                        "explanation_ko": str(parsed.get("explanation_ko") or "").strip(),
                        "praise_ko": str(parsed.get("praise_ko") or "").strip(),
                        "alternative_expressions": alt_exprs,
                    }
                    turn_res = {
                        "reply": str(parsed["reply"]).strip(),
                        "korean_translation": str(parsed.get("korean_translation") or "").strip(),
                        "suggested_replies": [e["en"] for e in rec_exprs[:3]],
                        "recommended_expressions": rec_exprs,
                    }
                else:
                    feedback = _evaluate_english_mock(user_text, location_name_en, situation_en)
                    turn_res = _build_mock_turn_reply(location_name_en, partner_role, user_text, user_turns)
            except Exception:
                feedback = _evaluate_english_mock(user_text, location_name_en, situation_en)
                turn_res = _build_mock_turn_reply(location_name_en, partner_role, user_text, user_turns)

        now_iso = datetime.now(timezone.utc).isoformat()
        user_msg = {
            "message_id": uuid.uuid4().hex[:12],
            "role": "user",
            "text": user_text,
            "feedback": feedback,
            "created_at": now_iso,
        }
        ai_msg = {
            "message_id": uuid.uuid4().hex[:12],
            "role": "assistant",
            "text": turn_res["reply"],
            "korean_translation": turn_res.get("korean_translation") or "",
            "created_at": now_iso,
        }
        return {
            "action": "send_message",
            "user_message": user_msg,
            "assistant_message": ai_msg,
            "feedback": feedback,
            "suggested_replies": turn_res.get("suggested_replies") or [],
            "recommended_expressions": turn_res.get("recommended_expressions") or [],
            **_model_info_dict(client),
        }

    if action == "translate_message":
        src_text = str(payload.get("text") or "").strip()
        if not src_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="번역할 텍스트가 비어 있습니다.",
            )
        ko_text = (
            src_text
            if _is_predominantly_korean(src_text)
            else await _translate_en_to_ko(client, src_text)
        )
        return {
            "action": "translate_message",
            "korean_translation": ko_text,
        }

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"지원하지 않는 영어 공부 action입니다: {action}",
    )
