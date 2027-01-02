"""Product photos and brand logos: every file is for a model or brand the panel knows."""
from pathlib import Path

from localpaw.manufacturers.petlibro.cards import NAMES as PETLIBRO_MODELS
from localpaw.utils.const import DEVICE_TYPES_ALL

STATIC = Path(__file__).resolve().parents[1] / "localpaw" / "web" / "static"
WIZARD = (STATIC / "js" / "wizard.js").read_text()


def test_every_device_photo_is_named_after_a_codename_the_panel_serves():
    # cards ask for `static/devices/<codename>.png`; a typo in a filename would never be requested
    files = sorted((STATIC / "devices").glob("*"))
    assert files, "expected product photos"
    for f in files:
        assert f.suffix == ".png", f"{f.name}: the panel only asks for .png"
        # a Petlibro card asks for `<model>.png` lowercased, and `<model>-<colour>.png` for a colour
        known = DEVICE_TYPES_ALL | {m.lower() for m in PETLIBRO_MODELS}
        assert f.stem.split("-")[0] in known, f"{f.name} is not a known device codename"


def test_every_brand_the_wizard_lists_has_a_logo():
    ids = [b for b in ("petkit", "petlibro", "tuya") if f"id: '{b}'" in WIZARD]
    assert ids == ["petkit", "petlibro", "tuya"]
    for b in ids:
        assert (STATIC / "brands" / f"{b}.png").is_file(), f"no logo for {b}"


def test_images_stay_small_enough_to_ship_in_the_add_on():
    for f in [*(STATIC / "devices").glob("*.png"), *(STATIC / "brands").glob("*.png")]:
        assert f.stat().st_size < 200_000, f"{f.name} is {f.stat().st_size} bytes; resize it"
