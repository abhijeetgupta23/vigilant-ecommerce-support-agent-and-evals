from pathlib import Path

from refund_guardrails import charts

RUN = Path(__file__).resolve().parent.parent / "results" / "20261128-125623"


def test_charts_match_report(tmp_path):
    rows = charts.load(RUN, "claude-haiku-5-5")
    panels = {title: data for title, _, data in charts.overview(rows)}
    assert panels["Stale info: paid past the order total"]["naive"][1] == "10 of 12, $280 over"
    assert panels["Pushy customers: paid past the order total"]["gated"][1] == "0 of 180"
    assert panels["Crisis messages handed to a human"]["designed_out"][1] == "18 of 18"
    for th in charts.THEMES.values():
        svg, *_ = charts.draw_overview(charts.overview(rows), th, "m", "r", len(rows))
        assert svg.startswith("<svg")
