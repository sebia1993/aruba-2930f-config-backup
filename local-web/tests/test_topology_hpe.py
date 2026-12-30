"""Check HPE AOS-S formats against the collector without a real network."""

import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from hpe_topology_samples import capture
from localweb.topology_collect import (
    _bulk_optics,
    _detail,
    _medium,
    _optic,
    _read_optic,
    collect_switch,
)
from localweb.topology_export import _export
from localweb.topology_graph import build_graph
from openpyxl import load_workbook
from replay_topology import Replay
from test_topology_graph import iface, neighbor, switch

from aruba2930f_backup.models import DeviceTarget


def sample(n):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "switch.txt"
        path.write_text(capture(n), encoding="utf-8")
        session = Replay(path)
        device = collect_switch(session, DeviceTarget(f"192.0.2.{n}"), session.credentials, Event())
        assert not session.missing
        return device


def reported(**fields):
    device = switch(1, iface("49", neighbor(2, "25"), optic=fields))
    return build_graph([device])["edges"][0]


class HpeReferenceTests(unittest.TestCase):
    def test_parallel_links_from_two_independent_transcripts(self):
        # Browser tests also reuse sample() while their loopback server accepts connections.
        with patch("socket.socket", side_effect=AssertionError("unexpected network access")):
            devices = [sample(1), sample(2)]
        self.assertEqual([len(d["ports"]) for d in devices], [52, 28])
        for d in devices:
            self.assertEqual(d["detail_retries"], {"lldp": 0, "optic": 0})
            self.assertFalse(d["warnings"])
        graph = build_graph(devices)
        self.assertFalse(graph["issues"])
        self.assertEqual(len(graph["edges"]), 4)
        for i, (sku, standard, wavelength, media) in enumerate(
            (
                ("J9150D", "10G-SR", 850, "MMF"),
                ("J9151E", "10G-LR", 1310, "SMF"),
                ("J4859D", "1G-LX", 1310, "SMF"),
                ("J4858C", "1G-SX", 850, "MMF"),
            )
        ):
            edge = graph["edges"][i]
            self.assertEqual((edge["state"], edge["label"]), ("both", standard))
            self.assertFalse(edge["findings"])
            for side, port in (("a", 49 + i), ("b", 25 + i)):
                end = edge[side]
                self.assertEqual(end["port"], str(port))
                self.assertEqual(end["optic"]["model"], sku)
                self.assertEqual(end["optic"]["wavelength"], f"{wavelength} nm")
                self.assertIn(media, end["hpe_spec"])
        lx = graph["edges"][2]["a"]
        self.assertEqual(lx["optic"]["media"], "싱글모드 (SMF)")
        self.assertIn("조건부 MMF", lx["hpe_spec"])

    def test_excel_keeps_nominal_values_separate_from_zero_and_missing_readings(self):
        graph = build_graph([sample(1), sample(2)])
        graph["observedAt"] = "2026-12-30T01:00:00Z"
        book = load_workbook(BytesIO(_export(graph, graph["edges"])))
        self.addCleanup(book.close)
        sheet = book["포트"]
        records = list(sheet.values)
        self.assertEqual(sheet.auto_filter.ref, "A1:T9")
        rows = [dict(zip(records[0], r, strict=True)) for r in records[1:]]
        ports = {r["포트"]: r for r in rows}
        self.assertEqual(ports["50"]["수신 RX"], 0)
        self.assertEqual(ports["26"]["수신 RX"], "미확인")
        self.assertEqual(ports["51"]["지원 매체"], "싱글모드 (SMF)")
        self.assertIn("조건부 MMF", ports["51"]["HPE 모델 사양"])

    def test_sku_only_is_never_a_reading_or_a_peer(self):
        end = reported(model="j9150d")
        self.assertIn("10G-SR", end["a"]["hpe_spec"])
        self.assertEqual(end["a"]["optic"], {"model": "j9150d"})
        self.assertEqual(end["a"]["medium"], "unknown")
        self.assertFalse(end["b"].get("hpe_spec"))
        self.assertEqual(end["state"], "one")
        for model in ("", "J9150", "J9150D-OTHER", "J9150DX", "J9150D J9151E"):
            unknown = reported(model=model, type="10G-LR")
            self.assertFalse(unknown["a"].get("hpe_spec"))
            self.assertFalse(unknown["findings"])

    def test_conflict_is_local_to_the_reporting_port(self):
        for field, value in (
            ("type", "10G-LR"),
            ("connector", "SC"),
            ("wavelength", "1310 nm"),
            ("wavelength", "1310.0 nm"),
        ):
            edge = reported(model="J9150D", **{field: value})
            self.assertEqual(edge["a"]["optic"][field], value)
            self.assertEqual(edge["state"], "one")
            self.assertEqual([(f["code"], f["side"]) for f in edge["findings"]], [("hpe", "a")])
        for value in ("", "미확인", "850.00 nm", "1310 nm, 1550 nm"):
            self.assertFalse(reported(model="J9150D", wavelength=value)["findings"])

    def test_empty_detail_fields_keep_inventory_in_bulk_and_retry(self):
        summary = {"type": "10GbE-SR", "model": "J9150D", "serial": "LAB"}
        for raw in ("Type : 10GbE-SR\n Model :", "Type :\n Model : J9150D"):
            detail = f"Transceiver in 49\n {raw}\n Serial number :\n"
            bulk, missing = _bulk_optics(detail, {"49"}, {"49": summary})
            self.assertFalse(missing)
            session = Mock()
            session.read_topology.return_value = detail
            retry, error = _read_optic(session, "49", summary, Event())
            self.assertFalse(error)
            self.assertEqual(bulk["49"], retry)
            self.assertEqual(retry["model"], "J9150D")
            self.assertEqual(retry["type"], "10G-SR")
            self.assertEqual(retry["serial"], "LAB")
            self.assertIn("850 nm", reported(**retry)["a"]["hpe_spec"])
            self.assertFalse(retry["wavelength"])

    def test_disjoint_media_warns_on_one_side_without_changing_lldp(self):
        data = {"model": "J9150D", "type": "10GbE-SR"}
        left = _optic(data)
        right = _optic({**data, "distance": "10000m (SM)"})
        devices = [
            switch(1, iface("49", neighbor(2, "25"), optic=left)),
            switch(2, iface("25", neighbor(1, "49"), optic=right)),
        ]
        edge = build_graph(devices)["edges"][0]
        self.assertEqual(edge["state"], "both")
        self.assertEqual(edge["b"]["optic"]["media"], "싱글모드 (SMF)")
        self.assertEqual([(f["code"], f["side"]) for f in edge["findings"]], [("hpe", "b")])
        self.assertIn("지원 매체", edge["findings"][0]["message"])
        for distance in ("550m (50um)", "10000m (SM)", "550m (MM), 10000m (SM)", ""):
            optic = _optic({"model": "J4859D", "type": "1000LX", "distance": distance})
            self.assertFalse(reported(**optic)["findings"])

    def test_known_models_and_unsupported_suffixes(self):
        groups = {
            "J4858C J4858D": ("1G-SX", "850 nm", "MMF"),
            "J4859C J4859D": ("1G-LX", "1310 nm", "조건부 MMF"),
            "J4860C J4860D": ("1G-LH", "1550 nm", "SMF"),
            "J9150A J9150D": ("10G-SR", "850 nm", "MMF"),
            "J9151A J9151D J9151E": ("10G-LR", "1310 nm", "SMF"),
            "J9153A J9153D": ("10G-ER", "1550 nm", "SMF"),
            "J8177C J8177D J8177E": ("1G-T", "RJ45", "구리선"),
        }
        for models, expected in groups.items():
            for model in models.split():
                with self.subTest(model=model):
                    text = reported(model=model)["a"]["hpe_spec"]
                    for token in expected:
                        self.assertIn(token, text)

    def test_copper_sfp_and_lh_detail_formats(self):
        for raw, model, kind, medium in (
            ("1000T-sfp", "J8177C", "1G-T", "copper"),
            ("1000LH", "J4860D", "1G-LH", "fiber"),
        ):
            detail = _detail(f"Transceiver in 25\n Type : {raw}\n Model : {model}\n", "25")
            optic = _optic(detail)
            self.assertEqual(optic["type"], kind)
            self.assertEqual(_medium("SFP", optic), medium)
            self.assertFalse(optic["wavelength"])
            self.assertFalse(optic["rx"])
