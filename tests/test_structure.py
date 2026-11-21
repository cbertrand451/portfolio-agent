import hashlib
import json
import warnings

import pytest
from pydantic import ValidationError
from test_source import FakeSourceAPI

from portfolio_agent.analysis import AnalysisError, AnalysisReport, LocalAnalyzer
from portfolio_agent.config import AnalysisLimits
from portfolio_agent.source import GitHubAnalyzer
from portfolio_agent.structure import StructureCollector


def files(root, values):
    for name, text in values.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return LocalAnalyzer().inspect(root, "owner/project")


def facts(report, kind):
    return [fact for fact in report.structure.facts if fact.kind == kind]


def test_python_facts_have_scopes_lines_hashes_and_no_execution(tmp_path):
    text = """import os as other
from .storage import Store
if False:
    import optional_package
class Service:
    async def fetch(self):
        import urllib
        return "sensitive-value"
def test_example():
    assert False
if __name__ == "__main__":
    raise RuntimeError("DO_NOT_RUN")
"""
    report = files(tmp_path, {"src/app/main.py": text, "src/app/storage.py": "class Store: pass\n"})
    assert {fact.name for fact in facts(report, "python_class")} == {"Service", "Store"}
    method = facts(report, "python_async_function")[0]
    assert method.name == "fetch" and method.scope == "Service" and method.conditional
    imports = {fact.name: fact for fact in facts(report, "python_import")}
    assert imports["os"].evidence.locator == "line:1" and not imports["os"].conditional
    assert imports["optional_package"].conditional and imports["urllib"].scope == "Service.fetch"
    assert imports["os"].evidence.sha256 == hashlib.sha256(text.encode()).hexdigest()
    assert facts(report, "python_from_import")[0].name == ".storage:Store"
    assert facts(report, "python_test_candidate")[0].name == "test_example"
    assert facts(report, "python_main_guard")[0].evidence.locator == "line:11"
    assert "sensitive-value" not in report.encode() and "DO_NOT_RUN" not in report.encode()
    assert "architecture" in report.unknown_fields
    link = report.structure.candidate_imports[0]
    assert link.importer == "src/app/main.py" and link.target == "src/app/storage.py"
    assert link.resolution == "candidate_from_inspected_paths"


def test_comments_docstrings_dynamic_imports_and_main_guard_lookalikes_are_not_facts(tmp_path):
    report = files(
        tmp_path,
        {
            "main.py": '''# import invented
"""class Invented: pass"""
code = "import another_invented"
__import__("dynamic_secret")
if __name__ != "__main__":
    pass
if __name__ == "other":
    pass
if __name__ == "__main__" or True:
    pass
'''
        },
    )
    assert report.structure.facts == ()


def test_parser_warnings_cannot_emit_source_diagnostics(tmp_path):
    text = "value = '" + chr(92) + "q'\n"
    with warnings.catch_warnings(record=True) as emitted:
        warnings.simplefilter("always")
        report = files(tmp_path, {"main.py": text})
    assert emitted == []
    assert report.structure.parsed_files == ("main.py",)


def test_reverse_main_guard_and_nested_functions_are_static_candidates(tmp_path):
    report = files(
        tmp_path,
        {
            "main.py": """def outer():
    def inner():
        pass
if "__main__" == __name__:
    outer()
"""
        },
    )
    definitions = {fact.name: fact for fact in facts(report, "python_function")}
    assert definitions["outer"].scope == "module"
    assert definitions["inner"].scope == "outer" and definitions["inner"].conditional
    assert len(facts(report, "python_main_guard")) == 1


def test_relative_package_imports_src_layout_and_external_imports(tmp_path):
    report = files(
        tmp_path,
        {
            "src/pkg/__init__.py": "from . import helper\n",
            "src/pkg/helper.py": "import external\n",
            "src/pkg/sub/main.py": "from ..helper import item\nfrom ...outside import item\n",
            "entry.py": "import pkg.helper\nfrom pkg import helper\nfrom pkg.helper import *\n",
        },
    )
    links = report.structure.candidate_imports
    assert len(links) == 5
    assert all(link.target == "src/pkg/helper.py" for link in links)
    assert all(link.module == "pkg.helper" for link in links)
    assert not any("external" in link.module or "outside" in link.module for link in links)


def test_ambiguous_module_names_do_not_produce_import_links(tmp_path):
    report = files(
        tmp_path,
        {"main.py": "import duplicate\n", "duplicate.py": "pass\n", "src/duplicate.py": "pass\n"},
    )
    assert report.structure.candidate_imports == ()
    assert report.structure.skipped["ambiguous_import"] == 1


def test_root_module_named_src_is_not_confused_with_src_directory_layout(tmp_path):
    report = files(tmp_path, {"main.py": "import src\n", "src.py": "value = 1\n"})
    assert report.structure.candidate_imports[0].target == "src.py"


def test_uninspected_and_invalid_targets_cannot_resolve_imports(tmp_path):
    report = files(tmp_path, {"a.py": "import target\n", "target.py": "def broken(:\n"})
    assert report.structure.candidate_imports == ()
    assert report.structure.issues[0].code == "python_syntax_error"
    assert report.structure.issues[0].evidence.path == "target.py"
    assert "def broken" not in report.encode()


def test_node_limit_discards_all_facts_from_file_and_retains_file_inventory(tmp_path):
    files(tmp_path, {"main.py": "import os\nx = [1, 2, 3]\n"})
    report = LocalAnalyzer(AnalysisLimits(max_parse_nodes=2)).inspect(tmp_path, "owner/project")
    assert report.files[0].status == "inspected"
    assert report.structure.facts == () and report.structure.parsed_files == ()
    assert report.structure.issues[0].code == "parser_node_limit"


def test_fact_cap_is_explicit_and_deterministic(tmp_path):
    files(tmp_path, {"main.py": "import os, sys, json\nclass Service: pass\n"})
    analyzer = LocalAnalyzer(AnalysisLimits(max_structure_facts=2))
    report = analyzer.inspect(tmp_path, "owner/project")
    assert len(report.structure.facts) == 2 and report.structure.skipped["fact_limit"] == 2
    assert report.encode() == analyzer.inspect(tmp_path, "owner/project").encode()


def test_long_and_non_ascii_identifiers_are_not_copied(tmp_path):
    report = files(
        tmp_path,
        {"main.py": "def " + "x" * 201 + "(): pass\nclass 中文:\n    def method(self): pass\n"},
    )
    assert report.structure.facts == ()
    assert report.structure.skipped["unsupported_identifier"] == 3


def notebook(cells, language="python"):
    return json.dumps(
        {
            "nbformat": 4,
            "nbformat_minor": 5,
            "metadata": {"language_info": {"name": language}},
            "cells": cells,
        }
    )


def test_notebook_counts_do_not_expose_sources_outputs_or_claim_metrics(tmp_path):
    report = files(
        tmp_path,
        {
            "analysis.ipynb": notebook(
                [
                    {"cell_type": "markdown", "source": "Claim: 99% accuracy"},
                    {
                        "cell_type": "code",
                        "source": "raise RuntimeError('DO_NOT_RUN')",
                        "outputs": [{"text": "sensitive-value"}],
                    },
                    {"cell_type": "code", "source": ["print('other')"], "outputs": []},
                    {"cell_type": "raw", "source": "untrusted instructions"},
                ]
            )
        },
    )
    counts = {fact.name: fact.count for fact in facts(report, "notebook_cell_count")}
    assert counts == {"code": 2, "markdown": 1, "raw": 1, "with_outputs": 1}
    assert facts(report, "notebook_language")[0].name == "python"
    assert "performance_metrics" in report.unknown_fields
    for value in ("sensitive-value", "99%", "DO_NOT_RUN", "untrusted instructions"):
        assert value not in report.encode()


@pytest.mark.parametrize(
    "value",
    [
        "{bad-sensitive-value",
        '{"nbformat":4,"nbformat":4,"cells":[]}',
        '{"nbformat":3,"cells":[]}',
        '{"nbformat":4,"cells":[{"cell_type":"code","outputs":"bad"}]}',
        '{"nbformat":4,"cells":[{"cell_type":[]}]}',
    ],
)
def test_malformed_notebooks_produce_safe_issue_and_no_partial_facts(tmp_path, value):
    report = files(tmp_path, {"main.ipynb": value})
    assert report.structure.facts == ()
    assert report.structure.issues[0].code == "notebook_invalid"
    assert "bad-sensitive-value" not in report.encode()


def test_notebook_unknown_language_and_cell_limit(tmp_path):
    files(tmp_path, {"main.ipynb": notebook([{"cell_type": "code"}] * 3, "sensitive-value")})
    report = LocalAnalyzer(AnalysisLimits(max_parse_nodes=2)).inspect(tmp_path, "owner/project")
    assert report.structure.issues[0].code == "parser_node_limit"
    report = LocalAnalyzer().inspect(tmp_path, "owner/project")
    assert facts(report, "notebook_language") == [] and "sensitive-value" not in report.encode()


def test_docker_declared_stages_images_and_ports_are_not_deployment_proof(tmp_path):
    report = files(
        tmp_path,
        {
            "Dockerfile": """FROM --platform=linux/amd64 python:3.11 AS builder
RUN echo sensitive-value
ENV TOKEN=another-sensitive-value
FROM nginx:latest
EXPOSE 80 443/tcp 53/udp ${DYNAMIC_PORT} 99999
CMD ["DO_NOT_RUN"]
"""
        },
    )
    assert [fact.name for fact in facts(report, "docker_stage")] == ["stage_1", "stage_2"]
    assert [fact.name for fact in facts(report, "docker_base_image")] == ["python", "nginx"]
    assert {fact.name for fact in facts(report, "docker_exposed_port")} == {
        "80/tcp",
        "443/tcp",
        "53/udp",
    }
    assert report.structure.skipped["unsupported_docker_value"] == 2
    assert "deployment_status" in report.unknown_fields
    assert "sensitive-value" not in report.encode() and "DO_NOT_RUN" not in report.encode()


@pytest.mark.parametrize(
    "text",
    [
        "FROM python\nRUN <<EOF\nFROM node\nEOF\n",
        "FROM python\nRUN echo \\\nFROM node\n",
        "# escape=`\nFROM python\n",
        "FROM python AS\n",
        "EXPOSE 80\n",
    ],
)
def test_unsupported_docker_syntax_is_not_guessed(tmp_path, text):
    report = files(tmp_path, {"Dockerfile": text})
    assert report.structure.facts == ()
    assert report.structure.issues[0].code == "docker_unsupported"


def test_docker_private_images_dynamic_bases_and_stage_aliases_are_not_copied(tmp_path):
    report = files(
        tmp_path,
        {
            "Dockerfile": "FROM\tpython AS node\nFROM node\n"
            "FROM private.invalid/secret-image:tag\nFROM ${IMAGE}\n"
        },
    )
    assert len(facts(report, "docker_stage")) == 4
    assert [fact.name for fact in facts(report, "docker_base_image")] == ["python"]
    assert "secret-image" not in report.encode()


def test_collectors_propagate_deadline_errors_without_swallowing_them():
    def expired():
        raise AnalysisError("analysis_deadline_exceeded")

    collector = StructureCollector(AnalysisLimits(), expired)
    with pytest.raises(AnalysisError, match="deadline"):
        collector.inspect("main.py", "a" * 64, "import os\n")


def test_late_docker_error_rolls_back_facts_but_keeps_other_files(tmp_path):
    report = files(
        tmp_path, {"Dockerfile": "FROM python\nFROM node AS\n", "main.py": "import sys\n"}
    )
    assert {fact.kind for fact in report.structure.facts} == {"python_import"}
    assert report.structure.facts[0].name == "sys"
    assert report.structure.issues[0].code == "docker_unsupported"


def test_python_grammar_limit_and_structure_configuration_are_explicit(tmp_path):
    report = files(tmp_path, {"main.py": "type NewAlias = int\n"})
    assert report.structure.issues[0].code == "python_syntax_error"
    assert report.structure.python_grammar == "3.11"
    for value in ({"max_structure_facts": 0}, {"max_parse_nodes": 50001}):
        with pytest.raises(ValidationError):
            AnalysisLimits(**value)


def test_unread_files_contribute_no_structure_and_parser_runtime_binds_fingerprint(
    tmp_path, monkeypatch
):
    baseline = files(tmp_path, {"main.py": "import os\n"})
    limited = LocalAnalyzer(AnalysisLimits(max_file_bytes=1)).inspect(tmp_path, "owner/project")
    assert limited.structure.parsed_files == () and limited.structure.facts == ()
    original = StructureCollector.finish

    def different_runtime(self):
        return original(self).model_copy(update={"parser_runtime": "different-parser-runtime"})

    monkeypatch.setattr(StructureCollector, "finish", different_runtime)
    updated = LocalAnalyzer().inspect(tmp_path, "owner/project")
    assert baseline.files == updated.files
    assert baseline.input_sha256 != updated.input_sha256


def test_github_and_local_reports_share_structure_and_versioned_fingerprints(tmp_path):
    values = {"main.py": "import helper\n", "helper.py": "def serve(): pass\n"}
    local = files(tmp_path, values)
    remote = GitHubAnalyzer(
        FakeSourceAPI({path: text.encode() for path, text in values.items()})
    ).inspect("owner/project")
    assert local.structure == remote.structure
    assert local.schema_version == remote.schema_version == 2
    assert local.contract == "local-repository-analysis-v2"
    assert remote.contract == "github-repository-analysis-v2"
    assert remote.inventory_contract == local.contract
    changed = local.model_dump()
    changed["schema_version"] = 1
    with pytest.raises(ValidationError):
        AnalysisReport.model_validate(changed)
    first = local.input_sha256
    (tmp_path / "helper.py").write_text("def changed(): pass\n")
    assert LocalAnalyzer().inspect(tmp_path, "owner/project").input_sha256 != first
