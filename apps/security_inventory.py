"""Validate imported Nmap inventory and classify open ports on lab networks."""

from ipaddress import IPv4Address, IPv4Network
from xml.etree import ElementTree

MAX_REPORT_BYTES = 1024 * 1024
EXPECTED = {
    1883: {"mqtt", "mosquitto"},
    8883: {"mqtt", "mqtts", "ssl/mqtt"},
    5020: {"http", "modbus", "modbus-tcp"},
    8081: {"http", "blackice-icecap"},
}


def allowed_subnet(value, configured):
    subnet = IPv4Network(value)
    candidates = [IPv4Network(item.strip()) for item in configured.split(",") if item.strip()]
    if not subnet.is_private or subnet.num_addresses > 256 or subnet not in candidates:
        raise ValueError("Subnet must match a configured lab IPv4 network of at most 256 addresses")
    return subnet


def classify(port, protocol, service):
    return protocol == "tcp" and service.lower() in EXPECTED.get(port, ())


def host_address(host, subnet):
    address = host.find("address[@addrtype='ipv4']")
    if address is None:
        return None
    ip = IPv4Address(address.attrib["addr"])
    if ip not in subnet:
        raise ValueError("Report contains an address outside the lab subnet")
    return str(ip)


def parse_report(report, subnet):
    if len(report) > MAX_REPORT_BYTES or b"<!ENTITY" in report.upper():
        raise ValueError("Invalid or oversized XML report")
    try:
        root = ElementTree.fromstring(report.decode("utf-8"))
    except (ElementTree.ParseError, UnicodeDecodeError) as error:
        raise ValueError("Malformed report XML") from error
    if root.tag != "nmaprun" or root.get("scanner") != "nmap":
        raise ValueError("Report must be an Nmap XML export")
    rows = {}
    for host in root.findall("host"):
        address = host_address(host, subnet)
        if address is None:
            continue
        for number, protocol, service, expected, severity in open_ports(host):
            rows[address, number, protocol] = (address, number, protocol, service, expected, severity)
    return list(rows.values())


def open_ports(host):
    for port in host.findall("./ports/port"):
        if port.find("state[@state='open']") is None:
            continue
        number = int(port.attrib["portid"])
        protocol = port.attrib["protocol"]
        if not 1 <= number <= 65535 or protocol not in {"tcp", "udp"}:
            raise ValueError("Invalid network port")
        service_tag = port.find("service")
        service = service_tag.get("name", "unknown") if service_tag is not None else "unknown"
        expected = classify(number, protocol, service)
        yield number, protocol, service[:100], expected, ("INFO" if expected else "WARNING")
