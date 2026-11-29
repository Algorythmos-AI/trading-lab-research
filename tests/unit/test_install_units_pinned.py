"""wt-install-units installs, as root, only what GitHub's main holds for the deployed commit (ADR 0011's residual risk,
closed 2026-11-29). The checkout `wt` owns names the commit and nothing else: wt-install-source stages that commit
from GitHub in a root-owned folder, the job units are rendered there by the system python3 with the standard
library only, and every unit, helper and the fingerprint come from that folder.

wt-install-source runs here in its test mode, against a local repository standing in for GitHub."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from wt.ops import units

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "deploy" / "oci" / "bin"
SOURCE = BIN / "wt-install-source"
INSTALL = BIN / "wt-install-units"
RENDER_FILES = ("src/wt/__init__.py", "src/wt/ops/__init__.py", "src/wt/ops/units.py", "src/wt/ops/schedule.py")


# ---- the installer reads nothing it installs from the checkout ------------------------------------------------------

def test_every_file_installed_as_root_comes_from_the_stage():
    text = INSTALL.read_text()
    installs = [line for line in text.splitlines() if line.lstrip().startswith("install -m")]
    assert len(installs) == 3, installs
    assert all('"$stage"/' in line for line in installs), installs
    assert "var/units" not in text and ".venv/bin/python -m wt.ops.units" not in text
    assert "stage=$(/usr/local/bin/wt-install-source " in text                   # the installed helper, never the tree
    assert "/usr/bin/python3 -I -S -B" in text                                    # pinned code, stdlib only
    assert text.index("make -s gate") < text.index("stage=$(/usr/local/bin/wt-install-source")   # gate first


def test_the_fetch_is_anonymous_first_and_the_token_never_reaches_a_command_line():
    text = SOURCE.read_text()
    assert "GIT_CONFIG_VALUE_0=" in text and "-c http.extraHeader" not in text
    assert "GH_TOKEN" in text and "unset GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0" in text
    assert text.index('if ! git_ fetch') < text.index("GH_TOKEN=")              # the token only after an anonymous try


def test_the_installer_records_the_commit_and_passes_it_as_the_floor():
    text = INSTALL.read_text()
    assert 'stage=$(/usr/local/bin/wt-install-source "$sha" ${since:+"$since"})' in text
    assert 'printf \'%s\\n\' "$sha" > "$installed_commit"' in text and "--allow-older" in text
    # the floor is written as soon as the helpers are in, and a damaged floor file refuses instead of being skipped
    assert text.index('"$stage"/deploy/oci/bin/* /usr/local/bin/') < text.index('> "$installed_commit"')
    assert text.index('> "$installed_commit"') < text.index("systemctl daemon-reload")
    assert "is not a commit id" in text
    assert '/usr/local/bin/wt-webull-code install "$stage/src/wt/webull"' in text   # the Webull code from the stage too
    assert '"$root/src/wt/webull"' not in text


# ---- the units render with the standard library alone ---------------------------------------------------------------

def test_the_units_render_from_the_four_pinned_files_with_no_site_packages(tmp_path: Path):
    """What lets root render the units without running wt's venv: units.py and schedule.py import only the standard
    library. -I -S drops the venv's site-packages, as /usr/bin/python3 -I -S does on the host."""
    for f in RENDER_FILES:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, tmp_path / f)
    out = tmp_path / "units"
    code = "import sys; sys.path.insert(0, sys.argv[1]); from wt.ops.units import main; sys.exit(main(sys.argv[2:]))"
    r = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(tmp_path / "src"), "render", "--out",
                        str(out), "--root", "/home/wt/trading"], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    want = units.render_all(Path("/home/wt/trading"))
    assert {p.name: p.read_text() for p in out.iterdir()} == want


# ---- wt-install-source against a local stand-in for GitHub ---------------------------------------------------------

def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True,
                          env=env).stdout.strip()


@pytest.fixture
def github(tmp_path: Path) -> Path:
    """A repository with a main branch holding every file the installer needs."""
    repo = tmp_path / "github"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.test")
    git(repo, "config", "user.name", "t")
    for f in RENDER_FILES:
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, repo / f)
    (repo / "deploy/oci/bin").mkdir(parents=True)
    (repo / "deploy/oci/systemd").mkdir(parents=True)
    (repo / "deploy/oci/bin/wt-alert").write_text("#!/bin/sh\necho from-main\n")
    (repo / "deploy/oci/bin/wt-install-source").write_text("#!/bin/sh\n")      # the pinned install's own marker
    (repo / "src/wt/webull").mkdir(parents=True)
    (repo / "src/wt/webull/pull.py").write_text("x = 1\n")
    (repo / "deploy/oci/systemd/wt-alert@.service").write_text("[Unit]\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "release")
    return repo


def stage(tmp_path: Path, repo: Path, sha: str, **env: str) -> subprocess.CompletedProcess[str]:
    e = {**os.environ, "WT_INSTALL_SOURCE_TEST": "1", "WT_INSTALL_SOURCE_URL": str(repo),
         "WT_INSTALL_SOURCE_BASE": str(tmp_path / "base"), "GIT_CONFIG_GLOBAL": "/dev/null", **env}
    return subprocess.run([str(SOURCE), sha], capture_output=True, text=True, env=e, check=False)


def test_a_commit_on_main_is_staged_with_only_the_install_files(tmp_path: Path, github: Path):
    sha = git(github, "rev-parse", "HEAD")
    r = stage(tmp_path, github, sha)
    assert r.returncode == 0, r.stderr
    tree = Path(r.stdout.strip())
    assert (tree / "deploy/oci/bin/wt-alert").read_text() == "#!/bin/sh\necho from-main\n"
    assert sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*") if p.is_file()) == sorted(
        ["deploy/oci/bin/wt-alert", "deploy/oci/bin/wt-install-source", "deploy/oci/systemd/wt-alert@.service",
         "src/wt/webull/pull.py", *RENDER_FILES])
    assert oct(tree.parent.stat().st_mode & 0o777) == "0o700"                    # root-owned and private on the host
    assert not (tree.parent / "repo").exists()


def test_a_commit_that_is_not_on_main_is_refused(tmp_path: Path, github: Path):
    git(github, "checkout", "-q", "-b", "other")
    (github / "deploy/oci/bin/wt-alert").write_text("#!/bin/sh\necho planted\n")
    git(github, "commit", "-q", "-am", "not merged")
    sha = git(github, "rev-parse", "HEAD")
    r = stage(tmp_path, github, sha)
    assert r.returncode == 2 and "not on GitHub's main" in r.stderr
    assert not list((tmp_path / "base").glob("src.*"))                           # nothing left behind


def test_a_link_in_the_install_files_is_refused(tmp_path: Path, github: Path):
    (github / "deploy/oci/bin/wt-evil").symlink_to("/etc/shadow")
    git(github, "add", "-A")
    git(github, "commit", "-q", "-m", "a link")
    r = stage(tmp_path, github, git(github, "rev-parse", "HEAD"))
    assert r.returncode == 2 and "a link" in r.stderr


@pytest.mark.parametrize("sha", ["", "HEAD", "abc", "g" * 40, "A" * 40, "0" * 39])
def test_anything_but_a_full_commit_id_is_refused(tmp_path: Path, github: Path, sha: str):
    r = stage(tmp_path, github, sha)
    assert r.returncode == 2 and "40 hex digits" in r.stderr


def test_a_commit_from_before_the_pinned_install_is_refused(tmp_path: Path, github: Path):
    """Its wt-install-units would trust wt's checkout again: no downgrade past the fix, whatever wt names."""
    (github / "deploy/oci/bin/wt-install-source").unlink()
    git(github, "commit", "-q", "-am", "an old release")
    r = stage(tmp_path, github, git(github, "rev-parse", "HEAD"))
    assert r.returncode == 2 and "predates the pinned install" in r.stderr


def test_an_older_commit_than_the_last_install_is_refused_unless_the_owner_allows_it(tmp_path: Path, github: Path):
    old = git(github, "rev-parse", "HEAD")
    (github / "deploy/oci/bin/wt-alert").write_text("#!/bin/sh\necho newer\n")
    git(github, "commit", "-q", "-am", "the next release")
    new = git(github, "rev-parse", "HEAD")
    assert stage(tmp_path, github, new).returncode == 0                           # no floor yet: a first install
    r = subprocess.run([str(SOURCE), new, old], capture_output=True, text=True, check=False,
                       env={**os.environ, "WT_INSTALL_SOURCE_TEST": "1", "WT_INSTALL_SOURCE_URL": str(github),
                            "WT_INSTALL_SOURCE_BASE": str(tmp_path / "base"), "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert r.returncode == 0, r.stderr                                          # forward: the new one descends
    down = subprocess.run([str(SOURCE), old, new], capture_output=True, text=True, check=False,
                          env={**os.environ, "WT_INSTALL_SOURCE_TEST": "1", "WT_INSTALL_SOURCE_URL": str(github),
                               "WT_INSTALL_SOURCE_BASE": str(tmp_path / "base"), "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert down.returncode == 2 and "a downgrade" in down.stderr
    beyond = subprocess.run([str(SOURCE), new, "f" * 40], capture_output=True, text=True, check=False,
                            env={**os.environ, "WT_INSTALL_SOURCE_TEST": "1", "WT_INSTALL_SOURCE_URL": str(github),
                                 "WT_INSTALL_SOURCE_BASE": str(tmp_path / "base"), "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert beyond.returncode == 2 and "beyond main's last" in beyond.stderr      # a floor the fetch can't see
    ok = subprocess.run([str(SOURCE), old, "--allow-older"], capture_output=True, text=True, check=False,
                        env={**os.environ, "WT_INSTALL_SOURCE_TEST": "1", "WT_INSTALL_SOURCE_URL": str(github),
                             "WT_INSTALL_SOURCE_BASE": str(tmp_path / "base"), "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert ok.returncode == 0, ok.stderr


def test_github_that_cannot_be_read_installs_nothing(tmp_path: Path, github: Path):
    r = stage(tmp_path, tmp_path / "no-such-repo", git(github, "rev-parse", "HEAD"))
    assert r.returncode == 3 and "could not be read" in r.stderr


def test_test_mode_is_refused_as_root():
    text = SOURCE.read_text()
    assert 'test mode is refused as root' in text and '[[ $EUID -eq 0 ]] || { echo "run as root' in text
