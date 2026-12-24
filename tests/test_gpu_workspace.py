"""Static contracts for the GPU workspace; no image, Docker or GPU is used."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_claudecode_loopback import is_loopback_publish  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "services" / "gpu-workspace"
BUILD = MODULE / "build"
ENTRYPOINT = BUILD / "entrypoint.sh"


def sshd_options() -> dict[str, list[str]]:
    options: dict[str, list[str]] = {}
    for line in (BUILD / "sshd_config").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition(" ")
            options.setdefault(key.lower(), []).append(value.strip())
    return options


class GpuWorkspaceCatalogContract(unittest.TestCase):
    def setUp(self):
        self.manifest = yaml.safe_load((MODULE / "service.yaml").read_text())
        self.compose = yaml.safe_load((MODULE / "compose.yml").read_text())["services"]["gpu-workspace"]

    def test_every_publish_is_loopback(self):
        self.assertEqual(len(self.compose["ports"]), 2)
        for port in self.compose["ports"]:
            with self.subTest(port=port):
                self.assertTrue(is_loopback_publish(port), f"unsafe publish: {port}")

    def test_manifest_ports_match_compose(self):
        published = [
            (int(re.search(r":-(\d+)\}", p).group(1)), int(p.rsplit(":", 1)[1])) for p in self.compose["ports"]
        ]
        declared = [(p["host"], p["container"]) for p in self.manifest["ports"]]
        self.assertEqual(published, declared)
        self.assertEqual(declared, [(8221, 8888), (8222, 2222)])
        self.assertEqual(self.manifest["health_check"]["port"], 8221)
        self.assertIn(f"localhost:8888{self.manifest['health_check']['endpoint']}'", self.compose["healthcheck"]["test"][-1])

    def test_no_other_catalog_module_claims_the_ports(self):
        mine = {p["host"] for p in self.manifest["ports"]}
        for path in sorted((ROOT / "services").glob("*/service.yaml")):
            if path.parent == MODULE:
                continue
            for port in yaml.safe_load(path.read_text()).get("ports", []) or []:
                self.assertNotIn(port.get("host"), mine, f"Catalog collision: {path.parent.name}")

    def test_container_is_unprivileged(self):
        dockerfile = (BUILD / "Dockerfile").read_text()
        users = re.findall(r"(?m)^USER\s+(\S+)", dockerfile)
        self.assertEqual(users[-1], "workspace")
        self.assertNotIn("sudo", dockerfile)
        self.assertNotIn("user", self.compose, "compose must not override the image user")
        self.assertIs(self.compose["read_only"], True)
        self.assertEqual(self.compose["cap_drop"], ["ALL"])
        self.assertIn("no-new-privileges:true", self.compose["security_opt"])
        self.assertNotIn("privileged", self.compose)

    def test_one_data_volume_and_gpu(self):
        self.assertEqual(self.compose["volumes"], ["workspace:/workspace"])
        self.assertEqual(self.manifest["volumes"][0]["container"], "/workspace")
        devices = self.compose["deploy"]["resources"]["reservations"]["devices"]
        self.assertEqual(devices[0]["driver"], "nvidia")
        self.assertIs(self.manifest["requires"]["gpu"], True)

    def test_jupyter_token_is_required_and_minted(self):
        token = next(c for c in self.manifest["config"] if c["name"] == "JUPYTER_TOKEN")
        self.assertEqual(token.get("generate"), "secret")
        self.assertIn("JUPYTER_TOKEN=${JUPYTER_TOKEN:?", " ".join(self.compose["environment"]))

    def test_registry_and_readme_list_the_module(self):
        names = [s["name"] for s in yaml.safe_load((ROOT / "registry.yaml").read_text())["services"]]
        self.assertEqual(names.count("gpu-workspace"), 1)
        self.assertIn("[gpu-workspace](services/gpu-workspace/)", (ROOT / "README.md").read_text())


class GpuWorkspaceSshdContract(unittest.TestCase):
    def test_key_only_no_root(self):
        opts = sshd_options()
        expected = {
            "pubkeyauthentication": "yes",
            "passwordauthentication": "no",
            "kbdinteractiveauthentication": "no",
            "permitemptypasswords": "no",
            "authenticationmethods": "publickey",
            "permitrootlogin": "no",
            "allowusers": "workspace",
            "gatewayports": "no",
            "permituserenvironment": "no",
            "authorizedkeysfile": "/run/workspace/authorized_keys",
        }
        for key, value in expected.items():
            with self.subTest(option=key):
                self.assertEqual(opts.get(key), [value])

    def test_authorized_keys_are_not_read_from_the_volume(self):
        self.assertFalse(sshd_options()["authorizedkeysfile"][0].startswith("/workspace"))


@unittest.skipUnless(shutil.which("bash") and shutil.which("ssh-keygen"), "needs bash and ssh-keygen")
class GpuWorkspaceAuthorizedKeys(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        keys = []
        for name in ("a", "b"):
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"user-{name}", "-f", str(self.tmp / name)],
                check=True,
            )
            keys.append((self.tmp / f"{name}.pub").read_text().strip())
        self.keys = keys

    def write(self, value: str) -> subprocess.CompletedProcess:
        dest = self.tmp / "authorized_keys"
        return subprocess.run(
            ["bash", "-c", 'source "$1" && write_authorized_keys "$2"', "bash", str(ENTRYPOINT), str(dest)],
            env={**os.environ, "SSH_AUTHORIZED_KEYS": value},
            capture_output=True,
            text=True,
        )

    def test_writes_each_key_with_private_mode(self):
        result = self.write(f"{self.keys[0]}\r\n\n# laptop\n{self.keys[1]}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "2")
        dest = self.tmp / "authorized_keys"
        self.assertEqual(dest.read_text().splitlines(), self.keys)
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)

    def test_empty_config_writes_no_keys(self):
        result = self.write("")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "0")
        self.assertEqual((self.tmp / "authorized_keys").read_text(), "")

    def test_rejects_options_and_garbage_without_writing(self):
        bad = [
            f'command="/bin/sh" {self.keys[0]}',
            f'from="10.0.0.0/8" {self.keys[0]}',
            "ssh-ed25519 notbase64!",
            "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGFiYw==",
            self.keys[0].replace("ssh-ed25519", "ssh-dss"),
        ]
        for line in bad:
            with self.subTest(line=line[:40]):
                result = self.write(f"{self.keys[1]}\n{line}")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.tmp / "authorized_keys").exists())
                self.assertEqual(list(self.tmp.glob("authorized_keys.*")), [])


if __name__ == "__main__":
    unittest.main()
