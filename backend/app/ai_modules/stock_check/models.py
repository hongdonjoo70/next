"""stock-check 전용 테이블. 다른 서비스 테이블과 섞이지 않게 이름에 app_stock_check_ 접두사를 씁니다.

코어 테이블(users 등)은 읽기만 하고 고치지 않습니다. users.id는 외래키로 "누가 조회했는지"만 연결합니다.
"""

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class StockCheckCorp(Base):
    """DART 상장사 목록 캐시. 매 요청마다 전체 목록(수 MB)을 받지 않으려고 저장해 둡니다."""

    __tablename__ = "app_stock_check_corp"

    corp_code: Mapped[str] = mapped_column(String(8), primary_key=True)
    stock_code: Mapped[str] = mapped_column(String(6), index=True)
    corp_name: Mapped[str] = mapped_column(String(100), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class StockCheckPrice(Base):
    """일별 시세 저장 (금융위 API). 지난 날짜의 시세는 바뀌지 않으므로 한 번 받으면 다시 받지 않습니다."""

    __tablename__ = "app_stock_check_price"

    # (종목코드, 날짜) 두 칸을 합쳐 기본키로 씁니다: 같은 종목의 같은 날 시세가 두 번 저장되지 않게.
    stock_code: Mapped[str] = mapped_column(String(6), primary_key=True)
    bas_dt: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class StockCheckResult(Base):
    """체크 결과 저장. 같은 글을 다시 넣으면 AI를 다시 부르지 않고 이 결과를 돌려줍니다 (월 1만 원 이하 목표)."""

    __tablename__ = "app_stock_check_result"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    input_hash: Mapped[str] = mapped_column(String(64), index=True)  # 원문 대신 해시로 찾음
    result_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class StockCheckQuizCase(Base):
    """판단 훈련 사례. 한 번 만들면 여러 사람이 다시 씁니다 (DART·시세 호출 절약).

    문제 화면(question_json)과 정답 공개(reveal_json)를 따로 저장하는 이유:
    답하기 전 응답에는 question_json만 쓰므로, 미래 데이터·종목명이 실수로 섞여 나갈 길이 없습니다 (원칙 4).
    """

    __tablename__ = "app_stock_check_quiz_case"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # 추측할 수 없는 임의 값
    rcept_no: Mapped[str] = mapped_column(String(20), unique=True)  # 같은 공시로 문제를 두 번 만들지 않음
    stock_code: Mapped[str] = mapped_column(String(6))
    corp_name: Mapped[str] = mapped_column(String(100))
    event_date: Mapped[date] = mapped_column(Date)
    correct_choice: Mapped[str] = mapped_column(String(8))
    return_pct: Mapped[float] = mapped_column(Float)
    question_json: Mapped[str] = mapped_column(Text)  # QuizQuestion (가린 문제)
    reveal_json: Mapped[str] = mapped_column(Text)  # 정답·경로·사실·공개 차트
    model_answer: Mapped[str] = mapped_column(Text, default="")  # 처음 답할 때 한 번 만들어 저장 (AI 비용 절약)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class StockCheckQuizAnswer(Base):
    """이용자 답안. 같은 문제에는 한 번만 답할 수 있습니다 (답을 바꿔 가며 정답 찾기 방지)."""

    __tablename__ = "app_stock_check_quiz_answer"
    __table_args__ = (UniqueConstraint("user_id", "case_id", name="uq_app_stock_check_quiz_answer_user_case"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    case_id: Mapped[str] = mapped_column(String(32), ForeignKey("app_stock_check_quiz_case.id", ondelete="CASCADE"))
    choice: Mapped[str] = mapped_column(String(8))
    is_correct: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class StockCheckSimPlay(Base):
    """모의 대응 훈련 한 판. 사례는 판단 훈련 사례(quiz_case)를 그대로 씁니다.

    단계별 응답은 저장하지 않고, 저장된 주문 목록(orders_json)으로 매번 다시 계산합니다.
    같은 주문이면 늘 같은 체결이 나오므로 저장 공간을 아끼고, 앞 단계로 돌아가 주문을 바꾸는 것은 막힙니다.
    """

    __tablename__ = "app_stock_check_sim_play"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # 추측할 수 없는 임의 값
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    case_id: Mapped[str] = mapped_column(String(32), ForeignKey("app_stock_check_quiz_case.id", ondelete="CASCADE"))
    stage: Mapped[int] = mapped_column(Integer, default=0)  # 낸 주문 수 (3이면 종료)
    orders_json: Mapped[str] = mapped_column(Text, default="[]")  # [{"stage", "side", "amount", "all"}]
    explanation: Mapped[str] = mapped_column(Text, default="")  # 종료 후 AI 해설 (성공했을 때만 저장)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
