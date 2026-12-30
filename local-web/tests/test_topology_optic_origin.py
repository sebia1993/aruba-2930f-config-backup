"""Media capabilities need a provenance independent from installed cable evidence."""

import unittest

from localweb.topology_collect import _detail, _optic
from localweb.topology_optics import hpe_spec


class MediaSourceTests(unittest.TestCase):
    def test_device_distance_takes_precedence_over_incompatible_type(self):
        for distance, expected in (
            ("10000m (SM)", "싱글모드 (SMF)"),
            ("550m (50um), 275m (62.5µm)", "멀티모드 (MMF)"),
            ("550m (MMF), 10000m (SMF)", "멀티모드 (MMF) / 싱글모드 (SMF)"),
        ):
            with self.subTest(distance=distance):
                raw = f"Transceiver in 49\n Type : 1000SX\n Transfer distance : {distance}\n"
                actual = _optic(_detail(raw, "49"))
                self.assertEqual(actual["media"], expected)
                self.assertEqual(actual["media_source"], "device")

    def test_type_only_is_explicitly_inferred_even_with_unlabelled_distance(self):
        for kind, expected in (
            ("1000SX", "MMF"),
            ("10GbE-SR", "MMF"),
            ("10GbE-LR", "SMF"),
            ("10GbE-ER", "SMF"),
            ("1000LH", "SMF"),
        ):
            with self.subTest(kind=kind):
                optic = _optic({"type": kind, "distance": "10000m"})
                self.assertIn(expected, optic["media"])
                self.assertEqual(optic["media_source"], "type")

    def test_conditional_and_unknown_models_dont_manufacture_observations(self):
        lx = _optic({"type": "1000LX", "model": "J4859D"})
        self.assertIn("조건부 MMF", hpe_spec(lx))
        for optic in (lx, _optic({"model": "J9150D"}), _optic({"type": "1000T-sfp"}), _optic({})):
            self.assertEqual((optic["media"], optic["media_source"]), ("", ""))
