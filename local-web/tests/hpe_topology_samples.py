"""Synthetic CLI inputs, never a hardware capture or a switch configuration.

Column names and field layouts follow the HPE Aruba Networking 2930 M/F
Management and Configuration Guide, AOS-S 16.11, pp. 225-227 and 459-463.
The endpoints, links and readings below are test data.
"""

# Type, product, wavelength field and reported transfer media. The LX input
# deliberately reports only SM so a catalog cannot be mistaken for an observation.
_MODULES = (
    ("10GbE-SR", "J9150D", "850nm", "300m (50um), 33m (62.5um),"),
    ("10GbE-LR", "J9151E", "Channel #0: 1310nm, #1:0nm, #2:0nm, #3:0nm", "10000m (SM)"),
    ("1000LX", "J4859D", "1310nm", "10000m (SM)"),
    ("1000SX", "J4858C", "850nm", "550m (50um), 275m (62.5um),"),
)


def capture(n: int) -> str:
    """Return one nine-command transcript for the SW1 / SW2 parallel uplink pair."""
    if n not in (1, 2):
        raise ValueError("Choose SW1 or SW2")
    other = 3 - n
    access, peer_access = (48, 24) if n == 1 else (24, 48)
    model = "JL254A" if n == 1 else "JL253A"
    chassis = f"Aruba 2930F-{access}G-4SFP+ Switch {model}"
    peer_mac = f"02 00 00 00 00 {other:02x}"
    status = [
        "Port     Name       Status  Config-mode   Speed    Type       Tagged Untagged",
        "-------- ---------- ------- ------------- -------- ---------- ------ --------",
    ]
    local = [
        "LLDP Local Device Information",
        " Chassis Type : mac-address",
        f" Chassis Id : 02 00 00 00 00 {n:02x}",
        f" System Name : SW{n}",
        " LLDP Port Information",
        " Port  | PortType  PortId   PortDesc",
        " ----- + --------- -------- --------",
    ]
    for p in range(1, access + 5):
        local.append(f" {p:<5} | local     {p:<8} {p}")
        kind = _MODULES[p - access - 1][0] if p > access else "100/1000T"
        speed = "10GFDx" if kind.startswith("10G") else "1000FDx"
        link = "Up" if p > access else "Down"
        status.append(f"{p:<8} {'':10} {link:<7} {'Auto':13} {speed:<8} {kind:<10} No     1")

    inventory = [
        "Transceiver Technical information:",
        "                    Product      Serial             Part",
        " Port   Type        Number       Number             Number",
        " ------ ----------- ------------ ------------------ ----------",
    ]
    details = []
    neighbors = [
        "LLDP Remote Devices Information",
        " LocalPort | ChassisId         PortId PortDescr SysName",
        " --------- + ----------------- ------ --------- --------",
    ]
    advertised = ["LLDP Remote Device Information Detail"]
    for i, (kind, sku, wavelength, distance) in enumerate(_MODULES, 1):
        port, peer = access + i, peer_access + i
        serial = f"LAB-{n}-{port}"
        inventory.append(f" {port:<6} {kind:<11} {sku:<12} {serial:<18} 0000-00{i:02}")
        details.extend(
            [
                f"Transceiver in {port}",
                f" Interface Index : {port}",
                f" Type : {kind}",
                f" Model : {sku}",
                " Connector type : LC",
                f" Wavelength : {wavelength}",
                f" Transfer distance : {distance}",
                " Diagnostic support : DOM",
                f" Serial number : {serial}",
                " Status",
                " TX Power : 1.259mW, 1dBm" if port == 26 else " TX Power : 0.501mW, -3dBm",
            ]
        )
        # A real numeric zero and an unavailable reading on opposite ends of LR.
        if port != 26:
            details.append(" RX Power : 1mW, 0dBm" if port == 50 else " RX Power : 0.316mW, -5dBm")
        neighbors.append(f" {port:<9} | {peer_mac} {peer:<6} {peer:<9} SW{other}")
        advertised.extend(
            [
                f" Local Port : {port}",
                " ChassisType : mac-address",
                f" ChassisId : {peer_mac}",
                " PortType : local",
                f" PortId : {peer}",
                f" SysName : SW{other}",
                f" System Descr : Aruba 2930F-{peer_access}G-4SFP+ Switch",
                f" PortDescr : {peer}",
                " System Capabilities Supported : bridge, router",
                " System Capabilities Enabled : bridge",
                " Remote Management Address",
                " Type : ipv4",
                f" Address : 192.0.2.{other}",
            ]
        )

    results = {
        "show version": [chassis, "Software revision : WC.16.11.0001"],
        "show modules": [f"Chassis: {chassis}"],
        "show system information": [f"System Name : SW{n}"],
        "show interfaces status": status,
        "show lldp info local-device": local,
        "show interfaces transceiver": inventory,
        "show interfaces transceiver detail": details,
        "show lldp info remote-device": neighbors,
        f"show lldp info remote-device 1-{access + 4}": advertised,
    }
    lines = []
    for command, rows in results.items():
        lines.append(f"SW{n}# {command}")
        lines.extend(rows)
    return "\n".join([*lines, f"SW{n}#", ""])
