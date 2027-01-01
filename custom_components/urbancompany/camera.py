"""Expose the latest visitor snapshot through Home Assistant's camera proxy."""

import aiohttp

from homeassistant.components.camera import Camera
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .coordinator import ApplianceCoordinator, ApplianceEntity
from .urbancompany_native.client import GEN4_LOCK

MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg", "binary/octet-stream", "application/octet-stream"}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add the visitor camera for each supported lock."""
    async_add_entities(
        NativeVisitorCamera(coordinator)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.kind == "lock"
    )
    async_add_entities(
        NativeAlertCamera(coordinator)
        for coordinator in entry.runtime_data.values()
        if coordinator.device.model == GEN4_LOCK
    )


class NativeVisitorCamera(ApplianceEntity, Camera):
    """Show the image of the most recent doorbell press."""

    _attr_name = "Visitor camera"
    _attr_icon = "mdi:camera-front-variant"
    _source = "doorbell_events"
    _id_prefix = "uc_camera"

    def __init__(self, coordinator: ApplianceCoordinator) -> None:
        super().__init__(coordinator, f"{self._id_prefix}_{coordinator.device.id}")
        Camera.__init__(self)
        self._cached_url: str | None = None
        self._cached_image: bytes | None = None

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None,
    ) -> bytes | None:
        """Fetch a bounded image from the Native CDN without exposing its URL."""
        events = self.coordinator.data.get(self._source)
        url = events[0]["image"] if events else None
        if not url:
            return None
        if url == self._cached_url:
            return self._cached_image

        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                url, allow_redirects=False, timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status != 200 or response.content_type not in IMAGE_TYPES:
                    return None
                image = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    image.extend(chunk)
                    if len(image) > MAX_IMAGE_BYTES:
                        return None
        except (aiohttp.ClientError, TimeoutError):
            return None

        if not image.startswith(b"\xff\xd8\xff"):
            return None
        self._cached_image = bytes(image)
        self._cached_url = url
        return self._cached_image


class NativeAlertCamera(NativeVisitorCamera):
    """Show the image of the most recent security alert."""

    _attr_name = "Alert camera"
    _attr_icon = "mdi:shield-account"
    _source = "alerts"
    _id_prefix = "uc_alert_camera"
