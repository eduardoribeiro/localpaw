"""Portion calibration in the panel (LPW-155): a card per feeder, the three-weighing dialog, and honest labels."""

from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "localpaw" / "web"
JS = (WEB / "static" / "js" / "preferences-settings.js").read_text()


def test_each_feeder_says_whether_its_grams_are_yours_an_estimate_or_absent():
    row = JS[JS.index("function calibrationRow") : JS.index("function calibrationBlock")]
    assert "Calibrated by you" in row  # the owner's own measurement
    assert (
        "Estimate (" in row and "estimate_source" in row
    )  # the manufacturer's figure is named as such
    assert (
        "Not calibrated" in row and "Shown in portions" in row
    )  # nothing is invented for Petlibro


def test_the_dialog_takes_three_weighings_in_grams_and_saves_their_average():
    assert "Step ${step + 1} of 3" in JS
    assert "Weighing ${i + 1} (g)" in JS and "const avg = " in JS
    assert (
        "const MIN_G = 0.5;" in JS and "const MAX_G = 250;" in JS
    )  # the same bounds the server enforces
    assert "grams_per_portion: avg()" in JS


def test_the_panel_bounds_match_the_servers():
    from localpaw.web.api import calibration

    assert (calibration.MIN_GRAMS, calibration.MAX_GRAMS) == (0.5, 250.0)
    assert calibration.PETKIT_ESTIMATE_GRAMS == 10.0
