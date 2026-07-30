import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict

from ..errors import SkillValidationError
from ..util import canonical_json_bytes, hash_tree, load_json, sha256_bytes
from .validator import validate_portable_skill


class SkillDeployer:
    """Atomically mirror a validated compiled Skill into a runtime host."""

    def deploy(
        self,
        source: Path,
        target: Path,
        host: str,
        adapter_file: Path,
    ) -> Dict[str, Any]:
        source = source.resolve()
        target = target.resolve()
        adapter_file = adapter_file.resolve()
        if host != "intelligentoffice":
            raise SkillValidationError(f"Unsupported deployment host: {host}")
        if source == target or source in target.parents or target in source.parents:
            raise SkillValidationError(
                "Skill deployment source and target must not overlap"
            )
        if not adapter_file.is_file() or not adapter_file.read_text(
            encoding="utf-8"
        ).strip():
            raise SkillValidationError(
                f"Runtime adapter is missing or empty: {adapter_file}"
            )
        if any(path.is_symlink() for path in source.rglob("*")):
            raise SkillValidationError(
                "Compiled Skill must not contain symbolic links"
            )

        validation = validate_portable_skill(source)
        source_hashes = hash_tree(source)
        source_manifest = load_json(source / "manifest.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        candidate = target.parent / f".{target.name}.candidate-{uuid.uuid4().hex}"
        backup = target.parent / f".{target.name}.backup-{uuid.uuid4().hex}"
        try:
            shutil.copytree(source, candidate)
            candidate_validation = validate_portable_skill(candidate)
            candidate_hashes = hash_tree(candidate)
            if candidate_hashes != source_hashes:
                raise SkillValidationError(
                    "Runtime Skill candidate differs from compiled source"
                )
            had_target = self._publish_directory(candidate, target, backup)
            try:
                deployed_hashes = hash_tree(target)
                if deployed_hashes != source_hashes:
                    raise SkillValidationError(
                        "Runtime Skill differs after atomic publication"
                    )
            except Exception:
                if had_target and backup.exists():
                    shutil.rmtree(target)
                    os.replace(backup, target)
                raise
            if backup.exists():
                shutil.rmtree(backup)
            return {
                "status": "passed",
                "host": host,
                "source": str(source),
                "target": str(target),
                "source_version": source_manifest.get("version"),
                "file_count": len(source_hashes),
                "package_hash": sha256_bytes(
                    canonical_json_bytes(source_hashes)
                ),
                "portable_validation": validation["status"],
                "runtime_validation": candidate_validation["status"],
                "runtime_adapter": str(adapter_file),
            }
        except Exception:
            if candidate.exists():
                shutil.rmtree(candidate)
            if backup.exists() and not target.exists():
                os.replace(backup, target)
            raise

    @staticmethod
    def _publish_directory(
        candidate: Path, target: Path, backup: Path
    ) -> bool:
        had_target = target.exists()
        if had_target:
            os.replace(target, backup)
        try:
            os.replace(candidate, target)
        except Exception:
            if had_target and backup.exists() and not target.exists():
                os.replace(backup, target)
            raise
        return had_target
