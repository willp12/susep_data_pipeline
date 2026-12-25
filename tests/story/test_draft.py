from src.story.draft import ClosingDraft, SlideDraft, describe


def test_the_input_is_described_as_typescript() -> None:
    text = describe(SlideDraft)
    assert text.startswith("type Slide = {")
    assert "  section: string; // shared by neighbouring slides" in text
    assert "  exhibits: Exhibit[]; // 1 to 2" in text
    assert "  panel?: Panel;" in text
    assert "  chart: Line | Column | Bar | Waterfall | Marimekko | HeatMap | Bubble" in text


def test_every_chart_starts_with_its_kind_and_purpose() -> None:
    text = describe(SlideDraft)
    assert (
        '// Ranking, up to 15 bars. More than one series = stacked.\ntype Bar = {\n  kind: "bar";'
        in text
    )
    assert text.count("  kind: ") == 9


def test_every_type_mentioned_is_defined_once() -> None:
    text = describe(ClosingDraft)
    for name in ("Closing", "Block", "Check", "Cover"):
        assert text.count(f"type {name} = {{") == 1


def test_the_closing_says_where_it_goes() -> None:
    text = describe(ClosingDraft)
    assert text.startswith("// The executive summary. It also goes out alone, as the e-mail")
    assert "  blocks: Block[]; // exactly 3; the most important first" in text
