import json
from datetime import date
from types import SimpleNamespace

from app.ai_modules.plana import tutor_analysis


def _project(**overrides):
    values = {
        "id": 1,
        "idea": "업무 개선",
        "created_at": None,
        "department": "",
        "overview": "",
        "market_analysis": "",
        "expected_effect": "",
        "schedule": "",
        "team": "",
        "org_info": "{}",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_rule_items_reports_missing_content_and_team():
    project = _project(schedule="1주차: 준비\n2주차: 실행")

    items = tutor_analysis.rule_items(project)

    assert {item["id"] for item in items} == {
        "no_members",
        "few_steps",
        "overview_short",
        "effect_no_number",
        "analysis_short",
    }


def test_rule_items_detects_ghost_assignees_and_people_count_mismatch():
    project = _project(
        overview="추진을 위해 팀원 3명을 투입합니다.",
        schedule="1주차: 준비\n2주차: 실행\n3주차: 점검\n4주차: 보고",
        expected_effect="목표 10% 개선",
        market_analysis="현재 절차의 문제와 개선 필요성을 충분히 설명하는 현황 분석입니다.",
        org_info=json.dumps(
            {
                "team_members": [{"name": "민지"}],
                "team_assign": ["삭제된 담당자", "", "", ""],
            }
        ),
    )

    items = tutor_analysis.rule_items(project)

    assert "ghost_assignee" in {item["id"] for item in items}
    assert "people_mismatch" in {item["id"] for item in items}
    assert "unassigned" in {item["id"] for item in items}


def test_rule_items_returns_empty_for_a_complete_consistent_project():
    project = _project(
        overview="팀원 1명이 업무 절차를 점검하고 개선안을 적용하는 계획입니다. " * 3,
        schedule="1주차: 준비\n2주차: 실행\n3주차: 점검\n4주차: 보고",
        expected_effect="처리 시간을 10% 줄이는 것을 목표로 합니다.",
        market_analysis="현황과 개선 필요성, 실행 조건을 정리한 충분한 분석 내용입니다. " * 2,
        org_info=json.dumps(
            {
                "team_members": [{"name": "민지"}],
                "team_assign": ["민지", "민지", "민지", "민지"],
            }
        ),
    )

    assert tutor_analysis.rule_items(project) == []


def test_clean_ai_requires_evidence_limits_items_and_normalizes_severity():
    items = tutor_analysis.clean_ai(
        {
            "items": [
                {"title": "근거 없음", "detail": "삭제", "evidence": "", "severity": "high"},
                {
                    "title": "확인 필요",
                    "detail": "내용을 확인합니다.",
                    "evidence": "원문 근거",
                    "severity": "urgent",
                },
                {
                    "title": "예산 검토",
                    "detail": "비용 기준을 검토합니다.",
                    "evidence": "예산은 별도 승인합니다.",
                    "severity": "high",
                },
                {
                    "title": "네 번째",
                    "detail": "목록 한도를 넘습니다.",
                    "evidence": "추가 근거",
                    "severity": "low",
                },
            ]
        }
    )

    assert [item["title"] for item in items] == ["확인 필요", "예산 검토"]
    assert [item["sev"] for item in items] == ["mid", "high"]
    assert all(item["ai"] for item in items)
    assert items[0]["id"].startswith("ai_")


def test_loads_rejects_malformed_and_wrong_shaped_json():
    default = []

    assert tutor_analysis.loads("{", default) is default
    assert tutor_analysis.loads('{"unexpected": true}', default) is default
    assert tutor_analysis.loads('["ok"]', default) == ["ok"]


def test_view_counts_dismissed_and_unseen_items():
    items = [{"id": "one"}, {"id": "two"}]
    row = SimpleNamespace(
        items=json.dumps(items),
        dismissed=json.dumps(["one"]),
        seen=False,
    )

    result = tutor_analysis.view(row)

    assert result == {
        "ok": True,
        "items": [{"id": "two"}],
        "ignored": 1,
        "unseen": 1,
        "analyzed": True,
    }


def test_over_limit_expires_old_day_counts_and_enforces_daily_cap(monkeypatch):
    class FixedDate:
        @staticmethod
        def today():
            return date(2026, 12, 22)

    monkeypatch.setattr(tutor_analysis, "date", FixedDate)
    monkeypatch.setattr(
        tutor_analysis,
        "_used",
        {("old-user", "2026-12-21"): 30},
    )

    assert tutor_analysis.over_limit("user-1") is False
    for _ in range(tutor_analysis.DAILY_LIMIT - 1):
        assert tutor_analysis.over_limit("user-1") is False
    assert tutor_analysis.over_limit("user-1") is True
    assert ("old-user", "2026-12-21") not in tutor_analysis._used


def test_ai_items_skips_mock_runtime_without_requesting_ai(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("mock mode must not call the AI client")

    monkeypatch.setattr(tutor_analysis, "over_limit", fail_if_called)
    runtime = SimpleNamespace(mock=True, client=SimpleNamespace())

    assert tutor_analysis.ai_items(_project(), 1, runtime) == []
