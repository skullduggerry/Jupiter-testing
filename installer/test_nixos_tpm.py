"""Phase 4's TPM step on NixOS (jupiter/nixos/tpm.py) against stand-ins: binding the
root volume to the TPM, recording the crypttab options it needs in the
machine's settings and rebuilding, the recovery key, and what it says where
something is missing.

The machine is a folder: its TPM (tpm_version_major, PCR 7), its EFI
variables (Secure Boot's state, the stub's mark), hosts/box/settings.json
and the measurement log. Each command (sudo, findmnt, lsblk, cryptsetup,
systemd-cryptenroll, sbctl, nixos-rebuild, chown, cat) is a stand-in that
records its argv and answers from the LUKS header kept in `header.json`:
the Arch installer's test_tpm's machine, which this builds on; what is the
same there (the policy, the header backup) is tested there.
"""

import json
import os
import subprocess
import unittest
from typing import Any
from unittest import mock

from jupiter import tpm as core
from jupiter.nixos import common, system, tpm

from installer import test_tpm
from installer.test_tpm import LUKS_UUID, VOLUME_KEY_ID

SETTINGS = {"hostname": "box", "tpm": False, "volumeKey": None}


class Machine(test_tpm.Machine):
    """The encrypted machine of the Arch installer's test_tpm, as NixOS has
    it: this host's settings in hosts/box, rebuilt where Arch edits
    /etc/crypttab and builds its image again."""

    def setUp(self) -> None:
        super().setUp()
        hosts = self.world / "repo/hosts"
        common.write_settings(hosts / "box", SETTINGS)
        self.settings_file = hosts / "box/settings.json"
        for module, name, value in (
            (tpm, "HOSTS", hosts),
            (common, "HOSTS", hosts),
            (system, "INSTALLER_DIR", self.world / "repo"),
        ):
            self.enterContext(mock.patch.object(module, name, value))
        self.enterContext(mock.patch.object(tpm, "host", return_value="box"))

    def step(self) -> None:
        tpm.main()

    def settings(self) -> dict[str, Any]:
        settings: dict[str, Any] = json.loads(self.settings_file.read_text())
        return settings


REBUILD = ["nixos-rebuild", "switch", "--sudo", "--flake"]


class Binding(Machine):
    def test_records_the_slot_and_the_key_and_rebuilds(self) -> None:
        calls = self.enroll()
        self.assertIn(
            [
                "systemd-cryptenroll",
                "--wipe-slot=tpm2",
                "--tpm2-device=auto",
                "--tpm2-pcrs=7+15:sha256=" + "0" * 64,
                "--tpm2-pcrlock=",
                "--tpm2-public-key=",
                "/dev/vda2",
            ],
            calls,
        )
        self.assertEqual(
            self.settings(),
            SETTINGS | {"tpm": True, "volumeKey": VOLUME_KEY_ID},
        )
        self.assertIn([*REBUILD, f"{self.world}/repo#box"], calls)

    def test_run_again_changes_nothing(self) -> None:
        self.enroll()
        calls = self.enroll()
        self.assertFalse([c for c in calls if c[0] == "nixos-rebuild"])
        self.assertFalse([c for c in calls if c[0] == "systemd-cryptenroll"])
        self.assertIn("nothing to change", self.said())

    def test_a_failed_rebuild_is_rebuilt_by_a_rerun(self) -> None:
        os.environ["REBUILD_FAILS"] = "1"
        with self.assertRaises(subprocess.CalledProcessError):
            self.enroll()
        self.assertEqual(self.settings(), SETTINGS, "put back")
        del os.environ["REBUILD_FAILS"]
        calls = self.enroll()
        self.assertIn([*REBUILD, f"{self.world}/repo#box"], calls)
        self.assertTrue(self.settings()["tpm"])

    def test_waits_a_boot_for_the_volume_key_measured(self) -> None:
        self.measured.unlink()
        self.enroll()
        self.assertEqual(
            self.settings(), SETTINGS | {"tpm": True, "volumeKey": None}
        )
        self.assertIn("Reboot and run bootstrap.sh 4 again", self.said())
        self.measured.write_text("")
        self.assertIsNone(core.volume_key_id("root", LUKS_UUID))


class Missing(Machine):
    def test_a_boot_not_from_a_signed_image(self) -> None:
        self.stub.unlink()
        calls = self.enroll()
        self.assertFalse([c for c in calls if c[0] == "systemd-cryptenroll"])
        self.assertIn("kernel image lanzaboote signed", self.said())

    def test_no_tpm(self) -> None:
        (self.tpm / "tpm_version_major").write_text("1\n")
        self.assertEqual(self.enroll()[2:], [])
        self.assertIn("No TPM 2.0 here", self.said())


if __name__ == "__main__":
    unittest.main()
