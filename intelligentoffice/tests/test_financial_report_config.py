from src.app.config import Settings


def test_financial_report_model_config_is_independent(monkeypatch):
    monkeypatch.setenv("LLM_AUTHORIZATION", "Bearer main")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "https://main.example/v1")
    monkeypatch.setenv("PIC_REC_MODEL_API_KEY", "internal-key")
    monkeypatch.setenv("PIC_REC_MODEL_URL", "http://internal.example/v1")
    monkeypatch.setenv("FINANCIAL_REPORT_MODEL_API_KEY", "Bearer financial")
    monkeypatch.setenv("FINANCIAL_REPORT_MODEL_URL", "https://financial.example/v1")
    monkeypatch.setenv("FINANCIAL_REPORT_MODEL_NAME", "financial-vl")

    config = Settings(_env_file=None)

    assert config.FINANCIAL_REPORT_MODEL_API_KEY == "Bearer financial"
    assert config.FINANCIAL_REPORT_MODEL_URL == "https://financial.example/v1"
    assert config.FINANCIAL_REPORT_MODEL_NAME == "financial-vl"


def test_financial_report_model_config_has_no_cross_scene_fallback(monkeypatch):
    monkeypatch.setenv("LLM_AUTHORIZATION", "Bearer main")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "https://main.example/v1")
    monkeypatch.setenv("PIC_REC_MODEL_API_KEY", "internal-key")
    monkeypatch.setenv("PIC_REC_MODEL_URL", "http://internal.example/v1")
    monkeypatch.delenv("FINANCIAL_REPORT_MODEL_API_KEY", raising=False)
    monkeypatch.delenv("FINANCIAL_REPORT_MODEL_URL", raising=False)

    config = Settings(_env_file=None)

    assert config.FINANCIAL_REPORT_MODEL_API_KEY == ""
    assert config.FINANCIAL_REPORT_MODEL_URL == ""
