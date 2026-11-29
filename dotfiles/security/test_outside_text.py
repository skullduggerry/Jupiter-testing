"""What the shell shows from outside: as text, never as markup.

A Text's default format, AutoText, renders anything that looks like rich
text as such, and Qt fetches an <img> from wherever it points. Whoever names
a Wi-Fi network or a Bluetooth device nearby, sends a notification, a
calendar invitation or a file, or answers through PAM, chooses that text.
So the shell draws its text as a ShellText, plain unless told otherwise,
and on every surface that shows such text, a Text sets its format: PlainText,
or the notification body's StyledText without images
(qml/NotificationBodyTest).
"""

from __future__ import annotations

import unittest

from harness import DOTFILES, QUICKSHELL, source

SURFACES = [
    "lock/*.qml",
    "notifications/*.qml",
    "panels/Notification*.qml",
    "panels/Calendar*.qml",
    "panels/Bluetooth*.qml",
    "panels/Wifi*.qml",
    "panels/Clipboard*.qml",
    "panels/Shelf*.qml",
    "panels/Media*.qml",
    "panels/TrackSeek.qml",
    "panels/AudioPanel.qml",
    "panels/VolumeRow.qml",
    "panels/BatteryPanel.qml",
    "panels/DetailRow.qml",
    "bar/widgets/MediaWidget.qml",
    "bar/widgets/Tray*.qml",
    "quickmenu/QuickMenuApps.qml",
    "quickmenu/QuickMenuClipboard.qml",
    "settings/NetworkPage.qml",
    "settings/BluetoothPage.qml",
    "settings/SoundPage.qml",
    "settings/AudioDeviceRow.qml",
    "settings/AppVolumeRow.qml",
    "settings/StartupPage.qml",
    # A player's name (MediaPanel's picker), an app's reply placeholder, the
    # keyboard's and the monitors' names, the system's font families.
    "panels/PillButton.qml",
    "panels/InputField.qml",
    "bar/widgets/KeyboardWidget.qml",
    "panels/WorkspacePanel.qml",
    "settings/DisplaysPage.qml",
    "settings/ChoiceField.qml",
]
# The format each kind of text has where it sets none: Text's own, AutoText,
# and ShellText's (style/ShellText.qml), plain.
UNSET = {"Text": None, "ShellText": "Text.PlainText"}


class OutsideText(unittest.TestCase):
    def test_every_text_on_a_surface_sets_its_format(self) -> None:
        files = sorted({p for g in SURFACES for p in QUICKSHELL.glob(g)})
        files += sorted((DOTFILES / "etc/greetd/quickshell").glob("*.qml"))
        self.assertGreater(len(files), 30, "the surfaces were found")
        for path in files:
            text = path.read_text()
            for kind, unset in UNSET.items():
                for block in source.objects(text, kind):
                    shown = source.binding(block.text, "text")
                    if shown is None:
                        continue
                    line = text.count("\n", 0, block.start) + 1
                    with self.subTest(f"{path.relative_to(DOTFILES)}:{line}"):
                        self.assertIn(
                            source.binding(block.text, "textFormat") or unset,
                            ("Text.PlainText", "Text.StyledText"),
                            f"shows {shown} in its default format",
                        )

    def test_shell_text_is_plain_unless_told_otherwise(self) -> None:
        text = (QUICKSHELL / "style/ShellText.qml").read_text()
        [block] = source.objects(text, "Text")
        self.assertEqual(
            source.binding(block.text, "textFormat"), UNSET["ShellText"]
        )

    def test_styled_text_is_the_notification_body_alone(self) -> None:
        styled = []
        for path in source.qml_files():
            text = path.read_text()
            blocks = [b for kind in UNSET for b in source.objects(text, kind)]
            for block in blocks:
                if source.binding(block.text, "textFormat") in (
                    "Text.StyledText",
                    "Text.RichText",
                    "Text.MarkdownText",
                ):
                    styled.append(
                        (
                            str(path.relative_to(QUICKSHELL)),
                            source.binding(block.text, "text"),
                        )
                    )
        self.assertEqual(
            styled,
            [
                (
                    "panels/NotificationEntry.qml",
                    "NotificationService.withoutImages(root.modelData.body)",
                )
            ],
        )


if __name__ == "__main__":
    unittest.main()
