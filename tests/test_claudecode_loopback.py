"""Check the live Claude Code catalog publish without starting a container."""

import re
import unittest
from pathlib import Path

import yaml


COMPOSE = Path(__file__).resolve().parents[1] / "services" / "claudecode" / "compose.yml"


def is_loopback_publish(port: object) -> bool:
    """Require an explicit loopback host IP for every Compose port entry."""
    if isinstance(port, dict):
        return port.get("host_ip") in ("127.0.0.1", "::1")
    if not isinstance(port, (str, int)):
        return False
    # A Compose variable can contain a colon in its default or error message.
    fields = re.sub(r"\$\{[^}]+\}", "PORT", str(port)).split(":")
    return len(fields) >= 3 and fields[0] == "127.0.0.1"


class ClaudeCodeLoopbackContract(unittest.TestCase):
    def test_live_catalog_publish_is_loopback(self):
        services = yaml.safe_load(COMPOSE.read_text())["services"]
        ports = services["claudecode"]["ports"]
        self.assertTrue(ports, "Claude Code must declare its publish")
        for port in ports:
            with self.subTest(port=port):
                self.assertTrue(is_loopback_publish(port), f"unsafe publish: {port}")

    def test_implicit_and_all_interface_publishes_fail(self):
        for port in ("9999", 9999, "9999:80", "0.0.0.0:9999:80", "[::]:9999:80"):
            with self.subTest(port=port):
                self.assertFalse(is_loopback_publish(port))
        self.assertTrue(is_loopback_publish("127.0.0.1:9999:80"))
        self.assertFalse(is_loopback_publish({"target": 80, "published": 9999}))
        self.assertTrue(is_loopback_publish({"target": 80, "published": 9999, "host_ip": "127.0.0.1"}))


if __name__ == "__main__":
    unittest.main()
