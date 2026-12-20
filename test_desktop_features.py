import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desktop_features import Preferences, SpeedMeter, clamp_position, selected_count, parse_latency, format_latency


class LatencyTests(unittest.TestCase):
    def test_parse_and_format(self):
        data = parse_latency("LATENCY:100,1000,1200;2,100,150,20,30,120,180;0,0,0,0,0,0,0;1,0,0,10,10,10,10")
        self.assertIsNotNone(data)
        text = format_latency(data, ["total", "scan"], "K1")
        self.assertIn("0.120 мс", text)
        self.assertIn("Сканирование", text)
        self.assertNotIn("K2", text)

    def test_invalid_packet(self):
        self.assertIsNone(parse_latency("LATENCY:1,2;3"))


class SelectedCountTests(unittest.TestCase):
    def test_selected_buttons(self):
        self.assertEqual(selected_count([10, 20, 30], [True, False, True]), 40)
        self.assertEqual(selected_count([10, 20, 30], [False, False, False]), 0)


class OverlayPositionTests(unittest.TestCase):
    def test_clamps_to_screen(self):
        self.assertEqual(clamp_position(-500, 3000, 200, 80, 1920, 1080), (0, 1000))
        self.assertEqual(clamp_position(3000, -20, 200, 80, 1920, 1080), (1720, 0))
        self.assertEqual(clamp_position(10, 10, 3000, 2000, 1920, 1080), (0, 0))


class SpeedMeterTests(unittest.TestCase):
    def test_rate_and_idle(self):
        meter = SpeedMeter()
        meter.update(100, 0)
        meter.update(110, 1)
        self.assertEqual(meter.display("KPS"), "10.0 KPS")
        self.assertEqual(meter.display("WPM"), "120 WPM")
        for t in range(2, 8):
            meter.update(110, t)
        self.assertEqual(meter.rate, 0)

    def test_device_restart(self):
        meter = SpeedMeter()
        meter.update(100, 0)
        meter.update(2, 1)
        meter.update(5, 2)
        self.assertEqual(meter.rate, 3)


class PreferencesTests(unittest.TestCase):
    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict("os.environ", {"LOCALAPPDATA": directory}):
                prefs = Preferences()
                prefs.data["theme"] = "Неон"
                prefs.data["colors"]["accent"] = "#123456"
                self.assertTrue(prefs.save())
                loaded = Preferences()
                self.assertEqual(loaded.palette()["accent"], "#123456")
                self.assertEqual(loaded.data["theme"], "Неон")
                Path(loaded.path).write_text("{", encoding="utf-8")
                self.assertEqual(Preferences().data["theme"], "Ночной")


if __name__ == "__main__":
    unittest.main()
