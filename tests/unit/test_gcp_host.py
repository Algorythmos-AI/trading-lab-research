"""The GCP free-tier host (docs/runbooks/gcp-host.md): its first boot and the file secrets source, pinned by test."""
from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
GCP = ROOT / "deploy" / "gcp"
BIN = ROOT / "deploy" / "oci" / "bin"


def cloud_init() -> dict:
    text = (GCP / "cloud-init.yaml").read_text()
    assert text.startswith("#cloud-config\n")
    return yaml.safe_load(text)


def commands() -> list[str]:
    return [" ".join(c) if isinstance(c, list) else c for c in cloud_init()["runcmd"]]


def test_first_boot_uses_the_file_source_and_no_cloud_cli():
    files = {f["path"]: f["content"] for f in cloud_init()["write_files"]}
    assert files["/etc/wt/secrets-source"].strip() == "file"
    cmds = commands()
    assert not any("oci-cli" in c or "gcloud" in c for c in cmds)      # no cloud credentials or CLIs on the host
    assert any("uv/0.11.7" in c for c in cmds)
    assert any("--require-hashes requirements.lock.txt" in c for c in cmds)
    assert any("--uid-owner wt" in c and "169.254.169.254" in c for c in cmds)
    assert any("apt-mark hold cloudflared" in c for c in cmds)
    assert not any(re.search(r"wt-(routine|paper-b|forward)", c) for c in cmds)   # the owner enables jobs


def test_first_boot_hardening_matches_the_oci_host():
    files = {f["path"]: f["content"] for f in cloud_init()["write_files"]}
    assert "server 169.254.169.254" in files["/etc/chrony/sources.d/gce.sources"]
    assert "zram-size = min(ram / 2, 2048)" in files["/etc/systemd/zram-generator.conf"]      # 1 GB RAM: swap in RAM, never disk
    assert "override_rc" in files["/etc/needrestart/conf.d/wt.conf"]
    assert '"${distro_id}:${distro_codename}-security"' in files["/etc/apt/apt.conf.d/52wt-unattended"]
    assert "Sat 16:00 UTC" in files["/etc/systemd/system/apt-daily-upgrade.timer.d/saturday.conf"]
    assert "SystemMaxUse" in files["/etc/systemd/journald.conf.d/wt.conf"]


def test_first_boot_installs_only_files_that_exist():
    cmds = commands()
    assert any("deploy/oci/bin/*" in c for c in cmds) and any("deploy/oci/systemd/*" in c for c in cmds)
    ssh_dir = next(i for i, c in enumerate(cmds) if "install -d -m 0700 /home/wt/.ssh" in c)
    keygen = next(i for i, c in enumerate(cmds) if "ssh-keygen" in c)
    assert ssh_dir < keygen
    for name in ("wt-fetch-secrets", "wt-set-secrets"):
        assert (BIN / name).stat().st_mode & stat.S_IXUSR, name


def test_the_deploy_key_exists_before_the_clone_and_the_clone_prefers_it():
    """Going private (docs/runbooks/gcp-host.md): the host must be able to fetch without anonymous HTTPS."""
    cmds = commands()
    keygen = next(i for i, c in enumerate(cmds) if "ssh-keygen" in c)
    clone = next(i for i, c in enumerate(cmds) if "git clone" in c)
    assert keygen < clone
    assert "git@github.com:Algorythmos-AI/trading-lab-research.git" in cmds[clone]
    assert "|| git clone --quiet https://github.com/Algorythmos-AI/trading-lab-research.git" in cmds[clone]
    assert "BatchMode=yes" in cmds[clone] and "2>/dev/null" not in cmds[clone]         # a refused key is reported
    assert not any("ssh-keyscan" in c for c in cmds)                                    # pinned, never trust-on-first-use
    assert any("github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" in c and "known_hosts" in c for c in cmds)
    assert any("IdentityFile ~/.ssh/github_deploy" in c and "IdentitiesOnly yes" in c for c in cmds)
    marker = next(c for c in cmds if "wt-bootstrap-done" in c)
    assert "test -d /home/wt/trading/.git &&" in marker                                  # no checkout, no "bootstrapped"
    assert "raw.githubusercontent.com" not in (ROOT / "docs/runbooks/gcp-host.md").read_text()


def test_the_runbook_says_how_to_go_private_without_breaking_the_deploy():
    book = (ROOT / "docs/runbooks/gcp-host.md").read_text()
    section = book.split("## Going private (owner)")[1].split("\n## ")[0]
    for needle in ("github_deploy.pub", "remote set-url origin git@github.com:Algorythmos-AI/trading-lab-research.git",
                   "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl", "GH_TOKEN", "wt-set-secrets", "origin reachable", "never pushes through `origin`",
                   "credential.helper '!gh auth git-credential'", "deploy keys disabled"):
        assert needle in section, needle
    assert book.index("## Going private (owner)") < book.index("## Primary host (cutover v2, 2026-10)")


def test_the_runbook_keeps_the_vm_free_and_closed():
    book = (ROOT / "docs/runbooks/gcp-host.md").read_text()
    for flag in ("--machine-type e2-micro", "--boot-disk-type pd-standard", "--boot-disk-size 30GB",
                 "--zone us-east1-b", "--no-service-account --no-scopes", "--source-ranges 35.235.240.0/20",
                 "--deletion-protection", "user-data=wt-cloud-init.yaml"):
        assert flag in book, flag


def run_fetch(tmp_path: Path, secrets: str) -> subprocess.CompletedProcess[str]:
    """wt-fetch-secrets' file branch, with its root-owned paths moved into tmp_path (no root needed)."""
    etc, run = tmp_path / "etc", tmp_path / "run"
    etc.mkdir(exist_ok=True)
    (etc / "secrets-source").write_text("file\n")
    (etc / "secrets.env").write_text(secrets)
    script = (BIN / "wt-fetch-secrets").read_text()
    script = (re.sub(r"/etc/wt(?=[/\s])", str(etc), script)
                    .replace("/run/wt-secrets", str(run))
                    .replace("install -d -m 0750 -o root -g wt", "mkdir -p")
                    .replace("chown wt:wt", "true").replace("chown root:wt", "true"))
    fake = tmp_path / "wt-fetch-secrets"
    fake.write_text(script)
    return subprocess.run(["bash", str(fake)], capture_output=True, text=True, env={"PATH": os.environ["PATH"]})


REQUIRED = ("APCA_API_KEY_ID=k\nAPCA_API_SECRET_KEY=s=with=equals\nDASHBOARD_INGEST_URL=https://x.invalid/api/ingest\n"
            "DASHBOARD_INGEST_SECRET=d\nVERCEL_AUTOMATION_BYPASS_SECRET=b\nNTFY_TOPIC=t\n")


def test_file_source_writes_the_env_and_paging_files_without_printing_values(tmp_path):
    r = run_fetch(tmp_path, REQUIRED + "WT_ROLE=shadow\nDASHBOARD_KEY_ID=gcp-use1\nUNRELATED=x\n")
    assert r.returncode == 0, r.stderr
    env = (tmp_path / "run" / "env").read_text()
    assert "APCA_API_SECRET_KEY=s=with=equals\n" in env                    # values may contain '='
    assert "WT_ROLE=shadow\n" in env and "DASHBOARD_KEY_ID=gcp-use1\n" in env
    assert "UNRELATED" not in env                                          # only names the host reads
    assert (tmp_path / "etc" / "paging").read_text() == "NTFY_TOPIC=t\n"
    assert "s=with=equals" not in r.stdout + r.stderr and "values written" in r.stdout


def test_file_source_fails_closed_on_a_missing_required_value(tmp_path):
    r = run_fetch(tmp_path, REQUIRED.replace("NTFY_TOPIC=t\n", ""))
    assert r.returncode == 1 and "NTFY_TOPIC" in r.stderr
    assert not (tmp_path / "run" / "env").exists()


def test_the_prompt_script_hides_secrets_and_writes_root_only():
    text = (BIN / "wt-set-secrets").read_text()
    fields = dict(re.findall(r'"([A-Z_0-9]+)\|[^|]*\|([01])\|[01]"', text))
    for name in ("DASHBOARD_INGEST_SECRET", "VERCEL_AUTOMATION_BYPASS_SECRET", "APCA_API_KEY_ID",
                 "APCA_API_SECRET_KEY", "NTFY_TOPIC", "RESTIC_PASSWORD", "CLOUDFLARED_TOKEN"):
        assert fields[name] == "1", f"{name} must be typed hidden"
    assert "read -rsp" in text and "umask 077" in text and "chmod 0600" in text
    fetch = (BIN / "wt-fetch-secrets").read_text()
    wanted = set(re.findall(r"\b[A-Z][A-Z_0-9]+\b(?!=)", fetch.split("REQUIRED=(")[1].split("OCI=")[0]))
    assert wanted == set(fields), "wt-set-secrets must prompt for exactly the names wt-fetch-secrets reads"


PRIMARY = ("R2_ACCOUNT_ID=a\nR2_ACCESS_KEY_ID=b\nR2_SECRET_ACCESS_KEY=c\nRESTIC_REPOSITORY=s3:x\nRESTIC_PASSWORD=p\n"
           "HC_PING_KEY=h\n")


@pytest.mark.parametrize("role", ["WT_ROLE=primary\n", ""])            # no role means primary (runner_b's default)
def test_a_primary_refuses_to_start_without_backups_lease_and_pings(tmp_path, role):
    r = run_fetch(tmp_path, REQUIRED + role)
    assert r.returncode == 1 and "RESTIC_PASSWORD (primary)" in r.stderr and "HC_PING_KEY (primary)" in r.stderr
    assert not (tmp_path / "run" / "env").exists()
    r = run_fetch(tmp_path, REQUIRED + role + PRIMARY + "NTFY_SERVER=https://ntfy.example\nGH_TOKEN=g\n")
    assert r.returncode == 0, r.stderr
    env = (tmp_path / "run" / "env").read_text()
    assert "GH_TOKEN=g\n" in env and "RESTIC_REPOSITORY=s3:x\n" in env
    assert "NTFY_SERVER=https://ntfy.example\n" in (tmp_path / "etc" / "paging").read_text()


def test_a_shadow_host_may_run_without_backups(tmp_path):
    r = run_fetch(tmp_path, REQUIRED + "WT_ROLE=shadow\n")
    assert r.returncode == 0, r.stderr


def test_boot_reconcile_starts_only_units_whose_timer_is_enabled():
    text = (BIN / "wt-boot-reconcile").read_text()
    assert "systemctl is-enabled" in text and '!= enabled' in text
    assert "WT_ENV_FILE=" in text and '[[ -r "$env_file" ]]' in text


def test_install_units_installs_helpers_and_static_units_and_records_the_fingerprint():
    text = (BIN / "wt-install-units").read_text()
    for needle in ('"$stage"/deploy/oci/bin/* /usr/local/bin/', '"$stage"/deploy/oci/systemd/* /etc/systemd/system/',
                   "pinned fingerprint", "/etc/wt/installed.sha256", "wt-backup.timer wt-restore-test.timer",
                   "systemctl disable --now", "chrony-wait.service"):
        assert needle in text, needle
    assert text.index("make -s gate") < text.index("install -m")        # never installs with the gate closed


def test_tune_host_brings_an_existing_vm_to_the_first_boot_settings():
    """cloud-init runs once; wt-tune-host applies the same settings to a host that already exists."""
    tune = (ROOT / "deploy/gcp/bin/wt-tune-host").read_text()
    boot = (ROOT / "deploy/gcp/cloud-init.yaml").read_text()
    for setting in ("zram-size = min(ram / 2, 2048)", "SystemMaxUse=500M", "kernelhints} = -1"):
        assert setting in tune and setting in boot, setting
    for pkg in ("gh", "time"):
        assert re.search(rf"^\s+- {pkg}\b", boot, re.M) and pkg in tune
    assert "--check" in tune and "a wt job is running" in tune           # report-only mode; never while a job runs
