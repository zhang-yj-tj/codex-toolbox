"""In-process, thread-bound approvals based on genuine Codex message activity."""

from __future__ import annotations

import getpass
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from typing import Callable, Iterable

from . import ActivityFailure
from .activity import ActivityError, ActivityReader


IDLE_SECONDS = 3 * 60 * 60


class ApprovalError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _valid_identity(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value.strip() == value and len(value) <= 512


def thread_id_from_metadata(params: object) -> str:
    """Extract a chat identity from host-supplied MCP request metadata.

    A transport session can be shared by chats, so its sessionId is insufficient.
    Tool arguments are deliberately not read by this function.
    """
    metadata = params.get("_meta") if isinstance(params, dict) else None
    thread_id = metadata.get("threadId") if isinstance(metadata, dict) else None
    if not _valid_identity(thread_id):
        raise ApprovalError("NO_THREAD_ID", "The host did not supply a trusted chat identity.")
    return thread_id


@dataclass(frozen=True)
class GrantKey:
    os_user: str
    thread_id: str
    local_identity: str
    target_id: str
    activation_identity: str
    capabilities: frozenset[str]
    grant_id: str


@dataclass
class _Grant:
    last_mono: float
    last_wall: float
    lease: object = None


@dataclass
class ChatLease:
    handle: object
    last_stamp: float

    def close(self):
        self.handle.close()


@dataclass
class _ThreadActivity:
    reader: ActivityReader
    anchor_mono: float
    anchor_wall: float
    last_stamp: float | None = None
    revocations: int = 0


def _os_user() -> str:
    username = getpass.getuser()
    if hasattr(os, "getuid"):
        return f"{os.getuid()}:{username}"
    domain = os.environ.get("USERDOMAIN")
    return f"{domain}\\{username}" if domain else username


class ApprovalManager:
    """Keep approvals in memory and queue revoked connection identities.

    Only the host's trusted interactive approval callback may create a grant.
    The callback is deliberately called outside the state lock so the watchdog
    can expire existing approvals while a human decides.
    """

    def __init__(
        self,
        codex_home: str | Path | None = None,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        reader_factory: Callable = ActivityReader,
    ):
        self._home = codex_home
        self._monotonic = monotonic
        self._wall = wall
        self._reader_factory = reader_factory
        self._user = _os_user()
        self._lock = threading.RLock()
        self._threads: dict[str, _ThreadActivity] = {}
        self._grants: dict[GrantKey, _Grant] = {}
        self._pending: dict[str, object] = {}
        self._scanning: dict[str, object] = {}
        self._revoked: dict[GrantKey, str] = {}

    def _discard(self, key: GrantKey, reason: str = "APPROVAL_ENDED") -> None:
        grant = self._grants.pop(key, None)
        if grant is not None:
            if grant.lease is not None:
                grant.lease.close()
            self._revoked[key] = reason

    def _thread_keys(self, thread_id: str) -> list[GrantKey]:
        return [key for key in self._grants if key.thread_id == thread_id]

    def _forget_if_idle(self, thread_id: str) -> None:
        if thread_id not in self._pending and not self._thread_keys(thread_id):
            self._threads.pop(thread_id, None)

    def _lose_source(self, thread_id: str, reason: ActivityFailure | None) -> None:
        code = reason.value if isinstance(reason, ActivityFailure) else "ACTIVITY_CHECK_FAILED"
        for key in self._thread_keys(thread_id):
            self._discard(key, code)
        self._threads.pop(thread_id, None)
        self._pending.pop(thread_id, None)

    def _new_activity(self, thread_id: str) -> _ThreadActivity:
        return _ThreadActivity(self._reader_factory(self._home, thread_id), self._monotonic(), self._wall())

    @contextmanager
    def _ensure_activity(self, thread_id: str):
        with self._lock:
            if thread_id in self._threads:
                self._refresh(thread_id)
                yield
                return
            if thread_id in self._scanning:
                raise ApprovalError("APPROVAL_PENDING", "The chat's activity is being verified.")
            ticket = object()
            self._scanning[thread_id] = ticket

        try:
            # A cold scan can take longer than a live poll. Keep other threads'
            # expiry and revocation checks running while we verify this one.
            try:
                state = self._new_activity(thread_id)
                initial_events = state.reader.poll()
            except ActivityError:
                raise ApprovalError("NO_ACTIVITY_SOURCE", "The chat activity could not be verified.") from None

            with self._lock:
                if self._scanning.get(thread_id) is not ticket:
                    raise ApprovalError("APPROVAL_STALE", "The activity check is no longer current.")
                self._threads[thread_id] = state
                # Revalidate identity and scan any appends before publishing
                # events or starting an approval on this snapshot.
                self._refresh(thread_id, initial_events)
                yield
        finally:
            with self._lock:
                if self._scanning.get(thread_id) is ticket:
                    self._scanning.pop(thread_id)

    def _refresh(self, thread_id: str, initial_events=()) -> _ThreadActivity:
        try:
            state = self._threads.get(thread_id)
            if state is None:
                state = self._new_activity(thread_id)
                self._threads[thread_id] = state
            events = state.reader.poll()
            now_mono = self._monotonic()
            now_wall = self._wall()
            for event in chain(initial_events, events):
                stamp = event.timestamp
                if stamp > now_wall + 60 or (state.last_stamp is not None and stamp < state.last_stamp):
                    raise ActivityError("Activity message times are inconsistent.", reason=ActivityFailure.INVALID_TIME)
                if event.revoke:
                    state.revocations += 1
                    self._pending.pop(thread_id, None)
                state.last_stamp = stamp
                # The fixed monotonic anchor prevents a wall-clock rollback
                # from moving an existing grant's inactivity deadline forward.
                event_mono = min(now_mono, state.anchor_mono + stamp - state.anchor_wall)
                for key in self._thread_keys(thread_id):
                    grant = self._grants[key]
                    if (event.revoke or event_mono - grant.last_mono >= IDLE_SECONDS
                            or stamp - grant.last_wall >= IDLE_SECONDS):
                        self._discard(key)
                    elif event_mono > grant.last_mono:
                        grant.last_mono = event_mono
                        grant.last_wall = max(grant.last_wall, stamp)
            for key in self._thread_keys(thread_id):
                if now_mono - self._grants[key].last_mono >= IDLE_SECONDS:
                    self._discard(key)
            if state.last_stamp is None:
                raise ActivityError("No genuine completed message was found for this chat.", reason=ActivityFailure.NO_MESSAGES)
            return state
        except ActivityError as error:
            self._lose_source(thread_id, error.reason)
            raise ApprovalError("NO_ACTIVITY_SOURCE", "The chat activity could not be verified.") from None

    def check_activity(self, thread_id: str) -> None:
        """Check the same source and timestamps without consuming any live reader or grant."""
        probe = ApprovalManager(self._home, monotonic=self._monotonic, wall=self._wall,
                                reader_factory=self._reader_factory)
        probe._refresh(thread_id)

    def ensure(
        self,
        thread_id: str,
        local_identity: str,
        target_id: str,
        activation_identity: str,
        capabilities: Iterable[str],
        approve: Callable[[dict], bool],
    ) -> GrantKey:
        """Return an existing live approval or ask the host for a new one."""
        if not _valid_identity(thread_id):
            raise ApprovalError("NO_THREAD_ID", "The host did not supply a trusted chat identity.")
        if not _valid_identity(local_identity) or not _valid_identity(activation_identity):
            raise ApprovalError("INVALID_BINDING", "The local controller or activation identity is unavailable.")
        if not isinstance(target_id, str) or not re.fullmatch(r"[0-9]{9}", target_id):
            raise ApprovalError("INVALID_BINDING", "The target must be a nine-digit device identity.")
        try:
            requested = frozenset(capabilities)
        except TypeError:
            raise ApprovalError("INVALID_BINDING", "The requested remote capabilities are invalid.") from None
        if not requested or not requested <= {"ssh", "watch"}:
            raise ApprovalError("INVALID_BINDING", "The requested remote capabilities are invalid.")

        with self._ensure_activity(thread_id):
            for key in self._thread_keys(thread_id):
                if (
                    key.os_user == self._user
                    and key.local_identity == local_identity
                    and key.target_id == target_id
                    and key.activation_identity == activation_identity
                    and key.capabilities == requested
                ):
                    return key
            if thread_id in self._pending:
                raise ApprovalError("APPROVAL_PENDING", "The chat already has a pending approval request.")
            if not callable(approve):
                self._forget_if_idle(thread_id)
                raise ApprovalError("APPROVAL_REQUIRED", "A verified chat instruction is required.")
            for key in self._thread_keys(thread_id):
                if (
                    key.os_user != self._user
                    or key.local_identity != local_identity
                    or key.activation_identity != activation_identity
                    or (key.target_id == target_id and not key.capabilities.isdisjoint(requested))
                ):
                    self._discard(key)
            ticket = object()
            self._pending[thread_id] = ticket

        prompt = {
            "message": f"Allow this chat to use {', '.join(sorted(requested))} on device {target_id}? "
            "The approval expires after three hours without a genuine message in this chat.",
            "thread_id": thread_id,
            "local_identity": local_identity,
            "target_id": target_id,
            "activation_identity": activation_identity,
            "capabilities": sorted(requested),
        }
        failure = lease = None
        try:
            result = approve(prompt)
            lease = result if isinstance(result, ChatLease) else None
            accepted = result is True or lease is not None
        except ApprovalError as error:
            failure, accepted = error, False
        except Exception:
            accepted = False

        with self._lock:
            if self._pending.get(thread_id) is not ticket:
                if lease:
                    lease.close()
                raise ApprovalError("APPROVAL_STALE", "The pending approval is no longer valid.")
            self._pending.pop(thread_id)
            if not accepted:
                self._forget_if_idle(thread_id)
                if failure is not None:
                    raise failure
                raise ApprovalError("APPROVAL_DENIED", "The remote device approval was declined or unavailable.")
            try:
                revocations = self._threads[thread_id].revocations
                state = self._refresh(thread_id)
                now_mono = self._monotonic()
                if lease and (state.revocations != revocations or state.last_stamp < lease.last_stamp or
                              self._wall() - lease.last_stamp >= IDLE_SECONDS):
                    raise ApprovalError("APPROVAL_STALE", "Chat authorization expired.")
            except Exception:
                if lease:
                    lease.close()
                raise
            key = GrantKey(
                self._user, thread_id, local_identity, target_id, activation_identity, requested, uuid.uuid4().hex
            )
            # Reopening transport cannot move the last genuine message forward.
            effective_wall = state.anchor_wall + (now_mono - state.anchor_mono)
            stamp = min(state.last_stamp, effective_wall) if lease else effective_wall
            self._grants[key] = _Grant(now_mono - (effective_wall - stamp), stamp, lease)
            return key

    def valid(self, key: GrantKey) -> bool:
        """Check live activity before starting another protected operation."""
        with self._lock:
            if key not in self._grants:
                return False
            try:
                self._refresh(key.thread_id)
            except ApprovalError:
                return False
            self._forget_if_idle(key.thread_id)
            return key in self._grants

    def sweep(self) -> set[GrantKey]:
        return set(self.sweep_reasons())

    def revoked_reason(self, key: GrantKey) -> str:
        with self._lock:
            return self._revoked.get(key, "APPROVAL_ENDED")

    def sweep_reasons(self) -> dict[GrantKey, str]:
        """Consume the same revocations together with their fixed diagnostic codes."""
        with self._lock:
            thread_ids = {key.thread_id for key in self._grants} | set(self._pending)
            for thread_id in thread_ids:
                try:
                    self._refresh(thread_id)
                except ApprovalError:
                    continue
                self._forget_if_idle(thread_id)
            revoked = self._revoked
            self._revoked = {}
            return revoked

    def revoke(self, key: GrantKey) -> None:
        with self._lock:
            self._discard(key)
            self._forget_if_idle(key.thread_id)

    def revoke_all(self) -> None:
        with self._lock:
            for key in list(self._grants):
                self._discard(key)
            self._pending.clear()
            self._scanning.clear()
            self._threads.clear()
