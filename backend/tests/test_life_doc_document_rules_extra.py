"""Extra unit tests for life_doc.document_rules (required docs, date_spans, sections, payment_total)."""

from datetime import date

from app.ai_modules.life_doc import document_rules as rules


TODAY = date(2026, 12, 1)


def test_extract_required_documents_inline_bullets_and_conflicts():
    # 1) Inline '구비서류:' + bullet continuation + conflict in caution -> check + excluded
    text = (
        "■ 신청 안내\n"
        "구비서류: 신분증 사본, 재직증명서\n"
        "- 통장 사본\n"
        "- 주민등록등본 (제출 불필요)\n"
        "\n"
        "■ 유의사항\n"
        "재직증명서는 제출할 필요 없습니다.\n"
        "가족관계증명서는 별도 제출 불필요합니다.\n"
    )
    sections = rules.split_sections(text)
    req, excl = rules.extract_required_documents(sections)
    by_name = {d["name"]: d for d in req}
    assert any("신분증" in k for k in by_name)
    assert any(d["requirement"] == "check" and "재직증명서" in d["name"] for d in req)
    assert any("가족관계증명서" in d["name"] for d in excl)

    # 2) No explicit docs list -> extracted from body mentions + conflict with negative mention
    text_mentions = (
        "■ 절차 안내\n"
        "신청 시 신분증 사본과 재직증명서를 제출해 주세요.\n"
        "■ 유의사항\n"
        "재직증명서는 제출할 필요 없습니다.\n"
        "가족관계증명서는 제출 불필요합니다.\n"
    )
    req2, excl2 = rules.extract_required_documents(rules.split_sections(text_mentions))
    assert any("신분증" in d["name"] for d in req2)
    assert any("재직증명서" in d["name"] and d["requirement"] == "check" for d in req2)
    assert any("가족관계증명서" in d["name"] for d in excl2)


def test_date_spans_sections_and_payment_total_branches():
    # date_spans: YYYY.MM.DD, MM월 DD일 (inferred), invalid calendar day skipped, range
    s = "접수 기간: 2026.12.05 ~ 2026.12.20, 참고: 2026-02-30, 추가 마감: 1월 15일, 발표: 12/28"
    spans = rules.date_spans(s, TODAY)
    iso_dates = [sp["date"].isoformat() for sp in spans]
    assert "2026-12-05" in iso_dates
    assert "2026-12-20" in iso_dates
    assert "2027-01-15" in iso_dates or "2026-01-15" in iso_dates

    # split_sections with multiple heading styles
    sec_text = (
        "안내문 제목\n"
        "1. 납부 안내\n"
        "수강료: 100,000원\n"
        "[제출 서류]\n"
        "- 신분증 사본\n"
        "■ 유의사항\n"
        "기한 내 미납 시 취소됩니다.\n"
    )
    secs = rules.split_sections(sec_text)
    cats = {sc["category"] for sc in secs}
    assert "docs" in cats and "caution" in cats

    # payment_total: confirmed multi-item sum vs blocked by receive/support/other/condition vs single item
    assert rules.payment_total("수강료: 100,000원\n납부 기한: 2026년 12월 25일", TODAY) is None

    multi = rules.payment_total(
        "■ 납부 안내\n수강료: 100,000원 (2026년 12월 25일까지 납부)\n교재비: 20,000원 (2026년 12월 25일까지 납부)\n",
        TODAY,
    )
    assert multi is not None and multi["amount"] == "120,000원"

    assert rules.payment_total("수강료: 100,000원\n교재비: 20,000원\n지원금: 30,000원\n납부 기한: 2026년 12월 25일", TODAY) is None
    assert rules.payment_total("수강료: 100,000원\n교재비: 20,000원\n분할 납부 가능\n납부 기한: 2026년 12월 25일", TODAY) is None
    assert rules.payment_total("수강료: 100,000원\n교재비: 20,000원\n참고: 5천원\n납부 기한: 2026년 12월 25일", TODAY) is None
    assert rules.payment_total("납부금: 100,000원\n교재비: 20,000원\n납부 기한: 2026년 12월 25일", TODAY) is None

    # _action_title helper
    assert rules._action_title({"context": "2026년 12월 25일까지 현장 방문 등록", "evidence": "2026년 12월 25일까지 현장 방문 등록"}, TODAY)
    assert rules._action_title({"context": "2026년 12월 25일까지 신청은", "evidence": "2026년 12월 25일까지 신청은"}, TODAY)
