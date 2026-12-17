"""Small host-side regressions for the Vita runtime and build."""
import re
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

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

    def test_preload_distinct(self):
        queued = []
        cache = NS(cache={}, preload_image=queued.append)
        renpy = NS(context=NS, display=NS(im=NS(cache=cache, Image=str)),
                   game=NS(context=lambda: NS(current=1, return_stack=[]), script=NS(lookup=str)))
        env = dict(renpy=renpy, re=re, vita_image_size=lambda name: (1, 1))
        exec(section("vita_ui.rpy", "    VITA_PRELOAD_IMAGES =", "    config.expensive_predict_callbacks.append"), env)
        env["vita_upcoming_images"] = lambda *args: iter(["tk0003a_l", "tk0003a_l", "tk0009a", "extra"])
        env["vita_preload_images"]()
        self.assertEqual(queued, ["images/tk0003a_l.webp", "images/tk0009a.webp"])
