"""입출력 형식(스키마). 라우터가 요청을 DailyPauseRequest로 검사해 틀리면 422를 돌려준다."""

from datetime import date
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field, RootModel, computed_field, model_validator

from .clock import today_kst
from .grades import overall_grade
from .decor import DECOR_IDS
from .garden import CHOSEN_IDS, FLOWERS, MISSION_IDS, POT_STYLE_IDS
from .tarot import DECK_SIZE, SPREAD_SIZE
from .work_style_questions import QUESTIONS, TEST_ID


# ---------- 요청 ----------
PeriodKind = Literal["day", "week", "month"]


class PeriodFields(BaseModel):
    """운세 기간 3단계(설계서 §14). 두 칸을 보내지 않으면 지금까지처럼 '오늘' 운세다."""

    period: PeriodKind = "day"
    # 0 이번, 1 다음. 지난 기간은 열지 않기로 합의해 0·1만 받는다.
    offset: int = Field(default=0, ge=0, le=1)

    @model_validator(mode="after")
    def _day_has_no_next(self):
        if self.period == "day" and self.offset:
            raise ValueError("오늘 운세에는 '다음'이 없습니다.")
        return self


class ZodiacRequest(PeriodFields):
    mode: Literal["zodiac"]
    birth_month: int = Field(ge=1, le=12)
    birth_day: int = Field(ge=1, le=31)

    @model_validator(mode="after")
    def _real_date(self):
        # 4/31, 2/30 같은 없는 날짜를 막는다. 윤년인 2000년으로 확인해 2/29는 허용한다.
        try:
            date(2000, self.birth_month, self.birth_day)
        except ValueError as exc:
            raise ValueError("존재하지 않는 날짜입니다.") from exc
        return self


class SajuRequest(PeriodFields):
    mode: Literal["saju"]
    birth_date: date
    # 시각을 모르는 사람이 많아 선택 입력. 없으면 시주를 계산하지 않는다.
    birth_hour: Optional[int] = Field(default=None, ge=0, le=23)

    @model_validator(mode="after")
    def _date_range(self):
        if not date(1900, 1, 1) <= self.birth_date <= today_kst():
            raise ValueError("생년월일은 1900-01-01부터 오늘까지만 입력할 수 있습니다.")
        return self


# 요청 하나에 기능이 여러 개라 mode 값으로 어느 모델로 검사할지 고른다(discriminated union).
# RootModel을 쓰는 이유: 라우터는 request_model.model_validate(payload) 한 번만 부르므로,
# 모드가 여러 개여도 "모델 하나"로 감싸 두어야 하기 때문.
class TestListRequest(BaseModel):
    mode: Literal["test_list"]


class TestSubmitRequest(BaseModel):
    mode: Literal["test_submit"]
    test_id: Literal[TEST_ID]  # type: ignore[valid-type]  # 지금은 테스트가 하나뿐
    # 5단계 척도 답 40개. 값은 A쪽이 +2, B쪽이 -2. 개수와 범위가 틀리면 라우터가 422로 막는다.
    answers: list[Annotated[int, Field(ge=-2, le=2)]] = Field(
        min_length=len(QUESTIONS), max_length=len(QUESTIONS)
    )


TarotSpread = Literal["one", "three"]  # 한 장 / 세 장(지금·조언·흐름)
TarotTopic = Literal["today", "work", "relation"]


class TarotTodayRequest(PeriodFields):
    """오늘(또는 그 주·그 달) 이미 뽑았는지 묻기. 뽑았으면 섞기·펼치기를 건너뛰고 결과를 바로 보여 준다."""

    mode: Literal["tarot_today"]
    spread: TarotSpread
    topic: TarotTopic


class TarotRequest(PeriodFields):
    mode: Literal["tarot"]
    spread: TarotSpread
    topic: TarotTopic
    # 펼친 22장 중 고른 자리 번호(0~21), 고른 순서대로. 개수는 방식(1 또는 3)과 같아야 한다.
    picks: list[Annotated[int, Field(ge=0, le=DECK_SIZE - 1)]] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def _picks_match_spread(self):
        if len(self.picks) != SPREAD_SIZE[self.spread]:
            raise ValueError("고른 카드 수가 방식과 맞지 않습니다.")
        if len(set(self.picks)) != len(self.picks):
            raise ValueError("같은 자리를 두 번 고를 수 없습니다.")
        return self


# ---------- 쉼 화분 (§13) ----------
class GardenRequest(BaseModel):
    """지금 화분·도감·뱃지 조회."""

    mode: Literal["garden"]


class GardenPlantRequest(BaseModel):
    mode: Literal["garden_plant"]
    seed: Literal["random", "chosen"]
    # 직접 고를 수 있는 꽃은 '선택 꽃' 10종뿐이다. 무작위 꽃 이름을 보내 골라 심는 것을 여기서 막는다(422).
    flower: Optional[Literal[CHOSEN_IDS]] = None  # type: ignore[valid-type]

    @model_validator(mode="after")
    def _flower_matches_seed(self):
        if self.seed == "chosen" and self.flower is None:
            raise ValueError("심을 꽃을 골라 주세요.")
        if self.seed == "random" and self.flower is not None:
            raise ValueError("무작위 씨앗은 꽃을 고르지 않습니다.")
        return self


class GardenWaterRequest(BaseModel):
    mode: Literal["garden_water"]


class GardenKeepRequest(BaseModel):
    """만개한 꽃 계속 키우기 (§23). 화분을 비우고 새 씨앗을 심으려면 garden_collect."""

    mode: Literal["garden_keep"]


class GardenCollectRequest(BaseModel):
    mode: Literal["garden_collect"]


class GardenClaimRequest(BaseModel):
    """완료한 미션의 물 받기 (§13-11). 완료 여부는 서버가 다시 판정하므로 화면이 보낸 값을 믿지 않는다."""

    mode: Literal["garden_claim"]
    mission_id: Literal[MISSION_IDS]  # type: ignore[valid-type]  # 없는 미션은 422
    # 포털 미션이면 서비스 slug. 쉼표 안 미션은 비워 둔다.
    target: Optional[str] = Field(default=None, max_length=64)


class GardenPotStyleRequest(BaseModel):
    """화분 디자인 고르기 (§13-13). 없는 디자인은 422, 잠긴 디자인은 서버가 다시 판정해 ok=false."""

    mode: Literal["garden_pot_style"]
    pot_style: Literal[POT_STYLE_IDS]  # type: ignore[valid-type]


# ---------- 쉼 화분 전시관 (§15) ----------
FLOWER_IDS: tuple[str, ...] = tuple(FLOWERS)


class GardenShowcaseSetRequest(BaseModel):
    """전시 켜기·끄기, 별명·대표 꽃 바꾸기. 별명 규칙·도감에 있는지는 서버 코드가 판정해 reason으로 답한다."""

    mode: Literal["garden_showcase_set"]
    is_on: bool
    # None이면 저장된 별명을 그대로 쓴다. 길이 상한은 넉넉히(정리 전 공백 포함) 두고, 실제 2~10자 규칙은 showcase.py가 본다.
    nickname: Optional[str] = Field(default=None, max_length=30)
    # 없는 꽃 이름은 422, 4개 이상도 422
    flowers: list[Literal[FLOWER_IDS]] = Field(default_factory=list, max_length=3)  # type: ignore[valid-type]

    @model_validator(mode="after")
    def _no_duplicate_flowers(self):
        if len(set(self.flowers)) != len(self.flowers):
            raise ValueError("같은 꽃을 두 번 고를 수 없습니다.")
        return self


class GardenShowcaseListRequest(BaseModel):
    mode: Literal["garden_showcase_list"]
    sort: Literal["recent", "hearts"] = "recent"
    page: int = Field(default=0, ge=0, le=500)


class GardenHeartRequest(BaseModel):
    mode: Literal["garden_heart"]
    showcase_id: str = Field(min_length=1, max_length=24)


# ---------- 쉼 포인트와 화분 장식 (§17) ----------
class GardenDecorBuyRequest(BaseModel):
    """장식 교환. 없는 장식은 422, 포인트가 모자라거나 같은 장식을 6개 가졌으면 서버가 판정해 ok=false."""

    mode: Literal["garden_decor_buy"]
    decor_id: Literal[DECOR_IDS]  # type: ignore[valid-type]


# piece_id: 가진 장식 하나하나의 번호 (§17-11). 남의 번호인지·6개를 넘는지는 서버가 기록으로 판정한다.
PieceId = Annotated[int, Field(ge=1)]


class GardenDecorPlaceRequest(BaseModel):
    """가진 장식 놓기(placed=true) 또는 빼기(false)."""

    mode: Literal["garden_decor_place"]
    piece_id: PieceId
    placed: bool


class GardenDecorMoveRequest(BaseModel):
    """놓은 장식 옮기기 (§17-9). x·y는 화분 그림 칸(120 × 150) 안의 정수, 둘 다 null이면 제자리로."""

    mode: Literal["garden_decor_move"]
    piece_id: PieceId
    x: Optional[int] = Field(default=None, ge=0, le=120)
    y: Optional[int] = Field(default=None, ge=0, le=150)

    @model_validator(mode="after")
    def _both_or_neither(self):
        if (self.x is None) != (self.y is None):
            raise ValueError("x와 y는 함께 보내거나 둘 다 비워야 합니다.")
        return self


class GardenDecorPoseRequest(BaseModel):
    """놓은 장식 좌우 반전·회전 (§17-10). flip·angle 모두 필수, 각도는 0~359 정수(시계 방향)."""

    mode: Literal["garden_decor_pose"]
    piece_id: PieceId
    flip: bool
    angle: int = Field(ge=0, le=359)


# ---------- 지난 운세 (§22) ----------
# 누구의 기록인지는 요청에 없다: 로그인 정보로만 정해 남의 기록을 달라고 할 수 없게 한다.
class HistoryRequest(BaseModel):
    """한 달치 달력."""

    mode: Literal["history"]
    month: str = Field(pattern=r"^20\d{2}-(0[1-9]|1[0-2])$")


class HistoryDayRequest(BaseModel):
    mode: Literal["history_day"]
    day: date


class HistorySetRequest(BaseModel):
    mode: Literal["history_set"]
    is_on: bool


class HistoryDeleteRequest(BaseModel):
    """하루치 또는 전부 지우기. day를 빠뜨린 실수로 전부 지워지지 않게, 전부 지우려면 all=true를 꼭 보내야 한다."""

    mode: Literal["history_delete"]
    day: Optional[date] = None
    all: bool = False

    @model_validator(mode="after")
    def _one_target(self):
        if (self.day is not None) == self.all:
            raise ValueError("하루(day)와 전부(all) 중 하나만 골라야 합니다.")
        return self


AnyRequest = Annotated[
    Union[
        ZodiacRequest,
        SajuRequest,
        TestListRequest,
        TestSubmitRequest,
        TarotTodayRequest,
        TarotRequest,
        GardenRequest,
        GardenPlantRequest,
        GardenWaterRequest,
        GardenCollectRequest,
        GardenKeepRequest,
        GardenClaimRequest,
        GardenPotStyleRequest,
        GardenShowcaseSetRequest,
        GardenShowcaseListRequest,
        GardenHeartRequest,
        GardenDecorBuyRequest,
        GardenDecorPlaceRequest,
        GardenDecorMoveRequest,
        GardenDecorPoseRequest,
        HistoryRequest,
        HistoryDayRequest,
        HistorySetRequest,
        HistoryDeleteRequest,
    ],
    Field(discriminator="mode"),
]


class DailyPauseRequest(RootModel[AnyRequest]):
    pass


# ---------- 응답 ----------
class Scores(BaseModel):
    overall: int = Field(ge=30, le=100)  # 총운만 100점 단위 (설계서 §16). 나머지는 별 5개.
    work: int = Field(ge=1, le=5)
    relation: int = Field(ge=1, le=5)
    rest: int = Field(ge=1, le=5)

    # computed_field: 저장하지 않고 overall에서 계산해 응답(JSON)에 함께 싣는 칸.
    # 단계 규칙을 화면이 따로 갖지 않게 서버가 계산해 준다.
    @computed_field
    @property
    def overall_grade(self) -> int:
        return overall_grade(self.overall)[0]

    @computed_field
    @property
    def overall_label(self) -> str:
        return overall_grade(self.overall)[1]


class Lucky(BaseModel):
    color: str
    number: int
    keyword: str


class ZodiacSign(BaseModel):
    key: str
    name: str
    symbol: str
    period: str


class PeriodDayOut(BaseModel):
    date: str
    weekday: str  # 월~일
    overall: int  # 그날 일간 총운 (오늘 운세와 같은 값, 30~100)
    relation_key: Optional[str] = None  # 사주만: 그날 일진과 나의 관계

    @computed_field
    @property
    def grade(self) -> int:
        return overall_grade(self.overall)[0]

    @computed_field
    @property
    def label(self) -> str:
        return overall_grade(self.overall)[1]


class PeriodResultFields(BaseModel):
    """주간·월간에서만 채워진다. 일간이면 period="day"이고 나머지는 비어 있다."""

    period: PeriodKind = "day"
    offset: int = 0
    range_start: str = ""
    range_end: str = ""
    days: list[PeriodDayOut] = Field(default_factory=list)
    best_days: list[str] = Field(default_factory=list)  # 힘내기 좋은 날
    rest_days: list[str] = Field(default_factory=list)  # 쉬어 가기 좋은 날
    relation_counts: dict[str, int] = Field(default_factory=dict)  # 사주만: 관계 key → 일수


class ZodiacResult(PeriodResultFields):
    mode: Literal["zodiac"] = "zodiac"
    date: str
    sign: ZodiacSign
    scores: Scores
    lucky: Lucky
    message: str
    message_source: Literal["ai", "fallback"]


class PillarInfo(BaseModel):
    hanja: str
    hangul: str
    stem_element: str  # 예: "화(불)"
    yin_yang: Literal["양", "음"]


class DayPillarInfo(PillarInfo):
    image: str  # 예: "세상을 비추는 태양"
    keywords: list[str]


class HourPillarInfo(PillarInfo):
    time_range: str  # 예: "11~13시"


class RelationInfo(BaseModel):
    key: str
    label: str
    description: str


class SajuResult(PeriodResultFields):
    mode: Literal["saju"] = "saju"
    date: str
    day_pillar: DayPillarInfo
    hour_pillar: Optional[HourPillarInfo]
    today_pillar: PillarInfo
    relation: RelationInfo
    scores: Scores
    lucky: Lucky
    message: str
    message_source: Literal["ai", "fallback"]


# ---------- 성향테스트 응답 ----------
class QuestionOut(BaseModel):
    # 축·성향 글자는 보내지 않는다: 답하기 전에 어느 쪽이 어떤 성향인지 보이면 결과가 흔들린다.
    id: str
    text: str
    a: str
    b: str


class ScaleOption(BaseModel):
    value: int
    label: str


class TestInfo(BaseModel):
    id: str
    title: str
    description: str
    notice: str
    scale: list[ScaleOption]
    questions: list[QuestionOut]


class TestListResult(BaseModel):
    mode: Literal["test_list"] = "test_list"
    tests: list[TestInfo]


class AxisOut(BaseModel):
    key: str
    name: str
    left_letter: str
    left_name: str
    right_letter: str
    right_name: str
    left_percent: float
    letter: str
    strength: Literal["balanced", "slight", "clear"]
    strength_label: str  # 예: "약간 계획 먼저 쪽", "두 성향을 오가는 균형형"


class SceneOut(BaseModel):
    key: str
    label: str
    text: str


class TypeOut(BaseModel):
    code: str
    name: str
    summary: str
    strengths: list[str]
    cautions: list[str]
    scenes: list[SceneOut]
    roles: list[str]
    rest: str


class PeerOut(BaseModel):
    code: str
    name: str
    text: str  # 잘 맞는 이유 또는 함께 일하는 팁


class TestSubmitResult(BaseModel):
    mode: Literal["test_submit"] = "test_submit"
    test_id: str
    type: TypeOut
    axes: list[AxisOut]
    mate: PeerOut
    clash: PeerOut
    notice: str


# ---------- 타로 응답 ----------
class TarotCardOut(BaseModel):
    position: str  # 한 장: today / period, 세 장: now·advice·flow / early·middle·late(주간·월간)
    position_label: str
    number: int
    roman: str
    key: str
    name: str
    name_en: str
    symbol: str
    reversed: bool
    orientation_label: str  # "정방향" / "역방향 · 점검할 때"
    keywords: list[str]
    meaning: str
    image: str  # 그림 파일 번호 "00"~"21" (화면이 tarot/<번호>.jpg를 보여 줌)


class TarotResult(BaseModel):
    mode: Literal["tarot"] = "tarot"
    date: str
    spread: Literal["one", "three"]
    topic: str
    topic_label: str
    cards: list[TarotCardOut]
    message: str
    message_source: Literal["ai", "fallback"]
    notice: str
    period: PeriodKind = "day"
    offset: int = 0
    period_label: str = "오늘"  # 오늘 / 이번 주 / 다음 달 …
    range_start: str = ""  # 주간·월간에서만 채운다
    range_end: str = ""
    locked: bool  # True면 오늘(그 기간에) 이미 고른 카드를 돌려준 것 (새로 보낸 picks는 쓰지 않음)
    attribution: str  # 카드 그림 출처 표기


class TarotTodayResult(BaseModel):
    mode: Literal["tarot_today"] = "tarot_today"
    drawn: bool
    result: Optional[TarotResult]


class HistoryScore(BaseModel):
    """달력 칸의 총운. 단계·이름은 저장하지 않고 다른 화면과 같은 규칙으로 계산한다."""

    overall: int

    @computed_field
    @property
    def grade(self) -> int:
        return overall_grade(self.overall)[0]

    @computed_field
    @property
    def label(self) -> str:
        return overall_grade(self.overall)[1]


class HistoryCell(BaseModel):
    date: str
    zodiac: Optional[HistoryScore] = None
    saju: Optional[HistoryScore] = None
    tarot_count: int = 0


class HistoryResult(BaseModel):
    mode: Literal["history"] = "history"
    is_on: bool
    total: int  # 남아 있는 내 기록 수 (「전부 지우기」를 보여 줄지 정함)
    month: str
    today: str
    first_month: str  # 넘겨 볼 수 있는 가장 오래된 달 (보관 1년)
    days: list[HistoryCell]  # 기록이 있는 날만


class HistoryTarot(BaseModel):
    spread: Literal["one", "three"]
    topic: str
    topic_label: str
    cards: list[TarotCardOut]
    message: str
    message_source: Literal["ai", "fallback"]


class HistoryDayResult(BaseModel):
    mode: Literal["history_day"] = "history_day"
    date: str
    zodiac: Optional[Scores] = None
    saju: Optional[Scores] = None
    tarot: list[HistoryTarot] = Field(default_factory=list)


class HistorySetResult(BaseModel):
    mode: Literal["history_set"] = "history_set"
    is_on: bool


class HistoryDeleteResult(BaseModel):
    mode: Literal["history_delete"] = "history_delete"
    removed: int


class FlowerInfo(BaseModel):
    id: str
    name: str
    group: Literal["random", "chosen"]
    meaning: str  # 화면은 피운 꽃의 꽃말만 보여 준다
    meaning_line: str


class PotOut(BaseModel):
    pot_no: int
    seed_kind: Literal["random", "chosen"]
    flower: str  # 그림용 꽃 id (무작위 씨앗도 보냄)
    flower_name: Optional[str]  # 무작위 씨앗은 만개 전까지 null: 화면에 이름만 숨긴다
    drops: int
    stage: int  # 0 씨앗 ~ 6 만개
    stage_name: str
    next_stage_at: Optional[int]  # 다음 단계가 되는 누적 방울 수 (만개면 null)
    bloom_at: int
    cheer: str  # 화분 아래 응원 글귀 (물 줄 때마다 바뀜)
    meaning: Optional[str]  # 꽃말: 만개했을 때만
    meaning_line: Optional[str]
    kept: bool  # 만개 뒤 「계속 키우기」를 골랐는지 (§23)
    kept_days: Optional[int]  # 만개한 날을 1일째로 센 날수
    extra_waters: int  # 만개 뒤에 준 물


class CollectionOut(BaseModel):
    flower: str
    name: str
    group: Literal["random", "chosen"]
    first_bloomed_on: str
    count: int
    meaning: str
    meaning_line: str


class BadgeOut(BaseModel):
    id: str
    kind: Literal["flower", "grand"]
    flower: Optional[str]
    name: str
    earned_on: str
    # 뱃지 통계 (§13-12): 숫자만 싣고 다른 사람 정보는 싣지 않는다
    holders: int
    my_rank: int
    percent: Optional[int]  # 화분을 심어 본 사람이 5명 미만이면 null


class MissionOut(BaseModel):
    id: str
    slot: int
    title: str
    target: str  # 「물 받기」 때 그대로 돌려보낼 값 (포털 미션의 서비스 slug)
    service_name: Optional[str]  # 완료한 서비스, 아직이면 권하는 서비스
    route: Optional[str]  # 그 서비스 주소 (포털 미션)
    tab: Optional[str]  # 그 일을 하는 쉼표 탭 (쉼표 안 미션)
    done: bool
    claimed: bool
    available: bool  # 포털 이용 기록을 읽지 못했으면 false


class PotStyleOut(BaseModel):
    id: str
    kind: Literal["milestone", "flower"]
    name: str
    unlocked: bool
    unlock_text: str  # 잠겨 있으면 여는 방법 안내


class MyShowcaseOut(BaseModel):
    """내 전시 설정 (§15). 한 번도 켜지 않았으면 is_on=false, nickname=null."""

    is_on: bool
    nickname: Optional[str]
    flowers: list[str]
    hearts_total: int
    hearts_today: int


class PointsOut(BaseModel):
    earned: int  # 지금까지 받은 포인트 (기록에서 계산)
    spent: int  # 교환에 쓴 포인트
    balance: int


class DecorOut(BaseModel):
    id: str
    name: str
    kind: Literal["soil", "ground", "air"]  # 모양 종류 (그림 크기·처음 놓일 곳)
    price: int
    theme: Literal["", "christmas"]  # 교환소에서 따로 묶는 주제 (없으면 빈 글자)
    owned_count: int  # 가진 개수 (같은 장식은 6개까지)


class DecorPieceOut(BaseModel):
    """가진 장식 하나 (§17-11). 위치(x, y)는 화분 그림 칸(120 × 150) 좌표, 각도는 0~359(시계 방향)."""

    id: int  # 장식 번호. 0이면 아직 옮기지 않은 옛 기록(전시 카드에만 나옴)
    decor_id: str
    placed: bool
    x: int
    y: int
    flip: bool
    angle: int


class GardenState(BaseModel):
    pot: Optional[PotOut]
    today_waters: int
    daily_limit: int
    base_water: int  # 미션 없이 매일 받는 물
    water_left: int  # 지금 줄 수 있는 물 (기본 + 받은 미션 − 오늘 준 물)
    test_mode: bool  # 물 제한 없는 테스트 모드인지 (미리보기 서버 전용, 화면에 표시)
    missions: list[MissionOut]
    collection: list[CollectionOut]
    badges: list[BadgeOut]
    catalog: list[FlowerInfo]  # 꽃 20종 이름표 (그림은 화면이 id로 그린다)
    message: str
    pot_style: str  # 지금 쓰는 화분 디자인 (§13-13)
    pot_styles: list[PotStyleOut]  # 화분 25종과 열림 여부
    my_showcase: MyShowcaseOut  # 전시관 설정 (§15)
    points: PointsOut  # 쉼 포인트 (§17)
    decor: list[DecorOut]  # 장식 16종과 가진 개수
    decor_pieces: list[DecorPieceOut]  # 가진 장식 전부: 놓은 것(그리는 순서) 먼저, 그다음 안 놓은 것 (§17-11)
    decor_max_placed: int  # 한 화분에 함께 놓을 수 있는 수 (6)
    decor_max_per_item: int  # 같은 장식을 가질 수 있는 수 (6)


GardenReason = Literal[
    "pot_exists", "no_pot", "bloomed", "daily_limit", "no_water", "duplicate", "not_bloomed", "not_done", "claimed",
    "pot_locked", "nickname_invalid", "nickname_banned", "nickname_taken", "flower_not_collected",
    "points_short", "decor_max", "decor_full", "decor_not_owned", "decor_not_placed",
]


class GardenResult(BaseModel):
    """화분 요청의 공통 응답. 막힌 요청도 오류가 아니라 ok=false와 이유로 돌려준다."""

    mode: Literal[
        "garden", "garden_plant", "garden_water", "garden_collect", "garden_keep", "garden_claim", "garden_pot_style", "garden_showcase_set",
        "garden_decor_buy", "garden_decor_place", "garden_decor_move", "garden_decor_pose",
    ]
    ok: bool
    reason: Optional[GardenReason]
    stage_up: bool
    new_badges: list[BadgeOut]
    new_pot_styles: list[str]  # 이번에 새로 열린 화분 id (만개할 때)
    points_gained: int  # 이번 요청으로 늘어난 포인트 (물 주기로 단계가 오르거나, 만개해 새 뱃지를 받을 때)
    garden: GardenState


class ShowcasePotOut(BaseModel):
    stage: int
    stage_name: str
    flower: str  # 그림용 꽃 id
    flower_name: Optional[str]  # 무작위 씨앗은 만개 전까지 null (내 화면과 같은 규칙)


class ShowcaseCardOut(BaseModel):
    """전시관 카드 한 장. user_id·포털 아이디는 싣지 않는다."""

    showcase_id: str
    nickname: str
    pot: Optional[ShowcasePotOut]  # null이면 「잠시 쉬는 중」
    pot_style: str
    decor_pieces: list[DecorPieceOut]  # 놓은 장식만, 그리는 순서대로 (§17-11)
    flowers: list[str]
    badge_count: int
    book_count: int
    hearts: int
    hearted_today: bool  # 내가 오늘 이 화분에 하트를 보냈는지
    is_mine: bool


class ShowcaseListResult(BaseModel):
    mode: Literal["garden_showcase_list"] = "garden_showcase_list"
    sort: Literal["recent", "hearts"]
    page: int
    items: list[ShowcaseCardOut]
    has_more: bool


class HeartResult(BaseModel):
    mode: Literal["garden_heart"] = "garden_heart"
    ok: bool
    reason: Optional[Literal["already", "own", "not_found"]]
    showcase_id: str
    hearts: int
    hearted_today: bool


# AI에게 받는 형식. 필드에 기본값을 두지 않아야(=required) 제공자의 strict 스키마 규칙과 맞는다.
class FortuneText(BaseModel):
    message: str
