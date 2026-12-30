"""End to end through the real ``bootstrap()``: an EmuDeck machine gets launch commands.

The unit tests hand the resolver its cores dir and launcher map, so they stayed
green while ``bootstrap()`` passed neither and no game could launch. These start
from the production wiring and an EmuDeck install on disk.
"""

from __future__ import annotations

import json
import logging
import os
import shlex

import pytest
from bootstrap import bootstrap

from adapters.emudeck_launchers import EMULATOR_LAUNCHERS
from domain.emudeck_launch import RESOLUTION_LAUNCHER_MISSING
from domain.shortcut_data import build_launch_options

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FLATPAK = os.path.join(".local", "share", "flatpak", "app")


class _EmuDeck:
    """A home directory with EmuDeck set up, and the plugin wired onto it."""

    def __init__(self, home, storage) -> None:
        self.home = home
        self.launchers = storage / "Emulation" / "tools" / "launchers"
        self.launchers.mkdir(parents=True)
        for script in {*EMULATOR_LAUNCHERS.values(), "retroarch.sh"}:
            (self.launchers / script).write_text("#!/bin/sh\n")
            (self.launchers / script).chmod(0o755)
        config = home / ".config" / "EmuDeck"
        config.mkdir(parents=True)
        (config / "settings.json").write_text(json.dumps({"storagePath": str(storage)}))
        state = home / "plugin-state"
        state.mkdir()
        result = bootstrap(
            settings_dir=str(state),
            runtime_dir=str(state),
            plugin_dir=_REPO,
            user_home=str(home),
            logger=logging.getLogger("test"),
        )
        self.cores = result.adapters.core_info_provider
        self.resolver = result.callbacks.launch_resolver

    def install(self, relative: str) -> None:
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")

    def command(self, system: str, rom: str) -> list[str]:
        """The default launch command for *system*, split the way a shell would."""
        resolution = self.resolver.resolve_for({}, self.cores.get_default_emulator(system), system)
        return shlex.split(build_launch_options(resolution.launch_options, rom))


@pytest.fixture
def emudeck(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    return _EmuDeck(home, home)


def test_retroarch_game_launches_through_emudeck(emudeck):
    assert emudeck.command("gba", "/roms/gba/My Game.gba") == [
        str(emudeck.launchers / "retroarch.sh"),
        "-L",
        str(emudeck.home / ".var/app/org.libretro.RetroArch/config/retroarch/cores/mgba_libretro.so"),
        "/roms/gba/My Game.gba",
    ]


@pytest.mark.parametrize(
    ("system", "installed", "script", "args"),
    [
        ("ps2", "Applications/pcsx2-Qt.AppImage", "pcsx2-qt.sh", ["-batch", "-fullscreen", "-nogui"]),
        ("psx", "Applications/DuckStation.AppImage", "duckstation.sh", ["-batch", "-fullscreen", "-nogui"]),
        ("gc", f"{_FLATPAK}/org.DolphinEmu.dolphin-emu", "dolphin-emu.sh", ["-b", "-e"]),
        ("psp", f"{_FLATPAK}/org.ppsspp.PPSSPP", "ppsspp.sh", ["-f", "-g"]),
        ("switch", "Applications/publish/Ryujinx.sh", "ryujinx.sh", ["--fullscreen"]),
    ],
)
def test_standalone_game_launches_through_its_launcher(emudeck, system, installed, script, args):
    emudeck.install(installed)
    assert emudeck.command(system, "/roms/game") == [str(emudeck.launchers / script), *args, "/roms/game"]


def test_an_installed_emulator_is_picked_over_a_missing_first_choice(emudeck):
    """Eden comes first for Switch, but only when it is installed."""
    emudeck.install("Applications/publish/Ryujinx.sh")
    assert emudeck.cores.get_default_emulator("switch").label == "Ryujinx"
    emudeck.install("Applications/Eden.AppImage")
    assert emudeck.cores.get_default_emulator("switch").label == "Eden"


def test_no_installed_emulator_leaves_the_placeholder(emudeck):
    assert emudeck.cores.get_default_emulator("ps2") is None
    assert emudeck.command("ps2", "/roms/ps2/game.iso") == []


def test_missing_launcher_script_is_reported(emudeck):
    (emudeck.launchers / "retroarch.sh").unlink()
    resolution = emudeck.resolver.resolve_for({}, emudeck.cores.get_default_emulator("gba"), "gba")
    assert (resolution.status, resolution.reason) == (RESOLUTION_LAUNCHER_MISSING, "retroarch.sh")


def test_storage_path_with_a_space(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    emudeck = _EmuDeck(home, tmp_path / "My Card")
    assert emudeck.command("gba", "/roms/a.gba")[0] == str(emudeck.launchers / "retroarch.sh")


def test_every_command_in_the_table_can_launch(emudeck):
    """No entry is unbakeable, and each standalone has a launcher script and install paths."""
    systems = emudeck.cores.parse_es_systems(emudeck.cores.find_es_systems_xml())
    rules = emudeck.cores.parse_es_find_rules(emudeck.cores.find_es_find_rules_xml())
    assert len(systems) > 50
    for system in systems:
        for option in emudeck.cores.get_emulator_options(system)["options"]:
            assert option.status == "bakeable" or option.reason == "not_installed", (system, option)
            token = option.command.split("%")[1].removeprefix("EMULATOR_")
            if option.kind == "standalone":
                assert token in EMULATOR_LAUNCHERS, (system, token)
                assert rules[token], (system, token)
            else:
                assert token == "RETROARCH", (system, token)
