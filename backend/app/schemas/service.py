from pydantic import BaseModel, ConfigDict, Field


class AIServiceItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    description: str
    icon_key: str
    badge_color: str
    route_path: str
    is_active: bool
    default_order: int
    categories: list[str] = Field(default_factory=lambda: ["기타"])
    my_clicks: int = 0
    my_duration_seconds: int = 0
    total_clicks: int = 0
    total_duration_seconds: int = 0


class PersonalRecommendationItem(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    icon_key: str
    badge_color: str
    route_path: str
    my_clicks: int
    my_duration_seconds: int
    score: float
    is_fallback: bool


class GlobalRecommendationItem(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    icon_key: str
    badge_color: str
    route_path: str
    total_clicks: int
    total_duration_seconds: int
    score: float
    is_fallback: bool


class DashboardResponse(BaseModel):
    personal_top3: list[PersonalRecommendationItem]
    global_top3: list[GlobalRecommendationItem]
    all_services: list[AIServiceItem]
    category_order: list[str] = Field(
        default_factory=lambda: ["그림", "게임", "주식", "일상생활", "역량강화"]
    )
