"""Unit and integration tests for EDA Tool (app-20) in OPENAI_MOCK_MODE."""
import base64
import io
import os

os.environ["OPENAI_MOCK_MODE"] = "true"

import openpyxl
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app


def _admin_headers(client: TestClient) -> dict[str, str]:
    settings = get_settings()
    resp = client.post(
        "/api/auth/login",
        json={"username": settings.ADMIN_USERNAME, "password": settings.ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _make_xlsx_b64(headers: list[str], rows: list[list[object]]) -> str:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_eda_tool_csv_excel_preview_analysis_and_ai_split():
    with TestClient(app) as client:
        headers = _admin_headers(client)

        # 1. Load a 120-row CSV and verify 100-line preview cap
        csv_lines = ["region,amount,status"]
        for i in range(1, 121):
            region = "Seoul" if i % 3 != 0 else "Busan"
            amount = 100 * (1 if i % 2 else 2)
            csv_lines.append(f"{region},{amount},OK")
        csv_b64 = base64.b64encode("\n".join(csv_lines).encode("utf-8")).decode("ascii")

        xlsx_b64 = _make_xlsx_b64(
            ["category", "price"],
            [["A", 10], ["A", 30], ["B", 20], ["B", 40]],
        )

        load_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "load_files",
                "replace": True,
                "files": [
                    {"filename": "sales.csv", "content_b64": csv_b64},
                    {"filename": "items.xlsx", "content_b64": xlsx_b64},
                ],
            },
            headers=headers,
        )
        assert load_res.status_code == 200, load_res.text
        load_data = load_res.json()["result"]
        assert len(load_data["loaded"]) == 2
        assert load_data["preview"]["row_count"] == 120
        assert len(load_data["preview"]["preview_rows"]) == 100

        csv_id = load_data["loaded"][0]["id"]
        xlsx_id = load_data["loaded"][1]["id"]

        # 1-b. Fetch distinct elements in chunks & verify in-memory cache hit on repeat call
        vals_res = client.post(
            "/api/ai-apps/app-20/run",
            json={"action": "get_column_values", "dataset_id": xlsx_id, "column": "category", "chunk_size": 2},
            headers=headers,
        )
        assert vals_res.status_code == 200, vals_res.text
        vals_body = vals_res.json()["result"]
        assert vals_body["cached"] is False
        assert vals_body["chunks_processed"] == 1 or vals_body["chunks_processed"] == 2
        assert {v["label"]: v["count"] for v in vals_body["values"]} == {"A": 2, "B": 2}

        vals_res2 = client.post(
            "/api/ai-apps/app-20/run",
            json={"action": "get_column_values", "dataset_id": xlsx_id, "column": "category", "chunk_size": 2},
            headers=headers,
        )
        assert vals_res2.status_code == 200
        assert vals_res2.json()["result"]["cached"] is True

        # 2. Analyze Excel dataset with main + sub column
        ana_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "analyze",
                "dataset_id": xlsx_id,
                "column": "category",
                "sub_column": "price",
                "bucket_size": 2,
            },
            headers=headers,
        )
        assert ana_res.status_code == 200, ana_res.text
        ana = ana_res.json()["result"]["analysis"]
        assert ana["main"]["distinct_count"] == 2
        assert ana["main"]["avg_count"] == 2.0
        assert ana["main"]["max_count"] == 2
        assert ana["main"]["min_count"] == 2
        assert len(ana["main"]["unit_buckets"]) == 2

        assert ana["sub"]["is_numeric"] is True
        assert ana["sub"]["count"] == 4
        assert ana["sub"]["sum"] == 100.0
        assert ana["sub"]["mean"] == 25.0
        assert ana["sub"]["cumulative_final"] == 100.0
        assert len(ana["sub"]["interval_stats"]) == 2
        assert ana["sub"]["interval_stats"][0]["sum"] == 40.0
        assert ana["sub"]["interval_stats"][1]["cumulative"] == 100.0
        assert len(ana["main"]["available_values"]) == 2

        # 2-b. Filter analysis to only category == 'A' -> both main & sub stats reflect only 'A'
        ana_a = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "analyze",
                "dataset_id": xlsx_id,
                "column": "category",
                "sub_column": "price",
                "bucket_size": 2,
                "selected_values": ["A"],
            },
            headers=headers,
        )
        assert ana_a.status_code == 200, ana_a.text
        ana_a_data = ana_a.json()["result"]["analysis"]
        assert ana_a_data["main"]["total_rows"] == 2
        assert ana_a_data["main"]["selected_values"] == ["A"]
        assert len(ana_a_data["main"]["available_values"]) == 2
        assert ana_a_data["sub"]["count"] == 2
        assert ana_a_data["sub"]["distinct_count"] == 2
        assert ana_a_data["sub"]["filter_column"] == "category"
        assert ana_a_data["sub"]["filter_label"] == "A"
        assert ana_a_data["sub"]["is_filtered"] is True
        assert ana_a_data["sub"]["filtered_row_count"] == 2
        assert len(ana_a_data["sub"]["item_counts"]) == 2
        assert ana_a_data["sub"]["interval_stats"][0]["count"] == 2
        assert ana_a_data["sub"]["sum"] == 40.0
        assert ana_a_data["sub"]["mean"] == 20.0
        assert ana_a_data["sub"]["cumulative_final"] == 40.0
        fp = ana_a_data["filtered_preview"]
        assert fp["total_rows"] == 2
        assert fp["shown_rows"] == 2
        assert fp["limit"] == 100
        assert all(r["category"] == "A" for r in fp["rows"])

        # 2-c. Verify filtered_preview caps at 100 lines on 120-row CSV
        ana_csv = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "analyze",
                "dataset_id": csv_id,
                "column": "region",
                "sub_column": "amount",
                "bucket_size": 10,
            },
            headers=headers,
        )
        assert ana_csv.status_code == 200, ana_csv.text
        fp_csv = ana_csv.json()["result"]["analysis"]["filtered_preview"]
        assert fp_csv["total_rows"] == 120
        assert fp_csv["shown_rows"] == 100
        assert len(fp_csv["rows"]) == 100

        # 3. AI Split CSV by region -> produces Seoul & Busan virtual CSV datasets
        split_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "ai_split",
                "dataset_id": csv_id,
                "criteria": "region 컬럼 기준으로 파일 분리",
            },
            headers=headers,
        )
        assert split_res.status_code == 200, split_res.text
        split_data = split_res.json()["result"]
        created = split_data["created_datasets"]
        assert len(created) == 2
        assert sum(d["row_count"] for d in created) == 120

        # 4. Immediately analyze one of the AI-split CSV files just like a loaded file
        split_first_id = created[0]["id"]
        split_ana = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "analyze",
                "dataset_id": split_first_id,
                "column": "region",
                "sub_column": "amount",
                "bucket_size": 10,
            },
            headers=headers,
        )
        assert split_ana.status_code == 200, split_ana.text
        assert split_ana.json()["result"]["analysis"]["main"]["distinct_count"] == 1

        # 5. Download split CSV
        dl_res = client.post(
            "/api/ai-apps/app-20/run",
            json={"action": "download_dataset", "dataset_id": split_first_id},
            headers=headers,
        )
        assert dl_res.status_code == 200, dl_res.text
        assert dl_res.json()["result"]["filename"].endswith(".csv")
        assert "region,amount,status" in dl_res.json()["result"]["content"]


def test_eda_tool_time_detection_and_manual_unit_update():
    """Verify automatic Time column detection on load, seconds derivation, manual override, and time-bucket analysis."""
    os.environ["OPENAI_MOCK_MODE"] = "true"
    with TestClient(app) as client:
        headers = _admin_headers(client)

        csv_lines = [
            "timestamp,elapsed_ms,cell_id,event_id",
            "2026-12-17 10:00:00.000,0,PCI_1,E1",
            "2026-12-17 10:00:04.500,4500,PCI_1,E2",
            "2026-12-17 10:00:12.000,12000,PCI_2,E1",
            "2026-12-17 10:00:25.000,25000,PCI_1,E3",
        ]
        csv_b64 = base64.b64encode("\n".join(csv_lines).encode("utf-8")).decode("ascii")

        load_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "load_files",
                "replace": True,
                "files": [{"filename": "nr_log.csv", "content_b64": csv_b64}],
            },
            headers=headers,
        )
        assert load_res.status_code == 200, load_res.text
        body = load_res.json()["result"]
        ds = body["loaded"][0]
        tc = ds["time_config"]
        assert tc["enabled"] is True
        assert tc["column"] == "timestamp"
        assert tc["unit"] == "datetime"
        assert tc["duration_sec"] == 25.0
        assert "time_sec" in ds["columns"]

        # Preview rows carry auto-derived time_sec
        pv_rows = body["preview"]["preview_rows"]
        assert [r["time_sec"] for r in pv_rows] == ["0", "4.5", "12", "25"]

        # Analyze uses 10s time buckets for PCI_1
        ana_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "analyze",
                "dataset_id": ds["id"],
                "column": "cell_id",
                "sub_column": "event_id",
                "bucket_size": 10,
                "selected_values": ["PCI_1"],
            },
            headers=headers,
        )
        assert ana_res.status_code == 200, ana_res.text
        sub = ana_res.json()["result"]["analysis"]["sub"]
        assert sub["interval_mode"] == "time_sec"
        assert sub["interval_unit_label"] == "10초"
        # 0~10s has 2 rows (0s, 4.5s), 10~20s has 0 rows, 20~30s has 1 row (25s)
        assert [b["count"] for b in sub["interval_stats"]] == [2, 0, 1]
        assert len(sub["available_values"]) == 3

        # Sub Column filter (event_id == 'E2') + specific Value Column (elapsed_ms) count/sum/mean
        sub_flt_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "analyze",
                "dataset_id": ds["id"],
                "column": "cell_id",
                "sub_column": "event_id",
                "value_column": "elapsed_ms",
                "bucket_size": 10,
                "selected_values": ["PCI_1"],
                "sub_selected_values": ["E2"],
            },
            headers=headers,
        )
        assert sub_flt_res.status_code == 200, sub_flt_res.text
        sub_flt = sub_flt_res.json()["result"]["analysis"]["sub"]
        assert sub_flt["is_sub_filtered"] is True
        assert sub_flt["sub_filter_label"] == "E2"
        assert sub_flt["metric_column"] == "elapsed_ms"
        assert sub_flt["count"] == 1
        assert sub_flt["sum"] == 4500.0
        assert sub_flt["mean"] == 4500.0
        assert sub_flt_res.json()["result"]["analysis"]["filtered_preview"]["total_rows"] == 1

        # Manual override: switch time column to elapsed_ms with unit 'ms'
        upd_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "update_time_config",
                "dataset_id": ds["id"],
                "time_column": "elapsed_ms",
                "time_unit": "ms",
            },
            headers=headers,
        )
        assert upd_res.status_code == 200, upd_res.text
        upd_body = upd_res.json()["result"]
        assert upd_body["dataset"]["time_config"]["column"] == "elapsed_ms"
        assert upd_body["dataset"]["time_config"]["unit"] == "ms"
        assert upd_body["dataset"]["time_config"]["detected_by"] == "manual"
        assert [r["time_sec"] for r in upd_body["preview"]["preview_rows"]] == ["0", "4.5", "12", "25"]

        # Disable time column -> falls back to row buckets
        off_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "update_time_config",
                "dataset_id": ds["id"],
                "time_column": "",
                "time_unit": "datetime",
            },
            headers=headers,
        )
        assert off_res.status_code == 200
        assert off_res.json()["result"]["dataset"]["time_config"]["enabled"] is False
        assert "time_sec" not in off_res.json()["result"]["dataset"]["columns"]


def test_eda_tool_ai_analyze_and_python_search_ra_sequence():
    """Verify AI sequence anomaly analysis, direct Python search, dataset saving, and AST sandbox."""
    os.environ["OPENAI_MOCK_MODE"] = "true"
    with TestClient(app) as client:
        headers = _admin_headers(client)

        csv_lines = [
            "timestamp,ue_context_id,event_id,result",
            # UE_OK: RA_001 -> RA_002 -> RA_003 -> RA_004 (SUCCESS) -> 정상 (제외되어야 함)
            "2026-12-17 12:00:00.000,UE_OK,RA_001,OK",
            "2026-12-17 12:00:01.000,UE_OK,RA_002,OK",
            "2026-12-17 12:00:02.000,UE_OK,RA_003,OK",
            "2026-12-17 12:00:03.000,UE_OK,RA_004,SUCCESS",
            # UE_MISS: RA_001 -> RA_002 -> RA_003 (RA_004 누락) -> 3행 모두 추출
            "2026-12-17 12:00:10.000,UE_MISS,RA_001,OK",
            "2026-12-17 12:00:11.000,UE_MISS,RA_002,OK",
            "2026-12-17 12:00:12.000,UE_MISS,RA_003,OK",
            # UE_FAIL: RA_001 -> RA_002 -> RA_003 -> RA_004 (FAIL) -> 4행 모두 추출
            "2026-12-17 12:00:20.000,UE_FAIL,RA_001,OK",
            "2026-12-17 12:00:21.000,UE_FAIL,RA_002,OK",
            "2026-12-17 12:00:22.000,UE_FAIL,RA_003,OK",
            "2026-12-17 12:00:23.000,UE_FAIL,RA_004,FAIL",
        ]
        csv_b64 = base64.b64encode("\n".join(csv_lines).encode("utf-8")).decode("ascii")

        load_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "load_files",
                "replace": True,
                "files": [{"filename": "ra_trace.csv", "content_b64": csv_b64}],
            },
            headers=headers,
        )
        assert load_res.status_code == 200, load_res.text
        ds_id = load_res.json()["result"]["loaded"][0]["id"]

        # 1. AI File Analysis & Python Search for RA_001..RA_003 -> missing RA_004 or RA_004 FAIL
        ai_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "ai_analyze_search",
                "dataset_id": ds_id,
                "query": "동일한 ue_context_id를 가지고, event_id가 RA_001, RA_002, RA_003 이후에 RA_004가 보이지 않거나 RA_004에 result가 FAIL인 경우 관련 로그를 모두 보여줘",
            },
            headers=headers,
        )
        assert ai_res.status_code == 200, ai_res.text
        search = ai_res.json()["result"]["search"]
        assert search["total_matched"] == 7  # 3 (UE_MISS) + 4 (UE_FAIL)
        matched_ues = {r["ue_context_id"] for r in search["matched_rows"]}
        assert matched_ues == {"UE_MISS", "UE_FAIL"}
        assert search["stats"]["missing_count"] == 1
        assert search["stats"]["fail_count"] == 1

        # 2. Direct Python search + save as dataset
        py_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "python_search",
                "dataset_id": ds_id,
                "code": "def search(rows):\n    m = [r for r in rows if r.get('result') == 'FAIL']\n    return {'matched_rows': m, 'summary': f'{len(m)}건'}\n",
                "save_as_dataset": True,
            },
            headers=headers,
        )
        assert py_res.status_code == 200, py_res.text
        py_body = py_res.json()["result"]
        assert py_body["search"]["total_matched"] == 1
        assert py_body["created_dataset"] is not None
        assert py_body["created_dataset"]["row_count"] == 1

        # 3. Sandbox blocks dangerous imports
        bad_res = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "python_search",
                "dataset_id": ds_id,
                "code": "import os\ndef search(rows): return rows",
            },
            headers=headers,
        )
        assert bad_res.status_code == 400


def test_eda_tool_splitter_and_time_detector_branches(monkeypatch):
    import asyncio
    from app.ai_modules.eda_tool import splitter, time_detector
    from app.core.config import get_settings

    # splitter helpers & all _eval_rule operators
    assert splitter._strip_code_fences('```json\n{"a":1}\n```') == '{"a":1}'
    assert splitter._strip_code_fences("plain") == "plain"
    assert splitter._safe_filename("a/b:c", "fb") == "a_b_c.csv"
    assert splitter._safe_filename("   ", "fb") == "fb.csv"
    assert splitter._to_float_or_none("1,234.5%") == 1234.5
    assert splitter._to_float_or_none("abc") is None
    assert splitter._to_float_or_none(None) is None

    row = {"val": "50", "txt": "ERROR timeout"}
    assert splitter._eval_rule(row, {"column": "val", "op": ">", "value": 40}) is True
    assert splitter._eval_rule(row, {"column": "val", "op": ">=", "value": 50}) is True
    assert splitter._eval_rule(row, {"column": "val", "op": "<", "value": 60}) is True
    assert splitter._eval_rule(row, {"column": "val", "op": "<=", "value": 50}) is True
    assert splitter._eval_rule(row, {"column": "val", "op": ">", "value": "nan_x"}) is False
    assert splitter._eval_rule(row, {"column": "val", "op": "==", "value": "50"}) is True
    assert splitter._eval_rule(row, {"column": "val", "op": "!=", "value": "10"}) is True
    assert splitter._eval_rule(row, {"column": "txt", "op": "contains", "value": "error"}) is True
    assert splitter._eval_rule(row, {"column": "txt", "op": "startswith", "value": "ERR"}) is True
    assert splitter._eval_rule(row, {"column": "txt", "op": "endswith", "value": "out"}) is True
    assert splitter._eval_rule(row, {"column": "txt", "op": "regex", "value": r"ERR\w+"}) is True
    assert splitter._eval_rule(row, {"column": "txt", "op": "regex", "value": "[bad("}) is False
    assert splitter._eval_rule(row, {"column": "txt", "op": "unsupported", "value": "x"}) is False

    # _mock_split_plan numeric threshold branch
    plan_num = splitter._mock_split_plan("m.csv", ["val", "name"], "val 50 이상 분리")
    assert plan_num["mode"] == "rules"
    assert plan_num["rules"][0]["op"] == ">="

    # generate_and_apply_split non-mock rules execution + validation
    class _FakeSplitAi:
        provider = "openai"
        default_model = "fake"
        _mock_mode = False

        def __init__(self, reply):
            self.reply = reply

        async def chat_completion(self, **kwargs):
            return self.reply

    fake_settings = get_settings().model_copy(update={"OPENAI_MOCK_MODE": False})
    monkeypatch.setattr(splitter, "get_settings", lambda: fake_settings)

    res_split = asyncio.run(
        splitter.generate_and_apply_split(
            filename="m.csv",
            columns=["val", "name"],
            rows=[{"val": "10", "name": "a"}, {"val": "80", "name": "b"}],
            criteria="val 50 이상",
            ai_client=_FakeSplitAi(
                '```json\n{"mode":"rules","rules":[{"filename":"high.csv","column":"val","op":">=","value":50}],"default_filename":"low.csv"}\n```'
            ),
        )
    )
    assert {f["filename"]: len(f["rows"]) for f in res_split["split_files"]} == {"high.csv": 1, "low.csv": 1}

    # Fuzzy group_by fallback when column not in columns
    res_fb = asyncio.run(
        splitter.generate_and_apply_split(
            filename="m.csv",
            columns=["val", "name"],
            rows=[{"val": "10", "name": "a"}],
            criteria="split",
            ai_client=_FakeSplitAi('{"mode":"group_by","column":"missing_col"}'),
        )
    )
    assert len(res_fb["split_files"]) == 1

    # time_detector helpers & non-mock AI path
    assert time_detector._strip_code_fences("```json\n{}\n```") == "{}"
    assert time_detector._parse_numeric_raw("") is None
    assert time_detector._parse_numeric_raw("12.5ms") == 12.5
    assert time_detector._parse_numeric_raw("nope") is None
    assert time_detector._parse_datetime_to_seconds("") is None
    assert time_detector._parse_datetime_to_seconds("2026-12-17T10:00:00Z") is not None
    assert time_detector._parse_datetime_to_seconds("10:05:30") == 36330.0
    assert time_detector.parse_value_to_seconds(None, "s") is None
    assert time_detector.parse_value_to_seconds("1700000000", "datetime") == 1700000000.0
    assert time_detector.parse_value_to_seconds("not-a-time", "datetime") is None
    assert time_detector.parse_value_to_seconds("10:00:00", "s") == 36000.0

    for name, vals, expected in [
        ("ts_ns", [1], "ns"),
        ("ts_us", [1], "us"),
        ("ts_ms", [1], "ms"),
        ("dur_min", [1], "min"),
        ("dur_hr", [1], "hour"),
        ("dur_sec", [1], "s"),
        ("epoch", [1e18], "ns"),
        ("epoch", [1e15], "us"),
        ("epoch", [1e12], "ms"),
        ("epoch", [100], "s"),
    ]:
        assert time_detector._guess_numeric_unit(name, vals) == expected

    h_empty = time_detector.heuristic_detect_time_column([], [])
    assert h_empty["has_time"] is False
    h_num = time_detector.heuristic_detect_time_column(["time_ms", "v"], [{"time_ms": "10", "v": "a"}, {"time_ms": "20", "v": "b"}])
    assert h_num["has_time"] is True and h_num["unit"] == "ms"
    h_none = time_detector.heuristic_detect_time_column(["label"], [{"label": "foo"}])
    assert h_none["has_time"] is False

    summary = time_detector._build_100_line_summary(["a"], [{"a": "x" * 30}] * 10, max_chars=50)
    assert "문자 한도" in summary

    monkeypatch.setattr(time_detector, "get_settings", lambda: fake_settings)
    ai_ok = asyncio.run(
        time_detector.detect_time_column_with_ai(
            filename="t.csv",
            columns=["ts", "v"],
            rows=[{"ts": "100", "v": "1"}],
            ai_client=_FakeSplitAi('```json\n{"has_time":true,"column":"ts","unit":"ms","reason":"ok"}\n```'),
        )
    )
    assert ai_ok["detected_by"] == "ai" and ai_ok["unit"] == "ms"

    ai_no = asyncio.run(
        time_detector.detect_time_column_with_ai(
            filename="t.csv",
            columns=["ts", "v"],
            rows=[{"ts": "100", "v": "1"}],
            ai_client=_FakeSplitAi('{"has_time":false,"column":null,"unit":"bad"}'),
        )
    )
    assert ai_no["has_time"] is False

    # apply_time_seconds when no values parse cleanly
    cols = ["ts", "time_sec"]
    rows = [{"ts": "abc", "time_sec": "0"}]
    tc_empty = time_detector.apply_time_seconds(cols, rows, time_column="ts", time_unit="invalid_unit")
    assert tc_empty["enabled"] is False
    assert "time_sec" not in cols


def test_eda_tool_parser_python_search_and_handler_errors(monkeypatch):
    import pytest
    from app.ai_modules.eda_tool import parser, python_search

    # parser edge cases
    assert parser.parse_tabular_file("empty.csv", base64.b64encode(b"").decode("ascii")) == ([], [])
    cols, rows = parser.parse_tabular_file("ok.csv", base64.b64encode(b"a,b\n1,2\n\n").decode("ascii"))
    assert cols == ["a", "b"] and len(rows) == 1
    with pytest.raises(ValueError):
        parser.parse_tabular_file("old.xls", base64.b64encode(b"123").decode("ascii"))
    buf = io.BytesIO()
    wb = openpyxl.Workbook()
    wb.save(buf)
    wb.close()
    assert parser.parse_tabular_file("empty.xlsx", base64.b64encode(buf.getvalue()).decode("ascii")) == ([], [])
    assert "a,b" in parser.rows_to_csv_text(cols, rows)

    # python_search sandbox & helper validation
    assert python_search._strip_code_fences("```python\nx=1\n```") == "x=1"
    with pytest.raises(ValueError):
        python_search._validate_safe_ast("def search(rows): return (")
    with pytest.raises(ValueError):
        python_search._validate_safe_ast("def search(rows): return rows.__class__")
    with pytest.raises(ValueError):
        python_search._validate_safe_ast("def search(rows): return eval('1')")
    with pytest.raises(ValueError):
        python_search.execute_python_search("def other(rows): return rows", [{"a": "1"}], ["a"])

    out = python_search.execute_python_search(
        "def search(rows):\n    return [r for r in rows if r['a'] == '1']\n",
        [{"a": "1"}, {"a": "2"}],
        ["a"],
    )
    assert out["total_matched"] == 1

    # API error branches
    with TestClient(app) as client:
        headers = _admin_headers(client)
        assert client.post("/api/ai-apps/app-20/run", json={"action": "unknown"}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-20/run", json={"action": "load_files", "files": []}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-20/run", json={"action": "analyze", "dataset_id": "missing"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-20/run", json={"action": "download_dataset", "dataset_id": "missing"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-20/run", json={"action": "delete_dataset", "dataset_id": "missing"}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-20/run", json={"action": "init"}, headers=headers).status_code == 200
        assert client.post("/api/ai-apps/app-20/run", json={"action": "clear_all"}, headers=headers).status_code == 400

        # Handler validation + dataset lifecycle (load, preview, column values cache, time config, search save, remove/clear)
        assert client.post(
            "/api/ai-apps/app-20/run",
            json={"action": "load_files", "files": [{"filename": "empty.csv", "content_b64": ""}]},
            headers=headers,
        ).status_code == 400

        csv_b64 = base64.b64encode(b"ts,group,val\n10,A,100\n20,B,200\n30,A,300\n").decode("ascii")
        loaded = client.post(
            "/api/ai-apps/app-20/run",
            json={"action": "load_files", "replace": True, "files": [{"filename": "sample.csv", "content_b64": csv_b64}]},
            headers=headers,
        )
        assert loaded.status_code == 200
        ds_id = loaded.json()["result"]["loaded"][0]["id"]

        assert client.post("/api/ai-apps/app-20/run", json={"action": "get_preview", "dataset_id": "missing"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-20/run", json={"action": "get_preview", "dataset_id": ds_id, "limit": 2}, headers=headers).status_code == 200

        assert client.post("/api/ai-apps/app-20/run", json={"action": "get_column_values", "dataset_id": "missing", "column": "group"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-20/run", json={"action": "get_column_values", "dataset_id": ds_id, "column": "nope"}, headers=headers).status_code == 400
        cv1 = client.post("/api/ai-apps/app-20/run", json={"action": "get_column_values", "dataset_id": ds_id, "column": "group"}, headers=headers).json()["result"]
        cv2 = client.post("/api/ai-apps/app-20/run", json={"action": "get_column_values", "dataset_id": ds_id, "column": "group"}, headers=headers).json()["result"]
        assert cv1["cached"] is False and cv2["cached"] is True

        assert client.post("/api/ai-apps/app-20/run", json={"action": "update_time_config", "dataset_id": "missing"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-20/run", json={"action": "update_time_config", "dataset_id": ds_id, "time_column": "nope"}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-20/run", json={"action": "update_time_config", "dataset_id": ds_id, "time_column": "ts", "time_unit": "ms"}, headers=headers).status_code == 200
        assert client.post("/api/ai-apps/app-20/run", json={"action": "update_time_config", "dataset_id": ds_id, "time_column": ""}, headers=headers).status_code == 200

        assert client.post("/api/ai-apps/app-20/run", json={"action": "analyze", "dataset_id": ds_id, "column": "nope"}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-20/run", json={"action": "analyze", "dataset_id": ds_id, "column": "group", "sub_column": "nope"}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-20/run", json={"action": "analyze", "dataset_id": ds_id, "column": "group", "value_column": "nope"}, headers=headers).status_code == 400

        assert client.post("/api/ai-apps/app-20/run", json={"action": "ai_split", "dataset_id": "missing", "criteria": "group"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-20/run", json={"action": "ai_split", "dataset_id": ds_id, "criteria": ""}, headers=headers).status_code == 400

        assert client.post("/api/ai-apps/app-20/run", json={"action": "ai_analyze_search", "dataset_id": "missing", "query": "A"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-20/run", json={"action": "ai_analyze_search", "dataset_id": ds_id, "query": ""}, headers=headers).status_code == 400
        ai_srch = client.post(
            "/api/ai-apps/app-20/run",
            json={"action": "ai_analyze_search", "dataset_id": ds_id, "query": "group이 A인 행", "save_as_dataset": True},
            headers=headers,
        )
        assert ai_srch.status_code == 200

        assert client.post("/api/ai-apps/app-20/run", json={"action": "python_search", "dataset_id": "missing", "code": "x"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-20/run", json={"action": "python_search", "dataset_id": ds_id, "code": ""}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-20/run", json={"action": "python_search", "dataset_id": ds_id, "code": "def search(rows): return eval('1')"}, headers=headers).status_code == 400
        py_srch = client.post(
            "/api/ai-apps/app-20/run",
            json={
                "action": "python_search",
                "dataset_id": ds_id,
                "code": "def search(rows):\n    return [r for r in rows if r['group'] == 'A']\n",
                "save_as_dataset": True,
            },
            headers=headers,
        )
        assert py_srch.status_code == 200
        saved_id = py_srch.json()["result"]["created_dataset"]["id"]

        dl = client.post("/api/ai-apps/app-20/run", json={"action": "download_dataset", "dataset_id": saved_id}, headers=headers)
        assert dl.status_code == 200 and "group" in dl.json()["result"]["content"]
        assert client.post("/api/ai-apps/app-20/run", json={"action": "remove_dataset", "dataset_id": saved_id}, headers=headers).status_code == 200
        assert client.post("/api/ai-apps/app-20/run", json={"action": "clear_datasets"}, headers=headers).json()["result"]["datasets"] == []


def test_eda_tool_python_search_sandbox_and_ai_generation(monkeypatch):
    import asyncio
    import json
    import pytest
    from types import SimpleNamespace
    from app.ai_modules.eda_tool import python_search as ps

    rows = [{"id": "1", "val": "1,200%", "msg": "FAIL timeout"}, {"id": "2", "val": "bad", "msg": "OK"}]
    cols = ["id", "val", "msg"]

    with pytest.raises(ValueError, match="입력해 주세요"):
        ps.execute_python_search("   ", rows, cols)
    with pytest.raises(ValueError, match="문법 오류"):
        ps.execute_python_search("def search(rows:", rows, cols)
    with pytest.raises(ValueError, match="import"):
        ps.execute_python_search("import sys\nresult = rows", rows, cols)
    with pytest.raises(ValueError, match="이중 언더스코어"):
        ps.execute_python_search("result = rows.__class__", rows, cols)
    with pytest.raises(ValueError, match="내부 식별자"):
        ps.execute_python_search("result = __builtins__", rows, cols)
    with pytest.raises(ValueError, match="허용되지 않습니다"):
        ps.execute_python_search("result = eval('1+1')", rows, cols)
    with pytest.raises(ValueError, match="코드 실행 오류"):
        ps.execute_python_search("x = 1 / 0\nresult = []", rows, cols)
    with pytest.raises(ValueError, match="search\\(rows\\) 실행 오류"):
        ps.execute_python_search("def search(rows):\n    return 1 / 0", rows, cols)
    with pytest.raises(ValueError, match="함수를 정의하거나"):
        ps.execute_python_search("x = 1", rows, cols)

    r_list = ps.execute_python_search(
        "```python\nprint('hi', to_float('1,200%'), to_float('bad', -1), to_float(None, 0))\nresult = [dict(r, extra='1') for r in rows]\n```",
        rows,
        cols,
        max_rows=1,
    )
    assert r_list["truncated"] is True and r_list["total_matched"] == 2
    assert "extra" in r_list["columns"]
    assert "hi 1200.0 -1 0" in r_list["stdout"]

    r_dict = ps.execute_python_search("result = {'rows': rows[:1], 'summary': 'one', 'stats': {'n': 1}}", rows, cols)
    assert r_dict["total_matched"] == 1 and r_dict["summary"] == "one"

    r_scalar = ps.execute_python_search("result = 42", rows, cols)
    assert r_scalar["summary"] == "42"

    r_matched = ps.execute_python_search("matched_rows = rows[:1]", rows, cols)
    assert r_matched["total_matched"] == 1

    kw_gen = ps._mock_generate_search_code(cols, "msg에서 'timeout' 찾기")
    assert "timeout" in kw_gen["code"]
    gen_fallback = ps._mock_generate_search_code(cols, "상위 로그 확인")
    assert "rows[:100]" in gen_fallback["code"]

    with pytest.raises(ValueError, match="비어 있습니다"):
        asyncio.run(ps.generate_python_search_with_ai(filename="a.csv", columns=[], rows=[], query="q", ai_client=None))
    with pytest.raises(ValueError, match="입력해 주세요"):
        asyncio.run(ps.generate_python_search_with_ai(filename="a.csv", columns=cols, rows=rows, query=" ", ai_client=None))

    monkeypatch.setattr(ps, "get_settings", lambda: SimpleNamespace(OPENAI_MOCK_MODE=False))

    class FakeAI:
        _mock_mode = False

        def __init__(self, reply):
            self._reply = reply

        async def chat_completion(self, **_kw):
            return self._reply

    ok_ai = asyncio.run(
        ps.generate_python_search_with_ai(
            filename="a.csv",
            columns=cols,
            rows=rows,
            query="FAIL 찾기",
            ai_client=FakeAI(json.dumps({"explanation": "설명", "code": "def search(rows): return rows"})),
        )
    )
    assert ok_ai["explanation"] == "설명" and "def search" in ok_ai["code"]

    with pytest.raises(ValueError, match="생성하지 못했습니다"):
        asyncio.run(
            ps.generate_python_search_with_ai(
                filename="a.csv",
                columns=cols,
                rows=rows,
                query="FAIL 찾기",
                ai_client=FakeAI(json.dumps({"explanation": "빈코드", "code": ""})),
            )
        )

