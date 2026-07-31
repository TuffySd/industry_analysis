import json
import os
import tempfile
import unittest
from pathlib import Path

from industry_skill_distiller.config import load_config
from industry_skill_distiller.errors import ConfigurationError, SchemaValidationError
from industry_skill_distiller.schema import validate


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ConfigAndSchemaTests(unittest.TestCase):
    def test_mock_config_loads_and_resolves_paths(self):
        config = load_config(PROJECT_ROOT / "config/pipeline.mock.json")
        self.assertEqual(config.llm.provider, "mock")
        self.assertEqual(config.paths.project_root, PROJECT_ROOT)
        self.assertEqual(config.paths.reports_dir, PROJECT_ROOT / "reports")
        self.assertEqual(
            config.paths.mcp_bindings_file,
            PROJECT_ROOT / "config/mcp-bindings.mock.json",
        )
        self.assertEqual(
            config.paths.standard_report_framework_file,
            PROJECT_ROOT / "config/standard-industry-report-framework.json",
        )
        self.assertIsNone(config.deployment)

    def test_real_config_resolves_intelligentoffice_deployment(self):
        config = load_config(PROJECT_ROOT / "config/pipeline.example.json")
        self.assertIsNotNone(config.deployment)
        assert config.deployment is not None
        self.assertEqual(config.deployment.host, "intelligentoffice")
        self.assertEqual(config.pipeline.max_concurrent_reports, 3)
        self.assertEqual(
            config.deployment.target_dir,
            PROJECT_ROOT
            / "intelligentoffice/src/tools/skills/"
            "generate-storage-industry-report",
        )
        self.assertEqual(
            config.deployment.adapter_file,
            PROJECT_ROOT
            / "intelligentoffice/src/tools/runtime-adapters/"
            "generate-storage-industry-report.md",
        )

    def test_report_concurrency_is_bounded(self):
        source = PROJECT_ROOT / "config/pipeline.example.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp) / "pipeline.json"
            data["project_root"] = str(PROJECT_ROOT)
            data["pipeline"]["max_concurrent_reports"] = 9
            temp_path.write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
            with self.assertRaises(ConfigurationError):
                load_config(temp_path)

    def test_real_llm_requires_environment_variables(self):
        config = load_config(PROJECT_ROOT / "config/pipeline.example.json")
        names = [
            config.llm.base_url_env,
            config.llm.api_key_env,
            config.llm.model_env,
        ]
        previous = {name: os.environ.pop(name, None) for name in names}
        try:
            with self.assertRaises(ConfigurationError):
                config.llm.resolve_secret_values()
        finally:
            for name, value in previous.items():
                if value is not None:
                    os.environ[name] = value

    def test_subset_schema_validator_rejects_unknown_fields(self):
        schema = {
            "type": "object",
            "required": ["name"],
            "properties": {"name": {"type": "string"}},
            "additionalProperties": False,
        }
        validate({"name": "ok"}, schema)
        with self.assertRaises(SchemaValidationError):
            validate({"name": "ok", "secret": "no"}, schema)

    def test_subset_schema_validator_enforces_min_items(self):
        schema = {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string"},
        }
        with self.assertRaises(SchemaValidationError):
            validate([], schema)


if __name__ == "__main__":
    unittest.main()
