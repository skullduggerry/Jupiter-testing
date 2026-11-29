"""scripts/ci-repos.sh, which lays the repos out for CI: every kind there,
each told by its files, from the pushed branch where its repo has that kind
on it, else from the default branch.

GitHub is a folder of bare repos (JUPITER_GITHUB); each branch holds only
the file its kind is told by.
"""

from __future__ import annotations

import os
import re
import subprocess
import unittest
from pathlib import Path

from harness import TESTING, temporary

SCRIPT = TESTING / "scripts/ci-repos.sh"
# The file each kind is told by (check.sh's kind_of).
FILES = {
    "dotfiles": [".config/quickshell/shell.qml"],
    "installer": ["jupiter/__main__.py"],
    "testing": ["harness/qml.py"],
}
GIT = [
    "-c",
    "user.name=test",
    "-c",
    "user.email=test",
    "-c",
    "init.defaultBranch=main",
]


def git(*arguments: str | Path, cwd: Path | None = None) -> str:
    return subprocess.run(
        ["git", *GIT, *map(str, arguments)],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


class Layout(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = temporary(self)
        self.github = self.tmp / "github"

    def repo(self, name: str, **branches: str) -> None:
        """A repo on the stand-in GitHub: branch=kind, main first."""
        tree = self.tmp / "trees" / name
        tree.mkdir(parents=True)
        git("init", "-q", tree)
        for branch, kind in branches.items():
            git("checkout", "-q", "--orphan", branch, cwd=tree)
            git("rm", "-rq", "--cached", "--ignore-unmatch", ".", cwd=tree)
            for path in tree.iterdir():
                if path.name != ".git":
                    subprocess.run(["rm", "-rf", str(path)], check=True)
            for file in FILES[kind]:
                (tree / file).parent.mkdir(parents=True, exist_ok=True)
                (tree / file).write_text(f"{name} {branch}\n")
            git("add", ".", cwd=tree)
            git("commit", "-qm", branch, cwd=tree)
        git("clone", "-q", "--bare", tree, self.github / f"{name}.git")
        git("--git-dir", self.github / f"{name}.git", "symbolic-ref",
            "HEAD", "refs/heads/main")  # fmt: skip

    def push(self, name: str, branch: str) -> Path:
        """The pushed repo, as actions/checkout leaves it, in a workspace of
        its own."""
        self.work = self.tmp / f"workspace-{len(list(self.tmp.iterdir()))}"
        self.work.mkdir()
        checkout = self.work / "checkout"
        git("clone", "-q", "--branch", branch,
            self.github / f"{name}.git", checkout)  # fmt: skip
        return checkout

    def layout(
        self, name: str, branch: str, **env: str
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
        self.push(name, branch)
        done = subprocess.run(
            [str(SCRIPT), "checkout", branch],
            cwd=self.work,
            env=os.environ | {"JUPITER_GITHUB": str(self.github)} | env,
            capture_output=True,
            text=True,
            check=False,
        )
        found = {}
        for folder in sorted(self.work.iterdir()):
            [content] = {
                (folder / file).read_text().strip()
                for files in FILES.values()
                for file in files
                if (folder / file).exists()
            }
            found[folder.name] = content
        return done, found

    def test_each_repo_from_the_branch_where_it_has_it(self) -> None:
        self.repo("Jupiter-dotfiles", main="dotfiles", work="dotfiles")
        self.repo("Jupiter-testing", main="testing")
        self.repo("Jupiter-installer", main="installer", work="installer")
        done, found = self.layout("Jupiter-dotfiles", "work")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            found,
            {
                "Jupiter-dotfiles": "Jupiter-dotfiles work",
                "Jupiter-installer": "Jupiter-installer work",
                "Jupiter-testing": "Jupiter-testing main",
            },
        )
        self.assertIn("Jupiter-installer: Jupiter-installer@work", done.stdout)

    def test_a_push_to_main_gets_main(self) -> None:
        self.repo("Jupiter-dotfiles", main="dotfiles")
        self.repo("Jupiter-testing", main="testing")
        self.repo("Jupiter-installer", main="installer", work="installer")
        done, found = self.layout("Jupiter-installer", "main")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(found["Jupiter-installer"], "Jupiter-installer main")
        self.assertIn("Jupiter-installer: the push", done.stdout)

    def test_testing_pushed_is_the_one_tested_with(self) -> None:
        self.repo("Jupiter-dotfiles", main="dotfiles")
        self.repo("Jupiter-testing", main="testing", work="testing")
        self.repo("Jupiter-installer", main="installer")
        done, found = self.layout("Jupiter-testing", "work")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(found["Jupiter-testing"], "Jupiter-testing work")
        self.assertEqual(found["Jupiter-dotfiles"], "Jupiter-dotfiles main")

    def test_a_branch_holding_something_else_is_passed_over(self) -> None:
        # Told by its files: a branch of the installer's repo that holds no
        # installer is not taken for one.
        self.repo("Jupiter-dotfiles", main="dotfiles", work="dotfiles")
        self.repo("Jupiter-testing", main="testing")
        self.repo("Jupiter-installer", main="installer", work="testing")
        done, found = self.layout("Jupiter-dotfiles", "work")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(found["Jupiter-installer"], "Jupiter-installer main")

    def test_a_repo_found_nowhere_fails_naming_where_it_looked(self) -> None:
        self.repo("Jupiter-dotfiles", main="dotfiles")
        self.repo("Jupiter-testing", main="testing")
        self.repo("Jupiter-installer", main="testing")
        done, _ = self.layout("Jupiter-dotfiles", "main")
        self.assertEqual(done.returncode, 2)
        self.assertIn("found no installer in", done.stderr)
        self.assertIn("Jupiter-installer@main", done.stderr)


class Workflows(unittest.TestCase):
    """Each tested repo's check.yml lays the repos out and checks that repo
    alone, on Arch and on NixOS; this repo's checks all three with its
    tools as pushed."""

    WORKFLOWS = Path(".github/workflows")

    def workflow(self, repo: Path) -> str:
        """Its steps, without the comments that describe them."""
        path = repo / self.WORKFLOWS / "check.yml"
        if not path.exists():
            self.skipTest(f"no {path}")
        return "".join(
            line
            for line in path.read_text().splitlines(keepends=True)
            if not line.lstrip().startswith("#")
        )

    def test_each_repo_checks_itself_alone(self) -> None:
        from harness import DOTFILES, INSTALLER

        for repo, kind, other in (
            (DOTFILES, "dotfiles", "installer"),
            (INSTALLER, "installer", "dotfiles"),
        ):
            with self.subTest(repo=repo.name):
                text = self.workflow(repo)
                self.assertIn("scripts/ci-repos.sh checkout", text)
                self.assertIn(f"cd Jupiter-{kind}\n", text)
                self.assertIn("./check.sh lint\n", text)
                self.assertIn(f"./check.sh test {kind}\n", text)
                self.assertIn(f"scripts/nixos-check.sh {kind}\n", text)
                for elsewhere in (
                    "test all",
                    f"test {other}",
                    f"nixos-check.sh {other}",
                    "nixos-check.sh\n",
                ):
                    self.assertNotIn(
                        elsewhere,
                        text,
                        f"{repo.name}'s check.yml checks more than itself",
                    )

    def test_the_installer_tests_its_nixos_side(self) -> None:
        from harness import INSTALLER

        self.assertIn("JUPITER_NIXPKGS", self.workflow(INSTALLER))

    def test_this_repo_checks_every_repo(self) -> None:
        # Its tools check all three: a change to them is checked on all
        # three, laid out from the pushed branch, Arch's and NixOS's checks.
        text = self.workflow(TESTING)
        self.assertIn("bash checkout/scripts/ci-repos.sh checkout", text)
        self.assertIn("./check.sh check all\n", text)
        self.assertIn("JUPITER_NIXPKGS", text)
        self.assertIn("scripts/nixos-check.sh\n", text)
        self.assertEqual(
            sorted(p.name for p in (TESTING / self.WORKFLOWS).iterdir()),
            ["check.yml", "mirror-codeberg.yml", "vm.yml"],
        )

    def test_the_vm_runs_or_fails(self) -> None:
        # scripts/vm.sh skips every scenario where the rig cannot run, which
        # a green run would hide: the workflow asks the rig first, gives it
        # KVM and the ISO, and the whole installer history its scenario of
        # an old revision installs.
        path = TESTING / self.WORKFLOWS / "vm.yml"
        text = "".join(
            line
            for line in path.read_text().splitlines(keepends=True)
            if not line.lstrip().startswith("#")
        )
        self.assertIn("rig.missing()", text)
        self.assertIn("raise SystemExit(1 if why else 0)", text)
        self.assertIn("scripts/vm.sh", text)
        self.assertIn("/dev/kvm", text)
        self.assertIn("archlinux-x86_64.iso", text)
        self.assertIn("sha256sum -c", text)
        self.assertIn("fetch --quiet --unshallow", text)
        self.assertIn("mkfs.btrfs", text)

    def test_the_vm_runs_every_group(self) -> None:
        # A group left out of the matrix would never run in CI.
        from vm.test_install import GROUPS

        text = (TESTING / self.WORKFLOWS / "vm.yml").read_text()
        matrix = re.search(r"(?m)^ +group: \[(.*)\]$", text)
        self.assertIsNotNone(matrix, "vm.yml has no matrix of groups")
        assert matrix  # for mypy
        self.assertEqual(
            [name.strip() for name in matrix.group(1).split(",")],
            list(GROUPS),
        )
        self.assertIn(
            "JUPITER_VM_GROUP=${{ matrix.group }} scripts/vm.sh", text
        )

    def test_this_repo_has_what_the_skipped_tests_need(self) -> None:
        # What the other repos' CI skips the tests of, by what they look for.
        text = self.workflow(TESTING)
        for package in ("gnome-keyring", "dbus", "glib2", "greetd"):
            with self.subTest(package=package):
                self.assertIn(f" {package}", text)
        # The PAM sandbox's user namespace, which GitHub's Ubuntu restricts.
        self.assertIn("apparmor_restrict_unprivileged_userns", text)
        # newuidmap's own capabilities, for a namespace of two users.
        self.assertIn("setcap cap_setuid=ep /usr/bin/newuidmap", text)


# check.sh's stand-in: records its arguments; with --fix it changes the
# pushed repo's file when $FORMAT is set, as a formatter would.
CHECK = """#!/bin/sh
echo "$*" >>"$CALLS"
case "$*" in *--fix*) [ -n "$FORMAT" ] && echo formatted >>"$2/file" ;; esac
exit 0
"""


class PrePush(unittest.TestCase):
    """.githooks/pre-push: the pushed repo linted (formatted first), then
    every repo's suites, Arch's and NixOS's; a change formatting made stops
    the push before them, and what the suites ran with that CI will not have
    is named."""

    def setUp(self) -> None:
        self.tmp = temporary(self)
        hooks = self.tmp / "testing/.githooks"
        hooks.mkdir(parents=True)
        (hooks / "pre-push").write_text(
            (TESTING / ".githooks/pre-push").read_text()
        )
        (hooks / "pre-push").chmod(0o755)
        (self.tmp / "testing/check.sh").write_text(CHECK)
        (self.tmp / "testing/check.sh").chmod(0o755)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        (self.repo / "file").write_text("as committed\n")
        git("init", "-q", self.repo)
        git("add", ".", cwd=self.repo)
        git("commit", "-qm", "x", cwd=self.repo)
        self.calls = self.tmp / "calls"

    def push(self, **env: str) -> tuple[int, list[str]]:
        self.calls.write_text("")
        # No other clone unless a test makes one: not the ones running this.
        others = {
            "JUPITER_DOTFILES": str(self.tmp / "none"),
            "JUPITER_INSTALLER": str(self.tmp / "none"),
        }
        done = subprocess.run(
            [str(self.tmp / "testing/.githooks/pre-push")],
            cwd=self.repo,
            env=os.environ
            | {"CALLS": str(self.calls), "FORMAT": ""}
            | others
            | env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.stderr = done.stderr
        return done.returncode, self.calls.read_text().splitlines()

    def clone(self, name: str) -> Path:
        """Another Jupiter repo beside the pushed one, its origin GitHub's
        stand-in, everything pushed."""
        origin = self.tmp / f"{name}.git"
        git("init", "-q", "--bare", origin)
        clone = self.tmp / name
        git("clone", "-q", origin, clone)
        (clone / "file").write_text("pushed\n")
        git("add", ".", cwd=clone)
        git("commit", "-qm", "x", cwd=clone)
        git("push", "-q", "--set-upstream", "origin", "HEAD", cwd=clone)
        return clone

    def test_names_what_ci_will_not_have(self) -> None:
        dotfiles, installer = self.clone("dots"), self.clone("installer")
        environment = {
            "JUPITER_DOTFILES": str(dotfiles),
            "JUPITER_INSTALLER": str(installer),
        }
        self.assertEqual(self.push(**environment)[0], 0)
        self.assertNotIn("pre-push: the suites ran with", self.stderr)
        (dotfiles / "file").write_text("changed here\n")
        (installer / "more").write_text("committed, not pushed\n")
        git("add", ".", cwd=installer)
        git("commit", "-qm", "y", cwd=installer)
        (self.repo / "file").write_text("not in this push\n")
        self.assertEqual(self.push(**environment)[0], 0, "only said")
        for line in (
            "dots has uncommitted changes",
            "installer has 1 commit(s) not pushed",
            "repo has uncommitted changes",
        ):
            with self.subTest(line=line):
                self.assertIn(line, self.stderr)

    def test_lints_the_repo_then_tests_every_repo(self) -> None:
        self.assertEqual(
            self.push(), (0, [f"lint {self.repo} --fix", "test all"])
        )

    def test_a_formatting_change_stops_it_before_the_suites(self) -> None:
        self.assertEqual(
            self.push(FORMAT="1"), (1, [f"lint {self.repo} --fix"])
        )


if __name__ == "__main__":
    unittest.main()
