import json
import sys
import types
from pathlib import Path

import pytest

from src.tools.local_tools import financial_report_tools as module


def response_text(response) -> str:
    return response.content[0]["text"]


class FakeDownloadResponse:
    def __init__(self, data: bytes):
        self.data = data
        self.headers = {"Content-Length": str(len(data))}

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        yield self.data

    def close(self):
        return None


class FakeModelResponse:
    def __init__(self, html: str):
        self.html = html

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self.html}}]}


@pytest.fixture
def isolated_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "_SKILL_TMP_ROOT", tmp_path)
    return tmp_path


def test_safe_url_uses_path_suffix_and_rejects_unsupported_type():
    value = "https://files.example/report.PNG?token=abc#preview"
    assert module._safe_url(value, module._IMAGE_EXTENSIONS) == value
    with pytest.raises(ValueError, match="不支持的附件类型"):
        module._safe_url("https://files.example/report.docx", module._IMAGE_EXTENSIONS)


def test_safe_url_accepts_pdf_suffix_carried_in_query():
    value = "http://101.34.254.87:8080/api/public/dl/Q71ORoIG?inline=true?a=123.pdf"
    assert module._safe_url(value, {".pdf"}) == value
    with pytest.raises(ValueError, match="不支持的附件类型"):
        module._safe_url("https://files.example/report.docx?filename=report.pdf", {".pdf"})


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://files.example/1.png", ["https://files.example/1.png"]),
        (
            "<img_url>https://files.example/1.png</img_url>",
            ["https://files.example/1.png"],
        ),
        (
            '["https://files.example/1.png", "https://files.example/2.png"]',
            ["https://files.example/1.png", "https://files.example/2.png"],
        ),
        (
            "<img_url1>https://files.example/1.png</img_url1>"
            "<img_url2>https://files.example/2.png</img_url2>",
            ["https://files.example/1.png", "https://files.example/2.png"],
        ),
    ],
)
def test_normalize_image_urls_accepts_tool_call_string_variants(value, expected):
    assert module._normalize_image_urls(value) == expected


def test_model_html_is_sanitized():
    value = (
        '<script>alert(1)</script><table onclick="x"><tr>'
        '<td rowspan="2" onmouseover="x">1</td></tr></table>'
    )
    result = module._sanitize_table_html(value)
    assert "script" not in result
    assert "onclick" not in result
    assert "onmouseover" not in result
    assert 'rowspan="2"' in result


def test_financial_model_missing_dedicated_config_fails_without_fallback(monkeypatch):
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_API_KEY", "")
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_URL", "")
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_NAME", "financial-vl")
    monkeypatch.setattr(module.settings, "DASHSCOPE_BASE_URL", "https://main.example/v1")
    monkeypatch.setattr(module.settings, "PIC_REC_MODEL_URL", "http://internal.example/v1")
    tool = module.FinancialReportRecognitionTool(
        module.FinancialReportWorkspace("user", "session")
    )

    with pytest.raises(RuntimeError, match="FINANCIAL_REPORT_MODEL_API_KEY"):
        tool._recognize_batch([], 1)


def test_workspace_isolates_users_and_rejects_path_traversal(isolated_tmp):
    first = module.FinancialReportWorkspace("user-a", "session")
    second = module.FinancialReportWorkspace("user-b", "session")
    job_id, job_dir = first.create_job()

    assert first.resolve_job(job_id) == job_dir
    with pytest.raises(ValueError, match="不存在"):
        second.resolve_job(job_id)
    with pytest.raises(ValueError, match="无效"):
        first.resolve_job("../../other-user")


def test_image_recognition_batches_by_three_and_preserves_order(monkeypatch, isolated_tmp):
    monkeypatch.setattr(module, "_download_limited", lambda _url, **_kwargs: b"image")
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_API_KEY", "Bearer test")
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_URL", "https://model.example/v1")
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_NAME", "qwen3.5-flash")
    monkeypatch.setattr(module.settings, "PIC_REC_MODEL_URL", "http://internal.example/v1")
    calls = []

    def fake_post(_url, **kwargs):
        assert _url == "https://model.example/v1/chat/completions"
        content = kwargs["json"]["messages"][0]["content"]
        image_count = sum(item["type"] == "image_url" for item in content)
        assert image_count <= 3
        prompt = content[0]["text"]
        start = int(prompt.rsplit("：", 1)[1])
        calls.append((start, image_count))
        return FakeModelResponse(f"<!-- image:{start} --><table><tr><td>{start}</td></tr></table>")

    monkeypatch.setattr(module.requests, "post", fake_post)
    tool = module.FinancialReportRecognitionTool(
        module.FinancialReportWorkspace("user", "session")
    )
    urls = [f"https://files.example/{index}.png" for index in range(7)]
    result = response_text(tool.execute(image_urls=urls))

    assert sorted(calls) == [(1, 3), (4, 3), (7, 1)]
    assert result.index("image:1") < result.index("image:4") < result.index("image:7")


def test_image_recognition_accepts_tagged_urls_as_string(monkeypatch, isolated_tmp):
    tool = module.FinancialReportRecognitionTool(
        module.FinancialReportWorkspace("user", "session")
    )
    batch_sizes = []

    def fake_recognize_batch(batch, _start_number):
        batch_sizes.append(len(batch))
        return "<table><tr><td>ok</td></tr></table>"

    monkeypatch.setattr(tool, "_recognize_batch", fake_recognize_batch)
    tagged_urls = (
        "<img_url1>https://files.example/1.png</img_url1>"
        "<img_url2>https://files.example/2.png</img_url2>"
    )

    result = response_text(tool.execute(image_urls=tagged_urls))

    assert "<table>" in result
    assert batch_sizes == [2]


def test_pdf_job_uses_base64_and_is_cleaned_after_recognition(
    monkeypatch, isolated_tmp
):
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_API_KEY", "Bearer test")
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_URL", "https://model.example/v1")
    monkeypatch.setattr(module.settings, "FINANCIAL_REPORT_MODEL_NAME", "qwen3.5-flash")
    workspace = module.FinancialReportWorkspace("user", "session")
    job_id, job_dir = workspace.create_job()
    (job_dir / "page-001.png").write_bytes(b"png-bytes")

    def fake_post(_url, **kwargs):
        image_url = kwargs["json"]["messages"][0]["content"][1]["image_url"]["url"]
        assert image_url.startswith("data:image/png;base64,")
        return FakeModelResponse("<table><tr><td>ok</td></tr></table>")

    monkeypatch.setattr(module.requests, "post", fake_post)
    tool = module.FinancialReportRecognitionTool(workspace)
    result = response_text(tool.execute(pdf_job_id=job_id))

    assert "<table>" in result
    assert not job_dir.exists()


def test_pdf_over_fifteen_pages_is_rejected_without_creating_job(
    monkeypatch, isolated_tmp
):
    monkeypatch.setattr(module, "_download_limited", lambda _url: b"%PDF-fake")

    class FakeDocument:
        needs_pass = False
        page_count = 16

        def close(self):
            return None

    fake_fitz = types.SimpleNamespace(
        open=lambda **_kwargs: FakeDocument(),
        Matrix=lambda *_args: object(),
    )
    monkeypatch.setitem(sys.modules, "fitz", fake_fitz)
    tool = module.FinancialReportPdfTool(
        module.FinancialReportWorkspace("user", "session")
    )
    payload = json.loads(response_text(tool.execute("https://files.example/report.pdf")))

    assert "超过15页" in payload["error"]
    assert list(Path(isolated_tmp).rglob("page-*.png")) == []


def test_pdf_pages_are_rendered_into_isolated_job(monkeypatch, isolated_tmp):
    monkeypatch.setattr(module, "_download_limited", lambda _url: b"%PDF-fake")

    class FakePixmap:
        def save(self, path):
            Path(path).write_bytes(b"png")

    class FakePage:
        rect = types.SimpleNamespace(width=600, height=800)

        def get_pixmap(self, **_kwargs):
            return FakePixmap()

    class FakeDocument:
        needs_pass = False
        page_count = 2

        def __iter__(self):
            return iter([FakePage(), FakePage()])

        def close(self):
            return None

    fake_fitz = types.SimpleNamespace(
        open=lambda **_kwargs: FakeDocument(),
        Matrix=lambda *_args: object(),
    )
    monkeypatch.setitem(sys.modules, "fitz", fake_fitz)
    workspace = module.FinancialReportWorkspace("user", "session")
    tool = module.FinancialReportPdfTool(workspace)
    payload = json.loads(response_text(tool.execute("https://files.example/report.pdf")))
    job_dir = workspace.resolve_job(payload["job_id"])

    assert payload["page_count"] == 2
    assert [path.name for path in sorted(job_dir.glob("*.png"))] == [
        "page-001.png",
        "page-002.png",
    ]
    workspace.cleanup(job_dir)
