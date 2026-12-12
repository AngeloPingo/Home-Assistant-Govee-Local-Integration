"""Govee per-SKU scene library fetch and cache."""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from aiohttp import ClientError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    SCENE_LIBRARY_APP_VERSION,
    SCENE_LIBRARY_CACHE_DAYS,
    SCENE_LIBRARY_URL,
)

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_KEY = "govee_light_local.scene_library"


@dataclass(frozen=True, slots=True)
class LibraryScene:
    """A scene from Govee's app catalog."""

    name: str
    code: int
    param: bytes
    scene_type: int = 0


def _library_scene_to_store(scene: LibraryScene) -> dict[str, Any]:
    return {
        "name": scene.name,
        "code": scene.code,
        "param_b64": base64.b64encode(scene.param).decode("ascii"),
        "scene_type": scene.scene_type,
    }


def _library_scene_from_store(data: dict[str, Any]) -> LibraryScene | None:
    name = data.get("name")
    code = data.get("code")
    if not name or code is None:
        return None
    param_b64 = data.get("param_b64", "")
    try:
        param = base64.b64decode(param_b64) if param_b64 else b""
    except (ValueError, TypeError):
        param = b""
    return LibraryScene(
        name=name,
        code=int(code),
        param=param,
        scene_type=int(data.get("scene_type", 0)),
    )


def _parse_library_payload(data: dict[str, Any]) -> list[LibraryScene]:
    scenes: list[LibraryScene] = []
    categories = data.get("categories") or []
    for category in categories:
        for scene in category.get("scenes") or []:
            name = scene.get("sceneName")
            if not name:
                continue
            effects = scene.get("lightEffects") or []
            if not effects:
                code = scene.get("sceneCode")
                if code is None:
                    continue
                scenes.append(
                    LibraryScene(name=name, code=int(code), param=b"", scene_type=0)
                )
                continue
            effect = effects[0]
            code = effect.get("sceneCode")
            if code is None:
                continue
            param_b64 = effect.get("scenceParam") or ""
            try:
                param = base64.b64decode(param_b64) if param_b64 else b""
            except (ValueError, TypeError):
                _LOGGER.debug("Invalid scenceParam for scene %s, using empty", name)
                param = b""
            scene_type = int(effect.get("sceneType") or 0)
            scenes.append(
                LibraryScene(
                    name=name,
                    code=int(code),
                    param=param,
                    scene_type=scene_type,
                )
            )
    return scenes


class SceneLibraryCache:
    """Persistent cache of per-SKU scene libraries."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._memory: dict[str, list[LibraryScene]] | None = None

    def _entry_scenes(self, entry: dict[str, Any]) -> list[LibraryScene]:
        raw = entry.get("scenes") or []
        scenes: list[LibraryScene] = []
        for item in raw:
            if isinstance(item, LibraryScene):
                scenes.append(item)
            elif isinstance(item, dict) and (parsed := _library_scene_from_store(item)):
                scenes.append(parsed)
        return scenes

    async def async_get_scenes(self, sku: str) -> list[LibraryScene]:
        """Return library scenes for SKU, fetching when missing or stale."""
        sku = sku.upper()
        await self._async_load()
        entry = (self._memory or {}).get(sku)
        if entry and not self._is_stale(entry):
            return self._entry_scenes(entry)

        scenes = await self._async_fetch(sku)
        if scenes:
            await self._async_save_entry(sku, scenes)
        elif entry:
            return self._entry_scenes(entry)
        return scenes

    def _is_stale(self, entry: dict[str, Any]) -> bool:
        fetched = entry.get("fetched")
        if not fetched:
            return True
        try:
            fetched_dt = datetime.fromisoformat(fetched)
        except ValueError:
            return True
        if fetched_dt.tzinfo is None:
            fetched_dt = fetched_dt.replace(tzinfo=dt_util.UTC)
        return dt_util.utcnow() - fetched_dt > timedelta(days=SCENE_LIBRARY_CACHE_DAYS)

    async def _async_load(self) -> None:
        if self._memory is not None:
            return
        self._memory = await self._store.async_load() or {}

    async def _async_save_entry(self, sku: str, scenes: list[LibraryScene]) -> None:
        await self._async_load()
        assert self._memory is not None
        self._memory[sku] = {
            "fetched": dt_util.utcnow().isoformat(),
            "scenes": [_library_scene_to_store(scene) for scene in scenes],
        }
        await self._store.async_save(self._memory)

    async def _async_fetch(self, sku: str) -> list[LibraryScene]:
        session = async_get_clientsession(self._hass)
        headers = {
            "AppVersion": SCENE_LIBRARY_APP_VERSION,
            "User-Agent": f"HomeAssistant-Govee-Local/{sku}",
        }
        url = f"{SCENE_LIBRARY_URL}?sku={sku}"
        try:
            async with session.get(url, headers=headers, timeout=30) as response:
                response.raise_for_status()
                payload = await response.json()
        except (ClientError, TimeoutError) as err:
            _LOGGER.warning("Scene library fetch failed for %s: %s", sku, err)
            return []
        if payload.get("status") != 200:
            _LOGGER.debug(
                "Scene library API returned status %s for %s",
                payload.get("status"),
                sku,
            )
            return []
        data = payload.get("data") or {}
        scenes = _parse_library_payload(data)
        _LOGGER.debug("Loaded %d library scenes for %s", len(scenes), sku)
        return scenes