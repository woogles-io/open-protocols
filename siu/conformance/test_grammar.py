"""Unit tests for grammar.py and the bundled positions. Run: python3 -m unittest -v"""

import json
import unittest
from pathlib import Path

import grammar

HERE = Path(__file__).resolve().parent


class MoveSyntax(unittest.TestCase):
    def test_valid(self):
        for move in ("8D.DJINN", "8D.DJINN.DIJNNR?", "J1.sCRIEVE", "11D.FIREFANG.AEFGINR.0.1",
                     "3M.CHTHoNIC.CCHIN?T.5.0", "13L.ONYX", "8d.ZA", "ex.ABC", "ex.ABC.ABCDEFG", "ex.?EI",
                     "ex.?EI.?EIJKLM", "ex.4",
                     "pass", "phony.H11.MAZEY", "8D.[CH]E", "8G.S(CAT)TER", "H1.(Q)I",
                     "8G.S(C)A(T)TER.AEERSST", "phony.8G.S(CAT)TER"):
            with self.subTest(move=move):
                self.assertTrue(grammar.is_valid_move(move))

    def test_invalid(self):
        for move in ("8D ZA", "\"8D ZA\"", "16A.ZA", "8P.ZA", "8D.", "ex.", "ex.A(B)C", "-AEI", "-", "8D.(ZA)", "8D.Z(A", "8D.Z()A",
                     "none"):
            with self.subTest(move=move):
                self.assertFalse(grammar.is_valid_move(move))

    def test_coordinates(self):
        self.assertTrue(grammar.coord_on_board("8D"))
        self.assertTrue(grammar.coord_on_board("H11"))
        self.assertTrue(grammar.coord_on_board("o15"))
        self.assertFalse(grammar.coord_on_board("0A"))
        self.assertFalse(grammar.coord_on_board("AA1"))


class Positions(unittest.TestCase):
    def test_bundled_positions_are_consistent(self):
        """Every position parses, and its tile count matches its declared bag size."""
        positions = json.loads((HERE / "positions.json").read_text())["positions"]
        for p in positions:
            with self.subTest(position=p["id"]):
                cgp = grammar.parse_cgp(p["cgp"])
                unseen = grammar.STANDARD_TILE_COUNT - cgp.tiles_on_board() - cgp.tiles_on_racks()
                unknown_rack_slots = 0
                if p["bag"] > 0:
                    unknown_rack_slots = sum(7 - len(rack) for rack in cgp.racks)
                self.assertEqual(unseen, p["bag"] + unknown_rack_slots)

    def test_operations(self):
        dash = grammar.parse_cgp("15/15/15/15/15/15/15/6SCATTER2/15/15/15/15/15/15/15 AEINRST/ 0/20 0 "
                                 "-lex NWL23 -lm 8G.S(CAT)TER 10 -tmr -2500/1000")
        self.assertEqual(dash.opcodes, {"lex": "NWL23", "lm": "8G.S(CAT)TER 10", "tmr": "-2500/1000"})
        old = grammar.parse_cgp("15/15/15/15/15/15/15/15/15/15/15/15/15/15/15 AEINRST/ 0/0 0 lex CSW21; oru;")
        self.assertEqual(old.opcodes, {"lex": "CSW21", "oru": ""})
        self.assertEqual(grammar.parse_operations("-oru -lex CSW24"), {"oru": "", "lex": "CSW24"})

    def test_rejects_bad_rows(self):
        with self.assertRaises(ValueError):
            grammar.parse_cgp("15/15 AEINRST/ 0/0 0")
        with self.assertRaises(ValueError):
            grammar.parse_cgp("14/15/15/15/15/15/15/15/15/15/15/15/15/15/15 AEINRST/ 0/0 0")


class InfoLines(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(grammar.info_kind("info sim move 8D.ZA wp 55"), "sim")
        self.assertTrue(grammar.is_provenance("info string provenance engine=x/1"))
        self.assertTrue(grammar.is_error("info string error no-position", "no-position"))
        self.assertFalse(grammar.is_error("info string error bad-move", "no-position"))

    def test_parse_info(self):
        info = grammar.parse_info("info endgame depth 4 move 1G.VIG spread 11 exact 0 line 1G.VIG 4A.HOER | G7.B(OO)")
        self.assertEqual(info.kind, "endgame")
        self.assertEqual(info.values, {"depth": "4", "move": "1G.VIG", "spread": "11", "exact": "0"})
        self.assertEqual(info.line, ["1G.VIG", "4A.HOER", "|", "G7.B(OO)"])
        self.assertIsNone(grammar.parse_info("bestmove 8D.ZA"))

    def test_info_shape(self):
        for ok in ["info progress time 1000 nodes 5 nps 5 best 8D.ZA",
                   "info endgame depth 4 move 1G.VIG spread 11 exact 0 line 1G.VIG | G7.B(OO)",
                   "info heatmap move 8D.QI ply 1 total 10 counts 0 1 2",
                   "info sim move 8D.ZA wp 55 ply1score 20.5",
                   "info string anything at all"]:
            self.assertIsNone(grammar.info_shape_problem(ok), ok)
        for bad in ["info time 1000 nodes 5",
                    "info outcome move 8D.QI bag AB win count 3",
                    "info infer leave AEIRS prob 0.12 imputed"]:
            self.assertIsNotNone(grammar.info_shape_problem(bad), bad)

    def test_parse_info_strict_pairs(self):
        info = grammar.parse_info("info progress time 1000 nodes 52000 nps 52000 iters 800 best 8D.RETAINS")
        self.assertEqual(info.kind, "progress")
        self.assertEqual(info.values["time"], "1000")
        self.assertEqual(info.values["best"], "8D.RETAINS")
        info = grammar.parse_info("info outcome move 8D.QI bag AB outcome win count 3")
        self.assertEqual(info.values["outcome"], "win")
        self.assertEqual(info.values["count"], "3")
        info = grammar.parse_info("info heatmap move 8D.QI ply 1 total 10 counts 0 1 2")
        self.assertEqual(info.values["total"], "10")
        self.assertEqual(info.line, ["0", "1", "2"])

    def test_protocol_version(self):
        self.assertEqual(grammar.protocol_version(["id name x 1", "id protocol siu 0.3"]), "0.3")
        self.assertIsNone(grammar.protocol_version(["id name x 1"]))

    def test_options(self):
        opt = grammar.parse_option("option name Endgame Hash type spin default 16 min 1 max 8000")
        self.assertEqual((opt.name, opt.type), ("Endgame Hash", "spin"))
        self.assertIsNone(grammar.parse_option("option name Foo type slider"))


if __name__ == "__main__":
    unittest.main()
