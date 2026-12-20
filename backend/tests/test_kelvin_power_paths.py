import unittest

from backend.run_vertical_slice import _power_path_width, _vin_feed_length_mm


def _segment(start, end, width, layer="F.Cu"):
    return {"net": "VIN", "a": start, "b": end, "width": width, "layer": layer}


def _terminal(ref, pin, x, y):
    return {"ref": ref, "pin": pin, "net": "VIN", "rect": (x - 0.2, x + 0.2, y - 0.2, y + 0.2)}


class PowerPathTests(unittest.TestCase):
    def setUp(self):
        self.pads = [
            _terminal("J2", "2", 0, 0), _terminal("Q1", "D", 4, 0),
            _terminal("Q3", "D", 8, 0), _terminal("Q5", "D", 12, 0),
        ]

    def test_logic_branch_does_not_set_bus_neck(self):
        tracks = [_segment((0, 0), (12, 0), 1.2), _segment((4, 0), (4, 2), 0.3)]
        self.assertEqual(_power_path_width("VIN", tracks, self.pads, []), 1.2)

    def test_narrow_section_on_bus_is_detected(self):
        tracks = [_segment((0, 0), (8, 0), 1.2), _segment((8, 0), (12, 0), 0.6)]
        self.assertEqual(_power_path_width("VIN", tracks, self.pads, []), 0.6)

    def test_it_does_not_join_copper_through_the_board_without_vias(self):
        tracks = [_segment((0, 0), (8, 0), 1.2), _segment((8, 0), (12, 0), 1.2, "B.Cu")]
        self.assertEqual(_power_path_width("VIN", tracks, self.pads, []), 0.0)
        vias = [{"net": "VIN", "x": x, "y": 0, "size": 0.8} for x in (8, 12)]
        self.assertEqual(_power_path_width("VIN", tracks, self.pads, vias), 1.2)

    def test_two_port_vin_model_uses_the_longest_load_path_not_total_copper(self):
        points = [("J2", "2", 0, 0), ("Q1", "D", 4, 2), ("Q3", "D", 8, 0), ("Q5", "D", 12, 0)]
        layout = {
            "pads": [dict(_terminal(ref, pin, x, y), x=x, y=y) for ref, pin, x, y in points],
            "traces": [
                {"net": "VIN", "layer": "F.Cu", "width": 1.2, "points": [(0, 0), (12, 0)]},
                {"net": "VIN", "layer": "F.Cu", "width": 1.2, "points": [(4, 0), (4, 2)]},
            ],
        }
        self.assertEqual(_vin_feed_length_mm(layout), 12.0)
