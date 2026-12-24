"""타로 카드 뽑기 규칙 (코드가 정한다, AI 없음). 설계서 §11-2.

핵심
- 씨앗 = 날짜 | "tarot" | 사용자 번호 | 주제. 같은 날 같은 사람이 같은 주제로 다시 눌러도 같은 카드가 나온다
  → "원하는 카드가 나올 때까지 다시 뽑기"를 막는다.
- 화면에 펼친 22장의 i번째 자리 = 섞인 덱의 i번째 카드 (설계서 §12-3). 사용자가 고른 자리 번호(picks)가 곧 결과 카드다.
  서버는 고르기 전에 덱 순서를 알려 주지 않으므로, 화면에서 미리 카드를 알 수 없다.
- 처음 고른 자리는 db.py에 하루 동안 잠가 두어 '원하는 카드가 나올 때까지 다시 고르기'를 막는다.
- 사용자 번호는 씨앗에만 쓰고 AI에게 보내지 않는다.
- 주간·월간(§20)은 날짜 자리에 기간 씨앗(week:월요일, month:연-월)을 넣어 따로 섞는다. 오늘 덱은 예전과 똑같다.
"""

import hashlib
from dataclasses import dataclass
from datetime import date

from .period import Period, PeriodKind
from .tarot_cards import CARDS, ONE_POSITION, PERIOD_POSITIONS, POSITIONS, TOPICS, WHOLE_TOPIC, Card

SPREAD_SIZE = {"one": 1, "three": 3}


@dataclass(frozen=True)
class Drawn:
    card: Card
    reversed: bool
    position: str
    position_label: str


def _hash(*parts: str) -> bytes:
    return hashlib.sha256("|".join(parts).encode("utf-8")).digest()


def shuffled_deck(when: date | Period, user_id: int, topic: str) -> list[tuple[Card, bool]]:
    """하루(또는 한 주·한 달) 단위로 섞은 덱 22장과 각 카드의 방향(역방향이면 True)."""
    base = when.seed if isinstance(when, Period) else when.isoformat()
    seed = f"{base}|tarot|{user_id}|{topic}"
    # random.shuffle 대신 '카드마다 해시값을 매겨 정렬'한다: 서버를 다시 켜도, 서버가 여러 대여도 순서가 같다.
    order = sorted(CARDS, key=lambda c: _hash(seed, c.key))
    # 역방향은 약 1/3: 기분 환기용이라 무거운 해석 비율을 낮춘다.
    return [(c, _hash(seed, c.key, "reversed")[0] % 3 == 0) for c in order]


DECK_SIZE = len(CARDS)


def draw(when: date | Period, user_id: int, topic: str, spread: str, picks: list[int]) -> list[Drawn]:
    """고른 자리 번호(고른 순서대로)를 카드로 바꾼다. 세 장이면 고른 순서가 지금·조언·흐름(주간·월간은 초반·중반·후반)."""
    if len(picks) != SPREAD_SIZE[spread] or len(set(picks)) != len(picks):
        raise ValueError("picks 개수나 중복이 맞지 않습니다.")  # 스키마가 먼저 막으므로 실제로는 오지 않는다
    deck = shuffled_deck(when, user_id, topic)
    if isinstance(when, Period) and when.kind != "day":
        slots = [("period", f"{when.label}의 카드")] if spread == "one" else list(PERIOD_POSITIONS)
    else:
        slots = [ONE_POSITION] if spread == "one" else list(POSITIONS)
    return [Drawn(*deck[p], key, label) for p, (key, label) in zip(picks, slots)]


def restore(cards: list[dict]) -> list[Drawn]:
    """지난 기록(카드 번호·방향)을 다시 카드로 바꾼다 (§22). '오늘' 타로만 남기므로 자리는 오늘 자리다."""
    slots = [ONE_POSITION] if len(cards) == 1 else list(POSITIONS)
    by_number = {c.number: c for c in CARDS}
    return [Drawn(by_number[c["number"]], bool(c["reversed"]), key, label) for c, (key, label) in zip(cards, slots)]


def topic_label(topic: str, kind: PeriodKind) -> str:
    return WHOLE_TOPIC[kind] if topic == "today" and kind != "day" else TOPICS[topic]


def lock_topic(topic: str, kind: PeriodKind) -> str:
    """잠금 표의 주제 칸에 적을 값. 주간·월간은 'work:week'처럼 기간을 붙인다.

    표에 기간 칸을 새로 만들지 않는 이유: create_all은 이미 만들어진 표에 칸을 더하지 못한다(배포된 DB가 깨진다).
    기간을 붙이지 않으면 월요일의 오늘 타로와 그 주의 주간 타로(시작일이 같은 월요일)가 서로를 잠가 버린다.
    """
    return topic if kind == "day" else f"{topic}:{kind}"


def cache_key(topic: str, spread: str, drawn: list[Drawn]) -> str:
    """AI 문장 저장 키. 사용자 정보 없이 '주제·방식·카드와 방향'만 쓴다 (같은 조합이면 같은 글을 다시 씀)."""
    cards = ",".join(f"{d.card.key}{'-r' if d.reversed else ''}" for d in drawn)
    return f"{topic}-{spread}-{cards}"
