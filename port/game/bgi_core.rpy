init python:
    import re
    import time

    renpy.music.register_channel("music1","music")
    renpy.music.register_channel("music2","music")
    renpy.music.register_channel("music3","music")
    renpy.music.register_channel("loop_se","sfx")

    # bgi_f_1a4 plays up to five voices at once, one per channel number.
    for bgi_n in range(5):
        renpy.music.register_channel("chorus%d" % bgi_n, "voice", loop=False)

    bgi_char_pos = [0] * 31
    bgi_f30x_pos = [0] * 31

    if persistent.global_var is None:
        persistent.global_var = [0] * 256

    bgi_f14b_dict = {}
    bgi_base_var = {}

    bgi_choices = []
    bgi_nvl_mode = 0
    bgi_timer = 0

    # The line being built from bgi_f_140 pieces: text typed so far (already
    # escaped), its speaker, whether some of it was displayed, and whether
    # the playing voice belongs to the line that comes next.
    bgi_line_text = u""
    bgi_line_who = None
    bgi_line_shown = False
    bgi_line_row = -1
    bgi_voice_hold = False

    # Voices the scripts ship but never call, by (speaker, text). A table
    # because adding calls would shift the node serials saves depend on.
    BGI_LOST_VOICES = {
        ("Old Man", u'"Suddenly I realized..."'): "yuki_001287a",
        ("Old Man", u'"No one else looked at me as a child anymore."'): "yuki_001287b",
        ("Old Man", u'"Before I knew it, I wasn\'t just an adult. I was well past that. I was downright old."'): "yuki_001287c",
        ("Old Man", u'"...Someone like you would call me an old fart."'): "yuki_001287d",
        ("Old Man", u'"Hahahaha..."'): "yuki_001289a",
        ("Old Man", u'"I look old now, but back in the day, everyone was jealous of my disco moves."'): "yuki_001289b",
        ("Old Man", u'"How about it? Wanna dance?"'): "yuki_001290a",
        ("Male Student", u'"It was Carl Gustav Jung. The collective unconscious, right?"'): "kiyo_000004",
        ("Male Student", u'"Like, just before you get sick, or get in an accident, you\'ll see an old lady standing at your bedside."'): "kiyo_000005",
        ("Kiyoshi", u'"Um, Minakami-san, would you please remember it this time? We are in the same class, after all."'): "kiyo_000017",
        ("Kiyoshi", u'"Um, we actually might need you to do something like that. We need someone strong."'): "kiyo_000044",
        ("Male Student", u'"There\'s something there... Something... there."'): "dansib_000029",
    }

    # Saves and rollback only record store names assigned after init. The
    # BGI slot tables and variables are only ever mutated in place, so the
    # original game never saved them: a load resumed with whatever tables
    # the session last built, or with empty slots after a fresh boot
    # (bgi_f_2c6 then failed on 0["name"]). These callbacks give them
    # `default` semantics without adding script statements, which would
    # shift the global node serials that existing saves depend on.
    BGI_SAVED_STATE = ("bgi_char_pos", "bgi_f30x_pos", "bgi_base_var")

    # Parameter names of the ATL transforms that bgi_f_2c0/2c2/2c4/2c6/2c8
    # and bgi_f_236 show slot sprites with, mapped to the parameters that
    # hold the slot's x2, y2 and angle.
    BGI_CHAR_TRANSFORMS = {
        frozenset(("x2", "y2")): ("x2", "y2", None),
        frozenset(("t", "x1", "x2", "y1", "y2", "r")): ("x2", "y2", "r"),
        frozenset(("t", "x2", "y2", "r1", "r2")): ("x2", "y2", "r2"),
        frozenset(("t", "x2", "y2")): ("x2", "y2", None),
        frozenset(("t", "x", "y", "dx", "dy", "cnt")): ("x", "y", None),
    }

    def bgi_new_state(name):
        if name == "bgi_base_var":
            return {}
        return [0] * 31

    def bgi_sunflower_slot():
        # Sunflower 1028 prepares this background without showing it. A
        # pre-1.1 save at 1033/1041 has no scene entry to rebuild at 1052.
        if bgi_f30x_pos[0] == 0:
            width, height = vita_image_size("bg1037a")
            bgi_f30x_pos[0] = {
                "name": "bg1037a", "xanchor": 640.0 / width, "yanchor": 480.0 / height,
                "x2": 320, "y2": 0, "z": 5, "angle": 0, "alpha": 1.0, "trig": 0,
            }
        return 0

    def bgi_shown_image_name(d):
        """
        Returns the name of the image a scene list entry shows, or None.
        renpy.show(tag=...) replaces the entry's own name with the tag, so
        the name comes from the ImageReference under the slot's transform.
        """

        while d is not None and not isinstance(d, renpy.display.image.ImageReference):
            d = getattr(d, "child", None)

        if d is None:
            return None

        return " ".join(d.name)

    def bgi_shown_slots(layer):
        """
        Yields (slot, scene list entry, image name, ATL parameters) for every
        numbered slot tag shown on `layer`.
        """

        for e in renpy.game.context().scene_lists.layers.get(layer, ()):
            if e.tag is None or not e.tag.isdigit():
                continue

            slot = int(e.tag)
            name = bgi_shown_image_name(e.displayable)
            params = getattr(getattr(e.displayable, "context", None), "context", None)

            # ATL contexts are plain dicts; the store's dict is RevertableDict.
            if slot < 31 and name is not None and isinstance(params, python_dict):
                yield slot, e, name, params

    def bgi_rebuild_slots():
        """
        Rebuilds the slot tables of a save made before they were saved,
        from the sprites the save shows. Anchor offsets are not recoverable
        (they are 0 in 1776 of the 1795 bgi_f_2c0 calls), and f30x slots
        whose image was never shown stay empty.
        """

        for slot, e, name, params in bgi_shown_slots("master"):
            keys = BGI_CHAR_TRANSFORMS.get(frozenset(params))

            if keys is None or bgi_char_pos[slot] != 0:
                continue

            x2, y2, angle = keys
            bgi_char_pos[slot] = {
                "name": name,
                "x2": params[x2],
                "y2": params[y2],
                "xa": 0,
                "ya": 0,
                "z": e.zorder,
                "angle": params[angle] if angle else 0,
                "trig": 1,
                "tag": e.tag,
            }

        for slot, e, name, params in bgi_shown_slots("f30x"):
            if bgi_f30x_pos[slot] != 0:
                continue

            bgi_f30x_pos[slot] = {
                "name": name,
                "xanchor": params.get("xa", 0.0),
                "yanchor": params.get("ya", 0.0),
                "x2": params.get("x2", 0),
                "y2": params.get("y2", 0),
                "z": e.zorder,
                "angle": 0,
                "alpha": params.get("a", 1.0),
                "trig": 0,
            }

    def bgi_track_state(start):
        d = store.__dict__
        missing = [ n for n in BGI_SAVED_STATE if start or n not in d.ever_been_changed ]

        for n in missing:
            d[n] = bgi_new_state(n)
            d.ever_been_changed.add(n)

        if missing and not start:
            bgi_rebuild_slots()

    def bgi_start_state():
        bgi_track_state(True)

    def bgi_after_load_state():
        bgi_track_state(False)

    config.start_callbacks.append(bgi_start_state)
    config.after_load_callbacks.append(bgi_after_load_state)

    def bgi_push_dword(num):
        bgi_stack.append(num)

    def bgi_push_offset(num):
        bgi_stack.append(num)

    def bgi_push_base_offset(num):
        bgi_stack.append(bgi_stack_base - num)

    def bgi_push_string(str):
        bgi_stack.append(str)

    def bgi_load(num):
        p1 = bgi_stack.pop()
        if p1 not in bgi_base_var.keys():
            bgi_base_var[p1] = 0
        bgi_stack.append(bgi_base_var[p1])

    def bgi_move(num):
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_base_var[p2] = p1

    def bgi_move_arg(num):
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_base_var[p1] = p2

    def bgi_load_base():
        bgi_stack.append(bgi_stack_base)

    def bgi_store_base():
        global bgi_stack_base
        bgi_stack_base = bgi_stack.pop()

    def bgi_jmp():
        p1 = bgi_stack.pop()
        renpy.jump(p1)

    def bgi_jc(num):
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        if p2 == 0:
            renpy.jump(p1)

    def bgi_reg_exception_handler():
        p1 = bgi_stack.pop()

    def bgi_unreg_exception_handler():
        pass

    def bgi_add():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p1 + p2)

    def bgi_sub():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 - p1)

    def bgi_mul():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 * p1)

    def bgi_div():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 / p1)

    def bgi_sar():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 >> (p1&0x1f))

    def bgi_eq():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 == p1)

    def bgi_neq():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 != p1)

    def bgi_leq():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 <= p1)

    def bgi_geq():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 >= p1)

    def bgi_lt():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 < p1)

    def bgi_gt():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 > p1)

    def bgi_bool_and():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 and p1)

    def bgi_bool_or():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_stack.append(p2 or p1)

    def bgi_bool_zero():
        p1 = bgi_stack.pop()
        bgi_stack.append(p1 == 0)

    def bgi_line(file,line):
        pass

    def bgi_f_0e0():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_local_var[p1] = p2

    def bgi_f_0e1():
        p1 = bgi_stack.pop()
        bgi_stack.append(bgi_local_var[p1])

    def bgi_f_0e2():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_local_var[p1] = p2

    def bgi_f_0e3():
        p1 = bgi_stack.pop()
        bgi_stack.append(bgi_local_var[p1])

    def bgi_f_0e4():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        bgi_local_var1[p1] = p2

    def bgi_f_0e5():
        p1 = bgi_stack.pop()
        bgi_stack.append(bgi_local_var1[p1])

    def bgi_f_0e6():
        p1 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        persistent.global_var[p1] = p2
        if 230 <= p1 <= 238 and p2:
            renpy.save_persistent()

    def bgi_global_value(index):
        flags = persistent.global_var
        # Older saves can have a later unlock without the chapter menu flag.
        # The two main Rabbit-Hole endings also record completion in the
        # credits, before their callers set 230 and 231. Ignore the alternate
        # ending (210) and leave the stored values untouched.
        if index == 230:
            return int(flags[211] or flags[212] or any(flags[230:239]))
        if index == 231:
            return flags[231] or flags[212]
        return flags[index]

    def bgi_f_0e7():
        bgi_stack.append(bgi_global_value(bgi_stack.pop()))

    def bgi_f_0f0():
        _window_hide(trans=0, auto=False)
        p1 = bgi_stack.pop()
        p1 = p1.lower()
        p1 = p1.replace('-', '_')
        bgi_line_reset()
        renpy.call('l' + p1)

    def bgi_f_101():
        bgi_stack.append(int(time.time() * 1000))

    def bgi_f_12c():
        bgi_stack.append(0)

    def bgi_renpy_text_refine(text):
        text = text.replace('%', '%%')
        text = text.replace('{', '{{')
        text = text.replace('[', '[[')
        text = text.replace('<i>', '{i}').replace('</i>', '{/i}')
        return text

    def bgi_renpy_text_f14b(text):
        # The translated scripts define only empty rubies, and replacing ""
        # would put ruby tags between all characters.
        for key,value in bgi_f14b_dict.items():
            if key and value:
                text = text.replace(key, "{rb}%s{/rb}{rt}%s{/rt}" %(key,value))
        bgi_f14b_dict.clear()
        return text

    def bgi_line_reset():
        store.bgi_line_text = u""
        store.bgi_line_who = None
        store.bgi_line_shown = False
        store.bgi_line_row = -1

    def bgi_line_blank():
        return not bgi_line_text.strip()

    # The original page is 80 half-width cells wide, these are narrower.
    BGI_NVL_COLS = 40
    BGI_ADV_COLS = 52
    BGI_NVL_MARK = unichr(0xe000)

    def bgi_cells(text):
        text = re.sub(r"(?<!\{)\{[^{}]*\}", "", text)
        for c in u"{[%":
            text = text.replace(c + c, c)
        return sum(2 if ord(c) >= 0x100 else 1 for c in text if c != BGI_NVL_MARK)

    def bgi_fit_row(row, cols):
        """
        Fits a row that places its words with spaces into the page.
        """

        # The names column of a conversation: spaces up to the next row.
        if re.match(u'\\w+:[ \u3000]{2,}"', row, re.UNICODE):
            return re.sub(u"[ \u3000]{8,}(%s?)(?=[^ \u3000%s])" % (BGI_NVL_MARK, BGI_NVL_MARK),
                lambda m: u" " + m.group(1) if bgi_cells(row[:m.end()]) >= 76 else m.group(0), row)

        body = row.lstrip(u" \u3000" + BGI_NVL_MARK)
        lead = row[:len(row) - len(body)]
        mark = BGI_NVL_MARK if BGI_NVL_MARK in lead else u""
        pad = bgi_cells(lead)
        width = bgi_cells(body.rstrip(u" \u3000" + BGI_NVL_MARK))

        if pad < 10 or not width or pad + width <= cols:
            return row

        if width <= cols:
            return u" " * (cols - width) + mark + body

        # Too long for one row: continue below its own beginning.
        pad = min(pad, 12)
        rows = [u""]
        for word in re.findall(u"[^ \u3000]+[ \u3000]*", body):
            if rows[-1] and bgi_cells(rows[-1] + word.rstrip()) > cols - pad:
                rows.append(u"")
            rows[-1] += word
        return u"\n".join(u" " * pad + (u"" if i else mark) + r for i, r in enumerate(rows))

    def bgi_fit_text(done, piece):
        cols = BGI_NVL_COLS if bgi_nvl_mode != 0 else BGI_ADV_COLS
        rows = (done + BGI_NVL_MARK + piece).split(u"\n")
        return u"\n".join(bgi_fit_row(r, cols) for r in rows).split(BGI_NVL_MARK)

    def bgi_nvl_text(text):
        if bgi_line_who:
            return "{color=#00314fff}{size=+6}%s{/size}{/color} %s" % (bgi_line_who, text)
        return text

    def bgi_say(done, piece, final):
        """
        Displays the line: `done` at once, then `piece` typed out. A line
        that is not final goes on without waiting for a click.
        """

        done, piece = bgi_fit_text(done, piece)

        text = done
        if piece.strip():
            text += "{fast}" if bgi_line_shown else ""
            if bgi_nvl_mode != 0:
                piece = "{cps=%d}%s{/cps}" % (bgi_text_cps, piece)
            text += piece
        elif bgi_line_shown:
            text += "{fast}"

        if not final:
            text += "{nw}"

        if bgi_nvl_mode != 0:
            if bgi_line_shown and nvl_list:
                nvl_narrator.do_extend()
            renpy.say(nvl_narrator, bgi_nvl_text(text))
        else:
            # Only the complete line goes to the history.
            renpy.say(bgi_line_who, text, _call_done=final)

    def bgi_show_partial():
        """
        Puts the unfinished ADV line on screen for the next interaction.
        """

        if bgi_nvl_mode == 0 and bgi_line_shown and not bgi_line_blank():
            renpy.say(bgi_line_who, bgi_line_text + "{fast}", interact=False, _call_done=False)

    def bgi_pause(delay=None):
        bgi_show_partial()
        return renpy.pause(delay)

    def bgi_wait_voice():
        """
        Waits until the voice started by bgi_f_1a5 ends, or for a click.
        """

        if bgi_pause(1.0):
            return
        for i in range(120):
            if config.skipping or not renpy.music.is_playing(channel="voice") or bgi_pause(.25):
                return

    def bgi_chorus(p3):
        return "chorus%d" % (p3 if p3 in range(5) else 0)

    def bgi_stop_sound(p1):
        renpy.music.stop(channel=u'sound', fadeout=None)
        renpy.music.stop(channel=bgi_chorus(p1), fadeout=None)

    def bgi_sound_duration(p1):
        return max(renpy.music.get_duration(channel=u'sound'), renpy.music.get_duration(channel=bgi_chorus(p1)))

    def bgi_newline():
        if bgi_nvl_mode != 0 or bgi_line_text:
            store.bgi_line_text = bgi_line_text + u"\n"

    def bgi_text_row(row):
        # bgi_f_146 moves the cursor; lines spoken at once use a row each.
        if bgi_nvl_mode == 0 and not bgi_line_blank() and row > bgi_line_text.count("\n"):
            store.bgi_line_text = bgi_line_text + u"\n"
        return row

    def bgi_text_cell(row):
        # bgi_f_147 moves the cursor to a row and column of the page. Going
        # down starts a new row, except inside one person's open quote,
        # where the pieces of a sentence were scattered over the page.
        text = bgi_line_text.rstrip(" ")
        scattered = bgi_line_who and text.count('"') % 2
        if row > bgi_line_row and not scattered and text.strip(u'" \u3000\n') and not text.endswith("\n"):
            store.bgi_line_text = bgi_line_text + u"\n"
        store.bgi_line_row = row
        return row

    def bgi_set_mode(mode):
        bgi_line_reset()
        return mode

    bgi_nvl_clear_base = nvl_clear

    def nvl_clear():
        # bgi_f_141 clears the page. An ADV line that never got its final
        # piece would go away unread, so it waits for a click here.
        if bgi_nvl_mode == 0 and bgi_line_shown and not bgi_line_blank():
            bgi_say(bgi_line_text.rstrip(), u"", True)
            store.bgi_voice_hold = False
        bgi_line_reset()
        bgi_nvl_clear_base()

    def bgi_voice_interact():
        """
        Ren'Py stops the voice at each interaction that does not start one.
        Keeps it playing over the pauses and pieces of a single line.
        """

        if renpy.get_mode() in (None, "with") or getattr(renpy.context(), "_menu", False):
            return

        if _voice.play:
            store.bgi_voice_hold = True
        elif bgi_voice_hold:
            voice_sustain()

    # Before Ren'Py's own voice_interact.
    config.start_interact_callbacks.insert(0, bgi_voice_interact)
    config.fast_skipping_callbacks.insert(0, bgi_voice_interact)

    def bgi_empty_window():
        # While the window is shown without dialogue, show the text that
        # belongs there instead of an empty box.
        if bgi_nvl_mode != 0:
            if nvl_list:
                nvl_show_core()
        else:
            bgi_show_partial()

    config.empty_window = bgi_empty_window

    def bgi_f_140():
        bgi_clean_cache()

        p5 = bgi_stack.pop()
        p4 = bgi_stack.pop()
        p3 = bgi_stack.pop()
        p2 = bgi_stack.pop()
        p1 = bgi_stack.pop()

        if (p4, p5) in BGI_LOST_VOICES and not _voice.play:
            voice('audio/' + BGI_LOST_VOICES[p4, p5] + '.ogg')

        # Speech without any words still needs something to read.
        if p2 != 0 and bgi_line_blank() and (p4 or '"' in p5) and not p5.strip(u'" \u3000\n'):
            p5 = u'"..."'

        piece = bgi_renpy_text_f14b(bgi_renpy_text_refine(p5))

        if p4:
            store.bgi_line_who = p4

        done = bgi_line_text
        store.bgi_line_text = done + piece

        if p2 == 0:
            # The line goes on in the next bgi_f_140.
            # A lone opening quote waits for its words.
            if piece.strip(u'" \u3000\n'):
                bgi_say(done, piece, False)
                store.bgi_line_shown = True
            return

        if bgi_line_blank():
            # Nothing to read: wait for the click without an empty box.
            renpy.pause()
        else:
            if not piece.strip():
                done = done.rstrip()
            bgi_say(done, piece.rstrip(), True)

        bgi_line_reset()
        store.bgi_voice_hold = False

    def bgi_f_164():
        bgi_choices.clear()

    def bgi_f_168():
        global bgi_choices
        x = 0
        y = 0
        pic = ''
        txt = ''

        p2 = bgi_stack.pop()
        p1 = bgi_stack.pop()

        for c in range(p2):
            pic = bgi_base_var[p1 + 16*c + 0]
            x = bgi_base_var[p1 + 16*c + 4]
            y = bgi_base_var[p1 + 16*c + 8]
            txt = bgi_base_var[p1 + 16*c + 12]
            bgi_choices.append((txt,c))
        user_choice = renpy.display_menu(bgi_choices)
        bgi_stack.append(user_choice)
        bgi_choices.clear()

    class ChapterShard(renpy.Displayable):
        """Draw a reusable glass button at the game's 1280x960 layout scale."""
        def __init__(self, variant, focused):
            super(ChapterShard, self).__init__()
            self.variant = variant
            self.focused = focused

        def render(self, width, height, st, at):
            result = renpy.Render(600, 180)
            canvas = result.canvas()
            points = (
                ((0, 144), (95, 29), (599, 0), (542, 132), (146, 179)),
                ((0, 124), (108, 20), (599, 0), (543, 146), (61, 179)),
            )[self.variant]
            canvas.polygon("#06558bf5" if self.focused else "#071838d9", points)
            canvas.polygon("#83ebff70", [points[0], points[1], (100, 67)])
            canvas.polygon("#d5ffff60", [points[2], points[3], (534, 101)])
            canvas.lines("#caffff" if self.focused else "#deefffa0", True,
                         points, 4 if self.focused else 1)
            return result

    chapter_shards = tuple((ChapterShard(i, False), ChapterShard(i, True))
                           for i in range(2))
    chapter_numbers = ("II", "III", "IV", "V", "VI", "VII", "END", "END", "END")

    def chapter_position(slot, count):
        # The first five slots run down the right. Keep the left logo clear.
        if slot < 5:
            return (655, 15 + slot * (235 if count <= 4 else 187))
        return (22, 15 + (slot - 5) * 187)

    def bgi_f_169():
        renpy.show('sgscslct990000',tag='30',zorder=0)
        renpy.music.play('audio/bgm019.ogg', channel="music", fadein=1.0,relative_volume=1.0)

        bgi_choices.clear()
        bgi_choices.append(("Down the Rabbit-Hole II",0))

        if bgi_global_value(231):
            bgi_choices.append(("It\'s my own Invention",1))
        if persistent.global_var[232]:
            bgi_choices.append(("Looking-glass Insects",2))
        if persistent.global_var[233]:
            bgi_choices.append(("Jabberwocky",3))
        if persistent.global_var[234]:
            bgi_choices.append(("Which Dreamed It",4))
        if persistent.global_var[235]:
            bgi_choices.append(("Jabberwocky II",5))
        if persistent.global_var[236]:
            bgi_choices.append(("The Hill of Sunflowers",6))
        if persistent.global_var[237]:
            bgi_choices.append(("Wonderful Everyday",7))
        if persistent.global_var[238]:
            bgi_choices.append(("End Sky II",8))

        # Use the same choice screen so Vita D-pad navigation stays active.
        chapter_ids = tuple(value for caption, value in bgi_choices)
        user_choice = renpy.display_menu(bgi_choices, scope={"chapter_ids": chapter_ids})
        renpy.music.stop(channel="music",fadeout=1.0)
        renpy.scene()
        renpy.scene(layer='f30x')
        renpy.show('black',tag='30',zorder=0)
        renpy.with_statement(Dissolve(p1/1000.0))
        bgi_stack.append(user_choice)

    def bgi_f_01c():
        global bgi_stack
        p1 = bgi_stack.pop()
        if p1 == 'RandomNumberReturn':
            bgi_stack.pop()
            bgi_stack.pop()
            bgi_stack.append(0)

        elif p1 == 'BSPosX' or p1 == 'BSPosY' or p1 == 'SPPosY' or p1 == 'SPPosX':
            bgi_stack.pop()
            bgi_stack.append(0)
        else:
            bgi_stack = []
# Decompiled by unrpyc: https://github.com/CensoredUsername/unrpyc
