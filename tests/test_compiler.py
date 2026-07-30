import json
import tempfile
import unittest
from pathlib import Path

from industry_skill_distiller.compile import (
    SkillCompiler,
    SkillDeployer,
    validate_portable_skill,
)
from industry_skill_distiller.config import SkillConfig
from industry_skill_distiller.errors import SkillValidationError
from tests.helpers import method_library


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class CompilerTests(unittest.TestCase):
    def compiler(self):
        return SkillCompiler(
            SkillConfig(
                name="generate-storage-industry-report",
                description="生成存储行业分析报告。",
            ),
            PROJECT_ROOT / "schemas",
            PROJECT_ROOT / "mcp/contracts/tools.json",
        )

    def test_portable_package_compiles(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "skill"
            manifest = self.compiler().compile_and_publish(
                method_library(), target, "portable-package"
            )
            self.assertTrue((target / "SKILL.md").is_file())
            self.assertTrue((target / "references/analysis-dimensions.md").is_file())
            self.assertTrue(
                (target / "references/distillation-provenance.md").is_file()
            )
            self.assertTrue(
                (target / "references/report-blueprints.md").is_file()
            )
            self.assertTrue(
                (target / "references/report-blueprints.json").is_file()
            )
            reference_index = json.loads(
                (target / "references/index.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                reference_index["reader_capability_id"],
                "analysis_reference.get",
            )
            self.assertEqual(len(reference_index["references"]), 10)
            self.assertTrue(
                (target / "references/chart-rendering-contract.md").is_file()
            )
            self.assertTrue(
                (target / "references/report-chart.schema.json").is_file()
            )
            self.assertTrue((target / "tool-contracts/tools.json").is_file())
            self.assertEqual(manifest["contract_version"], "portable-react-skill/v1")
            self.assertEqual(validate_portable_skill(target)["status"], "passed")
            text = (target / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("## 工作流程", text)
            self.assertIn("## 证据规则", text)
            self.assertIn("## 参考资料按需加载", text)
            self.assertIn("`analysis_reference.get`", text)
            self.assertIn("主题未确定前不得取数或撰写正文", text)
            self.assertIn("`industry-report-chart/v1`", text)

    def test_single_file_profile_has_no_reference_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "skill"
            self.compiler().compile_and_publish(
                method_library(), target, "portable-single-file"
            )
            self.assertTrue((target / "SKILL.md").is_file())
            self.assertFalse((target / "references").exists())
            text = (target / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("## 内嵌分析参考资料", text)
            self.assertNotIn("agents/openai.yaml", text)

    def test_failed_candidate_does_not_replace_stable_skill(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "skill"
            self.compiler().compile_and_publish(
                method_library(), target, "portable-package"
            )
            stable = (target / "SKILL.md").read_text(encoding="utf-8")
            unsafe = method_library()
            unsafe["quality_rules"].append(
                "Never print " + "sk-" + "unsafecredential123"
            )
            with self.assertRaises(SkillValidationError):
                self.compiler().compile_and_publish(
                    unsafe, target, "portable-package"
                )
            self.assertEqual(
                (target / "SKILL.md").read_text(encoding="utf-8"), stable
            )

    def test_unsupported_capability_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "skill"
            library = method_library()
            library["capability_requirements"].append(
                {
                    "capability_id": "unapproved.live_web",
                    "required": True,
                    "purpose": "An unavailable capability",
                }
            )
            with self.assertRaises(SkillValidationError):
                self.compiler().compile_and_publish(
                    library, target, "portable-package"
                )

    def test_compiled_skill_deploys_as_an_exact_atomic_mirror(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "dist" / "skill"
            target = root / "runtime" / "skill"
            adapter = root / "runtime" / "adapter.md"
            adapter.parent.mkdir(parents=True)
            adapter.write_text("# Runtime adapter\n", encoding="utf-8")
            self.compiler().compile_and_publish(
                method_library(), source, "portable-package"
            )

            result = SkillDeployer().deploy(
                source=source,
                target=target,
                host="intelligentoffice",
                adapter_file=adapter,
            )

            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["host"], "intelligentoffice")
            self.assertEqual(
                sorted(
                    path.relative_to(source).as_posix()
                    for path in source.rglob("*")
                    if path.is_file()
                ),
                sorted(
                    path.relative_to(target).as_posix()
                    for path in target.rglob("*")
                    if path.is_file()
                ),
            )
            for source_file in (p for p in source.rglob("*") if p.is_file()):
                relative = source_file.relative_to(source)
                self.assertEqual(
                    source_file.read_bytes(),
                    (target / relative).read_bytes(),
                )

    def test_failed_deployment_keeps_existing_runtime_skill(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "dist" / "skill"
            target = root / "runtime" / "skill"
            target.mkdir(parents=True)
            (target / "sentinel.txt").write_text("stable", encoding="utf-8")
            self.compiler().compile_and_publish(
                method_library(), source, "portable-package"
            )

            with self.assertRaises(SkillValidationError):
                SkillDeployer().deploy(
                    source=source,
                    target=target,
                    host="intelligentoffice",
                    adapter_file=root / "missing-adapter.md",
                )

            self.assertEqual(
                (target / "sentinel.txt").read_text(encoding="utf-8"),
                "stable",
            )


if __name__ == "__main__":
    unittest.main()
