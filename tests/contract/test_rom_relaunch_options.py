"""Contract test for ``get_rom_relaunch_options`` over the real nesting.

``Plugin.get_rom_relaunch_options(rom_id)`` is the single-ROM re-confirm seam
the Play-button funnel pulls just before launch to heal mid-session
``launch_options`` drift (#1150). It resolves through the real
:class:`RelaunchOptionsResolver`, whose ``active_core_for_rom`` opens its **own**
Unit of Work — the same non-reentrant ``BEGIN IMMEDIATE`` write-lock nesting the
batch path guards against (#1154). The unit tests inject a fake UoW; this tier
drives the real callable over the real file-based SQLite UoW the harness wires.

Called positionally as the frontend does, and pinned against the TS shape:
``{ app_id: number; launch_options: string } | null`` — a literal ``None`` where
the TS union says ``null``.
"""

from __future__ import annotations

from domain.rom_install import RomInstall

from ._seed import seed_es_find_rules, seed_es_systems, seed_install, seed_rom

# A ps3 system whose first bakeable command is RPCS3 Directory (Standalone): the
# shortcut form is un-bakeable (skipped), so the Directory command is the default.
_PS3_ES_SYSTEMS_XML = """\
<?xml version="1.0"?>
<systemList>
  <system>
    <name>ps3</name>
    <extension>.desktop .ps3 .ps3dir</extension>
    <command label="RPCS3 Shortcut (Standalone)">%ENABLESHORTCUTS% %EMULATOR_OS-SHELL% %ROM%</command>
    <command label="RPCS3 Directory (Standalone)">%EMULATOR_RPCS3% --no-gui %ROM%</command>
  </system>
</systemList>
"""

# Where EmuDeck installs RPCS3.
_PS3_ES_FIND_RULES_XML = """\
<?xml version="1.0"?>
<ruleList>
  <emulator name="RPCS3">
    <rule type="staticpath">
      <entry>~/Applications/rpcs3*.AppImage</entry>
    </rule>
  </emulator>
</ruleList>
"""


async def test_installed_bound_rom_returns_item(harness):
    """An installed+bound ROM → ``{app_id, launch_options}`` with a real command."""
    seed_install(harness, 42, system="gba", platform_slug="gba", file_name="pokemon.gba")

    item = await harness.plugin.get_rom_relaunch_options(42)

    assert item is not None
    assert set(item.keys()) == {"app_id", "launch_options"}
    assert item["app_id"] == 42
    assert isinstance(item["launch_options"], str)
    assert item["launch_options"]  # non-empty — the full launch command


async def test_bound_rom_with_no_install_returns_none(harness):
    """A bound-but-uninstalled ROM (no install row) → literal None (TS ``null``)."""
    seed_rom(harness, 7, platform_slug="gba", shortcut_app_id=7)

    item = await harness.plugin.get_rom_relaunch_options(7)

    assert item is None


async def test_unknown_rom_returns_none(harness):
    """A rom_id with no rows at all → None — nothing to re-confirm."""
    item = await harness.plugin.get_rom_relaunch_options(999)
    assert item is None


async def test_ps3_folder_install_launches_rpcs3_with_the_game_folder(harness):
    """A PS3 folder game hands RPCS3 the game FOLDER, not the nested EBOOT (ADR-0019 / #1212).

    The install's ``file_path`` stays the ``…/PS3_GAME/USRDIR/EBOOT.BIN`` launch
    file (the ADR-0008 anchor). EmuDeck's ``rpcs3.sh`` passes its arguments on
    unchanged, so no RetroDECK sandbox rewrite applies.
    """
    seed_es_systems(harness, _PS3_ES_SYSTEMS_XML)
    seed_es_find_rules(harness, _PS3_ES_FIND_RULES_XML)
    appimage = harness.tmp_path / "home" / "Applications" / "rpcs3.AppImage"
    appimage.parent.mkdir(parents=True, exist_ok=True)
    appimage.write_text("")

    rom_id = 55
    seed_rom(harness, rom_id, platform_slug="ps3", shortcut_app_id=rom_id)
    rom_dir = harness.tmp_path / "retrodeck" / "roms" / "ps3" / "MyGame"
    eboot = rom_dir / "PS3_GAME" / "USRDIR" / "EBOOT.BIN"
    eboot.parent.mkdir(parents=True, exist_ok=True)
    eboot.write_bytes(b"\x00" * 16)
    with harness.uow_factory() as uow:
        uow.rom_installs.save(
            RomInstall.mark_installed(
                rom_id=rom_id,
                file_path=str(eboot),
                rom_dir=str(rom_dir),
                platform_slug="ps3",
                system="ps3",
                installed_at="2026-01-01T00:00:00",
            )
        )

    item = await harness.plugin.get_rom_relaunch_options(rom_id)

    assert item is not None
    launch_options = item["launch_options"]
    assert "%EMULATOR_RPCS3% --no-gui %ROM%" in launch_options
    assert launch_options.endswith(f' "{rom_dir}"')
    assert "EBOOT.BIN" not in launch_options
    assert "--command=" not in launch_options
