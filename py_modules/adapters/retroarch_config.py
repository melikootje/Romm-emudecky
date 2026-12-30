"""RetroArch config adapter — reads retroarch.cfg for runtime settings.

Exposes only what the plugin currently needs from ``retroarch.cfg``:
the save-file layout — whether saves go under the RetroDECK saves root
(and with which subdir sorting) or next to the ROM in the content
directory. The adapter tries a small list of standard ``retroarch.cfg``
paths (RetroDECK Flatpak, standalone RetroArch Flatpak, native install)
and returns the first match as a ``SaveLayout`` value object.

No caching today — the cfg is read on each call. RetroDECK's default
call frequency is low (bootstrap + migration detection), so a TTL cache
isn't justified yet. It can be added later if more cfg fields are
needed.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from domain.save_layout import ContentDir, InSaveDir, SaveLayout

if TYPE_CHECKING:
    import logging


class RetroArchConfigAdapter:
    """Adapter for reading RetroArch runtime settings from retroarch.cfg."""

    _RA_CFG = "retroarch.cfg"
    _RETRODECK_CFG = os.path.join(".var", "app", "net.retrodeck.retrodeck", "config", "retroarch", _RA_CFG)
    _RETROARCH_CFG_SUFFIXES = (
        _RETRODECK_CFG,
        os.path.join(".var", "app", "org.libretro.RetroArch", "config", "retroarch", _RA_CFG),
        os.path.join(".config", "retroarch", _RA_CFG),
    )

    def __init__(self, *, user_home: str, logger: logging.Logger, use_retrodeck: bool = True) -> None:
        self._user_home = user_home
        self._logger = logger
        # On EmuDeck a retroarch.cfg left behind by RetroDECK must not win: the
        # games run in the RetroArch flatpak and follow that one's settings.
        self._cfg_suffixes = tuple(
            suffix for suffix in self._RETROARCH_CFG_SUFFIXES if use_retrodeck or suffix != self._RETRODECK_CFG
        )

    def get_saves_dir(self) -> str | None:
        """Read the folder RetroArch keeps its saves in, before any sorting.

        ``savefile_directory`` from the first readable ``retroarch.cfg``, or
        RetroArch's own default, ``saves`` beside the cfg, when it is unset.
        ``None`` when no cfg can be read or the value is relative to
        RetroArch's program folder (``:/``), which isn't known here.
        """
        for suffix in self._cfg_suffixes:
            cfg_path = os.path.join(self._user_home, suffix)
            value = ""
            try:
                with open(cfg_path) as f:
                    for line in f:
                        key, _, raw = line.partition("=")
                        if key.strip() == "savefile_directory":
                            value = raw.strip().strip('"')
            except FileNotFoundError:
                continue
            except (OSError, UnicodeDecodeError) as exc:
                self._logger.warning(f"Failed to read {cfg_path}: {exc}")
                continue
            if value in ("", "default"):
                return os.path.join(os.path.dirname(cfg_path), "saves")
            if value == "~" or value.startswith("~/"):
                value = self._user_home + value[1:]
            return os.path.normpath(value) if os.path.isabs(value) else None
        return None

    def get_save_layout(self) -> SaveLayout:
        """Read the RetroArch save-file layout from retroarch.cfg.

        Returns ``ContentDir()`` when ``savefiles_in_content_dir=true`` —
        saves are written next to the ROM and plugin save sync is
        unsupported. Otherwise returns ``InSaveDir(sort_by_content,
        sort_by_core)`` from the two ``sort_savefiles_*`` flags. Defaults
        to ``InSaveDir(sort_by_content=True, sort_by_core=False)`` matching
        RetroDECK defaults when no readable cfg is found.
        """
        for suffix in self._cfg_suffixes:
            cfg_path = os.path.join(self._user_home, suffix)
            try:
                in_content_dir = False
                sort_by_content = True  # RetroDECK default
                sort_by_core = False
                with open(cfg_path) as f:
                    for line in f:
                        stripped = line.strip()
                        if stripped.startswith("savefiles_in_content_dir"):
                            val = stripped.split("=", 1)[1].strip().strip('"').lower()
                            in_content_dir = val == "true"
                        elif stripped.startswith("sort_savefiles_by_content_enable"):
                            val = stripped.split("=", 1)[1].strip().strip('"').lower()
                            sort_by_content = val == "true"
                        elif stripped.startswith("sort_savefiles_enable"):
                            val = stripped.split("=", 1)[1].strip().strip('"').lower()
                            sort_by_core = val == "true"
                if in_content_dir:
                    return ContentDir()
                return InSaveDir(sort_by_content=sort_by_content, sort_by_core=sort_by_core)
            except FileNotFoundError:
                continue
            except (OSError, UnicodeDecodeError) as exc:
                self._logger.warning(f"Failed to read {cfg_path}: {exc}")
                continue
        return InSaveDir(sort_by_content=True, sort_by_core=False)
