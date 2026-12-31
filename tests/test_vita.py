"""Small host-side regressions for the Vita runtime and build."""
import io
import os
import re
import sys
import tempfile
import textwrap
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "port/game"
sys.path.insert(0, str(ROOT / "tools"))
import patch_vita_runtime as patch
import validate_vpk


def section(filename, start, end):
    source = (GAME / filename).read_text(encoding="utf-8")
    first = source.index(start)
    return textwrap.dedent(source[first:source.index(end, first)])


class VitaTests(unittest.TestCase):
    def test_chapter_progress(self):
        flags = [0] * 256
        stack, saved = [], []
        env = dict(persistent=NS(global_var=flags), bgi_stack=stack,
                   renpy=NS(save_persistent=lambda: saved.append(flags.copy())))
        exec(section("bgi_core.rpy", "    def bgi_f_0e6", "    def bgi_f_0f0"), env)

        def read(index):
            stack.append(index)
            env["bgi_f_0e7"]()
            return stack.pop()

        for flag in (None, 210, 220, 211, 212, *range(230, 239)):
            with self.subTest(flag=flag):
                flags[:] = [0] * 256
                if flag is not None:
                    flags[flag] = 1
                self.assertEqual(read(230), flag not in (None, 210, 220))
                self.assertEqual(read(231), flag in (212, 231))
        self.assertEqual(saved, [])
        stack.extend([7, 100])
        env["bgi_f_0e6"]()
        self.assertEqual(read(100), 7)
        self.assertEqual(saved, [])
        stack.extend([1, 231])
        env["bgi_f_0e6"]()
        self.assertEqual(saved, [flags])

    def test_chapter_shards_fit_game_area(self):
        env = {}
        exec(section("bgi_core.rpy", "    chapter_numbers =", "    def bgi_f_169"), env)
        self.assertEqual(len(env["chapter_numbers"]), 9)
        for count in range(1, 10):
            positions = [env["chapter_position"](slot, count) for slot in range(count)]
            for slot, (x, y) in enumerate(positions):
                self.assertTrue(0 <= x <= 1280 - 600 and 0 <= y <= 960 - 180)
                for other_x, other_y in positions[:slot]:
                    self.assertTrue(abs(other_x - x) >= 600 or abs(other_y - y) >= 180)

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

    def test_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "game/cache").mkdir(parents=True)
            (root / "renpy/common").mkdir(parents=True)
            script = root / "game/script.rpyc"
            script.write_bytes(b"current")
            (root / "renpy/common/_errorhandling.rpymc").write_bytes(b"common")
            patch.write_script_bundle(root)
            errors = []
            validate_vpk.validate_script_bundle(root, errors)
            self.assertFalse(errors)
            script.write_bytes(b"changed")
            validate_vpk.validate_script_bundle(root, errors)
            self.assertTrue(errors)
            (root / "game/cache/scripts.zip").write_bytes(b"broken")
            errors.clear()
            validate_vpk.validate_script_bundle(root, errors)
            self.assertTrue(errors)

    def test_bundle_fallback(self):
        messages = []
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(io=io, zipfile=zipfile, os=os, SCRIPT_BUNDLE="missing.zip",
                       renpy=NS(config=NS(gamedir=tmp), display=NS(log=NS(write=messages.append))))
            code = patch.READ_ONCE_REPLACEMENTS[2][1].split("    def load_file(")[0]
            exec(textwrap.dedent(code), env)
            loader = NS()
            env["load_script_bundle"](loader)
            self.assertEqual(loader.script_bundle, {})
            self.assertTrue(messages)

    def test_save_with_epoch_clock(self):
        info = zipfile.ZipInfo
        self.addCleanup(setattr, info, "__init__", info.__init__)
        self.addCleanup(lambda: info.__dict__.get("vita_clamped") and delattr(info, "vita_clamped"))
        env = {}
        exec(section("vita_saves.rpy", "    def vita_clamp_zip_dates", "    vita_clamp_zip_dates()"), env)
        env["vita_clamp_zip_dates"]()
        env["vita_clamp_zip_dates"]()
        # The Vita's Python 2.7 writestr() stamps names this way; the clock read
        # "Thu Jan 1 03:14:25 1970" in the reported traceback.
        stamped = zipfile.ZipInfo(filename="json", date_time=time.localtime(11665.0)[:6])
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as save:
            save.writestr(stamped, b"{}")
        self.assertEqual(zipfile.ZipFile(stream).getinfo("json").date_time, (1980, 1, 1, 0, 0, 0))
        self.assertEqual(zipfile.ZipInfo("log", (2026, 12, 17, 9, 30, 0)).date_time, (2026, 12, 17, 9, 30, 0))
