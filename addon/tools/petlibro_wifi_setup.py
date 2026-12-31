"""Put a Petlibro device on your Wi-Fi, pointed at LocalPaw, without the Petlibro app (LPW-240, early beta).

Adapted from Petlibro Local's `tools/wifi_setup.py` (MIT, adbsmith's work; see THIRD_PARTY.md). It gives a new or reset
device your Wi-Fi details and the address of the MQTT broker it should use, over the Wi-Fi hotspot the device opens
in setup mode. No Petlibro app, account or cloud is involved.

Reported working on ONE device by its author: a Dockstream RFID Smart Fountain (PLWF305, firmware 1.0.21). Nobody
has run it here. Other models may work differently or not at all, so treat it as early beta.

Needs Python 3.9+ and no extra packages, on a computer with Wi-Fi. You join the device's hotspot by hand, so it
is not tied to one operating system. It sends nothing until you press Enter.

SECURITY: the hotspot has no password and the setup message is not encrypted, so someone nearby could read your
Wi-Fi password while it is sent. The Petlibro app has the same weakness. The script asks for the password without
showing it and never saves it.

FEEDERS: write down the feeding plans before you reset one, in case the reset clears them, and have another way to
feed your pet ready.

How to use it
-------------
Start on your normal Wi-Fi. Give the address of the machine the device should reach: your Home Assistant, or the
host running LocalPaw.

    python3 petlibro_wifi_setup.py --broker 192.168.1.10

1. Type your Wi-Fi name and password. The device needs a 2.4 GHz network.
2. Put the device in setup mode (on the RFID fountain, hold Reset for 6 seconds until the light blinks white).
   Join this computer to the device's hotspot, whose name starts with "PL-", and press Enter.
3. Go back to your normal Wi-Fi and watch the device.

The device always dials port 1883 on that address. LocalPaw listens on `petlibro_port` (18830 by default), so
redirect the device's port-1883 traffic to it at your router, or use the same address of a broker that already
listens on 1883. LocalPaw's own broker takes whatever login the device brings, so nothing has to be copied
across first. A firewall must let the device through.
"""

import argparse
import getpass
import ipaddress
import socket
import sys
import time

MQTT_PORT = 1883                # the port the device dials; there is no way to tell it another
SETUP_PORT = 17484              # UDP, open on a device in setup mode
SET_WIFI_AND_BROKER = 3
ACCOUNT = "1"                   # normally the owner's Petlibro account number, but 1 works


# -- Talking to the device ----------------------------------------------------------------------------------------

def build_packet(wifi: str, password: str, broker: str) -> bytes:
    """The setup message, as recorded from the Petlibro app: a header, four length-prefixed strings, a trailer."""
    fields = b""
    for text in (wifi, password, f"{broker}:{MQTT_PORT}", ACCOUNT):
        raw = text.encode("utf-8")
        if len(raw) > 255:
            raise ValueError("a field is longer than the message can carry")
        fields += bytes([len(raw)]) + raw
    return b"DL" + bytes([SET_WIFI_AND_BROKER, 0, 0, len(fields)]) + fields + b"\xff"


def refuses(host: str, port: int) -> bool:
    """True if something at host answers that this UDP port is closed. An open port stays silent, and so does an
    address with nothing behind it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.7)
        try:
            s.connect((host, port))
            s.send(b"\0")
            s.recv(64)
        except ConnectionError:
            return True
        except OSError:
            pass
    return False


def in_setup_mode(host: str) -> bool:
    """The setup port is open and the one next to it is closed. This keeps the Wi-Fi password from going to a home
    router that happens to have the same address."""
    return not refuses(host, SETUP_PORT) and refuses(host, SETUP_PORT - 1)


def found_device(host: str) -> bool:
    """Checked three times in a row, since one lost packet could mislead it, for a few seconds: a hotspot that was
    just joined is not ready at once."""
    for _ in range(6):
        if all(in_setup_mode(host) for _ in range(3)):
            return True
        time.sleep(1)
    return False


def set_up(device: str, wifi: str, password: str, broker: str) -> None:
    """Send the setup message, once this computer is on the device's hotspot."""
    print("\nPut the device in setup mode, then join this computer to the device's Wi-Fi")
    print('hotspot. Its name starts with "PL-".')
    input(f'Then press Enter to tell it to join "{wifi}" and use the broker at {broker}. ')
    while not found_device(device):
        print(f"\nNothing was sent, because no device in setup mode answers at {device}.")
        input("Check that this computer is on the hotspot, then press Enter to try again. ")

    packet = build_packet(wifi, password, broker)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(packet, (device, SETUP_PORT))
    # It sends no reply. Closing its hotspot is the sign that it took the message.
    missed = 0
    for _ in range(20):
        missed = 0 if in_setup_mode(device) else missed + 1
        if missed == 3:
            print("The device closed its hotspot, so it got the message.")
            return
    sys.exit("The hotspot is still there, so the device didn't act on the message.")


# -- Questions ----------------------------------------------------------------------------------------------------

def check_wifi(wifi: str, password: str) -> None:
    """Refuse what a Wi-Fi network cannot have, before anything is sent."""
    if not 1 <= len(wifi.encode("utf-8")) <= 32:
        sys.exit("A Wi-Fi name has 1 to 32 characters.")
    if password and not 8 <= len(password.encode("utf-8")) <= 63:
        sys.exit("A Wi-Fi password has 8 to 63 characters. Leave it empty only for an open network.")


def ask_wifi() -> tuple[str, str]:
    wifi = input("Name of the Wi-Fi the device should join (2.4 GHz): ").strip()
    password = getpass.getpass("Its password (not shown): ")
    check_wifi(wifi, password)
    if getpass.getpass("The password again: ") != password:
        sys.exit("The two passwords are different. Nothing was sent.")
    return wifi, password


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Put a Petlibro device on your Wi-Fi, pointed at LocalPaw. The instructions are at the top of this file.")
    parser.add_argument("--broker", required=True, metavar="ADDRESS",
                        help="IP address the device should dial (port 1883): your Home Assistant, or the host running LocalPaw")
    parser.add_argument("--device", default="192.168.1.1", metavar="ADDRESS",
                        help="the device's address on its own hotspot (default: %(default)s)")
    args = parser.parse_args()
    for address in (args.broker, args.device):
        try:
            ipaddress.IPv4Address(address)
        except ValueError:
            parser.error(f"{address} is not an IP address like 192.168.1.10")

    wifi, password = ask_wifi()
    set_up(args.device, wifi, password, args.broker)
    print(f"""
Go back to your normal Wi-Fi and watch the device. On the RFID fountain, a solid white light means it worked.

If it goes back to blinking white, it gave up. Check that:
  - the Wi-Fi name and password are right, and it is a 2.4 GHz network
  - the device's port-1883 traffic reaches LocalPaw (its `petlibro_port`, 18830 by default)
  - nothing blocks the device from reaching {args.broker}, such as a firewall""")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
