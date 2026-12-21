import csv
from datetime import datetime, timezone
from pathlib import Path
import pytest
from uuid import uuid4

from geryon_core.analytics import build_entity_graph, compare_result_sets, summarize_results
from geryon_core.contracts import ResultEnvelope, TargetRef
from geryon_core.reporting import render_csv, render_html, render_json


def result(target="example.org", module="domain", status="success", data=None):
    return ResultEnvelope(
        result_id=uuid4(), task_id="task", agent_id="agent", module=module,
        status=status, created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        target=TargetRef(type="domain", value=target), data=data or {"ok": True},
    )


def test_summary_counts_modules_statuses_and_timeline():
    summary = summarize_results([result(), result(module="ssh_check", status="failed")])
    assert summary["total"] == 2
    assert summary["by_module"] == {"domain": 1, "ssh_check": 1}
    assert summary["by_status"] == {"failed": 1, "success": 1}
    assert summary["timeline"] == [{"date": "2026-12-01", "count": 2}]


def test_comparison_reports_added_removed_and_unchanged_records():
    left = [result("a.example"), result("b.example")]
    right = [result("b.example"), result("c.example")]
    comparison = compare_result_sets(left, right)
    assert comparison["added_count"] == 1
    assert comparison["removed_count"] == 1
    assert comparison["unchanged_count"] == 1


def test_reports_escape_html_and_include_result_data():
    item = result("<script>alert(1)</script>", data={"note": "<unsafe>"})
    html_report = render_html([item])
    assert "<script>" not in html_report
    assert "&lt;script&gt;" in html_report
    assert "&lt;unsafe&gt;" in html_report
    assert "example.org" not in render_json([item])
    assert "result_id" in render_csv([item])



def test_entity_graph_uses_only_explicit_entities_and_relations():
    item = result(
        data={
            "entities": [
                {"type": "email", "value": "user@example.org"},
                {"type": "domain", "value": "example.org"},
            ],
            "relations": [{
                "source": {"type": "email", "value": "user@example.org"},
                "target": {"type": "domain", "value": "example.org"},
                "type": "observed_on",
            }],
            "free_text": "unstructured text must not become a node",
        },
    )
    graph = build_entity_graph([item])
    assert graph["node_count"] == 2  # target and explicit domain identifier deduplicate
    assert graph["edge_count"] == 1
    assert graph["edges"][0]["type"] == "observed_on"
    assert all("unstructured" not in node["value"] for node in graph["nodes"])


def test_entity_graph_does_not_create_edges_to_unknown_nodes():
    item = result(data={
        "relations": [{
            "source": {"type": "email", "value": "missing@example.org"},
            "target": {"type": "domain", "value": "example.org"},
            "type": "associated_with",
        }],
    })
    graph = build_entity_graph([item])
    assert graph["edge_count"] == 0



def test_pdf_report_produces_valid_pdf_when_unicode_font_is_available():
    from geryon_core.reporting import render_pdf

    candidates = [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("/Library/Fonts/Arial.ttf"),
    ]
    font = next((path for path in candidates if path.is_file()), None)
    if font is None:
        pytest.skip("No supported system Unicode font is installed")
    pdf = render_pdf([result()])
    assert pdf.startswith(b"%PDF-")



def test_csv_export_neutralizes_formula_like_target_values():
    item = result("=HYPERLINK(\"https://example.org\",\"click\")")
    item.task_id = "+SUM(1,1)"
    rows = list(csv.reader(render_csv([item]).splitlines()))
    assert rows[1][6].startswith("'=")
    assert rows[1][1].startswith("'+")



@pytest.mark.parametrize("target", ["   =1+1", "\\t=1+1", "\\r=1+1", "\\n=1+1"])
def test_csv_export_neutralizes_formula_after_leading_whitespace(target):
    item = result(target)
    rows = list(csv.reader(render_csv([item]).splitlines()))
    assert rows[1][6].startswith("'")



def test_graph_keeps_case_sensitive_usernames_distinct():
    first = result("target-a", data={"entities": [{"type": "username", "value": "Rapture"}]})
    second = result("target-b", data={"entities": [{"type": "username", "value": "rapture"}]})
    graph = build_entity_graph([first, second])
    usernames = [node for node in graph["nodes"] if node["type"] == "username"]
    assert len(usernames) == 2


def test_graph_normalizes_domain_case_but_preserves_email_local_part():
    item = result("EXAMPLE.ORG.", data={"entities": [
        {"type": "domain", "value": "example.org"},
        {"type": "email", "value": "User@example.org"},
        {"type": "email", "value": "user@example.org"},
    ]})
    graph = build_entity_graph([item])
    domains = [node for node in graph["nodes"] if node["type"] == "domain"]
    emails = [node for node in graph["nodes"] if node["type"] == "email"]
    assert len(domains) == 1
    assert len(emails) == 2


def test_comparison_does_not_merge_case_sensitive_usernames():
    left_item = result("Rapture", module="username")
    right_item = result("rapture", module="username")
    left_item.target.type = "username"
    right_item.target.type = "username"
    left = [left_item]
    right = [right_item]
    comparison = compare_result_sets(left, right)
    assert comparison["added_count"] == 1
    assert comparison["removed_count"] == 1
    assert comparison["unchanged_count"] == 0
