"""Dota 2 Game State Integration over the local HTTP interface."""

from __future__ import annotations

import hmac
import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

GSI_HOST = "127.0.0.1"
GSI_PORT = 27616
GSI_PATH = "/midway/v1"
GSI_CONFIG_NAME = "gamestate_integration_midway_assistant.cfg"
_MAX_BODY_BYTES = 256 * 1024
_DOTA_CFG = Path("game", "dota", "cfg")
_ITEM_SLOT = re.compile(r"(slot|stash|neutral|teleport)([0-9]{0,3})")
_SLOT_ORDER = {"slot": 0, "neutral": 1, "teleport": 2, "stash": 3}
_RELIC_PREFIX = "item_dark_carnival_relic_"
_SCEPTER_ITEMS = {"item_ultimate_scepter", "item_ultimate_scepter_2"}


@dataclass(frozen=True, slots=True)
class GSIState:
    """One snapshot, with availability separated from empty or false values."""

    hero_id: str | None = None
    gold: int | None = None
    inventory: tuple[str, ...] = ()
    stash: tuple[str, ...] = ()
    has_shard: bool = False
    has_scepter: bool = False
    relics: tuple[str, ...] = ()
    items_available: bool = False
    shard_available: bool = False
    scepter_available: bool = False


def _object(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _gold_amount(value: object) -> int | None:
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    return None


def _flag(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        return {"true": True, "false": False, "1": True, "0": False}.get(
            value.lower()
        )
    return None


def parse_gsi_payload(payload: dict[str, object]) -> GSIState:
    """Read the direct player snapshot sent by Dota, excluding observer teams."""
    hero = _object(payload.get("hero"))
    hero_name = hero.get("name")
    hero_id = None
    if isinstance(hero_name, str):
        match = re.fullmatch(r"npc_dota_hero_([a-z0-9_]+)", hero_name)
        if match and match[1] != "base":
            hero_id = match[1]

    player = _object(payload.get("player"))
    gold = _gold_amount(player.get("gold"))
    if gold is None:
        reliable = _gold_amount(player.get("gold_reliable"))
        unreliable = _gold_amount(player.get("gold_unreliable"))
        if reliable is not None and unreliable is not None:
            gold = reliable + unreliable

    slots = []
    for key, entry in _object(payload.get("items")).items():
        match = _ITEM_SLOT.fullmatch(key)
        if match and isinstance(entry, dict):
            name = entry.get("name")
            item = name if isinstance(name, str) and name.startswith("item_") else None
            slots.append((_SLOT_ORDER[match[1]], int(match[2] or "0"), item))
    slots.sort(key=lambda slot: slot[:2])
    inventory = tuple(
        item for group, _, item in slots if group != _SLOT_ORDER["stash"] and item
    )
    stash = tuple(
        item for group, _, item in slots if group == _SLOT_ORDER["stash"] and item
    )
    relics = tuple(
        dict.fromkeys(
            item for item in (*inventory, *stash) if item.startswith(_RELIC_PREFIX)
        )
    )

    shard_flag = _flag(hero.get("aghanims_shard"))
    scepter_flag = _flag(hero.get("aghanims_scepter"))
    shard_item = "item_aghanims_shard" in inventory
    scepter_item = bool(_SCEPTER_ITEMS.intersection(inventory))
    return GSIState(
        hero_id=hero_id,
        gold=gold,
        inventory=inventory,
        stash=stash,
        has_shard=shard_flag is True or shard_item,
        has_scepter=scepter_flag is True or scepter_item,
        relics=relics,
        items_available=bool(slots),
        shard_available=shard_flag is not None or shard_item,
        scepter_available=scepter_flag is not None or scepter_item,
    )


def _validate_token(token: str) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", token):
        raise ValueError("GSI token must contain only URL-safe letters, digits, - or _.")


class GSIServer:
    """Run a loopback GSI listener and deliver snapshots on a worker thread."""

    def __init__(
        self,
        token: str,
        on_state: Callable[[GSIState], None],
        host: str = GSI_HOST,
        port: int = GSI_PORT,
        on_auth_error: Callable[[], None] | None = None,
    ) -> None:
        _validate_token(token)
        if host != GSI_HOST:
            raise ValueError(f"GSI server must bind to {GSI_HOST}.")
        self._host = host
        self._port = port
        self._token = token
        self._on_state = on_state
        self._on_auth_error = on_auth_error
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._server.server_address[1] if self._server else self._port

    def start(self) -> None:
        if self._server is not None:
            return

        expected_token = self._token
        on_state = self._on_state
        on_auth_error = self._on_auth_error

        class Handler(BaseHTTPRequestHandler):
            def setup(self) -> None:
                self.request.settimeout(3)
                super().setup()

            def log_message(self, format: str, *args: object) -> None:
                pass

            def _reply(self, status: HTTPStatus) -> None:
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self) -> None:
                if self.path != GSI_PATH:
                    self._reply(HTTPStatus.NOT_FOUND)
                    return

                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length <= 0:
                    self._reply(HTTPStatus.BAD_REQUEST)
                    return
                if length > _MAX_BODY_BYTES:
                    self._reply(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                    return

                try:
                    body = self.rfile.read(length)
                    payload = json.loads(body) if len(body) == length else None
                except (ValueError, RecursionError, TimeoutError):
                    payload = None
                if not isinstance(payload, dict):
                    self._reply(HTTPStatus.BAD_REQUEST)
                    return

                supplied = _object(payload.get("auth")).get("token")
                if (
                    not isinstance(supplied, str)
                    or not supplied.isascii()
                    or not hmac.compare_digest(supplied, expected_token)
                ):
                    if on_auth_error is not None:
                        on_auth_error()
                    self._reply(HTTPStatus.FORBIDDEN)
                    return

                on_state(parse_gsi_payload(payload))
                self._reply(HTTPStatus.NO_CONTENT)

        server = ThreadingHTTPServer((self._host, self._port), Handler)
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.1},
            name="midway-gsi",
            daemon=True,
        )
        try:
            thread.start()
        except Exception:
            server.server_close()
            raise
        self._server = server
        self._thread = thread

    def stop(self) -> None:
        if self._server is None:
            return
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join()
        self._server = None
        self._thread = None


def _steam_install_roots() -> list[Path]:
    roots = []
    if os.name == "nt":
        import winreg

        for hive, subkey, field in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, field)
            except OSError:
                continue
            if isinstance(value, str) and value:
                roots.append(Path(os.path.expandvars(value)))

    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        if value := os.environ.get(variable):
            roots.append(Path(value) / "Steam")
    return roots


def _read_steam_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def find_dota_install() -> Path | None:
    """Find the Dota 2 install root through Steam's Windows library records."""
    libraries = []
    for root in dict.fromkeys(_steam_install_roots()):
        libraries.append(root)
        folders = _read_steam_file(root / "steamapps" / "libraryfolders.vdf")
        for raw_path in re.findall(r'^\s*"(?:path|[0-9]+)"\s*"([^"\r\n]+)"', folders, re.M):
            path = Path(raw_path.replace("\\\\", "\\"))
            if path.is_absolute():
                libraries.append(path)

    manifest_installs = []
    default_installs = []
    for library in dict.fromkeys(libraries):
        steamapps = library / "steamapps"
        common = steamapps / "common"
        manifest = _read_steam_file(steamapps / "appmanifest_570.acf")
        match = re.search(r'^\s*"installdir"\s*"([^":/\\\r\n]+)"', manifest, re.M)
        if match and match[1] not in (".", ".."):
            manifest_installs.append(common / match[1])
        default_installs.append(common / "dota 2 beta")

    for install in dict.fromkeys((*manifest_installs, *default_installs)):
        if (install / _DOTA_CFG).is_dir():
            return install
    return None


def read_installed_gsi_token(dota_install: Path | str | None = None) -> str | None:
    """Read an existing valid token from this assistant's Dota 2 GSI config, if present."""
    install = find_dota_install() if dota_install is None else Path(dota_install)
    if install is None:
        return None
    target = install / _DOTA_CFG / "gamestate_integration" / GSI_CONFIG_NAME
    if not target.is_file():
        return None
    match = re.search(r'"token"\s+"([^"\r\n]+)"', _read_steam_file(target))
    if not match:
        return None
    token = match[1]
    try:
        _validate_token(token)
    except ValueError:
        return None
    return token


def install_gsi_config(token: str, dota_install: Path | str | None = None) -> Path:
    """Write or update this assistant's single Steam integration config."""
    _validate_token(token)
    install = find_dota_install() if dota_install is None else Path(dota_install)
    if install is None or not (cfg_dir := install / _DOTA_CFG).is_dir():
        raise FileNotFoundError("Dota 2 installation was not found (game/dota/cfg).")

    directory = cfg_dir / "gamestate_integration"
    directory.mkdir(exist_ok=True)
    target = directory / GSI_CONFIG_NAME
    config = f'''"Dota 2 Midway Assistant"
{{
    "uri"       "http://{GSI_HOST}:{GSI_PORT}{GSI_PATH}"
    "timeout"   "5.0"
    "buffer"    "0.1"
    "throttle"  "0.2"
    "heartbeat" "5.0"
    "data"
    {{
        "provider" "1"
        "player"   "1"
        "hero"     "1"
        "items"    "1"
    }}
    "auth"
    {{
        "token" "{token}"
    }}
}}
'''
    file = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="ascii",
        newline="\n",
        dir=directory,
        prefix=f".{target.name}.",
        suffix=".tmp",
        delete=False,
    )
    temporary_path = Path(file.name)
    try:
        with file:
            file.write(config)
        temporary_path.replace(target)
    finally:
        temporary_path.unlink(missing_ok=True)
    return target
