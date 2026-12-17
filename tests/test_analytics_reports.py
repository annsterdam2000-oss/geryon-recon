from datetime import datetime, timezone
from uuid import uuid4

from geryon_core.analytics import compare_result_sets, summarize_results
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
