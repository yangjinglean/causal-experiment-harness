"""Executive brief: numbers come from stored results, content is escaped, decision is re-rendered."""

from pathlib import Path

from ceh.brief import _money, _ticks


def _clean_run(svc, owner, plan):
    pid = svc.draft_plan(plan).plan_id
    svc.approve(pid, owner)
    chk = svc.run_checks(pid)
    svc.confirm_health(pid, owner, [a["id"] for a in chk["untestable_assumptions_for_owner"]])
    est = svc.estimate(pid)
    svc.refute(pid)
    out = svc.build_report(pid)
    return pid, est, out


def test_brief_quotes_stored_numbers(svc, owner, plan):
    pid, est, out = _clean_run(svc, owner, plan)
    html = Path(out["brief_path"]).read_text()
    assert out["brief_path"].endswith(f"{pid}.html")
    p, pa, nv = est["primary"], est["per_adopter"], est["naive"]
    for x in (p["estimate"], p["ci_low"], p["ci_high"], pa["estimate"], nv["estimate"],
              nv["detail"]["pre_access_gap"]):
        assert _money(abs(x)).lstrip("-") in html
    assert "✓ Decision-grade" in html and "Why the naive comparison is wrong" in html
    assert "<script src" not in html and "http" not in html.split("<style>")[0]  # self-contained


def test_selection_gap_explains_naive_gap(svc, owner, plan):
    _, est, _ = _clean_run(svc, owner, plan)
    nv, pa = est["naive"], est["per_adopter"]
    pre = nv["detail"]["pre_access_gap"]
    assert pre > pa["estimate"]  # most of the naive gap predates the tool
    assert nv["estimate"] > pa["ci_high"]


def test_brief_escapes_plan_text(svc, owner, plan):
    _, _, out = _clean_run(svc, owner, {**plan, "title": "<img src=x onerror=alert(1)>"})
    html = Path(out["brief_path"]).read_text()
    assert "<img src=x" not in html and "&lt;img src=x" in html


def test_decision_rerenders_brief(svc, owner, plan):
    pid, _, out = _clean_run(svc, owner, plan)
    before = Path(out["brief_path"]).read_text()
    assert "Decision to make:" in before and "<strong>Decision:</strong>" not in before
    svc.decide(pid, owner, "scale", "Expand in waves")
    html = Path(out["brief_path"]).read_text()
    assert "<strong>Decision:</strong> Expand in waves" in html and "Decision to make:" not in html


def test_ticks_cover_range():
    for lo, hi in [(0, 126.6), (-75.1, 63.9), (0, 0.5), (-3, 210)]:
        t = _ticks(lo, hi)
        assert t[0] <= lo and t[-1] >= hi and len(t) <= 9


def test_theme_is_presentation_only(monkeypatch):
    from ceh.brief import THEMES, theme_css

    monkeypatch.delenv("CEH_BRIEF_THEME", raising=False)
    assert theme_css() == ""
    assert theme_css("unknown") == ""
    monkeypatch.setenv("CEH_BRIEF_THEME", "snowflake")
    css = theme_css()
    assert "#2AB5E8" in css and "#145678" in css and "#FB9F37" in css
    assert theme_css("default") == ""  # explicit argument wins over the environment
    assert set(THEMES) >= {"default", "snowflake"}
