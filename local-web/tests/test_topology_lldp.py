"""Synthetic LLDP bulk output with normal, sparse and damaged replies."""

import unittest

from localweb.topology_lldp import parse_lldp_batch, parse_lldp_counts

from aruba2930f_backup.poe_power import parse_lldp_neighbors

HEADER = "LLDP Remote Device Information Detail\n"
PORTS = ("1", "2", "1/A1", "2/48")
TABLE = """LLDP Remote Devices Information

 LocalPort | ChassisId                PortId PortDescr SysName
 --------- + ------------------------ ------ --------- -------------
"""
SWITCH = """Local Port : 2/48
 ChassisType : mac-address
 ChassisId : 02 00 00 00 00 90
 PortType : local
 PortId : 1
 SysName : edge
 Remote Management Address
 Type : ipv4
 Address : 192.0.2.90
"""
AP = """ Local Port :1
 ChassisId : 02 00 00 00 00 91
 PortId : eth0
 System Descr : ArubaOS (MODEL:535)
 System Capabilities Enabled : bridge, wlanAccessPoint
"""


class BulkDetailTests(unittest.TestCase):
    def test_sparse_ports_use_only_local_port_and_keep_complete_neighbor_info(self):
        result = parse_lldp_batch(HEADER + SWITCH + AP, iter(PORTS))
        self.assertEqual(
            result,
            {
                "2/48": parse_lldp_neighbors(HEADER + SWITCH, "2/48"),
                "1": parse_lldp_neighbors(HEADER + AP, "1"),
            },
        )

    def test_repeated_headers_and_interleaved_neighbors(self):
        other = AP.replace("91", "92").replace("eth0", "eth1")
        output = (HEADER + AP + HEADER + SWITCH + HEADER + other).replace("\n", "\r\n")
        result = parse_lldp_batch(output, PORTS)
        self.assertEqual([n.port_id for n in result["1"]], ["eth0", "eth1"])
        self.assertEqual(result["2/48"][0].management_addresses, ("192.0.2.90",))

    def test_trunk_suffix_does_not_become_a_port_or_change_the_remote_id(self):
        output = HEADER + SWITCH.replace("2/48", "1/A1-Trk3").replace(
            "PortId : 1", "PortId : 1-Trk2"
        )
        result = parse_lldp_batch(output, PORTS)
        self.assertEqual(set(result), {"1/A1"})
        self.assertEqual(result["1/A1"][0].port_id, "1-Trk2")

    def test_known_bad_block_requires_retry_only_for_that_port(self):
        for damage in (
            "Local Port : 1\n",
            AP.replace("PortId : eth0", "PortId :"),
            AP + "Remote Management Address\nType : ipv4\n",
            AP + "ChassisId : duplicate\n",
            AP + "incomplete text\n",
        ):
            with self.subTest(damage=damage):
                result = parse_lldp_batch(HEADER + damage + SWITCH, PORTS)
                self.assertIsNone(result["1"])
                self.assertEqual(result["2/48"][0].system_name, "edge")
                self.assertNotIn("2", result)

    def test_bad_second_neighbor_invalidates_the_entire_port(self):
        result = parse_lldp_batch(HEADER + AP + SWITCH + "Local Port : 1\nChassisId : lost", PORTS)
        self.assertIsNone(result["1"])
        self.assertEqual(len(result["2/48"]), 1)

    def test_header_alone_is_ambiguous_but_explicit_global_empty_is_conclusive(self):
        self.assertEqual(parse_lldp_batch(HEADER, PORTS), {})
        self.assertEqual(
            parse_lldp_batch(HEADER + "No LLDP neighbors found.", PORTS),
            dict.fromkeys(PORTS, ()),
        )

    def test_unbound_or_contradictory_output_needs_a_fresh_read(self):
        for bad in (
            "",
            TABLE,
            SWITCH,
            "No neighbors found.",
            "Invalid input\n" + HEADER + AP,
            HEADER + "No neighbors found.\n" + AP,
            HEADER + "PortId : 1\n" + SWITCH,
            HEADER + SWITCH.replace("2/48", "999"),
            HEADER + SWITCH.replace("2/48", "1;exit"),
        ):
            with self.subTest(output=bad):
                self.assertIsNone(parse_lldp_batch(bad, PORTS))


class BulkCountTests(unittest.TestCase):
    def test_count_local_rows_including_trunks_and_repeated_ports(self):
        summary = (
            TABLE
            + """ 1         | 02 00 00 00 00 91         eth0   LAN       lab-ap
 2/48-Trk1 | 02 00 00 00 00 90         1      1         edge
 1         | 02 00 00 00 00 92         eth0
"""
        )
        self.assertEqual(parse_lldp_counts(summary, PORTS), {"1": 2, "2": 0, "1/A1": 0, "2/48": 1})

    def test_recognized_empty_table(self):
        for summary in (
            TABLE,
            TABLE + "No remote devices found.",
            "LLDP Remote Devices Information\nNo neighbors found.",
        ):
            with self.subTest(summary=summary):
                self.assertEqual(parse_lldp_counts(summary, PORTS), dict.fromkeys(PORTS, 0))

    def test_bad_summary_is_never_interpreted_as_absent_neighbors(self):
        for bad in (
            "",
            HEADER + SWITCH,
            "LLDP Remote Devices Information",
            TABLE.split("------")[0],
            TABLE + "1 |\n",
            TABLE + "Invalid input",
            TABLE + "1 | 020000-000091 eth0\nbroken row",
            TABLE + "1 | 020000-000091 eth0\nNo neighbors found.",
            TABLE + "1/36 | 020000-000090 48",
            TABLE + "1-Trk1;exit | 020000-000090 48",
        ):
            with self.subTest(output=bad):
                self.assertIsNone(parse_lldp_counts(bad, PORTS))

    def test_oobm_management_port_is_ignored_in_counts_and_batch_detail(self):
        summary = (
            TABLE
            + " 2/48-Trk1 | 02 00 00 00 00 90         1      1         edge\n"
            + " OOBM      | 02 00 00 00 00 99         mgmt   OOBM      mgmt-sw\n"
        )
        self.assertEqual(parse_lldp_counts(summary, PORTS), {"1": 0, "2": 0, "1/A1": 0, "2/48": 1})
        oobm_block = SWITCH.replace("2/48", "OOBM").replace("000090", "000099")
        batch = parse_lldp_batch(HEADER + oobm_block + SWITCH, PORTS)
        self.assertEqual(list(batch), ["2/48"])
        self.assertEqual(len(batch["2/48"]), 1)

    def test_multiline_system_descr_without_colons_or_with_urls_parses_in_batch(self):
        cisco_switch = SWITCH.replace(
            " SysName : edge\n",
            " SysName : cisco-core\n"
            " System Descr : Cisco IOS Software, C2960X Software\n"
            "                Technical Support: http://www.cisco.com/techsupport\n"
            "                Copyright (c) 1986-2023 by Cisco Systems, Inc.\n"
            "                Compiled Mon 15-May-23 12:00\n",
        )
        batch = parse_lldp_batch(HEADER + cisco_switch, PORTS)
        self.assertIsNotNone(batch)
        self.assertEqual(len(batch["2/48"]), 1)
        self.assertIn("Cisco Systems", batch["2/48"][0].system_description)
        self.assertIn("http://www.cisco.com/techsupport", batch["2/48"][0].system_description)
