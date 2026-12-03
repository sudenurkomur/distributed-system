from unittest import TestCase

from apps.security_inventory import allowed_subnet, parse_report


class InventoryTests(TestCase):
    def setUp(self):
        self.subnet = allowed_subnet("172.20.0.0/24", "172.20.0.0/24,172.21.0.0/24")
        self.report = b"""<?xml version="1.0"?>
        <!DOCTYPE nmaprun>
        <nmaprun scanner="nmap"><host>
          <address addr="172.20.0.2" addrtype="ipv4"/>
          <ports>
            <port protocol="tcp" portid="1883"><state state="open"/><service name="mqtt"/></port>
            <port protocol="tcp" portid="5432"><state state="open"/><service name="postgresql"/></port>
            <port protocol="tcp" portid="80"><state state="closed"/></port>
          </ports>
        </host></nmaprun>"""

    def test_expected_and_unexpected_services(self):
        rows = parse_report(self.report, self.subnet)
        self.assertEqual(rows[0], ("172.20.0.2", 1883, "tcp", "mqtt", True, "INFO"))
        self.assertEqual(rows[1], ("172.20.0.2", 5432, "tcp", "postgresql", False, "WARNING"))
        self.assertEqual(len(rows), 2)

    def test_rejects_malformed_or_external_reports(self):
        for sample in [b"<malformed", b'<nmaprun/>',
                       self.report.replace(b"172.20.0.2", b"8.8.8.8"),
                       self.report.replace(b"<!DOCTYPE nmaprun>", b"<!DOCTYPE nmaprun [<!ENTITY test 'a'>]>")]:
            with self.subTest(sample=sample[:45]), self.assertRaises(ValueError):
                parse_report(sample, self.subnet)

    def test_target_must_match_configured_network(self):
        with self.assertRaises(ValueError):
            allowed_subnet("172.20.0.0/16", "172.20.0.0/24")
