"""Pairing a collar to a One RFID feeder from LocalPaw, without the Petlibro app (LPW-223, early beta).

ADAPTED FROM smcneece/petlibro-local (MIT, copyright (c) 2026 Shawn McNeece): the flow and every safeguard in
`addon/app/devices.py` (v2026.12.4, "Collar pairing", from maslygan's PR #40), which its author ran on a One RFID
(firmware 3.0.72, local broker, no cloud): a collar read 12 s after the request, the add acknowledged with `code` 0 0.4 s
later, and the lid opened for the new collar. The commands were captured from the Petlibro app's own pairing. `reported`.

The flow:

1. `DISCOVERY_RFID_SERVICE`. The feeder answers on `service/post` with `code` 0 and `rfids: [<tag>]`, but only once a
   collar is held to the front of it (4 s after the request in the capture). We wait up to a minute.
2. `ADD_OR_UPDATE_RFID_SERVICE` with exactly one tag, then `DISCOVERY_STOP_SERVICE` with the SAME `msgId`, as the app does.
   The feeder answers the add on `system/post` with `code` 0.

What is guarded, because the feeder gives no other sign that it went wrong:

* **One tag only.** A command with two tags left only the last one working, so a collar paired in the Petlibro app before
  stops opening the lid once this pairs another. The panel says so before it starts.
* **A reply counts only for its own request**: the `cmd` and the `msgId` must match, so a late answer to an earlier attempt
  cannot confirm a new one. `code` must be the integer 0 (not `True`, not `"0"`). The read must be exactly one distinct
  tag of 6 to 20 digits; two different tags, or a malformed one, are refused.
* **STOP goes out on every way out** (no collar, a bad read, a refusal, no answer, a cancel, a task cancelled): a publish
  that fails or hangs is given up after 5 s and tried once more with the same `msgId`, and a new pairing on that feeder
  cannot start until then.
* **One pairing per feeder.** A cancel names its attempt and works only while the feeder still waits for a collar.
* **A collar another pet already owns is refused** before anything is paired.

The tag is linked to the chosen pet only after the feeder confirmed, and only if the pet still exists and no other pet took
the tag meanwhile. The feeder never says which tag it holds, so nothing here can read one back.

Nothing here touches the network itself: `send` and `link` are given by the caller, and replies are fed in with `on_reply`.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger(__name__)

MODEL = "PLAF301"  # the One RFID: nothing here is known to hold for any other feeder
DISCOVER_TIMEOUT_SECS = 60.0
ACK_TIMEOUT_SECS = 15.0
STOP_SEND_TIMEOUT_SECS = 5.0

DISCOVER, ADD, STOP = "DISCOVERY_RFID_SERVICE", "ADD_OR_UPDATE_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"
#: What a feeder may answer to us, whichever channel it uses. Anything else is not for the pairing.
COMMANDS = frozenset({DISCOVER, ADD, "DEL_RFID_SERVICE", STOP})

#: `send(serial, cmd, msg_id, **fields)` publishes one message to the feeder; False when it could not.
Send = Callable[..., Awaitable[bool]]
#: `link(pet_id, tag)` records the tag on a pet after the feeder confirmed; returns plain data for the panel.
Link = Callable[[int, str], Awaitable[dict[str, Any]]]


class PairingError(Exception):
    """A pairing that did not work. The text is ours and safe to show."""
    status = 400


class Busy(PairingError):
    status = 409


class TooLate(PairingError):
    status = 409


class NotFound(PairingError):
    status = 404


class _Cancelled(Exception):
    """The owner cancelled while the feeder was still waiting for a collar."""


def valid_tag(tag: Any) -> bool:
    return isinstance(tag, str) and 6 <= len(tag) <= 20 and tag.isascii() and tag.isdigit()


def code_of(reply: dict[str, Any] | None) -> int | None:
    """The reply's code when it is a real integer (not True, not "0"), else None."""
    code = (reply or {}).get("code")
    return code if type(code) is int else None


class Attempt:
    def __init__(self, pet_id: int | None) -> None:
        self.id = uuid.uuid4().hex
        self.pet_id = pet_id
        self.state = "waiting"  # waiting -> pairing -> done | failed | cancelled
        self.result: dict[str, Any] = {}
        self.cancel = asyncio.Event()
        self.closing = False  # the outcome is decided and STOP is still going out
        self.msg_id: str | None = None  # of the current request; STOP reuses it
        self.stop_sent = False
        self.task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self.state in ("waiting", "pairing")

    def view(self) -> dict[str, Any]:
        return {"attempt": self.id, "state": self.state, "pet_id": self.pet_id, **self.result}


class Pairing:
    def __init__(self, send: Send, link: Link, owner_of: Callable[[str], dict[str, Any] | None],
                 *, discover_timeout: float = DISCOVER_TIMEOUT_SECS, ack_timeout: float = ACK_TIMEOUT_SECS,
                 stop_timeout: float = STOP_SEND_TIMEOUT_SECS) -> None:
        self._send, self._link, self._owner_of = send, link, owner_of
        self._discover_timeout, self._ack_timeout, self._stop_timeout = discover_timeout, ack_timeout, stop_timeout
        self._waiting: dict[tuple[str, str, str], asyncio.Future[dict[str, Any]]] = {}
        self._attempts: dict[str, Attempt] = {}

    # ---- replies -------------------------------------------------------------------------------------------
    def on_reply(self, serial: str, msg: dict[str, Any]) -> None:
        """A feeder's answer. It settles only the request with the same `cmd` and `msgId`; anything else is ignored."""
        cmd, msg_id = msg.get("cmd"), msg.get("msgId")
        if not isinstance(cmd, str) or not isinstance(msg_id, str):
            return
        future = self._waiting.get((serial, cmd, msg_id))
        if future is not None and not future.done():
            log.info("Petlibro %s answered %s (code %s)", serial, cmd, msg.get("code"))
            future.set_result(msg)

    @contextlib.contextmanager
    def _expect(self, serial: str, cmd: str, msg_id: str):
        """Register for the reply before the request goes out, so a fast one cannot be missed."""
        key = (serial, cmd, msg_id)
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._waiting[key] = future
        try:
            yield future
        finally:
            self._waiting.pop(key, None)

    @staticmethod
    async def _wait(future: asyncio.Future[dict[str, Any]], timeout: float,
                    cancel: asyncio.Event | None = None) -> dict[str, Any] | None:
        """The reply, or None on a timeout. Raises `_Cancelled` when the cancel is set first."""
        waiters: set[asyncio.Future[Any]] = {future}
        cancel_wait = asyncio.ensure_future(cancel.wait()) if cancel is not None else None
        if cancel_wait is not None:
            waiters.add(cancel_wait)
        try:
            await asyncio.wait(waiters, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if cancel_wait is not None:
                cancel_wait.cancel()
        if future.done():
            return future.result()
        if cancel is not None and cancel.is_set():
            raise _Cancelled
        return None

    # ---- the flow --------------------------------------------------------------------------------------------
    async def _stop(self, serial: str, msg_id: str | None) -> bool:
        """End pairing mode, best effort: False when the publish failed or took too long. A task cancel still propagates."""
        if msg_id is None:
            return True
        try:
            return bool(await asyncio.wait_for(self._send(serial, STOP, msg_id), self._stop_timeout))
        except TimeoutError:
            return False
        except Exception:  # noqa: BLE001 - a broker fault must not hide the outcome
            log.exception("Petlibro %s: could not end pairing mode", serial)
            return False

    async def _discover(self, serial: str, attempt: Attempt) -> str:
        attempt.msg_id = uuid.uuid4().hex
        with self._expect(serial, DISCOVER, attempt.msg_id) as future:
            if not await self._send(serial, DISCOVER, attempt.msg_id):
                raise PairingError("Could not send the command to the feeder.")
            reply = await self._wait(future, self._discover_timeout, attempt.cancel)
        if reply is None:
            raise PairingError("No collar was read. Hold the collar flat against the front of the feeder and try again.")
        tags = reply.get("rfids")
        if code_of(reply) != 0 or not isinstance(tags, list) or not tags or not all(valid_tag(t) for t in tags):
            raise PairingError("The feeder could not read the collar. Try again.")
        if len(set(tags)) > 1:
            raise PairingError("More than one collar was read. Hold only one collar near the feeder.")
        return str(tags[0])

    def _check_owner(self, pet_id: int | None, tag: str) -> None:
        owner = self._owner_of(tag)
        if pet_id is not None and owner is not None and owner.get("id") != pet_id:
            raise PairingError(f"This collar belongs to {owner.get('name') or 'another pet'}. "
                               "Pick that pet, or remove the link from its profile first.")

    async def _add(self, serial: str, attempt: Attempt, tag: str) -> None:
        """Pair the tag. STOP goes out straight after the add with the same `msgId`, as the app does; the answer may
        arrive while STOP is still being sent."""
        attempt.msg_id = uuid.uuid4().hex
        with self._expect(serial, ADD, attempt.msg_id) as future:
            if not await self._send(serial, ADD, attempt.msg_id, rfids=[tag]):
                raise PairingError("Could not send the command to the feeder.")
            attempt.stop_sent = await self._stop(serial, attempt.msg_id)
            ack = await self._wait(future, self._ack_timeout)
        code = code_of(ack)
        if code is None:
            raise PairingError("The feeder did not confirm the pairing, so it is not known whether the collar was paired. "
                               "Try again.")
        if code != 0:
            raise PairingError(f"The feeder refused the pairing (code {code}).")

    async def _close(self, serial: str, attempt: Attempt, state: str, result: dict[str, Any]) -> None:
        """Send STOP (tried twice) before the outcome is shown. Until then the attempt still counts as running, so a new
        pairing cannot start before this STOP."""
        attempt.closing = True
        try:
            if not attempt.stop_sent:
                for _ in range(2):
                    if await self._stop(serial, attempt.msg_id):
                        break
        finally:
            attempt.state, attempt.result = state, result
            log.info("Petlibro %s: collar pairing %s", serial, state)

    async def _run(self, serial: str, attempt: Attempt) -> None:
        state, result = "failed", {"message": "Pairing failed."}
        try:
            tag = await self._discover(serial, attempt)
            self._check_owner(attempt.pet_id, tag)
            if attempt.cancel.is_set():  # cancelled in the same moment the collar was read
                raise _Cancelled
            attempt.state = "pairing"
            await self._add(serial, attempt, tag)
            log.info("Petlibro %s: paired collar ...%s", serial, tag[-4:])
            linked = await self._link(attempt.pet_id, tag) if attempt.pet_id is not None else {"pet_linked": False}
            result, state = {"tag": tag, **linked}, "done"
        except _Cancelled:
            state, result = "cancelled", {"message": "Pairing cancelled."}
        except PairingError as exc:
            result = {"message": str(exc)}
        except asyncio.CancelledError:
            result = {"message": "Pairing was interrupted."}
            raise
        except Exception:  # noqa: BLE001 - one pairing's fault is its own outcome, never a crash
            log.exception("Petlibro %s: collar pairing failed", serial)
        finally:
            await self._close(serial, attempt, state, result)

    # ---- what the panel calls ----------------------------------------------------------------------------------
    def start(self, serial: str, pet_id: int | None = None) -> dict[str, Any]:
        """Start waiting for the next collar held to the feeder. The caller has checked that the feeder is a One RFID, that
        it is online and that the pet exists. Raises `Busy` while another pairing on this feeder has not finished."""
        current = self._attempts.get(serial)
        if current is not None and current.running:
            raise Busy("A pairing is already running on this feeder.")
        attempt = Attempt(pet_id)
        self._attempts[serial] = attempt
        attempt.task = asyncio.get_running_loop().create_task(self._run(serial, attempt))
        return attempt.view()

    def status(self, serial: str) -> dict[str, Any]:
        attempt = self._attempts.get(serial)
        return attempt.view() if attempt is not None else {"state": "none"}

    def cancel(self, serial: str, attempt_id: Any) -> None:
        """Cancel the named attempt while the feeder still waits for a collar. Too late once the collar is being paired."""
        attempt = self._attempts.get(serial)
        if attempt is None or attempt.id != attempt_id or not attempt.running or attempt.closing:
            raise NotFound("No such pairing is running.")
        if attempt.state != "waiting":
            raise TooLate("Too late to cancel: the collar is already being paired.")
        attempt.cancel.set()

    async def close(self) -> None:
        """Stop every pairing still waiting (each one sends its STOP on the way out). Called when the add-on stops."""
        tasks = [a.task for a in self._attempts.values() if a.running and a.task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
