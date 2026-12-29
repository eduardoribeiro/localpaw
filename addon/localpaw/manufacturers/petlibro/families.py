"""What differs between Petlibro's device families, declared in one place (LPW-117).

A fountain, the One RFID feeder and the Polar report different attributes, take different commands and are
exposed differently, but they share the broker, the envelope, the receipts and the Home Assistant machinery. A
`Family` is the difference as data: which models belong to it, how its reports decode, which controls it
accepts and whether its clock may be set. `Service`, the Home Assistant exporter, the cards and the command API
look a device's family up here and never name a model or a fountain. A new family is a new `Family` value
and a module of decoders and builders; none of the shared code changes.

Only the fountain has decoders and controls today. The feeder family exists so a feeder is recognised as one (its
clock is watched, its card says "feeder"), and gets its readings and controls with LPW-104; until then it decodes
nothing and accepts no command, which is what "answered and shown, never driven" means.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from localpaw.manufacturers.petlibro import display, dockstream, feeder, luma, polar, protocol

Decoder = Callable[[dict[str, Any]], dict[str, Any]]
Builder = Callable[[Any, str, dict[str, Any]], bytes | display.Burst]


@dataclass(frozen=True)
class Control:
    """One thing a user may set. `build(value, msg_id, readings)` makes the message and raises `Refused` for a
    value that must not be sent; `parse(text)` turns a Home Assistant payload into a value, or None for junk;
    `kind` says what the value is (`switch` is a bool, `value` anything else, in the command API's `value`)."""
    capability: str
    key: str
    build: Builder
    parse: Callable[[str], Any]
    kind: str = "value"
    #: Moves something physical. Never retried or queued, and only one may be in flight per device: a second ask while
    #: the first is unanswered is refused, so a double tap cannot feed twice.
    actuator: bool = False
    #: What a successful send leaves on the readings (a setting the device never reports back): `remember(key, value)`.
    remember: Callable[[str, Any], dict[str, Any]] | None = None


def _parse_switch(text: str) -> Any:
    word = text.strip().upper()
    return None if word not in ("ON", "OFF") else word == "ON"


def _parse_mode(text: str) -> Any:
    word = text.strip().lower()
    return word if word in dockstream.FLOW_MODES else None


def _parse_time(text: str) -> Any:
    word = text.strip()
    return word if dockstream._hhmm(word) is not None else None


def _parse_minutes(text: str) -> Any:
    try:
        number = float(text.strip())
    except ValueError:
        return None
    return int(number) if abs(number) < 1e6 and number == int(number) else None


@dataclass(frozen=True)
class Family:
    name: str                   # "fountain"
    category: str               # what the panel calls it: "fountain" or "feeder"
    models: frozenset[str]
    decode_attributes: Decoder  # an attribute report (`ATTR_PUSH_EVENT`, the reply to `ATTR_GET_SERVICE`)
    events: Mapping[str, Decoder] = field(default_factory=dict)  # other events, by `cmd`
    derive: Decoder = lambda readings: {}  # readings worth deriving from the readings so far
    controls: Mapping[str, Control] = field(default_factory=dict)
    #: Events the device expects answered: `cmd` -> the fields the acknowledgement repeats.
    acks: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: May LocalPaw set this device's clock (LPW-110)? Only a feeder: what it feeds depends on its clock.
    sets_clock: bool = False
    #: Models of this family that are only watched, never set: LocalPaw cannot see the plans such a model runs on its own
    #: (the Polar), so a time jump could skip one. It gets no clock correction and no plan sent.
    observe_only: frozenset[str] = frozenset()
    #: Readings a model reports that mean nothing for it, per model: dropped, so no entity or alert is made of them.
    withheld: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def corrects_clock(self, model: str) -> bool:
        return self.sets_clock and model not in self.observe_only
    #: Controls a model of this family does not have: model -> control names. Nothing is built or sent for them.
    unsupported: Mapping[str, frozenset[str]] = field(default_factory=dict)


def _derive_fountain(readings: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if (low := dockstream.low_water(readings)) is not None:
        out["low_water"] = low
    if (water := dockstream.water_ml(readings)) is not None:
        out["water_ml"] = water
    return out


FOUNTAIN = Family(
    "fountain", "fountain", protocol.FOUNTAIN_MODELS,
    decode_attributes=dockstream.decode_attributes,
    events={"WATER_CAP_EVENT": dockstream.decode_water_cap},
    derive=_derive_fountain,
    unsupported={model: frozenset({"pump"}) for model in dockstream.NO_PUMP_MODELS},
    controls={
        "pump": Control("x-petlibro.pump", "pump_on", lambda v, i, r: dockstream.set_pump(bool(v), i),
                        _parse_switch, "switch"),
        "light": Control("x-petlibro.light", "light_on", lambda v, i, r: dockstream.set_light(bool(v), i),
                         _parse_switch, "switch"),
        "flow_mode": Control("x-petlibro.flow-mode", "flow_mode", dockstream.set_flow_mode, _parse_mode),
        "flow_on_min": Control("x-petlibro.flow-on-minutes", "flow_on_min", dockstream.set_flow_on_minutes,
                               _parse_minutes),
        "flow_off_min": Control("x-petlibro.flow-off-minutes", "flow_off_min", dockstream.set_flow_off_minutes,
                                _parse_minutes),
        "light_schedule": Control("x-petlibro.light-schedule", "light_scheduled", dockstream.set_light_scheduled,
                                  _parse_switch, "switch"),
        "light_start": Control("x-petlibro.light-start", "light_start", dockstream.set_light_start, _parse_time),
        "light_end": Control("x-petlibro.light-end", "light_end", dockstream.set_light_end, _parse_time),
        # Zeroes the scale (LPW-227, early beta): moves nothing, but one at a time, and the container must be off first.
        "calibrate_scale": Control("x-petlibro.scale-zero", "scale_zero", dockstream.calibrate_scale, lambda t: True,
                                   actuator=True),
        # Not a Home Assistant control (nothing can type a millisecond date): `Runtime.command("reset_filter")` computes it.
        "filter_due": Control("x-petlibro.filter-due", "filter_due_ms", dockstream.set_filter_due, lambda text: None),
    },
)

def _parse_portions(text: str) -> Any:
    try:
        number = float(text.strip())
    except ValueError:
        return None
    return int(number) if 0 < number < 1000 and number == int(number) else None


parse_portions = _parse_portions


def _parse_text(text: str) -> Any:
    text = " ".join(text.split())
    return text[:display.MAX_TEXT] or None


def _parse_icon(text: str) -> Any:
    """Any name up to 32 characters: which ones exist (built in or saved) is decided where the icon is looked up."""
    word = text.strip()
    return word if 0 < len(word) <= 32 else None


def _parse_animation(text: str) -> Any:
    word = text.strip()
    return word if 0 < len(word) <= 32 else None


def _parse_hours_mode(text: str) -> Any:
    word = text.strip()
    return word if word in feeder.HOURS_MODES else None


def _parse_hhmm(text: str) -> Any:
    word = text.strip()
    return word if dockstream._hhmm(word) is not None and len(word) == 5 else None


def _parse_volume(text: str) -> Any:
    try:
        number = float(text.strip())
    except ValueError:
        return None
    return int(number) if 0 <= number <= 100 and number == int(number) else None


FEEDER = Family(
    "feeder", "feeder", protocol.FEEDER_MODELS, decode_attributes=feeder.decode_attributes, derive=feeder.derive,
    controls={"feed_now": Control("x-petlibro.feed-now", "feed_now", feeder.feed_now, _parse_portions,
                                  actuator=True),
              "volume": Control("x-petlibro.volume", "volume", feeder.set_volume, _parse_volume),
              "indicator_light": Control("x-petlibro.indicator-light", "indicator_on", feeder.set_indicator_light,
                                         _parse_switch, "switch"),
              "buttons_lock": Control("x-petlibro.buttons-lock", "buttons_locked", feeder.set_buttons_lock,
                                      _parse_switch, "switch"),
              "display": Control("x-petlibro.display", "display_on", feeder.set_display, _parse_switch, "switch"),
              "display_text": Control("x-petlibro.display-text", "display_text", feeder.show_text, _parse_text,
                                      remember=feeder.remembered),
              "display_icon": Control("x-petlibro.display-icon", "display_icon", feeder.show_icon, _parse_icon,
                                      remember=feeder.remembered),
              "display_animation": Control("x-petlibro.display-animation", "display_animation", feeder.show_animation,
                                           _parse_animation, remember=feeder.remembered),
              "display_mode": Control("x-petlibro.display-hours", "display_mode", feeder.set_display_mode,
                                      _parse_hours_mode, remember=feeder.remembered),
              "display_start": Control("x-petlibro.display-hours-start", "display_start", feeder.set_display_start,
                                       _parse_hhmm, remember=feeder.remembered),
              "display_end": Control("x-petlibro.display-hours-end", "display_end", feeder.set_display_end, _parse_hhmm,
                                     remember=feeder.remembered),
              "polar_serve": Control("x-petlibro.polar-serve", "polar_busy_serve", polar.serve, lambda t: polar.parse_plate(t),
                                     actuator=True, remember=polar.remembered),
              "polar_stop": Control("x-petlibro.polar-stop", "polar_busy_stop", polar.stop, lambda t: True,
                                    remember=polar.remembered),
              "polar_door": Control("x-petlibro.polar-door", "polar_door", polar.door,
                                    lambda t: t.strip() if t.strip() in ("open", "close") else None, actuator=True),
              "polar_plate": Control("x-petlibro.polar-plate", "polar_plate", polar.move_plate, polar.parse_plate,
                                     actuator=True, remember=polar.remembered),
              "feed_sound": Control("x-petlibro.feed-sound", "audio_url", feeder.set_feed_sound, str,
                                   remember=feeder.remembered),
              "sound_mode": Control("x-petlibro.sound-hours", "sound_mode", feeder.set_sound_mode, _parse_hours_mode,
                                    remember=feeder.remembered),
              "sound_start": Control("x-petlibro.sound-hours-start", "sound_start", feeder.set_sound_start, _parse_hhmm,
                                     remember=feeder.remembered),
              "sound_end": Control("x-petlibro.sound-hours-end", "sound_end", feeder.set_sound_end, _parse_hhmm,
                                   remember=feeder.remembered)},
    unsupported={model: feeder.ALL_CONTROLS - feeder.CONTROLS_OF.get(model, frozenset())
                 for model in protocol.FEEDER_MODELS},
    events={"GRAIN_OUTPUT_EVENT": feeder.decode_grain_output, "WET_GRAIN_OUTPUT_EVENT": feeder.decode_wet_grain_output,
            "ERROR_EVENT": feeder.decode_error_event, "WAREHOUSE_DOOR_EVENT": feeder.decode_door_event},
    acks=feeder.ACKED_EVENTS, sets_clock=True, observe_only=feeder.OBSERVE_ONLY, withheld=feeder.WITHHELD,
)

#: The Luma litter box (early beta, LPW-219): status only, so no control and nothing to acknowledge beyond its start-up.
#: What it reports is followed by `luma.Tracker` (the service routes every message of this family to it), not by a decoder.
LITTERBOX = Family("litterbox", "litterbox", protocol.LITTERBOX_MODELS, decode_attributes=luma.decode_attributes)

FAMILIES: tuple[Family, ...] = (FOUNTAIN, FEEDER, LITTERBOX)


def family_of(model: str | None) -> Family | None:
    """The family a model code belongs to, or None for a model nobody has described."""
    return next((f for f in FAMILIES if model in f.models), None)


def control_named(name: str) -> Control | None:
    """A control by name from any family (names are unique across families), for a caller that has no device yet."""
    return next((f.controls[name] for f in FAMILIES if name in f.controls), None)


