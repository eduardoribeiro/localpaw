"""What a manufacturer tells the layer: something is, or is not, the case for a device."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    PROBLEM = "problem"


#: Kinds that are on until the owner turns them off. Everything else is off until chosen (ADR-0019 §3).
DEFAULT_KINDS = frozenset({
    "low_food", "low_water", "filter_due", "desiccant_due", "bowl_due", "housing_due",
    "cleaning_overdue", "offline", "door_jammed", "waste_full",
})


@dataclass(frozen=True)
class Condition:
    """One thing that can be true of one device. `active` False means "known not to be the case"."""
    manufacturer: str
    device_id: str
    device_name: str
    kind: str
    active: bool
    severity: Severity
    title: str
    message: str

    @property
    def key(self) -> str:
        return f"{self.manufacturer}:{self.device_id}:{self.kind}"

    @property
    def repeats(self) -> bool:
        """A "due" kind repeats while it stays active (at most daily); the others say it once."""
        return self.kind.endswith("_due") or self.kind.endswith("_overdue")
