import json
import random
import re
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from app.ai_modules.english_study.db import (
    count_recent_review_notes,
    delete_review_note,
    get_recent_review_notes,
    save_review_note,
)
from app.ai_modules.english_study.languages import (
    build_mock_opening_localized,
    build_mock_turn_reply_localized,
    evaluate_mock_localized,
    get_language_profile,
    localize_locations,
    localize_situation_text,
)
from app.ai_modules.english_study.scenarios import (
    ENGLISH_STUDY_LOCATIONS,
    LOCATIONS_BY_ID,
)
from app.core.config import get_settings
from app.core.openai_client import fit_image_size_to_display, get_openai_client

_HANGUL_RE = re.compile(r"[가-힣]")

# Active study language for the current request ("en" | "fr" | "ja" | "es").
_CURRENT_LANG: ContextVar[str] = ContextVar("language_study_lang", default="en")


def _current_profile() -> dict[str, Any]:
    return get_language_profile(_CURRENT_LANG.get())


def _localize_prompt(prompt: str) -> str:
    """Adapt an English-study system prompt to the active target language (no-op for English)."""
    profile = _current_profile()
    if profile["code"] == "en":
        return prompt
    lang_en = profile["name_en"]
    adapted = prompt.replace("ENGLISH", lang_en.upper()).replace("English", lang_en)
    extra = ""
    if profile["code"] == "ja":
        extra = " Use natural, polite Japanese (です/ます style unless the persona is a close friend or date partner)."
    return (
        f"{adapted}\n\nTARGET LANGUAGE RULE: The learner is practicing {lang_en}, NOT English. "
        f"Every in-character line, example sentence, alternative expression and recommended expression MUST be written in {lang_en}. "
        f'The JSON key "en" in expression objects holds the {lang_en} sentence. '
        f"Fields whose names end in _ko and all \"ko\" values must stay in Korean.{extra}"
    )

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
    "hospital": "/english-scenes/hospital_reception.jpg",
    "pharmacy": "/english-scenes/pharmacy_prescription.jpg",
    "car_rental": "/english-scenes/car_rental_pickup.jpg",
    "real_estate": "/english-scenes/real_estate_consult.jpg",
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
    "bus_stop_1": "/english-scenes/bus_stop_tickets.jpg",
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
    # Hospital / Clinic
    "hospital_1": "/english-scenes/hospital_reception.jpg",
    "hospital_2": "/english-scenes/hospital_doctor.jpg",
    "hospital_3": "/english-scenes/hospital_doctor.jpg",
    "hospital_4": "/english-scenes/hospital_doctor.jpg",
    "hospital_5": "/english-scenes/hospital_billing.jpg",
    "hospital_6": "/english-scenes/hospital_date.jpg",
    # Pharmacy
    "pharmacy_1": "/english-scenes/pharmacy_prescription.jpg",
    "pharmacy_2": "/english-scenes/pharmacy_otc.jpg",
    "pharmacy_3": "/english-scenes/pharmacy_pickup.jpg",
    "pharmacy_4": "/english-scenes/pharmacy_otc.jpg",
    "pharmacy_5": "/english-scenes/pharmacy_otc.jpg",
    "pharmacy_6": "/english-scenes/pharmacy_date.jpg",
    # Car Rental
    "car_rental_1": "/english-scenes/car_rental_pickup.jpg",
    "car_rental_2": "/english-scenes/car_rental_pickup.jpg",
    "car_rental_3": "/english-scenes/car_rental_pickup.jpg",
    "car_rental_4": "/english-scenes/car_rental_roadside.jpg",
    "car_rental_5": "/english-scenes/car_rental_return.jpg",
    "car_rental_6": "/english-scenes/car_rental_date.jpg",
    # Real Estate
    "real_estate_1": "/english-scenes/real_estate_consult.jpg",
    "real_estate_2": "/english-scenes/real_estate_consult.jpg",
    "real_estate_3": "/english-scenes/real_estate_contract.jpg",
    "real_estate_4": "/english-scenes/real_estate_contract.jpg",
    "real_estate_5": "/english-scenes/real_estate_contract.jpg",
    "real_estate_6": "/english-scenes/real_estate_date.jpg",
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
    "hospital": "/english-scenes/hospital_date.jpg",
    "pharmacy": "/english-scenes/pharmacy_date.jpg",
    "car_rental": "/english-scenes/car_rental_date.jpg",
    "real_estate": "/english-scenes/real_estate_date.jpg",
}
_DATE_KEYWORDS = ("데이트", "이성친구", "커플", "연인", "date partner", "romantic", "couple", "on a date", "dinner date", "movie date", "picnic date")

# Location-tailored 1-click special twist presets for mid-conversation updates
SPECIAL_CONDITION_PRESETS: dict[str, list[str]] = {
    "movie_theater": [
        "원하는 상영 회차 표가 모두 매진됨",
        "2자리를 요청했지만 연속된 좌석이 없음",
        "자막 없는 원어 상영(또는 3D 전용관)만 남아 있음",
        "원하는 팝콘 맛이 품절이고 카드 단말기가 일시 오류임",
    ],
    "airport": [
        "창가·복도 좌석이 모두 마감되고 중간 좌석만 남음",
        "위탁 수하물 무게 초과로 추가 요금이 발생함",
        "탑승 예정 항공편이 기상 악화로 3시간 지연됨",
    ],
    "restaurant": [
        "주문한 시그니처 메뉴가 방금 품절됨",
        "창가 자리가 만석이라 30분 이상 대기해야 함",
        "알레르기 재료 제거가 불가능한 메뉴라 대체 메뉴를 골라야 함",
    ],
    "hotel": [
        "예약한 트윈룸이 만실이라 킹베드 룸만 남아 있음",
        "레이트 체크아웃이 불가능하고 짐 보관만 가능함",
        "객실 에어컨 수리가 내일 오전에야 가능해 방을 옮겨야 함",
    ],
    "pub_bar": [
        "주문한 생맥주·시그니처 칵테일이 방금 소진됨",
        "신분증 원본이 없으면 주류 판매가 불가능함",
        "라스트 오더가 10분 남아 주문을 서둘러야 함",
    ],
    "bus_stop": [
        "가려던 직행 버스가 도로 공사로 우회 운행 중임",
        "현금 탑승이 불가능하고 교통카드·앱 결제만 가능함",
        "막차가 방금 떠나 다른 노선으로 환승해야 함",
    ],
    "taxi_stand": [
        "대형(밴) 택시가 현재 모두 배차 중이라 20분 대기해야 함",
        "카드 단말기가 고장 나 현금 결제만 가능한 택시임",
        "목적지 주변 행사로 차량 통제가 있어 근처에서 내려야 함",
    ],
    "directions": [
        "가려던 지하철역 출구가 공사로 폐쇄되어 우회해야 함",
        "목적지 카페가 오늘 임시 휴무라 근처 대안을 찾아야 함",
        "갑자기 비가 쏟아져 실내 이동 경로를 찾아야 함",
    ],
    "tourist_spot": [
        "오늘 입장권이 현장 매진되어 다음 시간대만 예약 가능함",
        "내부 수리로 주요 전시관 일부가 출입 제한됨",
        "물품보관함이 모두 만실이라 다른 보관 방법을 찾아야 함",
    ],
    "bus": [
        "교통카드 잔액이 부족해 결제가 거절됨",
        "목적지 정류장을 이미 한 정거장 지나쳐 버림",
        "갑작스런 교통 체증으로 도착이 크게 지연됨",
    ],
    "taxi": [
        "고속도로 정체로 유료도로 우회 여부를 급히 결정해야 함",
        "현금 거스름돈이 부족해 카드 결제나 잔돈 조율이 필요함",
        "목적지 건물 앞이 일방통행이라 건너편에 정차해야 함",
    ],
    "airplane": [
        "원하던 기내식 메뉴가 소진되어 다른 메뉴만 남아 있음",
        "기내 선반 공간이 가득 차서 다른 구역에 짐을 넣어야 함",
        "착륙 지연으로 다음 환승 시간이 매우 촉박해짐",
    ],
    "amusement_park": [
        "타려던 인기 놀이기구가 안전 점검으로 일시 중단됨",
        "패스트패스가 모두 매진되어 일반 대기 줄만 가능함",
        "갑작스런 소나기로 야외 퍼레이드가 취소·연기됨",
    ],
    "gym": [
        "원하던 그룹 수업이 정원 마감되어 대기자 등록만 가능함",
        "일일 락커 키가 모두 대여 중이라 잠시 기다려야 함",
        "사용하려던 기구가 점검 중이라 대체 운동을 찾아야 함",
    ],
    "park": [
        "대여용 일반 자전거가 모두 나가고 2인용 자전거만 남음",
        "푸드트럭 인기 메뉴가 품절이고 현금만 가능함",
        "갑자기 비가 와서 보트 운영이 중단됨",
    ],
    "supermarket": [
        "찾던 상품이 품절이라 대체 브랜드를 골라야 함",
        "1+1 행사가 멤버십 회원에게만 적용됨",
        "셀프 계산대 바코드 인식 오류로 직원 확인이 필요함",
    ],
    "department_store": [
        "원하는 사이즈가 품절이고 다른 지점에만 재고 있음",
        "할인 행사가 어제 종료되어 정가 구매만 가능함",
        "택스 리펀 최소 금액이 조금 부족해 추가 구매가 필요함",
    ],
    "hospital": [
        "예약 없이 방문해 대기 시간이 1시간 이상 걸림",
        "해외 여행자 보험 직접 청구가 안 되어 영문 서류를 따로 발급받아야 함",
        "알레르기가 있는 약 성분이 있어 대체 처방이 필요함",
    ],
    "pharmacy": [
        "원하던 브랜드 감기약이 품절이라 같은 성분의 대체 약을 골라야 함",
        "해외 처방전은 현지 의사 재처방이 필요해 일반의약품만 가능함",
        "복용 중인 다른 약과 함께 먹으면 안 되는 성분이 포함되어 있음",
    ],
    "car_rental": [
        "예약한 소형차가 모두 출고되어 추가 비용이 있는 SUV만 남아 있음",
        "국제운전면허증과 함께 실물 신용카드(체크카드 불가)가 필요함",
        "차량 반납 직전 주유를 못 해 주유 수수료 정산을 상의해야 함",
    ],
    "real_estate": [
        "마음에 든 집이 방금 다른 신청자에게 선점되어 대기해야 함",
        "반려동물 동반 시 추가 보증금과 월 관리비가 발생함",
        "입주 희망일보다 2주 늦게 입주가 가능해 일정을 조율해야 함",
    ],
    "custom": [
        "원하는 상품이나 자리가 방금 매진·품절됨",
        "예약 시간이나 조건에 예상치 못한 변경이 생김",
        "카드 결제가 일시 불가해 다른 결제 방법을 찾아야 함",
    ],
}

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
    "hospital": [
        (("진단서", "영수증", "수납", "처방전", "결제", "billing", "receipt", "certificate", "prescription", "cashier"), "/english-scenes/hospital_billing.jpg"),
        (("감기", "발열", "복통", "알레르기", "증상", "진료", "상처", "발목", "치료", "의사", "doctor", "symptom", "fever", "pain", "allergy", "injury", "sprain"), "/english-scenes/hospital_doctor.jpg"),
    ],
    "pharmacy": [
        (("복용", "졸음", "부작용", "결제", "수령", "dosage", "drowsy", "side effect", "pick up"), "/english-scenes/pharmacy_pickup.jpg"),
        (("감기약", "진통제", "소화제", "밴드", "연고", "알레르기", "비타민", "추천", "cold", "painkiller", "bandage", "ointment", "allergy", "vitamin", "otc"), "/english-scenes/pharmacy_otc.jpg"),
    ],
    "car_rental": [
        (("고장", "흠집", "경고등", "펑크", "사고", "출동", "scratch", "flat tire", "warning", "breakdown", "roadside"), "/english-scenes/car_rental_roadside.jpg"),
        (("반납", "연장", "타지점", "return", "drop-off", "extend", "key drop"), "/english-scenes/car_rental_return.jpg"),
    ],
    "real_estate": [
        (("계약", "협상", "월세", "보증금", "관리비", "수리", "퇴거", "반려동물", "lease", "contract", "rent", "deposit", "repair", "negotiate"), "/english-scenes/real_estate_contract.jpg"),
    ],
}


def _is_new_scene_situation(situation: Optional[dict[str, Any]]) -> bool:
    """True for situations without a curated scene picture: AI-recommended or user-typed ones."""
    sit = situation or {}
    sit_id = str(sit.get("id") or "").strip()
    return bool(
        sit.get("is_ai_generated")
        or sit.get("is_custom_situation")
        or sit_id.startswith(("ai_", "user_"))
    )


# Art direction matching the curated scene pictures in /english-scenes (warm semi-realistic webtoon style)
SCENE_ART_STYLE = (
    "Semi-realistic hand-drawn digital illustration in a warm modern webtoon style: clean confident line art, "
    "soft painterly cel shading, warm natural golden lighting, gentle film-like color grading, "
    "richly detailed realistic background. Friendly expressive characters with natural proportions, "
    "medium shot with both characters clearly visible and smiling while talking face to face, "
    "cinematic 16:9 landscape composition. Absolutely no written text of any language anywhere: "
    "signs, menus, posters and screens are blank or show only simple shapes. "
    "No captions, no speech bubbles, no watermark, no logos."
)
SCENE_DISPLAY_ASPECT: tuple[int, int] = (16, 9)


def _build_scene_image_prompt(
    location_en: str,
    situation_en: str,
    partner_role: str,
    partner_gender: str,
    learner_gender: str,
    partner_tone: str = "default",
) -> str:
    if partner_tone == "date":
        cast = (
            f"A young East Asian {learner_gender} and their {partner_gender} date partner, a cheerful couple "
            f"enjoying a cozy, affectionate moment together at {location_en}"
        )
    else:
        cast = (
            f"A friendly young East Asian (Korean) {learner_gender} traveler talking with a {partner_gender} "
            f"{partner_role} who works at {location_en}"
        )
    return f"{cast}. Situation: {situation_en}. {SCENE_ART_STYLE}"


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
        "speech_provider": client.speech_provider,
        "speech_model": client.speech_model,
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
    lang_en = _current_profile()["name_en"]
    if settings.OPENAI_MOCK_MODE:
        return f"[한국어 번역] {english_text}"
    try:
        translated = await client.chat_completion(
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"Translate the following {lang_en} conversation text into natural, friendly Korean. "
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
        profile = _current_profile()
        results.append(
            {
                "id": f"ai_{uuid.uuid4().hex[:8]}",
                "is_ai_generated": True,
                **{k: localize_situation_text(v, profile) for k, v in item.items()},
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
    profile = _current_profile()
    if profile["code"] != "en":
        return evaluate_mock_localized(profile, raw, location_name_en, _contains_korean(raw))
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

    # Build contextual paraphrases of what the learner actually just said (never a reply to the next question)
    core = raw.rstrip(".!?").strip()
    lower_core = core.lower()
    if lower_core.startswith(("could i have ", "can i have ", "may i have ")):
        rest = re.sub(r"^(?:could|can|may)\s+i\s+have\s+", "", core, flags=re.IGNORECASE).strip()
        rest_clean = re.sub(r",?\s*please$", "", rest, flags=re.IGNORECASE).strip()
        alt_exprs = [
            {
                "en": f"I'd like {rest_clean}, please.",
                "ko": "방금 요청하신 내용을 조금 더 부드럽고 자연스럽게 말하는 표현이에요.",
                "nuance": "부드러운 요청",
            },
            {
                "en": f"Would it be possible to get {rest_clean}?",
                "ko": "같은 요청을 한층 더 정중하게 표현한 문장이에요.",
                "nuance": "더 정중한 표현",
            },
        ]
    elif lower_core.startswith(("could i ", "can i ", "may i ")):
        rest = re.sub(r"^(?:could|can|may)\s+i\s+", "", core, flags=re.IGNORECASE).strip()
        rest_clean = re.sub(r",?\s*please$", "", rest, flags=re.IGNORECASE).strip()
        alt_exprs = [
            {
                "en": f"Would it be possible for me to {rest_clean}?",
                "ko": "방금 하신 요청을 좀 더 격식 있고 정중하게 바꾼 표현이에요.",
                "nuance": "더 정중한 표현",
            },
            {
                "en": f"I was wondering if I could {rest_clean}.",
                "ko": "원어민들이 일상에서 아주 자주 쓰는 부드러운 요청 표현이에요.",
                "nuance": "원어민 회화체",
            },
        ]
    elif lower_core.startswith(("i'd like ", "i would like ", "i want ")):
        rest = re.sub(r"^(?:i'd\s+like|i\s+would\s+like|i\s+want)\s+", "", core, flags=re.IGNORECASE).strip()
        rest_clean = re.sub(r",?\s*please$", "", rest, flags=re.IGNORECASE).strip()
        alt_exprs = [
            {
                "en": f"Could I possibly get {rest_clean}, please?",
                "ko": "방금 말씀하신 희망 사항을 정중한 질문 형태로 바꾼 표현이에요.",
                "nuance": "정중한 질문형",
            },
            {
                "en": f"I'll go with {rest_clean}, please.",
                "ko": "현장에서 자연스럽게 선택·주문할 때 자주 쓰는 원어민 표현이에요.",
                "nuance": "원어민 회화체",
            },
        ]
    else:
        alt_exprs = [
            {
                "en": f"Actually, {core[0].lower() + core[1:] if len(core) > 1 else core}.",
                "ko": "방금 말씀하신 문장 앞에 'Actually'를 넣어 회화감을 살린 표현이에요.",
                "nuance": "자연스러운 회화체",
            },
            {
                "en": f"Just to let you know, {core[0].lower() + core[1:] if len(core) > 1 else core}.",
                "ko": "같은 뜻을 상대방에게 부드럽게 전달할 때 쓰기 좋은 표현이에요.",
                "nuance": "부드러운 전달",
            },
        ]

    return {
        "is_natural": True,
        "detected_issue_ko": "",
        "natural_examples": [],
        "explanation_ko": "",
        "praise_ko": f"{location_name_en} 상황에 딱 맞는 자연스러운 영어 문장입니다!",
        "alternative_expressions": alt_exprs,
    }


_SPECIAL_PEER_ROLE_KEYWORDS = ("date partner", "fellow ", "friend", "seatmate")
_MALE_GENDER_KEYWORDS = (
    "immigration",
    "customs officer",
    "입국심사",
    "입국 심사",
    "남자",
    "남성",
    "남자친구",
    "boyfriend",
    "policeman",
    "father",
    "dad",
    "grandfather",
    "husband",
)


def _resolve_partner_gender(
    situation: Optional[dict[str, Any]],
    location_id: str = "",
) -> str:
    sit = situation or {}
    explicit = str(sit.get("partner_gender") or "").strip().lower()
    if explicit in ("male", "female"):
        return explicit
    sit_id = str(sit.get("id") or "").strip().lower()
    if sit_id == "airport_2":
        return "male"
    combined = " ".join(
        str(sit.get(k) or "")
        for k in ("title_ko", "title_en", "partner_role", "description_ko")
    ).lower()
    if any(kw in combined for kw in _MALE_GENDER_KEYWORDS):
        return "male"
    return "female"


_FEMALE_LEARNER_SCENE_URLS: set[str] = {
    "/english-scenes/airport_delay.jpg",
    "/english-scenes/airport_dutyfree.jpg",
}


def _resolve_learner_gender(
    situation: Optional[dict[str, Any]],
    preset_scene_url: str = "",
) -> str:
    """Resolve the learner's ('대화당사자') voice gender matching the scene illustration."""
    sit = situation or {}
    explicit = str(sit.get("learner_gender") or "").strip().lower()
    if explicit in ("male", "female"):
        return explicit
    if preset_scene_url in _FEMALE_LEARNER_SCENE_URLS:
        return "female"
    sit_id = str(sit.get("id") or "").strip().lower()
    if sit_id in ("airport_3", "airport_5"):
        return "female"
    return "male"


def _resolve_partner_tone(situation: Optional[dict[str, Any]]) -> str:
    sit = situation or {}
    explicit = str(sit.get("partner_tone") or sit.get("tone") or "").strip().lower()
    if explicit in ("date", "intimate", "warm"):
        return "date"
    sit_id = str(sit.get("id") or "").strip().lower()
    if sit_id.endswith("_6"):
        return "date"
    combined = " ".join(
        str(sit.get(k) or "")
        for k in ("title_ko", "title_en", "partner_role", "description_ko")
    ).lower()
    if any(kw in combined for kw in _DATE_KEYWORDS):
        return "date"
    return "default"


def _resolve_partner_role(
    location_id: str,
    location_name_en: str,
    raw_role: Optional[str],
) -> str:
    cleaned = str(raw_role or "").strip()
    if cleaned and cleaned.lower() not in ("conversation partner", "local partner"):
        return cleaned
    loc_meta = LOCATIONS_BY_ID.get(location_id)
    if loc_meta and location_id != "custom":
        return str(loc_meta.get("default_partner_role") or f"Staff / Local at {location_name_en}")
    return f"Local Staff / Host at {location_name_en}"


def _build_role_boundary_instruction(
    partner_role: str,
    location_name_en: str,
    location_name_ko: str,
    partner_gender: str = "female",
    partner_tone: str = "default",
) -> str:
    gender_label = "male" if partner_gender == "male" else "female"
    tone_cue = (
        " Tone: warm, affectionate, relaxed, and friendly like a close date partner."
        if partner_tone == "date"
        else ""
    )
    lower_role = (partner_role or "").lower()
    if any(kw in lower_role for kw in _SPECIAL_PEER_ROLE_KEYWORDS):
        return (
            f"Character persona: {gender_label} '{partner_role}' at '{location_name_en}' ({location_name_ko}) "
            f"interacting naturally with the learner.{tone_cue}"
        )
    return (
        f"DEFAULT ROLE RULE: The learner is a visitor/customer arriving at '{location_name_en}' ({location_name_ko}). "
        f"You MUST roleplay as a {gender_label} '{partner_role}' — the person who originally works at or belongs to '{location_name_en}' — "
        f"welcoming, informing, or assisting the visitor. Never switch roles to act like a visitor yourself.{tone_cue}"
    )


def _build_mock_opening(
    location_name_en: str,
    situation_en: str,
    partner_role: str,
    learner_name: str = "",
) -> dict[str, Any]:
    profile = _current_profile()
    if profile["code"] != "en":
        return build_mock_opening_localized(profile, location_name_en, partner_role, learner_name)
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
    special_condition: str = "",
) -> dict[str, Any]:
    profile = _current_profile()
    if profile["code"] != "en":
        return build_mock_turn_reply_localized(profile, turn_number, special_condition)
    if special_condition:
        reply = (
            f"I'm really sorry, but I just checked for you — there's an unexpected issue ({special_condition}). "
            "Would you like to look at an alternative option instead?"
        )
        ko = (
            f"정말 죄송하지만 방금 확인해 보니 예상치 못한 상황이 생겼습니다({special_condition}). "
            "대신 다른 대안을 함께 살펴보실래요?"
        )
        recommended = [
            {
                "en": "Oh, I see! What other options do you have available?",
                "ko": "아, 그렇군요! 대신 가능한 다른 선택지가 있을까요?",
                "nuance": "대안 문의하기",
            },
            {
                "en": "That's a bit unfortunate — is there a later time or another spot?",
                "ko": "조금 아쉽네요, 더 늦은 시간이나 다른 자리는 있을까요?",
                "nuance": "시간/자리 변경 요청",
            },
            {
                "en": "No problem, could you recommend the closest alternative?",
                "ko": "괜찮아요, 가장 비슷한 대안을 추천해 주실 수 있을까요?",
                "nuance": "부드러운 대처",
            },
        ]
        return {
            "reply": reply,
            "korean_translation": ko,
            "suggested_replies": [e["en"] for e in recommended[:3]],
            "recommended_expressions": recommended,
        }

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
    return await run_language_study(payload, user_id, lang="en")


async def run_language_study(payload: dict[str, Any], user_id: int, lang: str = "en") -> dict[str, Any]:
    """Shared entrypoint for the English/French/Japanese/Spanish conversation study apps."""
    token = _CURRENT_LANG.set(get_language_profile(lang)["code"])
    try:
        return await _run_language_study_impl(payload, user_id)
    finally:
        _CURRENT_LANG.reset(token)


async def _run_language_study_impl(payload: dict[str, Any], user_id: int) -> dict[str, Any]:
    profile = _current_profile()
    lang = profile["code"]
    lang_ko = profile["name_ko"]
    action = str(payload.get("action") or "init").strip().lower()
    learner_name = str(payload.get("learner_name") or "").strip()[:80]
    client = get_openai_client()
    settings = get_settings()

    if action == "init":
        return {
            "action": "init",
            "locations": localize_locations(ENGLISH_STUDY_LOCATIONS, profile),
            "difficulties": DIFFICULTY_LEVELS,
            "language": {"code": lang, "name_ko": lang_ko, "name_en": profile["name_en"]},
            "learner_name": learner_name,
            "review_count_7d": count_recent_review_notes(user_id, days=7, lang=lang),
            **_model_info_dict(client),
        }

    if action == "get_review_items":
        days = int(payload.get("days") or 7)
        days = max(1, min(30, days))
        items = get_recent_review_notes(user_id, days=days, lang=lang)
        random.shuffle(items)
        return {
            "action": "get_review_items",
            "items": items,
            "count": len(items),
            "window_days": days,
            **_model_info_dict(client),
        }

    if action == "delete_review_item":
        note_id = int(payload.get("note_id") or 0)
        deleted = delete_review_note(user_id, note_id, lang=lang) if note_id > 0 else False
        return {
            "action": "delete_review_item",
            "deleted": deleted,
            "review_count_7d": count_recent_review_notes(user_id, days=7, lang=lang),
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
                        "content": _localize_prompt(
                            "You are an English conversation curriculum designer. "
                            "Generate 4 fresh, realistic, everyday English speaking situations for the given location. "
                            "Do NOT duplicate any existing situations. "
                            "DEFAULT ROLE RULE: Unless the prompt explicitly asks for a special relationship (like a date), "
                            "ALWAYS set 'partner_role' to the person who originally works at or belongs to that location "
                            "(e.g. Staff, Clerk, Ticket Seller, Host, Doctor, Local Resident) conversing with the learner as a visitor. "
                            "Return ONLY a valid JSON array of objects, each with keys: "
                            '"title_ko" (very short Korean title, 8-15 Korean characters max so it fits on one line), "title_en" (concise English title), '
                            '"partner_role" (English role of the AI conversation partner, e.g. Barista, Hotel Clerk), '
                            '"partner_gender" ("male" when a male role such as an immigration officer is expected, otherwise "female"), '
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
                        gen_item = {
                            "id": f"ai_{uuid.uuid4().hex[:8]}",
                            "title_ko": t_ko,
                            "title_en": t_en or t_ko,
                            "partner_role": role,
                            "partner_gender": str(item.get("partner_gender") or "").strip().lower(),
                            "description_ko": desc_ko or f"{location_name_ko}에서의 실전 {lang_ko} 회화 상황입니다.",
                            "is_ai_generated": True,
                        }
                        gen_item["partner_gender"] = _resolve_partner_gender(gen_item, location_id)
                        generated.append(gen_item)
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
        partner_role = _resolve_partner_role(
            location_id, location_name_en, situation.get("partner_role")
        )
        partner_gender = _resolve_partner_gender(situation, location_id)
        partner_tone = _resolve_partner_tone(situation)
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
                            "content": _localize_prompt(
                                f"You are roleplaying as a {partner_gender} '{partner_role}' at '{location_name_en}' ({location_name_ko}) "
                                "to help a Korean learner practice real-life spoken English.\n"
                                f"{_build_role_boundary_instruction(partner_role, location_name_en, location_name_ko, partner_gender, partner_tone)}\n"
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
        # New scenes (custom place, AI-recommended or user-typed situation) are drawn by the image model;
        # the closest curated picture is kept as a fallback if generation fails.
        requires_ai_scene_image = is_custom_location or _is_new_scene_situation(situation)
        preset_scene_url = _resolve_preset_scene_url(location_id, situation)
        learner_gender = _resolve_learner_gender(situation, preset_scene_url)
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
                "partner_gender": partner_gender,
                "learner_gender": learner_gender,
                "partner_tone": partner_tone,
                "description_ko": description_ko,
            },
            "difficulty": diff_meta["id"],
            "preset_scene_url": preset_scene_url,
            "requires_ai_scene_image": requires_ai_scene_image,
            "special_condition_presets": SPECIAL_CONDITION_PRESETS.get(
                location_id, SPECIAL_CONDITION_PRESETS["custom"]
            ),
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
        loc_id = str((payload.get("location") or {}).get("id") or "")
        partner_gender = _resolve_partner_gender(situation, loc_id)
        learner_gender = _resolve_learner_gender(
            situation, _resolve_preset_scene_url(loc_id, situation)
        )

        scene_prompt = _build_scene_image_prompt(
            location_en=loc_en,
            situation_en=sit_en,
            partner_role=partner_role,
            partner_gender=partner_gender,
            learner_gender=learner_gender,
            partner_tone=_resolve_partner_tone(situation),
        )
        img_res = await client.generate_image(
            prompt=scene_prompt,
            size=fit_image_size_to_display(client.image_provider, *SCENE_DISPLAY_ASPECT),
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
            "learner_gender": learner_gender,
            "is_fallback": bool(img_res.get("is_fallback", False)),
            "fallback_notice": img_res.get("fallback_notice"),
            **_model_info_dict(client),
        }

    if action == "apply_special_condition":
        special_condition = str(payload.get("special_condition") or "").strip()[:240]
        if not special_condition:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="적용할 특별 상황을 입력해 주세요.",
            )
        location = payload.get("location") or {}
        location_id = str(location.get("id") or "custom").strip()
        location_name_ko = str(location.get("name_ko") or "지정 장소").strip()
        location_name_en = str(location.get("name_en") or location_name_ko).strip()
        situation = payload.get("situation") or {}
        situation_ko = str(situation.get("title_ko") or "").strip()
        situation_en = str(situation.get("title_en") or situation_ko).strip()
        partner_role = _resolve_partner_role(
            location_id, location_name_en, situation.get("partner_role")
        )
        partner_gender = _resolve_partner_gender(situation, location_id)
        partner_tone = _resolve_partner_tone(situation)
        diff_id = str(payload.get("difficulty") or "intermediate").strip().lower()
        diff_meta = _DIFFICULTY_MAP.get(diff_id, _DIFFICULTY_MAP["intermediate"])
        history = payload.get("history") or []

        if settings.OPENAI_MOCK_MODE:
            turn_res = _build_mock_turn_reply(
                location_name_en, partner_role, "", 1, special_condition=special_condition
            )
        else:
            sys_prompt = _localize_prompt(
                f"You are roleplaying in character as a {partner_gender} '{partner_role}' at '{location_name_en}' ({location_name_ko}) "
                f"for the scenario: {situation_en} ({situation_ko}).\n"
                f"{_build_role_boundary_instruction(partner_role, location_name_en, location_name_ko, partner_gender, partner_tone)}\n"
                f"Difficulty ({diff_meta['id']}): {diff_meta['guide_en']}\n"
                f'NEW UNEXPECTED SPECIAL CONDITION JUST HAPPENED: "{special_condition}"\n'
                "Naturally inform the learner in character about this unexpected situation (2-3 polite, realistic English sentences) "
                "and ask how they would like to proceed or offer realistic alternatives.\n"
                "Return ONLY valid JSON:\n"
                "{\n"
                '  "reply": "In-character English line announcing the special situation",\n'
                '  "korean_translation": "Natural Korean translation of reply",\n'
                '  "recommended_expressions": [{"en": "Useful natural English reply for the learner to handle this situation", "ko": "한국어 뜻", "nuance": "상황 대처 뉘앙스"}]\n'
                "}"
            )
            llm_messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
            for h in history[-8:]:
                if not isinstance(h, dict):
                    continue
                role = h.get("role")
                txt = str(h.get("text") or h.get("content") or "").strip()
                if role in ("user", "assistant") and txt:
                    llm_messages.append({"role": role, "content": txt[:1000]})
            llm_messages.append(
                {
                    "role": "user",
                    "content": f"[System director note: Introduce this special condition now in character: {special_condition}]",
                }
            )
            try:
                raw = await client.chat_completion(messages=llm_messages, temperature=0.65)
                parsed = _extract_json_object(raw)
                if parsed and str(parsed.get("reply") or "").strip():
                    rec_exprs = _normalize_recommended_expressions(
                        parsed.get("recommended_expressions")
                    )[:4]
                    if not rec_exprs:
                        rec_exprs = _build_mock_turn_reply(
                            location_name_en, partner_role, "", 1, special_condition=special_condition
                        )["recommended_expressions"]
                    turn_res = {
                        "reply": str(parsed["reply"]).strip(),
                        "korean_translation": str(parsed.get("korean_translation") or "").strip(),
                        "suggested_replies": [e["en"] for e in rec_exprs[:3]],
                        "recommended_expressions": rec_exprs,
                    }
                else:
                    turn_res = _build_mock_turn_reply(
                        location_name_en, partner_role, "", 1, special_condition=special_condition
                    )
            except Exception:
                turn_res = _build_mock_turn_reply(
                    location_name_en, partner_role, "", 1, special_condition=special_condition
                )

        now_iso = datetime.now(timezone.utc).isoformat()
        ai_msg = {
            "message_id": uuid.uuid4().hex[:12],
            "role": "assistant",
            "text": turn_res["reply"],
            "korean_translation": turn_res.get("korean_translation") or "",
            "special_condition_event": special_condition,
            "created_at": now_iso,
        }
        return {
            "action": "apply_special_condition",
            "special_condition": special_condition,
            "assistant_message": ai_msg,
            "suggested_replies": turn_res.get("suggested_replies") or [],
            "recommended_expressions": turn_res.get("recommended_expressions") or [],
            **_model_info_dict(client),
        }

    if action == "send_message":
        user_text = str(payload.get("message") or "").strip()
        if not user_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{lang_ko}로 대화할 문장을 입력해 주세요.",
            )

        location = payload.get("location") or {}
        location_id = str(location.get("id") or "custom").strip()
        location_name_ko = str(location.get("name_ko") or "지정 장소").strip()
        location_name_en = str(location.get("name_en") or location_name_ko).strip()
        situation = payload.get("situation") or {}
        situation_ko = str(situation.get("title_ko") or "").strip()
        situation_en = str(situation.get("title_en") or situation_ko).strip()
        partner_role = _resolve_partner_role(
            location_id, location_name_en, situation.get("partner_role")
        )
        partner_gender = _resolve_partner_gender(situation, location_id)
        partner_tone = _resolve_partner_tone(situation)
        description_ko = str(situation.get("description_ko") or "").strip()
        diff_id = str(payload.get("difficulty") or "intermediate").strip().lower()
        diff_meta = _DIFFICULTY_MAP.get(diff_id, _DIFFICULTY_MAP["intermediate"])
        history = payload.get("history") or []
        special_condition = str(payload.get("special_condition") or "").strip()[:240]
        user_turns = sum(1 for h in history if isinstance(h, dict) and h.get("role") == "user") + 1

        if settings.OPENAI_MOCK_MODE:
            feedback = _evaluate_english_mock(user_text, location_name_en, situation_en)
            turn_res = _build_mock_turn_reply(
                location_name_en,
                partner_role,
                user_text,
                user_turns,
                special_condition=special_condition,
            )
        else:
            special_cond_block = (
                f'\n   ACTIVE SPECIAL CONDITION / UNEXPECTED TWIST (MUST FOLLOW IN CHARACTER): "{special_condition}"\n'
                "   Make sure your reply naturally enforces this special condition (e.g., sold out, no adjacent seats, out of stock, delay, etc.) "
                "and offers realistic alternatives so the learner can practice problem-solving in English!\n"
                if special_condition
                else ""
            )
            sys_prompt = _localize_prompt(
                f"You are playing TWO synchronized roles for a Korean English learner ({learner_name or 'Guest'}):\n"
                "1. ENGLISH EXPRESSION COACH (EVALUATE THE LEARNER'S LATEST MESSAGE FIRST):\n"
                f'   The learner just said: "{user_text}"\n'
                "   Carefully evaluate ONLY what the learner just said:\n"
                "   - If the learner's English sounds unnatural, has grammar/word-order/politeness/vocabulary issues, or was written in Korean:\n"
                '     set "is_natural": false, provide 1-2 super natural idiomatic English example sentences expressing what they meant in "natural_examples", '
                '     a brief Korean label in "detected_issue_ko", a concise encouraging Korean explanation in "explanation_ko", and "alternative_expressions": [].\n'
                "   - If the learner's English is already natural and appropriate for the situation:\n"
                '     set "is_natural": true, "natural_examples": [], "explanation_ko": "", a brief encouraging Korean praise in "praise_ko", '
                '     AND provide 2 alternative natural English paraphrases of THE EXACT SAME SENTENCE THE LEARNER JUST SAID ("'
                f'{user_text}") in "alternative_expressions" (objects with "en", "ko", "nuance").\n'
                '     CRITICAL RULE FOR "alternative_expressions":\n'
                "     * Each item MUST convey the EXACT SAME meaning and speaker intent as the learner's message above, just phrased differently (e.g., more polite, more casual, or more native-like).\n"
                '     * NEVER write a reply to your own next question or a follow-up turn inside "alternative_expressions"!\n\n'
                f"2. ROLEPLAY PARTNER (GENERATE AFTER EVALUATING): Act naturally in character as a {partner_gender} '{partner_role}' at '{location_name_en}' ({location_name_ko}) "
                f"for the scenario: {situation_en} ({situation_ko}). {description_ko}\n"
                f"   {_build_role_boundary_instruction(partner_role, location_name_en, location_name_ko, partner_gender, partner_tone)}\n"
                f"   Difficulty ({diff_meta['id']}): {diff_meta['guide_en']}\n"
                f"{special_cond_block}"
                "   Keep your in-character reply concise (2-3 natural English sentences) and keep the conversation flowing.\n"
                '   Then put 3-4 suggested next-turn replies (that directly answer YOUR "reply") in "recommended_expressions".\n\n'
                "Return ONLY valid JSON with these exact keys in this exact order:\n"
                "{\n"
                '  "is_natural": true or false,\n'
                '  "detected_issue_ko": "Short Korean tag when is_natural is false, else empty string",\n'
                '  "natural_examples": ["Natural example sentence 1", "Optional alternative 2"],\n'
                '  "explanation_ko": "Concise Korean tip explaining why the natural examples sound better",\n'
                '  "praise_ko": "Short Korean praise when is_natural is true",\n'
                '  "alternative_expressions": [{"en": "Paraphrase with the SAME meaning as the learner\'s message above (NOT a reply to your next question)", "ko": "한국어 뜻", "nuance": "더 정중한 표현 / 원어민 회화체 / 캐주얼 표현"}],\n'
                '  "reply": "In-character English reply (2-3 sentences)",\n'
                '  "korean_translation": "Natural Korean translation of reply",\n'
                '  "recommended_expressions": [{"en": "Useful natural English reply for the learner\'s NEXT turn answering your reply", "ko": "한국어 뜻", "nuance": "상황 뉘앙스 태그"}]\n'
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

        # Automatically persist awkward/corrected or improved alternative expressions for 7-day review
        saved_note = None
        if not feedback.get("is_natural") and feedback.get("natural_examples"):
            corr_exprs = [
                {
                    "en": ex,
                    "ko": "",
                    "nuance": feedback.get("detected_issue_ko") or "자연스러운 표현",
                }
                for ex in (feedback.get("natural_examples") or [])
                if str(ex or "").strip()
            ]
            saved_note = save_review_note(
                user_id=user_id,
                location_name_ko=location_name_ko,
                situation_title_ko=situation_ko or situation_en,
                kind="correction",
                user_sentence=user_text,
                recommended_expressions=corr_exprs,
                explanation_ko=feedback.get("explanation_ko") or "",
                detected_issue_ko=feedback.get("detected_issue_ko") or f"더 자연스러운 {lang_ko} 표현 추천",
                lang=lang,
            )
        elif feedback.get("is_natural") and feedback.get("alternative_expressions"):
            saved_note = save_review_note(
                user_id=user_id,
                location_name_ko=location_name_ko,
                situation_title_ko=situation_ko or situation_en,
                kind="alternative",
                user_sentence=user_text,
                recommended_expressions=feedback.get("alternative_expressions") or [],
                explanation_ko=feedback.get("praise_ko") or "같은 뜻으로 써볼 수 있는 더 자연스러운 대안 표현입니다.",
                detected_issue_ko="같은 뜻의 더 자연스러운 표현",
                lang=lang,
            )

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
            "review_saved": saved_note is not None,
            "review_count_7d": count_recent_review_notes(user_id, days=7, lang=lang),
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

    if action == "speak":
        src_text = str(payload.get("text") or "").strip()
        if not src_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"음성으로 읽어줄 {lang_ko} 문장을 입력해 주세요.",
            )
        voice = str(payload.get("voice") or "").strip() or None
        gender = str(payload.get("gender") or "").strip().lower() or None
        tone = str(payload.get("tone") or "").strip().lower() or None
        speech_res = await client.generate_speech(
            text=src_text,
            voice=voice,
            gender=gender,
            tone=tone,
            language=lang,
        )
        return {
            "action": "speak",
            **speech_res,
            **_model_info_dict(client),
        }

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"지원하지 않는 {profile['service_name_ko']} action입니다: {action}",
    )
