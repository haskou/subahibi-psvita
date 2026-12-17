"""Small host-side regressions for the Vita runtime and build."""
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "port/game"


def section(filename, start, end):
    source = (GAME / filename).read_text(encoding="utf-8")
    first = source.index(start)
    return textwrap.dedent(source[first:source.index(end, first)])


class VitaTests(unittest.TestCase):
    def test_sunflower_old_save(self):
        slots = [0] * 31
        env = dict(bgi_f30x_pos=slots, vita_image_size=lambda name: (1280, 960))
        exec(section("bgi_core.rpy", "    def bgi_new_state", "    def bgi_shown_image_name"), env)
        scene = section("7-1_sunflower.rpy", "    $ bgi_line('7-1_SunFlower.bss', '1052')", "    call bgi_f_308")
        stack = []
        env["bgi_push_dword"] = stack.append
        for line in scene.splitlines()[1:]:
            exec(line.strip().removeprefix("$ "), env)
        self.assertEqual(stack, [0, 10000] + [0] * 8)
        self.assertEqual(slots[0]["name"], "bg1037a")
        self.assertEqual((slots[0]["xanchor"], slots[0]["yanchor"], slots[0]["z"]), (.5, .5, 5))
        slots[0] = {"name": "saved"}
        exec(scene.splitlines()[-1].strip().removeprefix("$ "), env)
        self.assertEqual(slots[0], {"name": "saved"})
