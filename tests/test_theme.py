from __future__ import annotations

import os
import re
import unittest
from dataclasses import fields
from unittest.mock import MagicMock, patch

from vps_ssh_tunnel import windows_api
from vps_ssh_tunnel.theme import DARK_THEME, LIGHT_THEME, theme_for_dark

HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


class ThemePaletteTests(unittest.TestCase):
    def test_palettes_are_complete_hex_colors(self) -> None:
        for theme in (LIGHT_THEME, DARK_THEME):
            for field in fields(theme):
                if field.name == "name":
                    continue
                value = getattr(theme, field.name)
                with self.subTest(theme=theme.name, field=field, value=value):
                    self.assertRegex(value, HEX_COLOR)

    def test_light_and_dark_are_distinct(self) -> None:
        self.assertEqual(theme_for_dark(False), LIGHT_THEME)
        self.assertEqual(theme_for_dark(True), DARK_THEME)
        self.assertNotEqual(LIGHT_THEME.window_bg, DARK_THEME.window_bg)
        self.assertNotEqual(LIGHT_THEME.surface, DARK_THEME.surface)
        self.assertNotEqual(LIGHT_THEME.text, DARK_THEME.text)

    def test_service_icon_colors_are_neutral_in_both_themes(self) -> None:
        for theme in (LIGHT_THEME, DARK_THEME):
            with self.subTest(theme=theme.name):
                self.assertEqual(theme.icon_neutral, theme.button_icon)
                self.assertEqual(theme.icon_neutral, theme.primary_icon)
                red = int(theme.icon_neutral[1:3], 16)
                green = int(theme.icon_neutral[3:5], 16)
                blue = int(theme.icon_neutral[5:7], 16)
                self.assertLessEqual(red, green + 6)
                self.assertLessEqual(green, blue + 12)


class SystemThemeDetectionTests(unittest.TestCase):
    def test_explicit_override(self) -> None:
        with patch.dict(os.environ, {"VPS_SSH_TUNNEL_THEME": "dark"}):
            self.assertTrue(windows_api.system_prefers_dark_theme())
        with patch.dict(os.environ, {"VPS_SSH_TUNNEL_THEME": "Light"}):
            self.assertFalse(windows_api.system_prefers_dark_theme())

    def test_reads_windows_apps_use_light_theme(self) -> None:
        key = MagicMock()
        key.__enter__.return_value = key
        key.__exit__.return_value = False
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VPS_SSH_TUNNEL_THEME", None)
            with patch("winreg.OpenKey", return_value=key) as open_key, patch(
                "winreg.QueryValueEx", return_value=(0, 4)
            ):
                self.assertTrue(windows_api.system_prefers_dark_theme())
                self.assertIn("Themes", str(open_key.call_args))
            with patch("winreg.OpenKey", return_value=key), patch(
                "winreg.QueryValueEx", return_value=(1, 4)
            ):
                self.assertFalse(windows_api.system_prefers_dark_theme())

    def test_missing_setting_falls_back_to_light(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VPS_SSH_TUNNEL_THEME", None)
            with patch("winreg.OpenKey", side_effect=FileNotFoundError):
                self.assertFalse(windows_api.system_prefers_dark_theme())


if __name__ == "__main__":
    unittest.main()
