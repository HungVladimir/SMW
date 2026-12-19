"""Ghi nhận online từ sự kiện đường thoại tổng đài, độc lập với phiên Admin."""

import asyncio
from datetime import datetime, time, timedelta
import json
import logging
from time import monotonic
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import UUID

from fastapi import HTTPException
import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from admin_statistics import VIETNAM_TIME
from directory import sip_registration_state
from postgres_store import StorageDatabaseUnavailable
from store import usage_account_hash
from wazo_directory_db import DirectoryDatabaseUnavailable

logger = logging.getLogger("uvicorn.error")
PRESENCE_EVENT = "chatd_presence_updated"
SNAPSHOT_RETRY_SECONDS = 60
WRITE_RETRY_SECONDS = 5
_SNAPSHOT_ERRORS = (HTTPException, httpx.HTTPError, DirectoryDatabaseUnavailable, StorageDatabaseUnavailable)


# Đọc sự kiện phiên bản 2, chỉ nhận đường thoại online thuộc đúng tenant đang theo dõi.
def online_user_from_event(raw_message, tenant_uuid):
    try:
        event = json.loads(raw_message)
        if event.get("op") == "event":
            event = event["data"]
        data = event["data"]
        tenant = data.get("tenant_uuid") or event.get("tenant_uuid")
        # Token dịch vụ có thể thấy tenant khác; loại sự kiện thiếu tenant hoặc không khớp trước khi ghi.
        if event.get("name") != PRESENCE_EVENT or tenant != tenant_uuid:
            return None
        if event.get("tenant_uuid") not in (None, tenant_uuid) or sip_registration_state(data) != "online":
            return None
        return str(UUID(data["uuid"]))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


# Quản lý các tác vụ đọc sự kiện theo số site cấu hình và đợi đóng socket trước khi đóng pool.
class SipUsageListener:
    # Giữ adapter dùng chung và ngữ cảnh TLS đã xác nhận CA trước khi kết nối tổng đài.
    def __init__(self, wazo, directory, store, tls_context):
        self.wazo = wazo
        self.directory = directory
        self.store = store
        self.tls_context = tls_context
        self.tasks = []

    # Khởi động một bộ nghe cho mỗi site, hoàn toàn độc lập với request đăng nhập và Admin.
    def start(self, sites):
        if not (self.wazo.settings.wazo_admin_username and self.wazo.settings.wazo_admin_password):
            return
        for site in sites:
            monitor = _SipSiteMonitor(site, self.wazo, self.directory, self.store, self.tls_context)
            self.tasks.append(asyncio.create_task(monitor.run(), name=f"sip-usage-{site.key}"))

    # Hủy kết nối và retry khi backend tắt để không dùng tài nguyên đã đóng.
    async def close(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks.clear()


class _SipSiteMonitor:
    # Giữ tập UUID đã nhận trong ngày và các sự kiện còn chờ DB xác nhận qua các lần reconnect.
    def __init__(self, site, wazo, directory, store, tls_context):
        self.site = site
        self.wazo = wazo
        self.directory = directory
        self.store = store
        self.tls_context = tls_context
        self.day = None
        self.seen = set()
        self.accounts = {}
        self.pending = {}
        self.write_after = 0

    # Cấp token WebSocket có hạn, mở lại khi kết nối mất và thu hồi token cũ khi thoát scope.
    async def run(self):
        retry = 2
        while True:
            try:
                async with self.wazo.admin_token_scope("smartcall-sip-usage", expiration=3600, site=self.site) as token:
                    host = urlsplit(self.site.wazo_url).netloc
                    query = urlencode({"version": 2, "token": token})
                    uri = urlunsplit(("wss", host, "/api/websocketd/", query, ""))
                    async with connect(uri, ssl=self.tls_context, proxy=None, open_timeout=8, close_timeout=2) as socket:
                        await self.subscribe(socket)
                        retry = 2
                        logger.info("Đã đăng ký kênh theo dõi SIP cho site %s.", self.site.key)
                        await self.consume(socket)
            except (HTTPException, httpx.HTTPError, OSError, WebSocketException, ValueError) as error:
                # Không ghi chuỗi lỗi từ thư viện vì URL WebSocket có chứa token tổng đài.
                logger.warning("Gián đoạn theo dõi SIP cho site %s (%s).", self.site.key, type(error).__name__)
                await self.flush()
                await asyncio.sleep(retry)
                retry = min(60, retry * 2)

    # Đợi xác nhận init, subscribe và start trước khi dùng dữ liệu sự kiện.
    async def subscribe(self, socket):
        await self.expect_ack(socket, "init")
        await socket.send(json.dumps({"op": "subscribe", "data": {"event_name": PRESENCE_EVENT}}))
        await self.expect_ack(socket, "subscribe")
        await socket.send(json.dumps({"op": "start"}))
        await self.expect_ack(socket, "start")

    # Xác nhận bước giao thức thành công và giới hạn thời gian chờ nếu socket không trả lời.
    async def expect_ack(self, socket, operation):
        message = json.loads(await asyncio.wait_for(socket.recv(), timeout=8))
        if not isinstance(message, dict) or message.get("op") != operation or message.get("code") != 0:
            raise ValueError("Tổng đài từ chối bước đăng ký sự kiện.")

    # Đọc sự kiện cho đến lần chụp lại, lần thử ghi DB tiếp theo hoặc mốc nửa đêm Việt Nam.
    async def consume(self, socket):
        snapshot_after = 0
        while True:
            if self.update_day():
                snapshot_after = 0
            if snapshot_after is not None and monotonic() >= snapshot_after:
                captured = await self.capture_snapshot()
                snapshot_after = None if captured else monotonic() + SNAPSHOT_RETRY_SECONDS
            await self.flush()

            midnight = datetime.combine(self.day + timedelta(days=1), time.min, VIETNAM_TIME)
            waits = [(midnight - datetime.now(VIETNAM_TIME)).total_seconds()]
            if snapshot_after is not None:
                waits.append(snapshot_after - monotonic())
            if self.pending:
                waits.append(self.write_after - monotonic())
            delay = min(waits)
            if delay <= 0:
                continue
            try:
                message = await asyncio.wait_for(socket.recv(), timeout=delay)
            except TimeoutError:
                continue

            user_uuid = online_user_from_event(message, self.site.tenant_uuid)
            if user_uuid is not None:
                if self.update_day():
                    snapshot_after = 0
                if user_uuid not in self.seen:
                    if user_uuid not in self.accounts:
                        await self.refresh_accounts(refresh=True)
                    self.queue_online(user_uuid)

    # Bỏ tập đã ghi khi sang ngày Việt Nam mới để các tài khoản đang kết nối được tính lại.
    def update_day(self):
        day = datetime.now(VIETNAM_TIME).date()
        if day == self.day:
            return False
        self.day = day
        self.seen.clear()
        return True

    # Nạp UUID và mã email từ danh bạ để nhận diện chung khi tài khoản đổi nền tảng hoặc site.
    async def refresh_accounts(self, *, refresh=False):
        try:
            snapshot, _ = await self.directory.admin_contacts(refresh=refresh, site=self.site)
        except _SNAPSHOT_ERRORS as error:
            logger.warning("Không đọc được danh bạ cho bộ nghe SIP site %s (%s).", self.site.key, type(error).__name__)
            return False
        self.accounts = {
            str(row["uuid"]): usage_account_hash(row.get("email"))
            for row in snapshot.rows if row.get("uuid")
        }
        return True

    # Đọc các đường thoại đang online lúc khởi động, reconnect và qua ngày cho phiên SIP dài.
    async def capture_snapshot(self):
        if not await self.refresh_accounts():
            return False
        unchecked = self.accounts.keys() - self.seen
        if not unchecked:
            return True
        states = await self.directory.admin_presences(unchecked, site=self.site, sip_only=True)
        # Nếu lần đọc đi qua nửa đêm, vòng lặp sẽ đọc lại theo ngày mới thay vì ghi lùi ngày.
        if datetime.now(VIETNAM_TIME).date() != self.day:
            return False
        for user_uuid, state in states.items():
            if state == "online":
                self.queue_online(user_uuid)
        return bool(states)

    # Mỗi UUID chỉ xếp hàng một lần trong ngày; DB sẽ khử trùng thêm theo mã tài khoản.
    def queue_online(self, user_uuid):
        if user_uuid in self.seen:
            return
        self.seen.add(user_uuid)
        account_hash = self.accounts.get(user_uuid) or usage_account_hash(f"sip:{self.site.tenant_uuid}:{user_uuid}")
        self.pending.setdefault(self.day, set()).add(account_hash)

    # Chỉ xóa hàng chờ khi DB xác nhận. Mạng lỗi thì đợi retry thay vì ghi lặp theo từng sự kiện.
    async def flush(self):
        if monotonic() < self.write_after:
            return
        for event_day in tuple(self.pending):
            try:
                await self.store.record_pbx_online(self.site.key, event_day, list(self.pending[event_day]))
            except StorageDatabaseUnavailable as error:
                logger.warning("Không ghi được online SIP tại site %s (%s).", self.site.key, type(error).__name__)
                self.write_after = monotonic() + WRITE_RETRY_SECONDS
                return
            del self.pending[event_day]
