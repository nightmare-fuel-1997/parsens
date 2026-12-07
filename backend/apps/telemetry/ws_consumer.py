"""Django Channels WebSocket consumers for live slot telemetry & scoped org alerts."""

from __future__ import annotations

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.db import transaction

from apps.accounts.permissions import allowed_slot_ids, can_access_slot
from apps.telemetry.ws import (
    authenticate_ws_scope,
    get_ws_redis,
    max_ws_connections_per_user,
)
from apps.tenants.context import tenant_context


@database_sync_to_async
def _auth_and_check_slot(scope, slot_id: int):
    user, claims = authenticate_ws_scope(scope)
    if user is None or claims is None:
        return None, None, False
    org_id = claims.get("org_id")
    if not org_id:
        return user, claims, False
    with transaction.atomic(), tenant_context(org_id):
        if claims.get("support_session") or claims.get("installer_session"):
            allowed = True
        else:
            allowed = can_access_slot(user, org_id, slot_id)
    return user, claims, allowed


@database_sync_to_async
def _auth_and_resolve_allowed_slots(scope):
    user, claims = authenticate_ws_scope(scope)
    if user is None or claims is None:
        return None, None, None
    org_id = claims.get("org_id")
    if not org_id:
        return user, claims, set()
    with transaction.atomic(), tenant_context(org_id):
        if claims.get("support_session") or claims.get("installer_session"):
            return user, claims, None
        return user, claims, allowed_slot_ids(user, org_id)


@database_sync_to_async
def _acquire_ws_slot(user_id: int) -> bool:
    try:
        r = get_ws_redis()
        key = f"ws:conn:{user_id}"
        cur = int(r.incr(key))
        r.expire(key, 3600)
        if cur > max_ws_connections_per_user():
            r.decr(key)
            return False
        return True
    except Exception:
        return True


@database_sync_to_async
def _release_ws_slot(user_id: int) -> None:
    try:
        r = get_ws_redis()
        key = f"ws:conn:{user_id}"
        val = int(r.decr(key))
        if val <= 0:
            r.delete(key)
    except Exception:
        pass


class _SafeWsMixin:
    """Ensures acquired WS slots in Redis are always released even on consumer crash."""

    _slot_acquired = False

    async def _release_if_acquired(self) -> None:
        if getattr(self, "_slot_acquired", False):
            self._slot_acquired = False
            if hasattr(self, "user_id"):
                await _release_ws_slot(self.user_id)

    async def __call__(self, scope, receive, send):
        self._slot_acquired = False
        try:
            return await super().__call__(scope, receive, send)
        finally:
            await self._release_if_acquired()


class SlotTelemetryConsumer(_SafeWsMixin, AsyncJsonWebsocketConsumer):
    """Streams real-time 1m telemetry & sub-second Live Auto-RoC frames for one SensorSlot."""

    async def connect(self):
        slot_id = int(self.scope["url_route"]["kwargs"]["slot_id"])
        user, claims, allowed = await _auth_and_check_slot(self.scope, slot_id)
        if user is None:
            await self.close(code=4401)
            return
        if not allowed or not claims.get("org_id"):
            await self.close(code=4403)
            return
        if not await _acquire_ws_slot(user.id):
            await self.close(code=4429)
            return

        self.user_id = user.id
        self._slot_acquired = True
        self.org_id = str(claims["org_id"])
        self.slot_id = slot_id
        self.group_name = f"telemetry_{self.org_id}_{slot_id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            try:
                await self.channel_layer.group_discard(self.group_name, self.channel_name)
            except Exception:
                pass
        await self._release_if_acquired()

    async def telemetry_reading(self, event):
        await self.send_json(event["payload"])

    async def telemetry_live(self, event):
        await self.send_json(event["payload"])


class OrgAlertConsumer(_SafeWsMixin, AsyncJsonWebsocketConsumer):
    """Streams real-time alerts for an org, strictly filtered to the caller's allowed slots."""

    async def connect(self):
        user, claims, allowed = await _auth_and_resolve_allowed_slots(self.scope)
        if user is None:
            await self.close(code=4401)
            return
        if not claims or not claims.get("org_id"):
            await self.close(code=4403)
            return
        if not await _acquire_ws_slot(user.id):
            await self.close(code=4429)
            return

        self.user_id = user.id
        self._slot_acquired = True
        self.org_id = str(claims["org_id"])
        self.allowed_slot_ids = allowed  # None = whole org; set[int] = narrowed
        self.group_name = f"alerts_{self.org_id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            try:
                await self.channel_layer.group_discard(self.group_name, self.channel_name)
            except Exception:
                pass
        await self._release_if_acquired()

    async def alert_event(self, event):
        payload = event["payload"]
        slot_id = payload.get("slot_id")
        if self.allowed_slot_ids is not None and slot_id not in self.allowed_slot_ids:
            return
        await self.send_json(payload)
