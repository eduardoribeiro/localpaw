"""The Petlibro Wi-Fi setup tool (LPW-240): the setup message and the checks made before anything is sent."""
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "petlibro_wifi_setup", Path(__file__).resolve().parent.parent / "tools" / "petlibro_wifi_setup.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)


def test_packet_layout():
    packet = tool.build_packet("Home", "secret12", "192.168.1.10")
    broker = b"192.168.1.10:1883"
    fields = bytes([4]) + b"Home" + bytes([8]) + b"secret12" + bytes([len(broker)]) + broker + bytes([1]) + b"1"
    assert packet == b"DL" + bytes([3, 0, 0, len(fields)]) + fields + b"\xff"


def test_packet_counts_bytes_not_characters():
    packet = tool.build_packet("Café", "", "10.0.0.2")
    assert bytes([5]) + "Café".encode() in packet


def test_a_field_too_long_for_one_length_byte_is_refused():
    with pytest.raises(ValueError):
        tool.build_packet("x" * 256, "", "10.0.0.2")


@pytest.mark.parametrize("wifi,password", [("", "password1"), ("n" * 33, "password1"), ("Home", "short")])
def test_impossible_wifi_details_are_refused(wifi, password):
    with pytest.raises(SystemExit):
        tool.check_wifi(wifi, password)


def test_open_network_and_valid_details_pass():
    tool.check_wifi("Home", "")
    tool.check_wifi("Home", "password1")


def test_setup_mode_needs_the_open_port_and_the_closed_neighbour(monkeypatch):
    closed = {tool.SETUP_PORT - 1}
    monkeypatch.setattr(tool, "refuses", lambda host, port: port in closed)
    assert tool.in_setup_mode("192.168.1.1")
    closed.clear()                                  # a router that refuses nothing is not a device in setup mode
    assert not tool.in_setup_mode("192.168.1.1")
    closed.update({tool.SETUP_PORT, tool.SETUP_PORT - 1})
    assert not tool.in_setup_mode("192.168.1.1")
