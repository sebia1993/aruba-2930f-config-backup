"""Exercise the normal 52-port topology path over a loopback SSH channel."""

import tempfile
import unittest
from pathlib import Path
from threading import Event

from localweb.operations import Operations
from localweb.topology_collect import collect_switch
from test_topology_collect import DETAIL, HEADER, LOCAL, NEIGHBOR, TABLE
from verify_http_ssh import interface_status_table

from aruba2930f_backup.models import Credentials, DeviceTarget
from loopback_server import LoopbackArubaSSHServer


class BatchTopologySSHTest(unittest.TestCase):
    def test_single_login_two_detail_commands_for_52_ports_and_four_optics(self):
        ports = range(1, 53)
        uplinks = range(49, 53)
        status = interface_status_table([(str(p), "", "Up") for p in ports])
        for p in uplinks:
            status[p + 1] = (
                status[p + 1].replace("100/1000T", "SFP+     ").replace("1000FDx", "10GFDx ")
            )
        header, row = TABLE.rstrip().rsplit("\n", 1)

        def optic(text, port):
            return text.replace("1/A1", f"{port:<4}").replace("TEST-OPTIC", f"TEST-SR-{port}")

        responses = {
            "show version": "Aruba JL254A 2930F-48G-4SFP+ Switch",
            "show modules": "Chassis: Aruba 2930F-48G-4SFP+ JL254A",
            "show system information": "System Name : lab-main",
            "show interfaces status": "\n".join(status),
            "show lldp info local-device": LOCAL.split(" 1        local")[0]
            + "\n".join(f" {p:<8} local    {p}" for p in ports),
            "show interfaces transceiver": header
            + "\n"
            + "\n".join(optic(row, p) for p in uplinks),
            "show interfaces transceiver detail": "\n".join(
                optic(DETAIL, p) for p in reversed(uplinks)
            ),
            "show lldp info remote-device": (
                "LLDP Remote Devices Information\n"
                " LocalPort | ChassisId         PortId PortDescr SysName\n"
                " --------- + ----------------- ------ --------- -------\n"
                " 52        | 02 00 00 00 00 02 49     49        remote"
            ),
            "show lldp info remote-device 1-52": HEADER + NEIGHBOR.replace("1/A1", "52"),
        }

        class Switch(LoopbackArubaSSHServer):
            def _respond(self, channel, command):
                if command not in responses:
                    return super()._respond(channel, command)
                with self._lock:
                    self.commands.append(command)
                channel.sendall(
                    "\r\n".join([command, *responses[command].splitlines(), self.prompt]).encode()
                )
                return False

        with tempfile.TemporaryDirectory() as folder, Switch() as switch:
            ops = Operations(Path(folder))
            ops.credentials = Credentials(switch.username, switch.password)
            device = collect_switch(
                ops, DeviceTarget(switch.ip, switch.port), ops.credentials, Event()
            )
            self.assertEqual(len(switch.auth_attempts), 1)
            self.assertCountEqual(
                [cmd for cmd in switch.commands if cmd.startswith("show ")], responses
            )

        rows = {row["interface"]: row for row in device["ports"]}
        self.assertEqual(set(rows), {str(p) for p in ports})
        self.assertEqual(
            {p: r["optic"]["serial"] for p, r in rows.items() if r["optic"]},
            {str(p): f"TEST-SR-{p}" for p in uplinks},
        )
        self.assertEqual(rows["52"]["optic"]["rx"], "-4.93 dBm")
        self.assertEqual(rows["52"]["neighbors"][0]["port_id"], "49")
        self.assertTrue(all(rows[str(p)]["lldp_status"] == "empty" for p in range(1, 52)))
