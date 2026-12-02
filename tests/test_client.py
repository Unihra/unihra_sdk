import pytest
from unittest.mock import MagicMock, patch
from unihra import UnihraClient
from unihra.exceptions import (
    UnihraValidationError,
    UnihraApiError,
    InsufficientCreditsError,
    ParserError,
    TripletAnalysisError,
)

@pytest.fixture
def client():
    """Fixture to create a client instance before each test."""
    return UnihraClient(api_key="test_key_123")

def test_init_headers(client):
    """Ensure that Authorization and User-Agent headers are set correctly."""
    headers = client.session.headers
    assert headers["Authorization"] == "Bearer test_key_123"
    assert "UnihraPythonSDK" in headers["User-Agent"]
    assert headers["Content-Type"] == "application/json"

def test_validation_empty_competitors(client):
    """Client should raise validation error if competitor list is empty."""
    with pytest.raises(UnihraValidationError) as exc:
        client.analyze("http://site.com", [])
    assert "cannot be empty" in str(exc.value)

@patch("unihra.client.requests.Session.post")
@patch("unihra.client.requests.Session.get")
def test_analyze_success_flow(mock_get, mock_post, client):
    """
    Test the full successful analysis flow:
    1. POST request creates a task.
    2. GET request streams SSE events.
    3. Client waits for SUCCESS state and returns the result.
    """
    # 1. Mock POST response (Task creation)
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"task_id": "uuid-123"}

    # 2. Mock GET response (SSE Stream)
    mock_stream_response = MagicMock()
    mock_stream_response.status_code = 200
    mock_stream_response.iter_lines.return_value = [
        b'',  # Keep-alive ping
        b'data: {"state": "PENDING", "progress": 0}',
        b'data: {"state": "PROCESSING", "progress": 50}',
        b'data: {"state": "SUCCESS", "result": {"data": "ok"}}'
    ]

    mock_get.return_value.__enter__.return_value = mock_stream_response

    # 3. Execute
    result = client.analyze("http://mysite.com", ["http://comp.com"])

    # 4. Assertions
    assert result.get("data") == "ok"
    # Standard analysis ⇒ 1 credit billed in _meta
    assert result["_meta"]["triplet_analysis"] is False
    assert result["_meta"]["credits_spent"] == 1
    mock_post.assert_called_once()
    # SDK calls /process/status/<id> for the SSE stream, then /report/structure/<id>.
    called_urls = [c.args[0] for c in mock_get.call_args_list if c.args]
    assert any("process/status/uuid-123" in u for u in called_urls)


@patch("unihra.client.requests.Session.post")
@patch("unihra.client.requests.Session.get")
def test_analyze_triplet_mode_flags_payload_and_meta(mock_get, mock_post, client):
    """
    triplet_analysis=True must:
    - be sent in the POST payload
    - bump credits_spent to 5 in the result meta
    - surface the triplets_analysis section returned by the API
    """
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"task_id": "uuid-tri"}

    triplets_payload = (
        b'data: {"state": "SUCCESS", "result": {'
        b'"triplets_analysis": {'
        b'"entities": [{"subject": "Mineral Wool", "tier": "core", '
        b'"triplets_count": 2, "sources_count": 3, '
        b'"triplets": [{"predicate": "does not burn", "object": "yes", '
        b'"sources": ["c1.com", "c2.com"]}]}],'
        b'"missing_triplets": {"critical": [], "important": [], "unique": []},'
        b'"stats": {"total_triplets": 2, "gaps_total": 0}'
        b'}}}'
    )

    mock_stream_response = MagicMock()
    mock_stream_response.status_code = 200
    mock_stream_response.iter_lines.return_value = [triplets_payload]
    mock_get.return_value.__enter__.return_value = mock_stream_response

    result = client.analyze(
        "http://mysite.com",
        ["http://comp.com"],
        triplet_analysis=True,
    )

    # Payload sent to /process must carry the flag
    sent_payload = mock_post.call_args.kwargs["json"]
    assert sent_payload["triplet_analysis"] is True

    # Cost surfaces in _meta
    assert result["_meta"]["triplet_analysis"] is True
    assert result["_meta"]["credits_spent"] == 5

    # Triplets block survives normalization
    triplets = result["triplets_analysis"]
    assert triplets["entities"][0]["subject"] == "Mineral Wool"
    assert triplets["stats"]["total_triplets"] == 2


@patch("unihra.client.requests.Session.post")
@patch("unihra.client.requests.Session.get")
def test_analyze_specific_error(mock_get, mock_post, client):
    """
    Test error mapping:
    If API returns FAILURE with code 1001, SDK should raise ParserError.
    """
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"task_id": "uuid-err"}

    mock_stream_response = MagicMock()
    mock_stream_response.iter_lines.return_value = [
        b'data: {"state": "FAILURE", "error": {"code": 1001, "message": "Failed to parse"}}'
    ]
    mock_get.return_value.__enter__.return_value = mock_stream_response

    with pytest.raises(ParserError) as exc:
        client.analyze("http://bad-site.com", ["http://comp.com"])

    assert "Failed to parse" in str(exc.value)


@patch("unihra.client.requests.Session.post")
@patch("unihra.client.requests.Session.get")
def test_analyze_triplet_failure_maps_to_1005(mock_get, mock_post, client):
    """API code 1005 (triplets failure) must map to TripletAnalysisError."""
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"task_id": "uuid-1005"}

    mock_stream_response = MagicMock()
    mock_stream_response.iter_lines.return_value = [
        b'data: {"state": "FAILURE", "error": {"code": 1005, "message": "Triplets extraction failed"}}'
    ]
    mock_get.return_value.__enter__.return_value = mock_stream_response

    with pytest.raises(TripletAnalysisError) as exc:
        client.analyze(
            "http://mysite.com",
            ["http://comp.com"],
            triplet_analysis=True,
        )
    assert exc.value.code == 1005

@patch("unihra.client.requests.Session.post")
def test_auth_error(mock_post, client):
    """Test handling of 401 Unauthorized response."""
    mock_post.return_value.status_code = 401
    mock_post.return_value.text = "Unauthorized"

    with pytest.raises(UnihraApiError) as exc:
        client.analyze("http://site.com", ["http://comp.com"])

    assert exc.value.code == 401

@patch("unihra.client.requests.Session.post")
def test_insufficient_credits_error(mock_post, client):
    """HTTP 402 must map to InsufficientCreditsError, not a network error."""
    mock_post.return_value.status_code = 402
    mock_post.return_value.text = "insufficient_credits"

    with pytest.raises(InsufficientCreditsError) as exc:
        client.analyze("http://site.com", ["http://comp.com"])

    assert exc.value.code == 402
    assert "1 credit" in str(exc.value)

@patch("unihra.client.requests.Session.post")
def test_insufficient_credits_error_triplets_cost(mock_post, client):
    """The 402 message must reflect the triplet task cost (5 credits)."""
    mock_post.return_value.status_code = 402
    mock_post.return_value.text = "insufficient_credits"

    with pytest.raises(InsufficientCreditsError) as exc:
        client.analyze("http://site.com", ["http://comp.com"], triplet_analysis=True)

    assert exc.value.code == 402
    assert "5 credit" in str(exc.value)

def test_health_check(client):
    """Test the health check method."""
    with patch("unihra.client.requests.Session.get") as mock_get:
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {"status": "healthy"}

        status = client.health()
        assert status["status"] == "healthy"

@patch("unihra.client.requests.Session.post")
@patch("unihra.client.requests.Session.get")
def test_analyze_anchors_with_links(mock_get, mock_post, client):
    """
    Test that anchors in the result include links when returned by the API.
    """
    # 1. Mock POST response (Task creation)
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"task_id": "uuid-links"}

    # 2. Mock GET response with anchors containing links
    mock_stream_response = MagicMock()
    mock_stream_response.status_code = 200
    mock_stream_response.iter_lines.return_value = [
        b'data: {"state": "SUCCESS", "result": {"anchors_analysis": [{"anchor": "buy now", "frequency_own": 0, "frequency_comp_avg": 5.0, "pages_count": 3, "links": ["https://comp1.com/buy", "https://comp2.com/shop"]}]}}'
    ]
    mock_get.return_value.__enter__.return_value = mock_stream_response

    result = client.analyze("http://mysite.com", ["http://comp.com"])

    anchors = result.get("anchors_analysis", [])
    assert len(anchors) == 1
    assert anchors[0]["anchor"] == "buy now"
    assert anchors[0]["links"] == ["https://comp1.com/buy", "https://comp2.com/shop"]


@patch("unihra.client.requests.Session.post")
@patch("unihra.client.requests.Session.get")
def test_umbrella_analysis_key_returned(mock_get, mock_post, client):
    """API returning 'Umbrella Analysis' key is normalized to umbrella_analysis."""
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"task_id": "uuid-umbrella"}

    mock_stream_response = MagicMock()
    mock_stream_response.status_code = 200
    mock_stream_response.iter_lines.return_value = [
        b'data: {"state": "SUCCESS", "result": {"Umbrella Analysis": [{"lemma": "test", "gap": 0.8}]}}'
    ]
    mock_get.return_value.__enter__.return_value = mock_stream_response

    result = client.analyze("http://mysite.com", ["http://comp.com"])

    assert "umbrella_analysis" in result
    assert result["umbrella_analysis"][0]["lemma"] == "test"
    assert "semantic_context_analysis" not in result


@patch("unihra.client.requests.Session.post")
@patch("unihra.client.requests.Session.get")
def test_failed_pages_key_returned_and_dataframe_supported(mock_get, mock_post, client):
    """API returns page coverage outside the analysis result."""
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"task_id": "uuid-failed-pages"}

    mock_stream_response = MagicMock()
    mock_stream_response.status_code = 200
    mock_stream_response.iter_lines.return_value = [
        (
            b'data: {"state": "SUCCESS", "result": {"Umbrella Analysis": []}, '
            b'"page_status": {"parsed": [{"url": "https://ok.example", "is_own_page": true}], '
            b'"failed": [{"url": "https://blocked.example", "is_own_page": false}]}}'
        )
    ]
    mock_get.return_value.__enter__.return_value = mock_stream_response

    result = client.analyze("http://mysite.com", ["http://comp.com"])

    assert "failed_pages" not in result
    assert result["_meta"]["page_status"]["failed"] == [
        {"url": "https://blocked.example", "is_own_page": False}
    ]
    parsed_df = client.get_dataframe(result, "parsed_pages")
    assert list(parsed_df["url"]) == ["https://ok.example"]
    df = client.get_dataframe(result, "failed_pages")
    assert list(df["url"]) == ["https://blocked.example"]


@patch("unihra.client.requests.Session.post")
@patch("unihra.client.requests.Session.get")
def test_missing_triplets_key_in_triplets(mock_get, mock_post, client):
    """missing_triplets key in triplets_analysis is accessible via get_dataframe."""
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"task_id": "uuid-mt"}

    mock_stream_response = MagicMock()
    mock_stream_response.status_code = 200
    mock_stream_response.iter_lines.return_value = [
        b'data: {"state": "SUCCESS", "result": {"triplets_analysis": {'
        b'"entities": [], "missing_triplets": {"critical": [{"subject": "GPU"}], "important": [], "unique": []}, '
        b'"stats": {"total_triplets": 0, "gaps_total": 1}}}}'
    ]
    mock_get.return_value.__enter__.return_value = mock_stream_response

    result = client.analyze("http://mysite.com", ["http://comp.com"], triplet_analysis=True)

    ta = result.get("triplets_analysis", {})
    assert "missing_triplets" in ta
    assert ta["missing_triplets"]["critical"][0]["subject"] == "GPU"


@patch("unihra.client.requests.Session.get")
def test_get_limits(mock_get, client):
    """get_limits calls /key/limits and returns the JSON response."""
    mock_get.return_value.status_code = 200
    mock_get.return_value.json.return_value = {
        "plan": "pro", "daily_limit": 5000, "used_today": 3, "remaining_today": 4997
    }

    limits = client.get_limits()

    called_url = mock_get.call_args.args[0]
    assert "key/limits" in called_url
    assert limits["plan"] == "pro"
    assert limits["remaining_today"] == 4997


@patch("unihra.client.requests.Session.get")
def test_list_analyses(mock_get, client):
    """list_analyses calls /analyses and returns list."""
    mock_get.return_value.status_code = 200
    mock_get.return_value.json.return_value = [{"task_id": "abc", "share_url": None}]

    result = client.list_analyses()

    called_url = mock_get.call_args.args[0]
    assert called_url.endswith("/analyses")
    assert result[0]["task_id"] == "abc"


@patch("unihra.client.requests.Session.post")
def test_share_analysis(mock_post, client):
    """share_analysis calls POST /analyses/{id}/share and returns share URL."""
    mock_post.return_value.status_code = 200
    mock_post.return_value.json.return_value = {"share_url": "https://unihra.ru/s/xyz"}

    result = client.share_analysis("task-123")

    called_url = mock_post.call_args.args[0]
    assert "analyses/task-123/share" in called_url
    assert result["share_url"] == "https://unihra.ru/s/xyz"


@patch("unihra.client.requests.Session.delete")
def test_unshare_analysis(mock_delete, client):
    """unshare_analysis calls DELETE /analyses/{id}/share."""
    mock_delete.return_value.status_code = 204

    client.unshare_analysis("task-123")

    called_url = mock_delete.call_args.args[0]
    assert "analyses/task-123/share" in called_url


def test_save_report_version_tag():
    """The User-Agent reflects the current SDK version (sanity check)."""
    import sys
    import pathlib

    # Ensure we use local source, not installed package
    project_root = pathlib.Path(__file__).resolve().parents[1]
    src_path = str(project_root / "src")
    if src_path not in sys.path:
        sys.path.insert(0, src_path)

    import importlib
    import unihra.client
    importlib.reload(unihra.client)

    from unihra.client import UnihraClient

    client = UnihraClient(api_key="test_key")
    assert "1.9.0" in client.session.headers.get("User-Agent", "")


# ---------------------------------------------------------------------------
# SEO pipeline methods
# ---------------------------------------------------------------------------

def _response(status=200, payload=None, text=""):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = payload if payload is not None else {}
    resp.text = text
    resp.encoding = "utf-8"
    return resp


def test_seo_start_sends_json_and_optional_gsc(client, tmp_path):
    gsc = tmp_path / "gsc.csv"
    gsc.write_bytes(b"query,clicks\nkofe,1\n")
    with patch.object(client.session, "request", return_value=_response(200, {"task_id": "t-1"})) as req:
        task_id = client.seo_start("https://site.ru/p", competitors=["https://c.ru/"], queries=["кофе"], gsc_csv=str(gsc))
    assert task_id == "t-1"
    method, url = req.call_args.args
    body = req.call_args.kwargs["json"]
    assert method == "POST" and url.endswith("/api/v1/seo-pipeline/process")
    assert body["queries"] == ["кофе"] and body["page_type"] == "auto"
    assert body["gsc_csv_base64"]


@pytest.mark.parametrize(("status", "exc_type"), [(402, InsufficientCreditsError), (403, UnihraApiError), (429, UnihraApiError)])
def test_seo_errors_are_mapped(client, status, exc_type):
    with patch.object(client.session, "request", return_value=_response(status, {"detail": "x"})):
        with pytest.raises(exc_type) as exc:
            client.seo_start("https://site.ru/p")
    assert exc.value.code == status


def test_seo_wait_returns_report_and_reports_cancellation(client):
    snapshots = iter([
        _response(200, {"status": "PROGRESS", "progress": 50}),
        _response(200, {"status": "SUCCESS", "progress": 100}),
        _response(200, {"task_id": "t-1", "status": "SUCCESS", "result": {"document": {"text": "x"}}}),
    ])
    with patch.object(client.session, "request", side_effect=lambda *a, **k: next(snapshots)):
        report = client.seo_wait("t-1", poll_interval=0)
    assert report["document"]["text"] == "x"

    with patch.object(client.session, "request", return_value=_response(200, {"status": "FAILURE", "cancelled": True})):
        with pytest.raises(UnihraApiError) as exc:
            client.seo_wait("t-1", poll_interval=0)
    assert "cancelled" in str(exc.value)


def test_seo_markdown_and_cancel(client):
    with patch.object(client.session, "request", return_value=_response(200, text="# Title")) as req:
        assert client.seo_markdown("t-1") == "# Title"
    assert req.call_args.kwargs["params"] == {"format": "markdown"}
    with patch.object(client.session, "request", return_value=_response(200, {"cancelled": True})) as req:
        assert client.seo_cancel("t-1")["cancelled"] is True
    assert req.call_args.args[1].endswith("/seo-pipeline/tasks/t-1/cancel")


SEO_REPORT = {
    "document": {"title": "T", "h1": "H", "text": "# H\n\nBody", "word_count": 2,
                 "sections": [{"h2": "S1", "passages": ["p1", "p2"], "h3": []}],
                 "faq": [{"question": "Q?", "answer": "A."}]},
    "changes": [{"action": "add", "location": "H2", "instruction": "i", "reason": "r",
                 "priority": "high", "source_urls": ["https://c.ru/"]}],
    "comparison": [{"topic": "t", "pages": [{"url": "https://s.ru/", "is_own_page": True, "state": "supported", "excerpt": "e"}]}],
    "evidence": {"facts": [{"statement": "S", "source": "https://s.ru/", "verified_at": "2026-12-02"}]},
    "sources": {"pages": [{"url": "https://s.ru/", "is_own_page": True, "included": True}]},
    "readiness": {"issues": [{"severity": "warning", "title": "x", "detail": "y", "code": "C"}]},
}


def test_seo_dataframes_and_excel_export(client, tmp_path):
    pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    assert list(client.get_seo_dataframe(SEO_REPORT, "changes")["source_urls"]) == ["https://c.ru/"]
    assert client.get_seo_dataframe(SEO_REPORT, "sections").iloc[0]["text"] == "p1\n\np2"
    path = client.save_seo_report(SEO_REPORT, str(tmp_path / "seo.xlsx"))
    import openpyxl
    sheets = openpyxl.load_workbook(path).sheetnames
    assert {"Document", "Sections", "Faq", "Changes", "Comparison", "Facts", "Sources", "Issues"} <= set(sheets)
    md = client.save_seo_report(SEO_REPORT, str(tmp_path / "page.md"))
    assert open(md, encoding="utf-8").read().startswith("# H")
    with pytest.raises(UnihraValidationError):
        client.get_seo_dataframe(SEO_REPORT, "nope")
