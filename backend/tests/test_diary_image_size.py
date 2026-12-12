"""그림일기 삽화는 화면에 보이는 삽화 영역 비율에 맞춰 생성합니다."""

import pytest

from app.ai_modules.picture_diary.handler import DIARY_DEFAULT_DISPLAY_SIZE, _diary_image_size
from app.core.openai_client import fit_image_size_to_display


class _Client:
    def __init__(self, provider: str):
        self.image_provider = provider


@pytest.mark.parametrize(
    "provider, display, expected",
    [
        # 데스크톱 삽화 영역(약 734x380, 가로로 긴 화면)
        ("openai", (734, 380), "1536x1024"),
        ("nvidia", (734, 380), "1408x704"),
        ("custom", (734, 380), "1408x704"),
        # 모바일처럼 폭이 좁은 화면(정사각형에 가까움)
        ("openai", (343, 380), "1024x1024"),
        ("nvidia", (343, 380), "960x1088"),
        # 크기 정보가 없으면 정사각형
        ("nvidia", (0, 0), "1024x1024"),
    ],
)
def test_fit_image_size_to_display(provider, display, expected):
    assert fit_image_size_to_display(provider, *display) == expected


def test_fitted_size_keeps_display_aspect_and_model_constraints():
    w, h = map(int, fit_image_size_to_display("nvidia", 734, 380).split("x"))
    assert w % 64 == 0 and h % 64 == 0
    assert 512 <= w <= 1536 and 512 <= h <= 1536
    assert abs((w / h) - (734 / 380)) < 0.1


def test_diary_uses_reported_display_size():
    payload = {"display_width": 343, "display_height": 380}
    assert _diary_image_size(_Client("nvidia"), payload) == "960x1088"


@pytest.mark.parametrize("payload", [{}, {"display_width": "abc"}, {"display_width": 0, "display_height": 380}])
def test_diary_default_is_desktop_display_box(payload):
    expected = fit_image_size_to_display("nvidia", *DIARY_DEFAULT_DISPLAY_SIZE)
    assert _diary_image_size(_Client("nvidia"), payload) == expected == "1408x704"
