import math
from datetime import datetime, timezone
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.seed import (
    build_visible_category_order,
    format_service_display_name,
    get_service_categories,
)
from app.models.service import AIService
from app.models.usage import UserServiceStat
from app.schemas.service import (
    AIServiceItem,
    DashboardResponse,
    GlobalRecommendationItem,
    PersonalRecommendationItem,
)


def _ts(dt: datetime | None) -> float:
    if dt is None:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _compute_scores(
    stats_map: dict[int, tuple[int, int, datetime | None]],
    weight_click: float,
    weight_duration: float,
) -> dict[int, float]:
    if not stats_map:
        return {}
    log_clicks = {sid: math.log1p(max(0, vals[0])) for sid, vals in stats_map.items()}
    log_durations = {sid: math.log1p(max(0, vals[1])) for sid, vals in stats_map.items()}
    max_c = max(log_clicks.values(), default=0.0)
    max_t = max(log_durations.values(), default=0.0)

    scores: dict[int, float] = {}
    for sid in stats_map:
        c_hat = (log_clicks[sid] / max_c) if max_c > 0 else 0.0
        t_hat = (log_durations[sid] / max_t) if max_t > 0 else 0.0
        scores[sid] = round(weight_click * c_hat + weight_duration * t_hat, 6)
    return scores


def get_dashboard_data(db: Session, user_id: int) -> DashboardResponse:
    settings = get_settings()
    w_c = settings.REC_WEIGHT_CLICK
    w_t = settings.REC_WEIGHT_DURATION

    active_services = (
        db.query(AIService)
        .filter(AIService.is_active.is_(True))
        .order_by(AIService.default_order.asc(), AIService.id.asc())
        .all()
    )
    service_by_id = {svc.id: svc for svc in active_services}

    # Global aggregation across all users
    global_rows = (
        db.query(
            UserServiceStat.service_id,
            func.sum(UserServiceStat.click_count).label("clicks"),
            func.sum(UserServiceStat.total_duration_seconds).label("duration"),
            func.max(UserServiceStat.last_used_at).label("last_used_at"),
        )
        .group_by(UserServiceStat.service_id)
        .all()
    )
    global_stats: dict[int, tuple[int, int, datetime | None]] = {}
    for row in global_rows:
        if row.service_id in service_by_id:
            clicks = int(row.clicks or 0)
            duration = int(row.duration or 0)
            if clicks > 0 or duration > 0:
                global_stats[row.service_id] = (clicks, duration, row.last_used_at)

    global_scores = _compute_scores(global_stats, w_c, w_t)
    ranked_global_ids = sorted(
        global_stats.keys(),
        key=lambda sid: (
            -global_scores[sid],
            -_ts(global_stats[sid][2]),
            service_by_id[sid].default_order,
        ),
    )

    global_top3: list[GlobalRecommendationItem] = []
    for sid in ranked_global_ids[:3]:
        svc = service_by_id[sid]
        clicks, duration, _ = global_stats[sid]
        global_top3.append(
            GlobalRecommendationItem(
                id=svc.id,
                slug=svc.slug,
                name=format_service_display_name(svc.slug, svc.name),
                description=svc.description,
                icon_key=svc.icon_key,
                badge_color=svc.badge_color,
                route_path=svc.route_path,
                total_clicks=clicks,
                total_duration_seconds=duration,
                score=global_scores[sid],
                is_fallback=False,
            )
        )

    used_global_ids = {item.id for item in global_top3}
    for svc in active_services:
        if len(global_top3) >= 3:
            break
        if svc.id not in used_global_ids:
            global_top3.append(
                GlobalRecommendationItem(
                    id=svc.id,
                    slug=svc.slug,
                    name=format_service_display_name(svc.slug, svc.name),
                    description=svc.description,
                    icon_key=svc.icon_key,
                    badge_color=svc.badge_color,
                    route_path=svc.route_path,
                    total_clicks=0,
                    total_duration_seconds=0,
                    score=0.0,
                    is_fallback=True,
                )
            )
            used_global_ids.add(svc.id)

    # Personal aggregation for current user
    personal_rows = (
        db.query(UserServiceStat)
        .filter(UserServiceStat.user_id == user_id)
        .all()
    )
    personal_stats: dict[int, tuple[int, int, datetime | None]] = {}
    for row in personal_rows:
        if row.service_id in service_by_id and (
            row.click_count > 0 or row.total_duration_seconds > 0
        ):
            personal_stats[row.service_id] = (
                row.click_count,
                row.total_duration_seconds,
                row.last_used_at,
            )

    personal_scores = _compute_scores(personal_stats, w_c, w_t)
    ranked_personal_ids = sorted(
        personal_stats.keys(),
        key=lambda sid: (
            -personal_scores[sid],
            -_ts(personal_stats[sid][2]),
            service_by_id[sid].default_order,
        ),
    )

    personal_top3: list[PersonalRecommendationItem] = []
    for sid in ranked_personal_ids[:3]:
        svc = service_by_id[sid]
        clicks, duration, _ = personal_stats[sid]
        personal_top3.append(
            PersonalRecommendationItem(
                id=svc.id,
                slug=svc.slug,
                name=format_service_display_name(svc.slug, svc.name),
                description=svc.description,
                icon_key=svc.icon_key,
                badge_color=svc.badge_color,
                route_path=svc.route_path,
                my_clicks=clicks,
                my_duration_seconds=duration,
                score=personal_scores[sid],
                is_fallback=False,
            )
        )

    used_personal_ids = {item.id for item in personal_top3}
    fallback_candidates = [service_by_id[g.id] for g in global_top3] + active_services
    for svc in fallback_candidates:
        if len(personal_top3) >= 3:
            break
        if svc.id not in used_personal_ids:
            personal_top3.append(
                PersonalRecommendationItem(
                    id=svc.id,
                    slug=svc.slug,
                    name=format_service_display_name(svc.slug, svc.name),
                    description=svc.description,
                    icon_key=svc.icon_key,
                    badge_color=svc.badge_color,
                    route_path=svc.route_path,
                    my_clicks=0,
                    my_duration_seconds=0,
                    score=0.0,
                    is_fallback=True,
                )
            )
            used_personal_ids.add(svc.id)

    all_services = []
    for svc in active_services:
        my_clicks, my_duration, _ = personal_stats.get(svc.id, (0, 0, None))
        total_clicks, total_duration, _ = global_stats.get(svc.id, (0, 0, None))
        all_services.append(
            AIServiceItem.model_validate(svc).model_copy(
                update={
                    "name": format_service_display_name(svc.slug, svc.name),
                    "categories": get_service_categories(svc.slug),
                    "my_clicks": my_clicks,
                    "my_duration_seconds": my_duration,
                    "total_clicks": total_clicks,
                    "total_duration_seconds": total_duration,
                }
            )
        )

    return DashboardResponse(
        personal_top3=personal_top3,
        global_top3=global_top3,
        all_services=all_services,
        category_order=build_visible_category_order([svc.categories for svc in all_services]),
    )
