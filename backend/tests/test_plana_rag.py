from app.ai_modules.plana import rag


def test_load_chunks_reads_sorted_nonempty_paragraphs_from_txt_files(tmp_path, monkeypatch):
    (tmp_path / "b.txt").write_text("첫 문단\n\n  \n둘째 문단  \n", encoding="utf-8")
    (tmp_path / "a.txt").write_text("[공통] 기본 원칙\n", encoding="utf-8")
    (tmp_path / "ignored.md").write_text("읽지 않음", encoding="utf-8")
    (tmp_path / "ignored.TXT").write_text("읽지 않음", encoding="utf-8")
    monkeypatch.setattr(rag, "KNOWLEDGE_DIR", str(tmp_path))

    assert rag.load_chunks() == [
        ("a.txt", "[공통] 기본 원칙"),
        ("b.txt", "첫 문단"),
        ("b.txt", "둘째 문단"),
    ]


def test_load_chunks_returns_empty_when_knowledge_directory_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(rag, "KNOWLEDGE_DIR", str(tmp_path / "missing"))

    assert rag.load_chunks() == []


def test_grams_ignores_whitespace_and_short_strings():
    assert rag.grams("출근  관리\n계획") == {"출근", "근관", "관리", "리계", "계획"}
    assert rag.grams("한") == set()


def test_search_docs_applies_min_score_k_and_stable_tie_order(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("출근 관리 기준을 지킵니다.", encoding="utf-8")
    (tmp_path / "b.txt").write_text("출근 관리 방법을 정합니다.", encoding="utf-8")
    (tmp_path / "c.txt").write_text("다른 업무 내용입니다.", encoding="utf-8")
    monkeypatch.setattr(rag, "KNOWLEDGE_DIR", str(tmp_path))

    result = rag.search_docs("출근 관리", k=1, min_score=3)

    assert len(result) == 1
    assert result[0][1:] == ("a.txt", "출근 관리 기준을 지킵니다.")
    assert rag.search_docs("출근 관리", min_score=4) == []


def test_build_knowledge_includes_common_and_relevant_docs_without_duplicates(
    tmp_path, monkeypatch
):
    common = "[공통] 문서 작성에서는 사실과 수치를 확인합니다."
    relevant = "기획서 일정은 8주차까지 주차별로 작성합니다."
    (tmp_path / "guide.txt").write_text(
        f"{common}\n\n{relevant}\n\n관계없는 안내문입니다.", encoding="utf-8"
    )
    monkeypatch.setattr(rag, "KNOWLEDGE_DIR", str(tmp_path))

    result = rag.build_knowledge("기획서 일정", k=1)

    assert result.startswith("\n\n[참고 자료")
    assert result.count(common) == 1
    assert relevant in result
    assert rag.build_knowledge("기획서 일정", k=1, include_common=False) == (
        "\n\n[참고 자료 - 아래 규칙과 팁을 반드시 반영해서 작성해]\n" + relevant
    )


def test_build_knowledge_returns_empty_when_nothing_is_relevant(tmp_path, monkeypatch):
    (tmp_path / "guide.txt").write_text("일반적인 안내문입니다.", encoding="utf-8")
    monkeypatch.setattr(rag, "KNOWLEDGE_DIR", str(tmp_path))

    assert rag.build_knowledge("zzzzzz") == ""
