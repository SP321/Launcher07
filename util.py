"""util.py"""

import json
import logging
import os
import re
import struct
import winreg
from pathlib import Path

import vdf

log = logging.getLogger("launcher07")

# --- Shared ---

DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Launcher07"

EXE_SKIP = re.compile(
    r"(unitycrashhandler|crashreport|crashpad|unins|setup|redist|vc_?redist|"
    r"dxsetup|launcherhelper|easyanticheat|be(service|launcher)|cefprocess)",
    re.IGNORECASE,
)


def find_main_exe(install_dir):
    """
    find_main_exe

    Args:
        install_dir (str or Path): Game install directory.

    Returns:
        str: Exe path, or "".
    """
    folder = Path(install_dir)
    if not folder.is_dir():
        return ""
    for pattern in ("*.exe", "*/*.exe"):
        candidates = [
            exe for exe in folder.glob(pattern) if not EXE_SKIP.search(exe.name)
        ]
        if candidates:
            return str(max(candidates, key=lambda exe: exe.stat().st_size))
    return ""


# --- Steam ---

STEAM_REG_PATHS = [
    (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
]
STEAM_SKIP_APPIDS = {
    "228980",
    "1070560",
    "1391110",
    "1628350",
    "1493710",
    "1826330",
    "2180100",
}
STEAM_ICON_URL = "https://cdn.cloudflare.steamstatic.com/steamcommunity/public/images/apps/{appid}/{hash}.ico"
ICON_CACHE = DATA_DIR / "icons"


def get_steam_install_path():
    """
    get_steam_install_path

    Returns:
        Path or None: Steam install directory.
    """
    for hive, path, value in STEAM_REG_PATHS:
        try:
            with winreg.OpenKey(hive, path) as key:
                return Path(winreg.QueryValueEx(key, value)[0])
        except (FileNotFoundError, OSError):
            continue
    return None


def parse_libraryfolders_vdf(vdf_path):
    """
    parse_libraryfolders_vdf

    Args:
        vdf_path (Path): libraryfolders.vdf path.

    Returns:
        list of Path: Library folders.
    """
    library_paths = set()
    try:
        with open(vdf_path, encoding="utf-8", errors="ignore") as file:
            data = vdf.load(file)
        folders = data.get("libraryfolders", {})
        for entry in folders.values():
            if isinstance(entry, dict) and "path" in entry:
                library_paths.add(Path(entry["path"]))
    except (OSError, SyntaxError, ValueError, AttributeError) as error:
        log.warning("Steam: cannot parse %s: %s", vdf_path, error)
    return list(library_paths)


def read_steam_client_icons(steam_path, wanted_appids):
    """
    read_steam_client_icons

    Args:
        steam_path (Path): Steam install directory.
        wanted_appids (set of int): App ids to read.

    Returns:
        dict: appid -> icon hash.
    """
    try:
        data = (steam_path / "appcache" / "appinfo.vdf").read_bytes()
    except OSError:
        return {}

    magic, _universe = struct.unpack_from("<II", data, 0)
    if magic == 0x07564429:  # v29
        (table_offset,) = struct.unpack_from("<q", data, 8)
        pos = 16
        (count,) = struct.unpack_from("<I", data, table_offset)
        strings, p = [], table_offset + 4
        for _ in range(count):
            end = data.index(b"\0", p)
            strings.append(data[p:end].decode("utf-8", "replace"))
            p = end + 1
    elif magic == 0x07564428:  # v28
        strings, pos = None, 8
    else:
        log.warning("Steam: unknown appinfo.vdf version %#x", magic)
        return {}

    def read_cstr(p):
        end = data.index(b"\0", p)
        return data[p:end].decode("utf-8", "replace"), end + 1

    def read_key(p):
        if strings is None:
            return read_cstr(p)
        return strings[struct.unpack_from("<I", data, p)[0]], p + 4

    def find_clienticon(p):
        """
        find_clienticon

        Args:
            p (int): Byte offset.

        Returns:
            tuple: (icon hash or None, next offset).
        """
        while True:
            kind = data[p]
            p += 1
            if kind == 0x08:
                return None, p
            key, p = read_key(p)
            if kind == 0x00:
                found, p = find_clienticon(p)
                if found:
                    return found, p
            elif kind == 0x01:
                value, p = read_cstr(p)
                if key == "clienticon" and value:
                    return value, p
            elif kind in (0x02, 0x03, 0x04, 0x06):
                p += 4
            elif kind in (0x07, 0x0A):
                p += 8
            else:
                raise ValueError(f"unknown KV type {kind:#x}")

    icons = {}
    while pos + 8 <= len(data):
        appid, size = struct.unpack_from("<II", data, pos)
        if appid == 0:
            break
        body = pos + 8
        if appid in wanted_appids:
            try:
                icon, _ = find_clienticon(body + 60)
                if icon:
                    icons[appid] = icon
            except (ValueError, IndexError, struct.error) as error:
                log.warning("Steam: appinfo parse error for %s: %s", appid, error)
        pos = body + size
    return icons


def get_steam_games():
    """
    get_steam_games

    Returns:
        list of tuple: (platform, name, URI, icon path, icon URL).
    """
    steam_path = get_steam_install_path()
    if not steam_path:
        log.info("Steam: not installed")
        return []

    vdf_path = steam_path / "steamapps" / "libraryfolders.vdf"
    if not vdf_path.exists():
        log.warning("Steam: libraryfolders.vdf missing")
        return []

    # Dedupe
    all_libraries = {}
    for library in [steam_path, *parse_libraryfolders_vdf(vdf_path)]:
        all_libraries.setdefault(str(library.resolve()).lower(), library)

    found = {}
    for library in all_libraries.values():
        steamapps = library / "steamapps"
        if not steamapps.exists():
            continue

        for acf_file in steamapps.glob("appmanifest_*.acf"):
            try:
                appid = re.findall(r"\d+", acf_file.name)[0]
                if appid in STEAM_SKIP_APPIDS or appid in found:
                    continue
                with open(acf_file, encoding="utf-8", errors="replace") as file:
                    content = file.read()
                name_match = re.search(r'"name"\s+"(.+?)"', content)
                dir_match = re.search(r'"installdir"\s+"(.+?)"', content)
                if name_match:
                    install_dir = (
                        steamapps / "common" / dir_match.group(1) if dir_match else None
                    )
                    found[appid] = (name_match.group(1), install_dir)
            except OSError as error:
                log.warning("Steam: cannot read %s: %s", acf_file, error)

    client_icons = read_steam_client_icons(steam_path, {int(a) for a in found})
    icon_dir = steam_path / "steam" / "games"

    steam_games = []
    for appid, (name, install_dir) in found.items():
        icon, icon_url = "", ""
        icon_hash = client_icons.get(int(appid))
        if icon_hash:
            steam_copy = icon_dir / f"{icon_hash}.ico"
            if steam_copy.exists():
                icon = str(steam_copy)
            else:
                # Fetch later
                icon = str(ICON_CACHE / f"{icon_hash}.ico")
                if not Path(icon).exists():
                    icon_url = STEAM_ICON_URL.format(appid=appid, hash=icon_hash)
        elif install_dir:
            icon = find_main_exe(install_dir)
        steam_games.append(("Steam", name, f"steam://run/{appid}", icon, icon_url))
    return steam_games


# --- Epic ---

EPIC_REG_PATH = (
    winreg.HKEY_CURRENT_USER,
    r"Software\Epic Games\EOS",
    "ModSdkMetadataDir",
)
EPIC_DEFAULT_MANIFESTS = Path(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests")


def get_epic_manifest_path():
    """
    get_epic_manifest_path

    Returns:
        Path or None: Epic manifest directory.
    """
    hive, path, value = EPIC_REG_PATH
    try:
        with winreg.OpenKey(hive, path) as key:
            return Path(winreg.QueryValueEx(key, value)[0])
    except (FileNotFoundError, OSError):
        return EPIC_DEFAULT_MANIFESTS if EPIC_DEFAULT_MANIFESTS.exists() else None


def build_epic_launcher_uri(meta: dict) -> str | None:
    """
    build_epic_launcher_uri

    Args:
        meta (dict): Epic manifest.

    Returns:
        str or None: Launch URI.
    """
    ns = meta.get("CatalogNamespace")
    cid = meta.get("CatalogItemId")
    aid = meta.get("AppName")
    if ns and cid and aid:
        encoded = f"{ns}:{cid}:{aid}".replace(":", "%3A")
        return f"com.epicgames.launcher://apps/{encoded}?action=launch&silent=true"
    return None


def get_epic_games():
    """
    get_epic_games

    Returns:
        list of tuple: (platform, name, URI, icon path, icon URL).
    """
    manifest_dir = get_epic_manifest_path()
    if not manifest_dir or not manifest_dir.exists():
        log.info("Epic: not installed")
        return []

    epic_games = []
    for file in manifest_dir.glob("*.item"):
        try:
            with open(file, encoding="utf-8") as file_obj:
                data = json.load(file_obj)
            # Skip extras
            main_app = data.get("MainGameAppName") or data.get("AppName")
            if data.get("bIsApplication") is False or main_app != data.get("AppName"):
                continue
            name = data.get("DisplayName", "Unknown")
            uri = build_epic_launcher_uri(data)

            install = data.get("InstallLocation", "")
            exe = Path(install) / data.get("LaunchExecutable", "")
            icon = str(exe) if install and exe.is_file() else find_main_exe(install)
            epic_games.append(("Epic", name, uri, icon, ""))
        except (OSError, ValueError, TypeError, AttributeError) as e:
            log.warning("Epic: cannot read %s: %s", file.name, e)
    return epic_games


# --- All ---


def get_games():
    """
    get_games

    Returns:
        list of tuple: (platform, name, URI, icon path, icon URL).
    """
    all_games = get_steam_games() + get_epic_games()
    all_games.sort(key=lambda g: g[1].lower())
    return all_games


if __name__ == "__main__":
    for game in get_games():
        print(game)
