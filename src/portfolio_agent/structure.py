"""Static source evidence only: never import, evaluate, build or execute a project."""

import ast
import json
import re
import shlex
import sys
import warnings
from collections import Counter
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Literal

from pydantic import Field

from .config import AnalysisLimits
from .evidence import Evidence, Record, json_object

IDENTIFIER = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\Z", re.ASCII)
SAFE_NAME = re.compile(r"[A-Za-z0-9_.:*/-]{1,200}\Z")
BASE_IMAGES = frozenset(
    {"python", "node", "alpine", "ubuntu", "debian", "nginx", "postgres", "redis"}
)


class StructuralFact(Record):
    kind: Literal[
        "python_import",
        "python_from_import",
        "python_class",
        "python_function",
        "python_async_function",
        "python_test_candidate",
        "python_main_guard",
        "notebook_cell_count",
        "notebook_language",
        "docker_stage",
        "docker_base_image",
        "docker_exposed_port",
    ]
    name: str = Field(min_length=1, max_length=200)
    scope: str = Field(default="module", max_length=200)
    conditional: bool = False
    count: int | None = Field(default=None, ge=0, strict=True)
    evidence: Evidence


class CandidateImport(Record):
    importer: str
    target: str
    module: str
    conditional: bool
    evidence: Evidence
    resolution: Literal["candidate_from_inspected_paths"] = "candidate_from_inspected_paths"


class StructuralIssue(Record):
    code: Literal[
        "python_syntax_error", "parser_node_limit", "notebook_invalid", "docker_unsupported"
    ]
    evidence: Evidence


class StructuralReport(Record):
    contract: Literal["static-evidence-v1"] = "static-evidence-v1"
    parser_runtime: str = (
        f"python-{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    )
    python_grammar: Literal["3.11"] = "3.11"
    parsed_files: tuple[str, ...] = Field(max_length=1000)
    facts: tuple[StructuralFact, ...] = Field(max_length=500)
    candidate_imports: tuple[CandidateImport, ...] = Field(max_length=500)
    issues: tuple[StructuralIssue, ...] = Field(max_length=1000)
    skipped: dict[str, int]
    limitations: tuple[str, ...] = (
        "syntax_declarations_are_not_proof_of_execution_or_dependency_installation",
        "import_links_are_candidates_not_python_runtime_resolution",
        "notebook_outputs_are_not_validated_metrics_or_execution_proof",
        "docker_declarations_do_not_prove_build_or_deployment",
        "unsupported_languages_and_dynamic_behavior_are_not_resolved",
    )


class ParseIssue(Exception):
    pass


def _module(path: str) -> str:
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if len(parts) > 1 and parts[0] == "src":
        parts.pop(0)
    if parts and parts[-1] == "__init__":
        parts.pop()
    value = ".".join(parts)
    return value if IDENTIFIER.fullmatch(value) else ""


class StructureCollector:
    def __init__(self, limits: AnalysisLimits, check_time: Callable[[], None]):
        self.limits, self.check_time = limits, check_time
        self.facts, self.issues, self.parsed = [], [], []
        self.skipped = Counter()

    def inspect(self, path: str, digest: str, text: str) -> None:
        suffix = PurePosixPath(path).suffix.casefold()
        parser = (
            self._python
            if suffix == ".py"
            else self._notebook
            if suffix == ".ipynb"
            else self._docker
            if PurePosixPath(path).name == "Dockerfile"
            else None
        )
        if parser is None:
            return
        self.check_time()
        prior, skipped = len(self.facts), self.skipped.copy()
        try:
            parser(path, digest, text)
        except (SyntaxError, ValueError, TypeError, RecursionError, ParseIssue) as error:
            del self.facts[prior:]
            self.skipped = skipped
            code = (
                str(error)
                if isinstance(error, ParseIssue)
                else (
                    "python_syntax_error"
                    if suffix == ".py"
                    else "notebook_invalid"
                    if suffix == ".ipynb"
                    else "docker_unsupported"
                )
            )
            self.issues.append(
                StructuralIssue(
                    code=code, evidence=Evidence(path=path, sha256=digest, locator="file")
                )
            )
            return
        self.parsed.append(path)

    def _emit(
        self, path, digest, locator, kind, name, *, scope="module", conditional=False, count=None
    ):
        self.check_time()
        if not SAFE_NAME.fullmatch(name) or len(scope) > 200 or not IDENTIFIER.fullmatch(scope):
            self.skipped["unsupported_identifier"] += 1
        elif len(self.facts) >= self.limits.max_structure_facts:
            self.skipped["fact_limit"] += 1
        else:
            self.facts.append(
                StructuralFact(
                    kind=kind,
                    name=name,
                    scope=scope,
                    conditional=conditional,
                    count=count,
                    evidence=Evidence(path=path, sha256=digest, locator=locator),
                )
            )

    def _python(self, path, digest, text):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text, filename="<inspected-source>", feature_version=(3, 11))
        stack, count = [tree], 0
        while stack:
            self.check_time()
            node = stack.pop()
            count += 1
            if count > self.limits.max_parse_nodes:
                raise ParseIssue("parser_node_limit")
            stack.extend(ast.iter_child_nodes(node))
        stack = [(tree, (), False)]
        controls = (
            ast.If,
            ast.For,
            ast.AsyncFor,
            ast.While,
            ast.Try,
            ast.TryStar,
            ast.With,
            ast.AsyncWith,
            ast.Match,
        )
        while stack:
            self.check_time()
            node, scope, conditional = stack.pop()
            locator = f"line:{getattr(node, 'lineno', 1)}"

            def emit(kind, name, locator=locator, scope=scope, conditional=conditional):
                self._emit(
                    path,
                    digest,
                    locator,
                    kind,
                    name,
                    scope=".".join(scope) or "module",
                    conditional=conditional or bool(scope),
                )

            if isinstance(node, ast.Import):
                for alias in node.names:
                    emit("python_import", alias.name)
            elif isinstance(node, ast.ImportFrom):
                module = "." * node.level + (node.module or "")
                for alias in node.names:
                    emit("python_from_import", f"{module}:{alias.name}")
            elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = (
                    "python_class"
                    if isinstance(node, ast.ClassDef)
                    else "python_test_candidate"
                    if node.name.startswith("test_")
                    else "python_async_function"
                    if isinstance(node, ast.AsyncFunctionDef)
                    else "python_function"
                )
                emit(kind, node.name)
            elif isinstance(node, ast.If) and not scope and self._main_guard(node.test):
                emit("python_main_guard", "__main__")
            child_scope = (
                scope + (node.name,)
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                else scope
            )
            children = list(ast.iter_child_nodes(node))
            stack.extend(
                (child, child_scope, conditional or isinstance(node, controls))
                for child in reversed(children)
            )

    @staticmethod
    def _main_guard(test):
        if (
            not isinstance(test, ast.Compare)
            or len(test.ops) != 1
            or not isinstance(test.ops[0], ast.Eq)
        ):
            return False
        left, right = test.left, test.comparators[0]

        def name(node):
            return isinstance(node, ast.Name) and node.id == "__name__"

        def value(node):
            return isinstance(node, ast.Constant) and node.value == "__main__"

        return (name(left) and value(right)) or (value(left) and name(right))

    def _notebook(self, path, digest, text):
        data = json.loads(text, object_pairs_hook=json_object)
        if (
            not isinstance(data, dict)
            or type(data.get("nbformat")) is not int
            or data["nbformat"] != 4
            or not isinstance(data.get("cells"), list)
        ):
            raise ParseIssue("notebook_invalid")
        cells = data["cells"]
        if len(cells) > self.limits.max_parse_nodes:
            raise ParseIssue("parser_node_limit")
        counts = Counter({"code": 0, "markdown": 0, "raw": 0, "with_outputs": 0})
        for cell in cells:
            self.check_time()
            if not isinstance(cell, dict) or cell.get("cell_type") not in {
                "code",
                "markdown",
                "raw",
            }:
                raise ParseIssue("notebook_invalid")
            counts[cell["cell_type"]] += 1
            if cell["cell_type"] == "code":
                outputs = cell.get("outputs", [])
                if not isinstance(outputs, list):
                    raise ParseIssue("notebook_invalid")
                counts["with_outputs"] += bool(outputs)
        for name, count in sorted(counts.items()):
            self._emit(path, digest, "cells", "notebook_cell_count", name, count=count)
        metadata = data.get("metadata", {})
        info = metadata.get("language_info", {}) if isinstance(metadata, dict) else {}
        language = info.get("name") if isinstance(info, dict) else None
        if isinstance(language, str) and language.casefold() in {"python", "r", "julia"}:
            self._emit(
                path,
                digest,
                "metadata.language_info.name",
                "notebook_language",
                language.casefold(),
            )

    def _docker(self, path, digest, text):
        lines = text.splitlines()
        if len(lines) > self.limits.max_parse_nodes:
            raise ParseIssue("parser_node_limit")
        if any(
            "<<" in line
            or line.rstrip().endswith("\\")
            or re.match(r"\s*#\s*escape\s*=", line, re.I)
            for line in lines
        ):
            raise ParseIssue("docker_unsupported")
        stage, aliases = 0, set()
        for index, line in enumerate(lines, 1):
            self.check_time()
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = stripped.split(None, 1)
            instruction, arguments = parts[0], parts[1] if len(parts) == 2 else ""
            if instruction.upper() == "FROM":
                words = shlex.split(arguments)
                if words and words[0].startswith("--platform="):
                    words.pop(0)
                if len(words) != 1 and not (len(words) == 3 and words[1].upper() == "AS"):
                    raise ParseIssue("docker_unsupported")
                stage += 1
                self._emit(path, digest, f"line:{index}", "docker_stage", f"stage_{stage}")
                image = re.fullmatch(
                    r"([a-z]+)(?::[A-Za-z0-9_.-]+)?(?:@sha256:[0-9a-f]{64})?", words[0]
                )
                if image and image[1] in BASE_IMAGES and words[0].casefold() not in aliases:
                    self._emit(path, digest, f"line:{index}", "docker_base_image", image[1])
                if len(words) == 3:
                    aliases.add(words[2].casefold())
            elif instruction.upper() == "EXPOSE":
                if stage == 0:
                    raise ParseIssue("docker_unsupported")
                for token in arguments.split():
                    port = re.fullmatch(r"([1-9][0-9]{0,4})(?:/(tcp|udp))?", token)
                    if port and int(port[1]) <= 65535:
                        self._emit(
                            path,
                            digest,
                            f"line:{index}",
                            "docker_exposed_port",
                            f"{port[1]}/{port[2] or 'tcp'}",
                        )
                    else:
                        self.skipped["unsupported_docker_value"] += 1

    def finish(self) -> StructuralReport:
        index = {}
        for path in self.parsed:
            if PurePosixPath(path).suffix.casefold() == ".py":
                module = _module(path)
                if module:
                    index.setdefault(module, []).append(path)
        links = []
        for fact in self.facts:
            self.check_time()
            if fact.kind not in {"python_import", "python_from_import"}:
                continue
            module, _, symbol = fact.name.partition(":")
            if module.startswith("."):
                level = len(module) - len(module.lstrip("."))
                package = _module(fact.evidence.path).split(".")
                if PurePosixPath(fact.evidence.path).stem != "__init__":
                    package.pop()
                if level > len(package):
                    continue
                module = ".".join(
                    package[: len(package) - level + 1]
                    + ([module[level:]] if module[level:] else [])
                )
            choices = [module + "." + symbol, module] if symbol and symbol != "*" else [module]
            for choice in choices:
                paths = index.get(choice, [])
                if len(paths) > 1:
                    self.skipped["ambiguous_import"] += 1
                    break
                if len(paths) == 1:
                    links.append(
                        CandidateImport(
                            importer=fact.evidence.path,
                            target=paths[0],
                            module=choice,
                            conditional=fact.conditional,
                            evidence=fact.evidence,
                        )
                    )
                    break
        return StructuralReport(
            parsed_files=tuple(sorted(self.parsed)),
            facts=tuple(self.facts),
            candidate_imports=tuple(links),
            issues=tuple(self.issues),
            skipped=dict(sorted(self.skipped.items())),
        )
