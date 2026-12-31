"""Dungeon menu loop: pick a dragon or dungeon, collect any loot, and salvage A/S-grade gear in batches.

Coordinates are 1280x720 viewport pixels measured from demo_danh_rong_ra_do.mp4 and dungeon.mp4.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ad_closer import KEYCODE_BACK
from tower_upgrade import Action


# Dungeon list labels; the label box is matched before its centre is tapped.
DRAGONS = {
    "green": (148, 130, 390, 172),
    "black": (564, 130, 796, 172),
    "red": (986, 130, 1188, 172),
    "sin": (236, 246, 300, 284),
    "legendary": (580, 228, 780, 302),
    "bone": (976, 246, 1198, 288),
    "ancient": (130, 356, 408, 396),
}
DUNGEONS = {
    "beginner": (184, 578, 352, 648),
    "intermediate": (558, 578, 802, 648),
    "expert": (944, 592, 1230, 632),
}
TARGETS = DRAGONS | DUNGEONS
TEMPLATE_BOXES = {
    "list_title": (72, 36, 262, 76),
    # Crossed swords: dungeons show a map price where dragons show the word BATTLE.
    "detail_battle": (916, 564, 970, 616),
    "dungeon_bar": (618, 43, 750, 67),
    "loot_get": (810, 478, 876, 508),
    "bag_title": (850, 36, 1080, 74),
    "bag_tab_a": (712, 474, 800, 526),
    "bag_tab_s": (750, 407, 776, 441),  # on an unselected tab; selecting it moves the letter left
    "chest": (814, 106, 880, 152),
    "item_salvage": (424, 503, 562, 533),
    "item_grade_a": (262, 198, 292, 236),
    # The videos never open an S item, so this is the S of the bag tab at the item panel's scale.
    "item_grade_s": (260, 196, 289, 234),
    "item_equip": (708, 478, 808, 508),
    "salvage_crystal": (846, 468, 890, 520),
    **{f"dragon_{name}": box for name, box in TARGETS.items()},
}
DRAGON_SCREENS = {"dragon_list", "dragon_detail", "dragon_loot", "bag", "bag_item"}
STATUE_POINT = (626, 250)
BAG_POINT = (961, 465)
BAG_CLOSE = (1243, 77)
TAB_POINTS = {"a": (763, 500), "s": (763, 425)}
DETAIL_CLOSE = (1006, 91)
SLOTS = tuple((x, y) for y in (138, 226, 314, 400, 487, 574) for x in (847, 933, 1020, 1107, 1194))
GEAR_COUNT = (938, 668, 1042, 694)
RUNE_COUNT = (1088, 668, 1196, 694)
BOSS_BAR = (618, 46, 1268, 64)
RETRY_SECONDS = 4.0


def _crop(rgb, box):
    left, top, right, bottom = box
    return rgb[top:bottom, left:right]


def _gray(rgb):
    return rgb.mean(axis=2, dtype=np.float32)


@dataclass(frozen=True)
class DragonInfo:
    point: tuple[int, int] | None = None
    close: tuple[int, int] | None = None
    tab: str = ""  # selected inventory tab, "a" or "s"
    items: tuple[tuple[int, int], ...] = ()
    gear_count: np.ndarray | None = None
    rune_count: np.ndarray | None = None
    grade: str = ""
    state: str = ""  # item panel: "ready", "confirm" or "" while neither is visible


class DragonVision:
    def __init__(self, dragon):
        self.dragon = dragon
        with np.load(Path(__file__).with_name("dragon_templates.npz"), allow_pickle=False) as atlas:
            self.templates = {}
            for name in TEMPLATE_BOXES:
                template = _gray(atlas[name])
                template -= template.mean()
                norm = float(np.linalg.norm(template))
                self.templates[name] = template / norm, norm

    def find(self, rgb, name, *, dy=4, dx=4, at=(0, 0), threshold=0.80):
        """Return the (x, y) shift of the best match, or None."""
        template, norm = self.templates[name]
        height, width = template.shape
        left, top = TEMPLATE_BOXES[name][0] + at[0], TEMPLATE_BOXES[name][1] + at[1]
        y0, x0 = max(0, top - dy), max(0, left - dx)
        area = _gray(rgb[y0:top + height + dy, x0:left + width + dx]).astype(np.float64)
        if area.shape[0] < height or area.shape[1] < width:
            return None
        rows, columns = area.shape[0] - height + 1, area.shape[1] - width + 1

        def window_sums(values):
            total = np.pad(values, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
            return total[height:, width:] - total[:-height, width:] - total[height:, :-width] + total[:-height, :-width]

        overlap = np.fft.irfft2(np.fft.rfft2(area) * np.fft.rfft2(template, s=area.shape).conj(),
                                s=area.shape)[:rows, :columns]
        energy = np.sqrt(np.maximum(window_sums(area ** 2) - window_sums(area) ** 2 / template.size, 0))
        # A dimmed copy behind another panel has the same shape but less contrast. Accepting it
        # could tap a point now covered by EQUIP or SALVAGE.
        score = np.where(energy > 0.7 * norm, overlap / np.maximum(energy, 1), -1)
        y, x = np.unravel_index(score.argmax(), score.shape)
        if score[y, x] < threshold:
            return None
        return int(x) + x0 - TEMPLATE_BOXES[name][0], int(y) + y0 - TEMPLATE_BOXES[name][1]

    @staticmethod
    def boss_dead(rgb):
        """True when the boss bar has no red left; the game returns home moments later."""
        red, _, blue = _crop(rgb, BOSS_BAR).transpose(2, 0, 1)
        return np.count_nonzero((red > 150) & (red - blue > 90)) < 3

    def panel(self, rgb):
        """Return (screen name, info) for a dungeon or inventory panel, or None."""
        # Popups grow with the number of stat lines and rune popups may lack other buttons,
        # so look for GET anywhere in the lower middle of the screen.
        if shift := self.find(rgb, "loot_get", at=(-180, 0), dx=250, dy=90):
            return "dragon_loot", DragonInfo(point=(845 + shift[0], 470 + shift[1]))
        if shift := self.find(rgb, "item_salvage", dy=60):
            state = ("ready" if self.find(rgb, "item_equip", at=shift) is not None
                     else "confirm" if self.find(rgb, "salvage_crystal", at=shift) is not None else "")
            # The panel grows symmetrically: its top moves opposite to its bottom.
            return "bag_item", DragonInfo(point=(495 + shift[0], 495 + shift[1]),
                                          close=(1027, 166 - shift[1]),
                                          grade=self.grade(rgb), state=state)
        if self.find(rgb, "bag_title") is not None:
            tab = ("a" if self.find(rgb, "bag_tab_a") is not None
                   else "s" if self.find(rgb, "bag_tab_s", at=(-16, 0)) is not None else "")
            return "bag", DragonInfo(close=BAG_CLOSE, tab=tab, items=self.items(rgb) if tab else (),
                                     gear_count=_crop(rgb, GEAR_COUNT).min(axis=2) > 130,
                                     rune_count=_crop(rgb, RUNE_COUNT).min(axis=2) > 130)
        if self.find(rgb, "detail_battle") is not None:
            return "dragon_detail", DragonInfo(point=(942, 625), close=DETAIL_CLOSE)
        if self.find(rgb, "list_title") is not None:
            box = TARGETS[self.dragon]
            shift = self.find(rgb, f"dragon_{self.dragon}")
            point = None if shift is None else ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
            return "dragon_list", DragonInfo(point=point)
        return None

    def grade(self, rgb):
        """Return the item panel's grade only when both the letter and its colour agree."""
        for grade in TAB_POINTS:
            if (shift := self.find(rgb, f"item_grade_{grade}", dy=60)) is None:
                continue
            left, top, right, bottom = TEMPLATE_BOXES[f"item_grade_{grade}"]
            letter = _crop(rgb, (left + shift[0], top + shift[1], right + shift[0], bottom + shift[1]))
            red, green, blue = letter.transpose(2, 0, 1)
            # Cyan A; magenta S, whose red is well above that of the violet U.
            coloured = ((green > 170) & (blue > 170) & (red < 130) if grade == "a"
                        else (red > 200) & (blue > 170) & (green < 140))
            if coloured.mean() >= 0.12:
                return grade
        return ""

    def items(self, rgb):
        """Occupied slots that are neither a chest nor a counted stack such as crystals."""
        found = []
        for x, y in SLOTS:
            if np.ptp(_gray(rgb[y - 30:y + 26, x - 30:x + 30])) < 60:
                continue
            badge = rgb[y + 20:y + 40, x + 2:x + 40]
            stacked = ((badge.min(axis=2) > 170) & (np.ptp(badge, axis=2) < 40)).sum() >= 25
            if not stacked and self.find(rgb, "chest", at=(x - SLOTS[0][0], y - SLOTS[0][1])) is None:
                found.append((x, y))
        return tuple(found)


class DragonRun:
    """Choose the next tap for the selected dragon and the periodic salvage batch."""

    def __init__(self, report, *, salvage_every=10, salvage_count=10, salvage_grades=("a",), kind="dragon"):
        self.report = report
        self.kind = kind
        self.salvage_every = salvage_every
        self.salvage_count = salvage_count
        self.salvage_grades = tuple(salvage_grades)
        self.rounds = 0
        self.since_salvage = 0
        self.fighting = False
        self.selected = False
        self.last = (None, float("-inf"))
        self.attempts = 0
        self.end_salvage()

    def end_salvage(self):
        self.salvaging = False
        self.finished = False
        self.salvaged = 0
        self.failures = 0
        self.grades = list(self.salvage_grades)
        self.skipped = set()
        self.slot = None
        self.pending = None  # counters read before the confirmed salvage

    def _tap(self, time, name, point, keyevent=None):
        """Emit a step once; repeat it only if the screen is still unchanged seconds later."""
        step, tapped_at = self.last
        if step == (name, point):
            if time - tapped_at < RETRY_SECONDS:
                return None
            self.attempts += 1
            if self.salvaging and self.attempts >= 5:
                self._finish(time, f"no response to '{name}'")
            elif self.attempts == 5:
                self.report(time, f"No response to '{name}' after 5 taps; still trying")
        else:
            self.attempts = 1
        self.last = ((name, point), time)
        return Action(name, point, keyevent=keyevent)

    def _finish(self, time, reason):
        if not self.finished:
            self.finished = True
            self.report(time, f"Salvage finished: {self.salvaged}/{self.salvage_count} item(s) ({reason})")

    def battle(self):
        self.fighting = True
        self.selected = False
        self.last = (None, float("-inf"))

    def round_ended(self, time):
        if self.fighting:
            self.fighting = False
            self.rounds += 1
            self.since_salvage += 1
            self.report(time, f"{self.kind.capitalize()} round {self.rounds} finished")

    def leaving_home(self, time):
        step, tapped_at = self.last
        return (step is not None and step[1] in (BAG_POINT, STATUE_POINT)
                and time - tapped_at < RETRY_SECONDS)

    def home(self, time):
        self.selected = False
        if self.finished:
            self.since_salvage = 0
            self.end_salvage()
        if self.salvage_every and self.since_salvage >= self.salvage_every:
            self.salvaging = True
            return self._tap(time, "open inventory", BAG_POINT)
        return self._tap(time, "open Dungeon", STATUE_POINT)

    def feed(self, time, screen, age):
        name, info = screen.name, screen.dragon
        if name == "unknown":
            # A slot may open a panel this tool does not know. BACK closes it without spending anything.
            if self.salvaging and not self.finished and self.slot is not None and age >= 6:
                self.skipped.add(self.slot)
                return self._tap(time, "close unknown item (BACK)", None, KEYCODE_BACK)
            return None
        if name == "dragon_loot":
            return self._tap(time, f"collect {self.kind} item (GET)", info.point)
        if name == "dragon_list":
            if self.salvaging or info.point is None:
                if age >= 3 and self.last[0] != ("dragon missing", None):
                    self.last = ("dragon missing", None), time
                    self.report(time, f"Selected {self.kind} was not recognized in the Dungeon list; waiting")
                return None
            self.selected = True
            return self._tap(time, f"select {self.kind}", info.point)
        if name == "dragon_detail":
            # Another dragon may already be open; go back and choose the configured one.
            if not self.selected:
                return self._tap(time, f"close {self.kind} detail", info.close)
            return self._tap(time, f"start {self.kind} Battle", info.point)
        if name == "bag":
            return self._bag(time, info)
        return self._item(time, info, age)

    def _bag(self, time, info):
        if not self.salvaging or self.finished:
            return self._tap(time, "close inventory", info.close)
        if info.tab != self.grades[0]:
            return self._show_grade(time)
        if self.pending is not None:
            gear, runes = self.pending
            self.pending = None
            if np.count_nonzero(gear ^ info.gear_count) > 12:
                self.salvaged += 1
                self.report(time, f"Salvaged item {self.salvaged}/{self.salvage_count}")
            else:
                self.failures += 1
            if np.count_nonzero(runes ^ info.rune_count) > 12:
                self.salvage_every = 0
                self._finish(time, "the rune counter changed; salvaging is off for this run")
        items = [point for point in info.items if point not in self.skipped]
        if self.salvaged >= self.salvage_count:
            self._finish(time, "requested count reached")
        elif self.failures >= 3:
            self._finish(time, "salvage was not confirmed by the item counter")
        elif not items and len(self.grades) > 1 and not self.finished:
            self.grades.pop(0)
            self.skipped.clear()
            self.slot = None
            return self._show_grade(time)
        elif not items:
            self._finish(time, f"no more {'/'.join(self.salvage_grades).upper()}-grade equipment")
        if self.finished:
            return self._tap(time, "close inventory", info.close)
        self.slot = items[0]
        self.counters = info.gear_count, info.rune_count
        return self._tap(time, f"open {info.tab.upper()}-grade item", self.slot)

    def _show_grade(self, time):
        return self._tap(time, f"show {self.grades[0].upper()}-grade items", TAB_POINTS[self.grades[0]])

    def _item(self, time, info, age):
        if not self.salvaging or self.finished or self.slot is None or info.grade != self.grades[0]:
            if age < 0.8:
                return None
            if self.slot is not None:
                self.skipped.add(self.slot)
            return self._tap(time, "close item", info.close)
        if info.state == "ready":
            return self._tap(time, "salvage item", info.point)
        if info.state == "confirm" and self.last[0] is not None and self.last[0][0] in (
                "salvage item", "confirm salvage"):
            self.pending = self.counters
            return self._tap(time, "confirm salvage", info.point)
        # No EQUIP button: an equipped item, or the panel is still changing.
        if age >= 6:
            self.skipped.add(self.slot)
            return self._tap(time, "close item", info.close)
        return None
