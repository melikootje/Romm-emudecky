"""Save sync against the folders EmuDeck gives RetroArch, over the real plugin.

EmuDeck keeps one folder per emulator under ``Emulation/saves`` and links
``retroarch/saves`` there to the RetroArch flatpak's own folder; its
``retroarch.cfg`` sorts saves into no subfolders. Save sync used to look in
``Emulation/saves/<system>``, where RetroArch never writes.
"""

from __future__ import annotations

import json
import os

import pytest

from domain.rom_save_state import RomSaveState

from ._seed import enable_save_sync, seed_es_systems, seed_install, seed_save_state

_RETROARCH = os.path.join("home", ".var", "app", "org.libretro.RetroArch", "config", "retroarch")


@pytest.fixture
def retroarch_saves(harness):
    """An EmuDeck install on disk; returns the folder RetroArch really uses."""
    home = harness.tmp_path / "home"
    emulation = home / "emudeck" / "Emulation"
    config = home / ".config" / "EmuDeck"
    config.mkdir(parents=True)
    (config / "settings.json").write_text(json.dumps({"storagePath": str(home / "emudeck")}))
    real = harness.tmp_path / _RETROARCH / "saves"
    real.mkdir(parents=True)
    (emulation / "saves" / "retroarch").mkdir(parents=True)
    (emulation / "saves" / "retroarch" / "saves").symlink_to(real)
    _write_cfg(harness, sort_by_core=False)
    enable_save_sync(harness)
    seed_install(harness, 42, system="gba", file_name="game.gba")
    seed_save_state(harness, 42, RomSaveState(active_slot="default", slot_confirmed=False, system="gba"))
    return real


def _write_cfg(harness, *, sort_by_core: bool) -> None:
    saves = harness.tmp_path / "home" / "emudeck" / "Emulation" / "saves" / "retroarch" / "saves"
    (harness.tmp_path / _RETROARCH / "retroarch.cfg").write_text(
        f'savefile_directory = "{saves}"\n'
        'savefiles_in_content_dir = "false"\n'
        'sort_savefiles_by_content_enable = "false"\n'
        f'sort_savefiles_enable = "{str(sort_by_core).lower()}"\n'
    )


async def test_a_save_made_in_retroarch_is_uploaded(harness, retroarch_saves):
    (retroarch_saves / "game.srm").write_bytes(b"played on the handheld")

    result = await harness.plugin.sync_rom_saves(42)

    assert result["errors"] == []
    assert result["synced"] == 1
    assert [c[0] for c in harness.romm.call_log].count("upload_save") == 1


async def test_a_save_from_another_device_lands_where_retroarch_reads_it(harness, retroarch_saves):
    harness.romm.seed_foreign_save(
        42,
        uploaded_by="device-B",
        slot="default",
        filename="game.srm",
        updated_at="2026-03-01T00:00:00Z",
        content=b"played elsewhere",
    )

    result = await harness.plugin.sync_rom_saves(42)

    assert result["errors"] == []
    assert result["synced"] == 1
    assert (retroarch_saves / "game.srm").read_bytes() == b"played elsewhere"
    # Nothing beside it: a per-system folder is one RetroArch never opens.
    assert not (harness.tmp_path / "home" / "emudeck" / "Emulation" / "saves" / "gba").exists()


async def test_saves_sorted_by_core_use_retroarchs_name_for_it(harness, retroarch_saves):
    seed_es_systems(harness)
    _write_cfg(harness, sort_by_core=True)
    info = harness.tmp_path / _RETROARCH / "info"
    info.mkdir()
    (info / "mgba_libretro.info").write_text('corename = "mGBA"\n')
    (retroarch_saves / "mGBA").mkdir()
    (retroarch_saves / "mGBA" / "game.srm").write_bytes(b"sorted by core")

    result = await harness.plugin.sync_rom_saves(42)

    assert result["errors"] == []
    assert result["synced"] == 1
