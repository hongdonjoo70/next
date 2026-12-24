import asyncio
import io
import zipfile
from datetime import date
from types import SimpleNamespace

import pytest

from app.ai_modules.stock_check import providers


def _zip_with_legacy_xml() -> bytes:
    content = (
        b"<html><body>\n"
        + "공시 내용".encode("euc-kr")
        + b"&cr;<p>"
        + "추가".encode("euc-kr")
        + b"</p></body></html>"
    )
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("document.xml", content)
    return stream.getvalue()


def test_disclosure_text_decodes_legacy_xml_from_zip(monkeypatch):
    provider = providers.DartProvider("test-key")

    async def get_document(path, **params):
        assert path == "document.xml"
        assert params == {"rcept_no": "receipt-1"}
        return SimpleNamespace(content=_zip_with_legacy_xml())

    monkeypatch.setattr(provider, "_get", get_document)

    text = asyncio.run(provider.disclosure_text("receipt-1"))

    assert text is not None
    assert text.strip() == "공시 내용 추가"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b"<status>014</status>", None),
        (b"<status>020</status>", "DART 요청 제한 초과"),
    ],
)
def test_disclosure_text_distinguishes_missing_documents_from_rate_limits(
    monkeypatch, body, expected
):
    provider = providers.DartProvider("test-key")

    async def get_document(_path, **_params):
        return SimpleNamespace(content=body)

    monkeypatch.setattr(provider, "_get", get_document)

    if expected is None:
        assert asyncio.run(provider.disclosure_text("receipt-1")) is None
    else:
        with pytest.raises(RuntimeError, match=expected):
            asyncio.run(provider.disclosure_text("receipt-1"))


def test_financial_prefers_consolidated_data_and_uses_annual_values_as_cumulative(
    monkeypatch,
):
    provider = providers.DartProvider("test-key")
    response = {
        "status": "000",
        "list": [
            {
                "fs_div": "OFS",
                "account_nm": "매출액",
                "thstrm_amount": "100",
                "frmtrm_amount": "80",
                "rcept_no": "separate",
            },
            {
                "fs_div": "CFS",
                "account_nm": "수익(매출액)",
                "thstrm_amount": "2,000",
                "frmtrm_amount": "1,500",
                "rcept_no": "consolidated",
            },
        ],
    }

    async def get_financial(path, **params):
        assert path == "fnlttSinglAcnt.json"
        assert params["reprt_code"] == "11011"
        return SimpleNamespace(json=lambda: response)

    monkeypatch.setattr(provider, "_get", get_financial)

    financial = asyncio.run(provider.financial("corp-1", 2026, "연간"))

    assert financial.basis == "연결"
    assert financial.url.endswith("consolidated")
    assert financial.metrics["매출액"] == providers.MetricValue(
        current=2000,
        current_cum=2000,
        prior=1500,
        prior_cum=1500,
    )


def test_major_report_returns_exact_receipt_without_searching_corrections(monkeypatch):
    provider = providers.DartProvider("test-key")
    exact = {"rcept_no": "202612010001", "value": "original"}
    calls = []

    async def get_report(path, **params):
        calls.append((path, params))
        return SimpleNamespace(json=lambda: {"list": [exact]})

    monkeypatch.setattr(provider, "_get", get_report)

    result = asyncio.run(
        provider.major_report("cvbdIsDecsn", "corp-1", "20261201", "202612010001")
    )

    assert result == exact
    assert len(calls) == 1
    assert calls[0] == (
        "cvbdIsDecsn.json",
        {"corp_code": "corp-1", "bgn_de": "20261201", "end_de": "20261201"},
    )


@pytest.mark.parametrize(
    ("later_rows", "expected"),
    [
        (
            [{"rcept_no": "202612020001", "value": "corrected"}],
            {"rcept_no": "202612020001", "value": "corrected", "_corrected": True},
        ),
        (
            [{"rcept_no": "202612020001"}, {"rcept_no": "202612030001"}],
            None,
        ),
        ([], None),
    ],
)
def test_major_report_uses_only_one_unambiguous_later_correction(
    monkeypatch, later_rows, expected
):
    provider = providers.DartProvider("test-key")
    calls = []
    responses = [{"list": []}, {"list": later_rows}]

    async def get_report(path, **params):
        calls.append((path, params))
        return SimpleNamespace(json=lambda: responses[len(calls) - 1])

    monkeypatch.setattr(provider, "_get", get_report)

    result = asyncio.run(
        provider.major_report("cvbdIsDecsn", "corp-1", "20261201", "202612010001")
    )

    assert result == expected
    assert calls[0] == (
        "cvbdIsDecsn.json",
        {"corp_code": "corp-1", "bgn_de": "20261201", "end_de": "20261201"},
    )
    assert calls[1] == (
        "cvbdIsDecsn.json",
        {"corp_code": "corp-1", "bgn_de": "20261201", "end_de": "20270530"},
    )


def test_daily_prices_filters_partial_rows_and_sorts_by_date(monkeypatch):
    rows = [
        {
            "srtnCd": "005930",
            "basDt": "20261222",
            "mkp": "1,000",
            "hipr": "1,100",
            "lopr": "900",
            "clpr": "1,050",
            "trqu": "10",
            "mrktTotAmt": "20,000",
        },
        {
            "srtnCd": "0059300",
            "basDt": "20261221",
            "mkp": "1",
            "hipr": "1",
            "lopr": "1",
            "clpr": "1",
            "trqu": "1",
        },
        {
            "srtnCd": "005930",
            "basDt": "20261220",
            "mkp": "1",
            "hipr": "1",
            "lopr": "1",
            "clpr": "-",
            "trqu": "1",
        },
        {
            "srtnCd": "005930",
            "basDt": "20261219",
            "mkp": "800",
            "hipr": "900",
            "lopr": "700",
            "clpr": "850",
            "trqu": "20",
        },
    ]

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "response": {
                    "body": {"totalCount": "4", "items": {"item": rows}}
                }
            }

    class FakeAsyncClient:
        def __init__(self, timeout):
            assert timeout == 15.0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, params):
            assert url == providers.PRICE_URL
            assert params["likeSrtnCd"] == "005930"
            return FakeResponse()

    monkeypatch.setattr(providers.httpx, "AsyncClient", FakeAsyncClient)
    provider = providers.DartProvider("dart-key", "price-key")

    prices = asyncio.run(
        provider.daily_prices(
            "005930", date(2026, 12, 19), date(2026, 12, 22)
        )
    )

    assert [price.day for price in prices] == [
        date(2026, 12, 19),
        date(2026, 12, 22),
    ]
    assert prices[-1].close == 1050
    assert prices[-1].market_cap == 20_000


def test_dart_provider_corps_quiz_candidates_insider_disclosures_and_get_provider(monkeypatch):
    # Empty api key rejected
    with pytest.raises(RuntimeError, match="DART_API_KEY"):
        providers.DartProvider("")

    # get_provider toggles FakeDartProvider vs DartProvider
    assert isinstance(
        providers.get_provider(SimpleNamespace(EXTERNAL_DATA_MOCK_MODE=True, DART_API_KEY="", DATA_GO_KR_API_KEY="")),
        providers.FakeDartProvider,
    )
    assert isinstance(
        providers.get_provider(SimpleNamespace(EXTERNAL_DATA_MOCK_MODE=False, DART_API_KEY="k", DATA_GO_KR_API_KEY="p")),
        providers.DartProvider,
    )

    # _to_number & _plain_text edge cases
    assert providers._to_number(None) is None
    assert providers._to_number("-") is None
    assert providers._to_number("abc") is None
    assert providers._plain_text(b"\xff\xfe<p>abc</p>").strip() == "abc"

    # daily_prices returns [] when no price key
    p_no_price = providers.DartProvider("dart-key", "")
    assert asyncio.run(p_no_price.daily_prices("005930", date(2026, 1, 1), date(2026, 1, 2))) == []
    assert isinstance(p_no_price.today(), date)

    # list_corps parses zip XML and keeps only listed companies
    xml_body = (
        b"<result>"
        b"<list><corp_code>001</corp_code><stock_code>005930</stock_code><corp_name>Samsung</corp_name></list>"
        b"<list><corp_code>002</corp_code><stock_code> </stock_code><corp_name>Unlisted</corp_name></list>"
        b"</result>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("CORPCODE.xml", xml_body)
    zip_bytes = buf.getvalue()

    provider = providers.DartProvider("dart-key", "price-key")
    monkeypatch.setattr(provider, "_get", lambda path, **_kw: _async_val(SimpleNamespace(content=zip_bytes)))
    corps = asyncio.run(provider.list_corps())
    assert len(corps) == 1 and corps[0].stock_code == "005930"

    # quiz_candidates multi-page + status != 000
    call_idx = {"n": 0}

    async def fake_quiz_get(path, **params):
        call_idx["n"] += 1
        return SimpleNamespace(
            json=lambda: {
                "status": "000",
                "total_page": 2,
                "list": [
                    {
                        "corp_code": "001",
                        "stock_code": "005930",
                        "corp_name": "테스트사",
                        "report_nm": "단일판매ㆍ공급계약체결",
                        "rcept_dt": "20240501",
                        "rcept_no": "20240501000001",
                        "corp_cls": "Y",
                    },
                    {
                        "corp_code": "002",
                        "stock_code": "",
                        "corp_name": "비상장",
                        "report_nm": "기타",
                        "rcept_dt": "20240501",
                        "rcept_no": "20240501000002",
                        "corp_cls": "E",
                    },
                ],
            }
        )

    monkeypatch.setattr(provider, "_get", fake_quiz_get)
    hits = asyncio.run(provider.quiz_candidates())
    assert len(hits) == 1 and call_idx["n"] == 2

    monkeypatch.setattr(provider, "_get", lambda *_a, **_kw: _async_val(SimpleNamespace(json=lambda: {"status": "013"})))
    assert asyncio.run(provider.quiz_candidates()) == []
    assert asyncio.run(provider.financial("001", 2026, "연간")) is None
    assert asyncio.run(provider.insider_reports("001")) == []

    # insider_reports parses valid rows and skips non-numeric changes
    async def fake_elestock(_path, **_kw):
        return SimpleNamespace(
            json=lambda: {
                "status": "000",
                "list": [
                    {"sp_stock_lmp_irds_cnt": "-1,500", "isu_exctv_ofcps": "대표이사", "rcept_dt": "2026-11-01", "rcept_no": "1"},
                    {"sp_stock_lmp_irds_cnt": "-", "isu_exctv_ofcps": "이사", "rcept_dt": "2026-11-02", "rcept_no": "2"},
                ],
            }
        )

    monkeypatch.setattr(provider, "_get", fake_elestock)
    insiders = asyncio.run(provider.insider_reports("001"))
    assert len(insiders) == 1 and insiders[0].change == -1500.0 and insiders[0].date == "20261101"

    # recent_disclosures aggregates across types & sorts descending
    async def fake_disc(_path, **params):
        if params.get("pblntf_ty") == "B":
            return SimpleNamespace(
                json=lambda: {
                    "status": "000",
                    "total_page": 1,
                    "list": [{"report_nm": "유상증자결정", "rcept_dt": "20261110", "rcept_no": "r1"}],
                }
            )
        return SimpleNamespace(json=lambda: {"status": "013"})

    monkeypatch.setattr(provider, "_get", fake_disc)
    discs = asyncio.run(provider.recent_disclosures("001", 30))
    assert len(discs) == 1 and discs[0].title == "유상증자결정"

    # _get via MockTransport
    import httpx
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        providers.httpx,
        "AsyncClient",
        lambda **kw: real_client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": req.url.params.get("crtfc_key")})),
            **kw,
        ),
    )
    p_http = providers.DartProvider("my-secret-key")
    resp = asyncio.run(p_http._get("ping.json"))
    assert resp.json() == {"ok": "my-secret-key"}


async def _async_val(val):
    return val
