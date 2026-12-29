"""Read-only topology acquisition with the real session lifecycle and a synthetic channel."""

import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from localweb.operations import Operations
from localweb.topology_collect import TopologySession, _medium, collect_switch
from verify_http_ssh import interface_status_table

from aruba2930f_backup.hostkeys import sha256_fingerprint
from aruba2930f_backup.models import (
    CollectionFailure,
    Credentials,
    DeviceTarget,
    ErrorCode,
    HostKeyObservation,
)
from aruba2930f_backup.port_control import parse_interface_media
from loopback_server import LoopbackArubaSSHServer

LOCAL = """LLDP Local Device Information
 Chassis Type : mac-address
 Chassis Id : 02 00 00 00 00 01
 System Name : lab-main
 LLDP Port Information
 Port     PortType PortId   PortDesc
 -------- -------- -------- --------
 1        local    1        desk
 1/A1     local    25       floor one
 2/48     local    148      unused
 OOBM     local    4000     OOBM
"""
TABLE = """Transceiver Technical information:
                    Product     Serial           Part
 Port   Type        Number      Number           Number
 ------ ----------- ----------- ---------------- ----------
 1/A1   10GbE-SR    J9150D      TEST-OPTIC       1234-5678
"""
DETAIL = """Transceiver in 1/A1
 Interface Index : 25
 Type : 10GbE-SR
 Model : J9150D
 Connector type : LC
 Wavelength : 850nm
 Transfer distance : 300m (50um), 33m (62.5um),
 Diagnostic support : DOM
 Serial number : TEST-OPTIC
 Status
 TX Power : 0.511mW, -2.91dBm
 RX Power : 0.321mW, -4.93dBm
 Recent alarms:
 Rx power low warning
"""
NEIGHBOR = """Local Port : 1/A1
 ChassisType : mac-address
 ChassisId : 02 00 00 00 00 02
 PortType : local
 PortId : 49
 PortDescr : 49
 SysName : remote
 System Capabilities Enabled : bridge, router
 Remote Management Address
 Type : ipv4
 Address : 192.0.2.2
"""
HEADER = "LLDP Remote Device Information Detail\n"
EMPTY = HEADER + "No neighbors found."
SUMMARY = "show interfaces transceiver"
OPTIC = SUMMARY + " 1/A1 detail"
PEER = "show lldp info remote-device 1/A1"
OWN = "show lldp info local-device"


class LoopbackTopologyTest(unittest.TestCase):
    def test_single_approved_loopback_target(self):
        table = interface_status_table([("1/A1", "uplink", "Up")])
        responses = {
            "show system information": "System Name : lab-main",
            "show interfaces status": "\n".join(table).replace("100/1000T", "SFP+     "),
            OWN: LOCAL,
            SUMMARY: TABLE,
            OPTIC: DETAIL,
            PEER: HEADER + NEIGHBOR,
        }

        class Switch(LoopbackArubaSSHServer):
            def _respond(self, channel, command):
                if command not in responses:
                    return super()._respond(channel, command)
                with self._lock:
                    self.commands.append(command)
                lines = [command, *responses[command].splitlines(), self.prompt]
                channel.sendall("\r\n".join(lines).encode())
                return False

        with tempfile.TemporaryDirectory() as folder, Switch() as switch:
            ops = Operations(Path(folder))
            ops.credentials = Credentials(switch.username, switch.password)
            target = DeviceTarget(switch.ip, switch.port)
            result = collect_switch(ops, target, ops.credentials, Event())
            self.assertEqual(result["ports"][0]["optic"]["type"], "10G-SR")
            self.assertEqual(result["ports"][0]["neighbors"][0]["system_name"], "remote")
            self.assertEqual(len(switch.auth_attempts), 1)
            self.assertCountEqual(
                [c for c in switch.commands if c.startswith("show ")],
                ["show version", "show modules", *responses],
            )


class TopologyCollectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ops = Operations(Path(folder.name))
        self.target = DeviceTarget("192.0.2.1")
        self.credentials = Credentials("observer", "never-return-this")
        self.ops.credentials = self.credentials
        self.cancel = Event()
        self.probe = self.ops.collector.host_key_probe = Mock()
        self.probe.probe.return_value = HostKeyObservation(
            self.target, "ssh-ed25519", sha256_fingerprint(b"first")
        )
        status = interface_status_table(
            [("1", "A/1 Down", "Up"), ("1/A1", "교육동", "Up"), ("2/48-Trk1", "", "Down")],
            terminal_width=True,
        )
        status[3] = status[3].replace("100/1000T", "SFP+     ").replace("1000FDx", "10GFDx ")
        self.answers = {
            "show version": "Aruba 2930F JL255A",
            "show modules": "Chassis: Aruba 2930F JL255A",
            "show system information": "System Name : lab-main",
            "show interfaces status": "\n".join(status),
            OWN: LOCAL,
            SUMMARY: TABLE,
            OPTIC: DETAIL,
            PEER: HEADER + NEIGHBOR,
            "show lldp info remote-device 1": EMPTY,
            "show lldp info remote-device 2/48": EMPTY,
        }
        self.written = []
        self.channel = Mock()
        self.channel.normalize_cmd.side_effect = lambda command: command
        self.channel.write_channel.side_effect = self.written.append
        self.channel.send_command.side_effect = lambda cmd, **_: f"{cmd}\nlab-main#"
        self.builder = self.enterContext(
            patch("aruba2930f_backup.ssh._build_pinned_connection", return_value=self.channel)
        )
        self.enterContext(patch("aruba2930f_backup.ssh._prepare_aruba_login"))
        self.enterContext(
            patch("aruba2930f_backup.ssh._read_verified_exec_prompt", return_value="lab-main#")
        )

        def answer(prompt, **_):
            command = self.written[-1]
            value = self.answers[command]
            if isinstance(value, Exception):
                raise value
            return f"{command}\n{value}\n{prompt}"

        self.enterContext(patch.object(TopologySession, "_read_until_prompt", side_effect=answer))

    def read(self, **kwargs):
        return collect_switch(self.ops, self.target, self.credentials, self.cancel, **kwargs)

    def test_physical_port_mapping_no_neighbor_login_no_change(self):
        device = self.read()
        self.assertEqual(device["chassis_id"], "02 00 00 00 00 01")
        self.assertEqual(device["hostname"], "lab-main")
        self.assertEqual(device["error"], "")
        self.assertEqual(device["ip"], "192.0.2.1")
        copper, uplink, down = device["ports"]
        self.assertEqual((copper["medium"], copper["lldp_status"]), ("copper", "empty"))
        self.assertIsNone(copper["optic"])
        self.assertEqual((uplink["interface"], uplink["port_id"]), ("1/A1", "25"))
        self.assertEqual((uplink["link"], uplink["speed"]), ("Up", "10GFDx"))
        self.assertEqual((down["interface"], down["link"]), ("2/48", "Down"))
        self.assertEqual(uplink["medium"], "fiber")
        self.assertEqual(uplink["lldp_status"], "ok")
        self.assertEqual(uplink["neighbors"][0]["management_addresses"][0], "192.0.2.2")
        optic = uplink["optic"]
        self.assertEqual(
            (optic["type"], optic["model"], optic["serial"]), ("10G-SR", "J9150D", "TEST-OPTIC")
        )
        self.assertEqual((optic["connector"], optic["wavelength"]), ("LC", "850 nm"))
        self.assertEqual(optic["media"], "멀티모드 (MMF)")
        self.assertEqual((optic["tx"], optic["rx"]), ("-2.91 dBm", "-4.93 dBm"))
        serialized = json.dumps(device)
        for sensitive in ("never-return-this", "Recent alarms", "LLDP Remote Device"):
            self.assertNotIn(sensitive, serialized)
        self.assertEqual(set(self.written), set(self.answers))
        self.assertEqual(len(self.written), len(self.answers))
        self.probe.probe.assert_called_once()
        self.builder.assert_called_once()
        self.channel.disconnect.assert_called_once()

    def test_local_identity_rejection_and_multiple_neighbors_are_independent(self):
        self.answers[OWN] = "Invalid input: local-device"
        self.answers[PEER] = HEADER + NEIGHBOR + NEIGHBOR.replace("PortId : 49", "PortId : 50")
        device = self.read()
        self.assertEqual(device["chassis_id"], "")
        self.assertTrue(device["warnings"])
        row = device["ports"][1]
        self.assertEqual(row["port_id"], "")
        self.assertEqual(row["lldp_status"], "multiple")
        self.assertEqual(len(row["neighbors"]), 2)

    def test_wrong_remote_and_wrong_optic_port_cannot_populate_local_row(self):
        self.answers[PEER] = HEADER + NEIGHBOR.replace("1/A1", "1")
        self.answers[OPTIC] = DETAIL.replace("1/A1", "25")
        row = self.read()["ports"][1]
        self.assertEqual(row["neighbors"], [])
        self.assertEqual(row["lldp_status"], "error")
        self.assertTrue(row["optic_error"])
        self.assertFalse((row["optic"] or {}).get("tx"))

    def test_summary_available_when_detail_cli_rejected_without_fabricated_readings(self):
        self.answers[OPTIC] = "Invalid input: detail"
        row = self.read()["ports"][1]
        self.assertEqual(row["optic"]["model"], "J9150D")
        self.assertEqual(row["optic"]["tx"], "")
        self.assertTrue(row["optic_error"])

    def test_supported_media_multiple_values_without_deducing_the_installed_fiber(self):
        self.answers[SUMMARY] = TABLE.replace("10GbE-SR", "1000LX")
        self.answers[OPTIC] = (
            DETAIL.replace("10GbE-SR", "1000LX")
            .replace("300m (50um), 33m (62.5um)", "10000m (SM), 550m (50um)")
            .replace("850nm", "Channel #0: 1310nm, #1:0nm, #2:0nm")
        )
        optic = self.read()["ports"][1]["optic"]
        self.assertEqual(optic["type"], "1G-LX")
        self.assertEqual(optic["wavelength"], "1310 nm")
        self.assertEqual(optic["media"], "멀티모드 (MMF) / 싱글모드 (SMF)")
        self.assertNotIn("installed", optic)

    def test_no_automatic_fiber_for_direct_attach_or_rj45_module(self):
        for kind, expected in (("10G-DAC", "dac"), ("1000T", "copper")):
            with self.subTest(kind=kind):
                self.answers[SUMMARY] = TABLE.replace("10GbE-SR", kind)
                self.answers[OPTIC] = f"Transceiver in 1/A1\nType : {kind}"
                row = self.read()["ports"][1]
                self.assertEqual(row["medium"], expected)
                self.assertEqual(row["optic"]["media"], "")

    def test_swap_between_inventory_and_detail_is_not_joined(self):
        self.answers[OPTIC] = DETAIL.replace("TEST-OPTIC", "TEST-REPLACEMENT")
        row = self.read()["ports"][1]
        self.assertIsNone(row["optic"])
        self.assertTrue(row["optic_error"])

    def test_an_empty_model_column_does_not_shift_serial_or_part_number(self):
        self.answers[SUMMARY] = TABLE.replace("J9150D", "      ")
        self.answers[OPTIC] = "Invalid input: detail"
        optic = self.read()["ports"][1]["optic"]
        self.assertEqual(("", "TEST-OPTIC"), (optic["model"], optic["serial"]))

    def test_absent_or_changed_module_on_detail_marks_inventory_as_stale(self):
        for output in (
            "No Transceiver found on interface 1/A1",
            "Transceiver in 1/A1\nType : 10G-LR",
        ):
            with self.subTest(output=output):
                self.answers[OPTIC] = output
                row = self.read()["ports"][1]
                self.assertIsNone(row["optic"])
                self.assertTrue(row["optic_error"])

    def test_match_physical_types_without_substrings_or_cage_inferences(self):
        for value, expected in {
            "1000SX": "fiber",
            "10GBASE-LR": "fiber",
            "10GbE-SR": "fiber",
            "10/100TX": "copper",
            "Copper": "copper",
            "Other": "unknown",
            "SFP+": "unknown",
            "": "unknown",
        }.items():
            with self.subTest(value=value):
                self.assertEqual(_medium(value, None), expected)

    def test_ignore_module_rows_outside_physical_scope_and_reject_injected_port(self):
        self.answers[SUMMARY] += " 31 1000SX J4858C SERIAL\n 1;exit SFP+ LINE\n"
        self.read()
        self.assertEqual(set(self.written), set(self.answers))
        for port in ("1;exit", "1\nshow running-config", "1,2", "all", "1-4", "0"):
            with self.assertRaises(ValueError):
                TopologySession.read_topology(Mock(), "detail", self.cancel, port=port)

    def test_missing_inventory_never_turns_a_cage_into_copper(self):
        self.answers[SUMMARY] = "Invalid input: transceiver"
        row = self.read()["ports"][1]
        self.assertEqual(row["medium"], "unknown")
        self.assertIsNone(row["optic"])
        self.assertEqual(row["lldp_status"], "ok")
        self.assertNotIn(OPTIC, self.written)

    def test_duplicate_status_rows_cannot_choose_between_media(self):
        lines = interface_status_table([("1", "", "Up"), ("1", "", "Down")])
        lines[-1] = lines[-1].replace("100/1000T", "SFP+     ")
        self.assertEqual(parse_interface_media("\n".join(lines))["1"], ("확인 불가", "", ""))

    def test_status_parse_failure_stops_without_using_untrusted_ports(self):
        self.answers["show interfaces status"] = "1;show running-config"
        with self.assertRaises(CollectionFailure):
            self.read()
        self.assertNotIn("show running-config", self.written)
        self.channel.disconnect.assert_called_once()

    def test_changed_pin_prevents_second_login(self):
        self.read()
        self.probe.probe.return_value = HostKeyObservation(
            self.target, "ssh-ed25519", sha256_fingerprint(b"replacement")
        )
        with self.assertRaises(CollectionFailure):
            self.read()
        self.builder.assert_called_once()

    def test_transport_failure_ends_session(self):
        self.answers[PEER] = CollectionFailure(ErrorCode.COMMAND_TIMEOUT, "중단")
        with self.assertRaises(CollectionFailure) as raised:
            self.read()
        self.assertEqual(raised.exception.code, ErrorCode.COMMAND_TIMEOUT)
        self.assertEqual(self.written[-1], PEER)
        self.channel.disconnect.assert_called_once()

    def test_cancellation_stops_before_the_next_port(self):
        def stop_after_first(*_):
            if "show lldp info remote-device 1" in self.written:
                self.cancel.set()

        with self.assertRaises(CollectionFailure) as raised:
            self.read(on_progress=stop_after_first)
        self.assertEqual(raised.exception.code, ErrorCode.CANCELLED)
        self.assertNotIn(PEER, self.written)
        self.channel.disconnect.assert_called_once()
