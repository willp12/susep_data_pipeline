"""``run_agent`` with the models, BigQuery, the bucket and the e-mail faked out.

The fake models call the real tools, so what gets published went through them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import src.agent.main as main
import src.agent.report as report
import src.agent.reviewer as reviewer
import src.agent.sdk_tools as sdk_tools
import src.agent.session as session
from src.config import Settings
from tests.agent._fakes import FakeClient, FakeServer
from tests.agent._run import Harness
from tests.story._data import COVERAGE, PULSE, RESULTS


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Harness:
    harness = Harness()

    def client(options: Any) -> FakeClient:
        scripts = {"submit_slide": harness.author, "submit_review": harness.reviewer}
        return FakeClient(options, scripts)

    def fake_run_sql(sql: str) -> dict[str, Any]:
        if "fct_pulso" in sql:
            result = PULSE.alerts if "WHERE alerta" in sql else PULSE.lines
        else:
            result = RESULTS[int(sql.split()[-1])]
        rows = [dict(row) for row in result.rows]
        usage = {"bytes_estimated": 1, "bytes_processed": 1, "cache_hit": False, "job_id": "j"}
        return {"rows": rows, "row_count": len(rows), **usage}

    def fake_pdf(pptx: Path) -> Path:
        pdf = pptx.with_suffix(".pdf")
        pdf.write_bytes(b"%PDF")
        return pdf

    def fake_images(pdf: Path, folder: Path) -> list[Path]:
        folder.mkdir()
        images = [folder / f"{page:02}.png" for page in range(1, 9)]
        for page, image in enumerate(images, start=1):
            image.write_bytes(f"page {page}".encode())
        return images

    settings = Settings(
        anthropic_api_key="k",
        gcp_project_id="p",
        agent_model="claude-opus-5-6",
        agent_max_budget_usd=3.0,
    )
    for module in (sdk_tools, reviewer):
        monkeypatch.setattr(module, "run_sql", fake_run_sql)
        monkeypatch.setattr(module, "create_sdk_mcp_server", FakeServer)
    for module in (report, reviewer):
        monkeypatch.setattr(module, "to_pdf", fake_pdf)
    monkeypatch.setattr(reviewer, "to_images", fake_images)
    monkeypatch.setattr(session, "ClaudeSDKClient", client)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "ReportStore", lambda: harness.store)
    monkeypatch.setattr(main, "read_coverage", lambda today: COVERAGE)
    monkeypatch.setattr(main, "_REPORTS_DIR", tmp_path)
    monkeypatch.setattr(main, "send_report", lambda *mail: harness.emails.append(mail) or "sent")
    return harness
