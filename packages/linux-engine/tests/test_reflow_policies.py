from __future__ import annotations

import pymupdf
import pytest
from pdf_linux_engine.layout import collect_page_runs
from pdf_linux_engine.reflow import FitPolicy, ReflowPlan, plan_reflow, reflow_text


def _policy_fixture() -> tuple[pymupdf.Document, str]:
    document = pymupdf.open()
    page = document.new_page(width=400, height=300)
    page.insert_text((30, 70), "Edit", fontname="helv", fontsize=12)
    page.insert_text((300, 200), "Right edge", fontname="helv", fontsize=12)
    reopened = pymupdf.open(stream=document.tobytes(), filetype="pdf")
    runs, _lines = collect_page_runs(reopened[0], 0)
    return reopened, runs[0].id


def _plan(
    policy: FitPolicy,
    text: str,
    width: float,
    *,
    max_tracking_reduction: float | None = None,
    min_font_size: float | None = None,
) -> ReflowPlan:
    document, run_id = _policy_fixture()
    return plan_reflow(
        document,
        run_id,
        text,
        fallback_policy="compatible",
        fit_policy=policy,
        frame={"bottom": 200, "left": 30, "right": 30 + width, "top": 250},
        max_tracking_reduction=max_tracking_reduction,
        min_font_size=min_font_size,
    )


def test_each_fit_policy_has_distinct_measured_behavior() -> None:
    preserved = _plan("preserve-size", "Short", 100)
    tracked = _plan("adjust-tracking", "Some wider words", 80, max_tracking_reduction=2)
    reduced = _plan("reduce-size", "Some much wider words here", 80, min_font_size=5)
    wrapped = _plan("wrap-frame", "Some much wider words here", 80)
    expanded = _plan("expand-frame", "Some wider words", 30)
    overflow = _plan("allow-overflow", "Some much wider words here", 30)

    assert preserved.font_size == 12
    assert preserved.tracking == 0
    assert tracked.tracking < 0
    assert tracked.font_size == 12
    assert 5 <= reduced.font_size < 12
    assert wrapped.lines == ("Some much", "wider words", "here")
    assert wrapped.shift > 0
    assert expanded.frame.width > 300
    assert overflow.warnings[0]["code"] == "text_overflow_allowed"


def test_non_overflow_policies_reject_unmeasurable_fit() -> None:
    with pytest.raises(ValueError, match="exceeds"):
        _plan("preserve-size", "Some much wider words here", 30)
    with pytest.raises(ValueError, match="tracking"):
        _plan("adjust-tracking", "Some much wider words here", 30, max_tracking_reduction=0.1)
    with pytest.raises(ValueError, match="minimum size"):
        _plan("reduce-size", "Some much wider words here", 30, min_font_size=10)


@pytest.mark.parametrize(
    ("alignment", "frame", "replacement"),
    [
        ("center", {"bottom": 200, "left": 20, "right": 380, "top": 250}, "Centered replacement"),
        ("right", {"bottom": 100, "left": 250, "right": 380, "top": 150}, "Right replacement"),
    ],
)
def test_reflow_preserves_center_and_right_alignment(
    alignment: str,
    frame: dict[str, float],
    replacement: str,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=400, height=300)
    original = "Centered" if alignment == "center" else "Right edge"
    width = pymupdf.get_text_length(original, fontname="helv", fontsize=12)
    x = (400 - width) / 2 if alignment == "center" else 380 - width
    page.insert_text((x, 70 if alignment == "center" else 170), original, fontname="helv", fontsize=12)
    page.insert_text((20, 230), "Body line stretching to the right edge", fontname="helv", fontsize=12)
    reopened = pymupdf.open(stream=document.tobytes(), filetype="pdf")
    runs, _lines = collect_page_runs(reopened[0], 0)
    target = next(run for run in runs if run.text == original)
    original_center = (target.bbox.x0 + target.bbox.x1) / 2
    original_right = target.bbox.x1

    result = reflow_text(
        reopened,
        target.id,
        replacement,
        fallback_policy="compatible",
        fit_policy="preserve-size",
        frame=frame,
    )
    after_runs, _after_lines = collect_page_runs(reopened[0], 0)
    after = next(run for run in after_runs if run.text == replacement)

    assert result["reflow"]["alignment"] == alignment
    if alignment == "center":
        assert (after.bbox.x0 + after.bbox.x1) / 2 == pytest.approx(original_center, abs=0.2)
    else:
        assert after.bbox.x1 == pytest.approx(original_right, abs=0.2)
