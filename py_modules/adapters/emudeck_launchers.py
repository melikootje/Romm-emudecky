"""EmuDeck launcher-script resolution adapter.

EmuDeck installs per-emulator launcher shell scripts under
``<storagePath>/Emulation/tools/launchers/`` (e.g. ``pcsx2-qt.sh``,
``dolphin-emu.sh``, ``retroarch.sh``). Each launcher exec's its emulator
(flatpak or native) with the right command shape; the plugin's Steam
shortcut ``launch_options`` becomes ``<launcher-path> <emulator-args> "<rom>"``.

The adapter owns the I/O — it probes the launcher directory on disk and
returns a structured resolution (``ok`` / ``launcher_missing`` /
``needs_setup``) so callers can surface the right state to the UI.

Launcher names are never guessed (port plan §6): :data:`EMULATOR_LAUNCHERS`
holds the script names EmuDeck itself deploys. An emulator without an entry
resolves to ``needs_setup`` — not to a flatpak/RetroDECK fallback.

The pure launch-string construction lives in
:mod:`domain.emudeck_launch`; this adapter wraps it with disk probes.
"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING, Any, Protocol

from domain.emudeck_launch import (
    RESOLUTION_LAUNCHER_MISSING,
    RESOLUTION_NEEDS_SETUP,
    EmuDeckLaunchResolution,
    resolve_emudeck_invocation,
)

if TYPE_CHECKING:
    import logging

    from domain.shortcut_data import EmulatorInvocation


class _EmuDeckPaths(Protocol):
    """Minimal paths surface the launcher adapter needs from EmuDeckPaths."""

    def launchers_path(self) -> str: ...


# Launcher script per ``%EMULATOR_<NAME>%`` token of the launch table
# (``defaults/emudeck_es_systems.xml``). Keyed by emulator, not by system: one
# system can offer several (Switch: Eden, Ryujinx, …), and the user picks.
# Names are the files EmuDeck deploys to ``Emulation/tools/launchers/``
# (dragoonDorise/EmuDeck ``tools/launchers``, revision ad84bdb).
EMULATOR_LAUNCHERS: dict[str, str] = {
    "AZAHAR": "azahar.sh",
    "BIGPEMU": "bigpemu.sh",
    "CEMU": "cemu.sh",
    "CITRON": "citron.sh",
    "DOLPHIN": "dolphin-emu.sh",
    "DUCKSTATION": "duckstation.sh",
    "EDEN": "eden.sh",
    "FLYCAST": "flycast.sh",
    "MELONDS": "melonds.sh",
    "MGBA": "mgba.sh",
    "PCSX2": "pcsx2-qt.sh",
    "PPSSPP": "ppsspp.sh",
    "RMG": "rosaliesmupengui.sh",
    "RPCS3": "rpcs3.sh",
    "RYUJINX": "ryujinx.sh",
    "XEMU": "xemu-emu.sh",
    "YUZU": "yuzu.sh",
}

_EMULATOR_TOKEN_RE = re.compile(r"%EMULATOR_([A-Z0-9_-]+)%")


class EmuDeckLauncherAdapter:
    """Resolve EmuDeck launcher scripts for a system + EmulatorInvocation.

    Holds the host roots (``launchers_path`` from EmuDeckPaths, plus the
    RetroArch cores dir for the libretro branch). A standalone's script
    comes from :data:`EMULATOR_LAUNCHERS` by its command's emulator token, or,
    when a ``system_launcher_map`` is given, from that map by system. Probes
    the disk so the resolution distinguishes: no launcher known for the
    emulator (``needs_setup``) vs the launcher
    being mapped but missing on disk (``launcher_missing`` — EmuDeck is
    half-installed or the SD card ejected).
    """

    def __init__(
        self,
        *,
        paths: _EmuDeckPaths,
        retroarch_cores_dir: str,
        system_launcher_map: dict[str, str] | None = None,
        retroarch_launcher_script: str = "retroarch.sh",
        logger: logging.Logger,
    ) -> None:
        self._paths = paths
        self._retroarch_cores_dir = retroarch_cores_dir
        self._system_launcher_map = None if system_launcher_map is None else dict(system_launcher_map)
        self._retroarch_launcher_script = retroarch_launcher_script
        self._logger = logger

    def set_system_launcher_map(self, mapping: dict[str, str]) -> None:
        """Replace the per-system launcher map (test/refresh seam)."""
        self._system_launcher_map = dict(mapping)

    def launcher_script(self, emulator: EmulatorInvocation, system: str | None) -> str | None:
        """The launcher script basename for *emulator* on *system*, or ``None``."""
        if self._system_launcher_map is not None:
            return self._system_launcher_map.get(system) if system else None
        token = _EMULATOR_TOKEN_RE.search(emulator.command or "")
        return EMULATOR_LAUNCHERS.get(token.group(1)) if token else None

    def _launcher_full_path(self, launcher_script: str) -> str:
        return os.path.join(self._paths.launchers_path(), launcher_script)

    def _launcher_exists(self, launcher_script: str) -> bool:
        path = self._launcher_full_path(launcher_script)
        return os.path.isfile(path) and os.access(path, os.X_OK)

    def resolve_for(
        self,
        rom: dict[str, Any],
        emulator: EmulatorInvocation | None,
        system: str | None,
    ) -> EmuDeckLaunchResolution:
        """Resolve the EmuDeck launch command for *rom* under *emulator*.

        Probes the disk for the chosen launcher script first so the
        ``launcher_missing`` state (mapped but not on disk) is
        distinguished from ``needs_setup`` (no launcher mapped for this
        system). Only delegates to the pure resolver once the launcher is
        confirmed on disk.
        """
        launchers_path = self._paths.launchers_path()
        system_launcher_map = self._system_launcher_map
        # For standalone/direct kinds we need a known launcher script.
        if emulator is not None and emulator.kind in ("standalone", "direct"):
            launcher_script = self.launcher_script(emulator, system)
            if launcher_script is None:
                return EmuDeckLaunchResolution(status=RESOLUTION_NEEDS_SETUP, reason="no_launcher_mapped")
            if not launchers_path or not self._launcher_exists(launcher_script):
                return EmuDeckLaunchResolution(status=RESOLUTION_LAUNCHER_MISSING, reason=launcher_script)
            # The pure resolver looks the script up by system; hand it this one.
            system = system or "standalone"
            system_launcher_map = {system: launcher_script}
        # For libretro we need the RetroArch launcher script on disk.
        if (
            emulator is not None
            and emulator.kind == "libretro"
            and (not launchers_path or not self._launcher_exists(self._retroarch_launcher_script))
        ):
            return EmuDeckLaunchResolution(status=RESOLUTION_LAUNCHER_MISSING, reason=self._retroarch_launcher_script)

        # The launcher is mapped AND on disk — delegate to the pure resolver,
        # which always returns ok for this branch.
        return resolve_emudeck_invocation(
            rom,
            emulator,
            launchers_path=launchers_path,
            retroarch_cores_dir=self._retroarch_cores_dir,
            system=system,
            system_launcher_map=system_launcher_map,
            retroarch_launcher_script=self._retroarch_launcher_script,
        )
