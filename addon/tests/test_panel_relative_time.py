"""LPW-190: devices.js called relUntil without importing it, so the Bluetooth accessory's retry line threw."""

import re
from pathlib import Path

JS = Path(__file__).resolve().parent.parent / "localpaw" / "web" / "static" / "js"


def test_core_exports_relUntil_and_devices_imports_it():
    core = (JS / "core.js").read_text()
    exported = re.search(r"export \{([^}]*)\}", core).group(1)
    assert "relUntil" in {n.strip() for n in exported.split(",")}

    devices = (JS / "devices.js").read_text()
    imported = re.search(r"import \{([^}]*)\} from './core\.js'", devices).group(1)
    assert "relUntil" in {n.strip() for n in imported.split(",")}
