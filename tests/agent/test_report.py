from src.agent.report import render_report


def test_the_run_is_described_above_the_text() -> None:
    facts = {"edition": "completa", "model": "claude-opus-5-6", "cost_usd": None}
    assert render_report("2026-12-28_2", "### 3. Título\n\ntexto", facts) == (
        "---\n"
        "date: 2026-12-28\n"
        "edition: completa\n"
        "model: claude-opus-5-6\n"
        "cost_usd: null\n"
        "generated_by: susep-insights-agent\n"
        "---\n"
        "\n"
        "# Insights SUSEP SES — 2026-12-28_2\n"
        "\n"
        "### 3. Título\n"
        "\n"
        "texto\n"
    )
