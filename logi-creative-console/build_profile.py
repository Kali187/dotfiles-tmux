#!/usr/bin/env python3
"""Build Logi Options+ profiles (.lp5) for the MX Creative Console: tmux and Claude Code.

The profile is tied to WezTerm (com.github.wez.wezterm), so the Keypad switches to it
whenever WezTerm is the front app. Most keys run a macro: the tmux prefix (Ctrl+B), a short
pause, then the command key. Three resize keys send Option+K/H/J directly (tmux root
bindings M-h/j/k), so holding them keeps resizing. Grow right uses prefix L,
because WezTerm keeps Option+L for its launcher.

The .lp5 format follows the owner's own exported vscode.lp5: a zip holding
ApplicationInfo.json, ProfileInfo.json, ActionImages/*.png (192 px key images),
ActionIcons/*.ict (editable icon layouts) and metadata/*.

Usage: build_profile.py [--out DIR]
Writes "tmux (WezTerm).lp5" and "Claude (WezTerm).lp5" (Keypad) and
"tmux (WezTerm) Dialpad.lp5", plus preview PNGs per page and profile, and a Dialpad schematic.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import subprocess
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
LUCIDE = Path.home() / "Library/Mobile Documents/com~apple~CloudDocs/-ASSETS-ICONS/lucide-icons"
FONT = "/System/Library/Fonts/SFNS.ttf"
WEZTERM_ICNS = Path("/Applications/WezTerm.app/Contents/Resources/terminal.icns")

APP_BUNDLE = "com.github.wez.wezterm"
APP_NAME = "WezTerm"
PROFILE_NAME = "tmux (WezTerm)"
KEYPAD = "Loupedeck70"  # MX Creative Console Keypad
DIALPAD = "Loupedeck71"  # MX Creative Console Dialpad
LAYOUT = "com.apple.keylayout.British"
LCID = "2057"  # en-GB
SEP = "#¤%&+?"  # field separator inside keyboardKey strings
PREFIX_PAUSE_MS = 40

# ---------------------------------------------------------------- keyboard encoding
# macOS virtual key codes (kVK_*).
KC = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "9": 25, "7": 26, "-": 27,
    "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37,
    "j": 38, "k": 40, ";": 41, ",": 43, "n": 45, "m": 46, "tab": 48, "space": 49,
    "return": 36, "escape": 53, "down": 125, "up": 126,
}
# Logi's cross-platform key names (Windows virtual-key style).
CODE = {"-": "OemMinus", "[": "Oem4", "]": "Oem6", ";": "Oem1", ",": "OemComma",
        "tab": "Tab", "space": "Space", "return": "Return", "escape": "Escape",
        "up": "ArrowUp", "down": "ArrowDown"}
ARROWS = {"up", "down"}
ARROW_FLAGS = 0xA00000  # macOS adds the numeric-pad and function bits to arrow keys
# Characters that named keys produce (Shift+Tab is the back-tab character).
KEY_CHARS = {"tab": "\t", "space": " ", "return": "\r", "escape": "\x1b", "up": "", "down": ""}
# Modifier: (code name, display name, NSEvent flag incl. the left-side device bit).
MODS = {
    "cmd": ("ControlOrCommand", "Cmd", 0x100008),
    "ctrl": ("Control", "Ctrl", 0x040001),
    "opt": ("AltOrOption", "Opt", 0x080020),
    "shift": ("Shift", "Shift", 0x020002),
}
MOD_ORDER = ["cmd", "ctrl", "opt", "shift"]
# British layout: what Shift and Option produce on the keys used here.
SHIFTED = {"5": "%", "1": "!", "4": "$", "9": "(", "0": ")", "7": "&", "[": "{", "]": "}",
           ";": ":", "c": "C", "s": "S", "e": "E", "q": "Q", "h": "H", "j": "J", "k": "K", "l": "L"}
OPTION = {"h": "˙", "j": "∆", "k": "˚", "l": "¬"}


def key_code_name(k: str) -> str:
    if k in CODE:
        return CODE[k]
    return f"Key{k.upper()}" if k.isalpha() else f"Key{k}"


def keyboard_key(key: str, *mods: str) -> str:
    """Encode one key press as Logi's keyboardKey string."""
    mods = [m for m in MOD_ORDER if m in mods]
    code = "+".join([MODS[m][0] for m in mods] + [key_code_name(key)])
    # Display order in Logi's own strings: Cmd, Opt, Ctrl, Shift.
    disp_order = [m for m in ["cmd", "opt", "ctrl", "shift"] if m in mods]
    label = key.upper() if len(key) == 1 else CODE.get(key, key.capitalize())
    disp = "+".join([MODS[m][1] for m in disp_order] + [label])
    flags = sum(MODS[m][2] for m in mods) + (ARROW_FLAGS if key in ARROWS else 0)
    if key == "tab" and "shift" in mods:
        chars = "\x19"
    elif key in KEY_CHARS:
        chars = KEY_CHARS[key]
    elif "ctrl" in mods and len(key) == 1 and key.isalpha():
        chars = chr(ord(key) - 96)  # control character, e.g. Ctrl+B -> \x02
    elif "opt" in mods:
        chars = OPTION.get(key, "")
    elif "shift" in mods:
        chars = SHIFTED.get(key, key.upper())
    else:
        chars = key
    return f"{code}___{LCID}___{disp}___mac-{KC[key]}{SEP}{flags}{SEP}{chars}{SEP}{LAYOUT}"


PREFIX = keyboard_key("b", "ctrl")


def stable_id(key: str) -> str:
    """A fixed profile id, so the switch keys keep pointing at the right profile."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"kali187/logi-creative-console/{key}").hex.upper()


TMUX_ID = stable_id("tmux-wezterm-keypad")
CLAUDE_ID = stable_id("claude-wezterm-keypad")
DIALPAD_ID = stable_id("tmux-wezterm-dialpad")
CLAUDE_PROFILE_NAME = "Claude (WezTerm)"

# ---------------------------------------------------------------- the layout
# Colours (RGB) by kind of action.
PANE, WINDOW, CREATE, RESIZE, SESSION, DANGER, TOOL, CLAUDE = (
    "#4FC3F7", "#FFB74D", "#81C784", "#B39DDB", "#4DB6AC", "#EF5350", "#ECEFF1", "#E58F6F")

# Each key: (label, lucide icon, colour, kind, key, mods, what it does, for the docs)
#   "prefix"  Ctrl+B, a pause, then key+mods
#   "hold"    one shortcut that repeats while held
#   "keys"    a sequence: key is a list of (key, mods), with short pauses between
#   "text"    types key as text; mods ("submit",) presses Return after it
#   "profile" switches the Keypad to the profile whose id is in key
PAGES = [
    ("Navigate", [
        ("Prev window", "chevrons-left", WINDOW, "prefix", "p", (), "previous-window"),
        ("Pane up", "square-arrow-up", PANE, "prefix", "k", (), "select-pane -U"),
        ("Next window", "chevrons-right", WINDOW, "prefix", "n", (), "next-window"),
        ("Pane left", "square-arrow-left", PANE, "prefix", "h", (), "select-pane -L"),
        ("Zoom pane", "maximize-2", PANE, "prefix", "z", (), "resize-pane -Z (toggle)"),
        ("Pane right", "square-arrow-right", PANE, "prefix", "l", (), "select-pane -R"),
        ("Pick window", "layout-list", WINDOW, "prefix", "w", (), "choose-tree -Zw"),
        ("Pane down", "square-arrow-down", PANE, "prefix", "j", (), "select-pane -D"),
        ("Last pane", "undo-2", PANE, "prefix", ";", (), "last-pane"),
    ]),
    ("Split & arrange", [
        ("Split right", "columns-2", CREATE, "prefix", "5", ("shift",), "split-window -h (prefix %)"),
        ("Split down", "rows-2", CREATE, "prefix", "-", (), "split-window -v (prefix -)"),
        ("New window", "square-plus", CREATE, "prefix", "c", (), "new-window"),
        ("Swap back", "move-up", PANE, "prefix", "[", ("shift",), "swap-pane -U (prefix {)"),
        ("Even out", "layout-grid", PANE, "prefix", "e", ("shift",), "select-layout -E (prefix E)"),
        ("Swap on", "move-down", PANE, "prefix", "]", ("shift",), "swap-pane -D (prefix })"),
        ("To window", "square-arrow-out-up-right", WINDOW, "prefix", "1", ("shift",), "break-pane (prefix !)"),
        ("Rename win", "pencil", WINDOW, "prefix", ",", (), "rename-window prompt"),
        ("Close pane", "square-x", DANGER, "prefix", "x", (), "kill-pane, asks y/n"),
    ]),
    ("Resize & copy", [
        ("Copy mode", "scroll-text", TOOL, "prefix", "[", (), "copy-mode"),
        ("Grow up", "arrow-up-from-line", RESIZE, "hold", "k", ("opt",), "resize-pane -U 1 (M-k), hold"),
        ("Paste", "clipboard-paste", TOOL, "prefix", "]", (), "paste-buffer"),
        ("Grow left", "arrow-left-from-line", RESIZE, "hold", "h", ("opt",), "resize-pane -L 1 (M-h), hold"),
        ("Pane numbers", "hash", PANE, "prefix", "q", (), "display-panes"),
        ("Grow right", "arrow-right-from-line", RESIZE, "prefix", "l", ("shift",), "resize-pane -R 5 (prefix L); WezTerm keeps Option+L for its launcher"),
        ("Sidebar", "folder-tree", TOOL, "prefix", "tab", (), "tmux-sidebar toggle"),
        ("Grow down", "arrow-down-from-line", RESIZE, "hold", "j", ("opt",), "resize-pane -D 1 (M-j), hold"),
        ("Close window", "trash-2", DANGER, "prefix", "7", ("shift",), "kill-window (prefix &), asks y/n"),
    ]),
    ("Sessions", [
        ("Pick session", "layers", SESSION, "prefix", "s", (), "choose-tree -Zs"),
        ("New session", "circle-plus", SESSION, "prefix", "c", ("shift",), "sessionist new session (prefix C)"),
        ("Last session", "history", SESSION, "prefix", "s", ("shift",), "switch-client -l (prefix S)"),
        ("Prev session", "circle-chevron-left", SESSION, "prefix", "9", ("shift",), "switch-client -p (prefix ()"),
        ("Command", "terminal", TOOL, "prefix", ";", ("shift",), "command-prompt (prefix :)"),
        ("Next session", "circle-chevron-right", SESSION, "prefix", "0", ("shift",), "switch-client -n (prefix ))"),
        ("Claude asks", "message-circle-question", WINDOW, "prefix", "q", ("shift",), "go to the asking Claude window (prefix Q)"),
        ("Claude keys", "bot", CLAUDE, "profile", CLAUDE_ID, (), "switch the Keypad to the Claude profile"),
        ("Detach", "log-out", DANGER, "prefix", "d", (), "detach-client"),
    ]),
]

# Claude Code in the active pane (keys from the Claude Code docs, checked 9 Dec 2026).
# Permission prompts: Up/Down pick an option, Return confirms, Esc declines.
SLASH = CLAUDE
CLAUDE_PAGES = [
    ("Answer", [
        ("Choice up", "chevron-up", PANE, "hold", "up", (), "Up: previous option, or previous prompt"),
        ("Confirm", "corner-down-left", CREATE, "hold", "return", (), "Return: confirm the option or send the prompt"),
        ("Choice down", "chevron-down", PANE, "hold", "down", (), "Down: next option"),
        ("Stop / No", "circle-stop", DANGER, "hold", "escape", (), "Esc: interrupt Claude, or decline a prompt"),
        ("Mode", "shield-half", RESIZE, "hold", "tab", ("shift",), "Shift+Tab: cycle permission modes"),
        ("New line", "wrap-text", TOOL, "hold", "j", ("ctrl",), "Ctrl+J: new line without sending"),
        ("Claude asks", "message-circle-question", WINDOW, "prefix", "q", ("shift",), "tmux prefix Q: go to the asking Claude window"),
        ("Clear input", "delete", DANGER, "hold", "c", ("ctrl",), "Ctrl+C: clear the prompt (twice on empty exits)"),
        ("tmux keys", "square-terminal", WINDOW, "profile", TMUX_ID, (), "switch the Keypad to the tmux profile"),
    ]),
    ("Session", [
        ("Compact", "shrink", SLASH, "text", "/compact", ("submit",), "/compact: summarise to free context"),
        ("Context", "gauge", SLASH, "text", "/context", ("submit",), "/context: show context use"),
        ("Usage", "chart-no-axes-column", SLASH, "text", "/usage", ("submit",), "/usage: cost and plan limits"),
        ("Model", "cpu", SLASH, "text", "/model", ("submit",), "/model: open the model picker"),
        ("Resume", "history", SLASH, "text", "/resume", ("submit",), "/resume: pick a session to resume"),
        ("Rewind", "rewind", SLASH, "text", "/rewind", ("submit",), "/rewind: roll back conversation or code"),
        ("Transcript", "scroll-text", SESSION, "hold", "o", ("ctrl",), "Ctrl+O: transcript with tool detail"),
        ("Tasks", "list-todo", SESSION, "hold", "t", ("ctrl",), "Ctrl+T: show or hide the to-do list"),
        ("tmux keys", "square-terminal", WINDOW, "profile", TMUX_ID, (), "switch the Keypad to the tmux profile"),
    ]),
    ("Tools", [
        ("Wrap up", "package-check", SLASH, "text", "/wrap-up-session", ("submit",), "/wrap-up-session: session note and transcript"),
        ("Code review", "scan-search", SLASH, "text", "/code-review", ("submit",), "/code-review: review the current diff"),
        ("Simplify", "sparkles", SLASH, "text", "/simplify", ("submit",), "/simplify: clean up the changed code"),
        ("Edit prompt", "square-pen", TOOL, "hold", "g", ("ctrl",), "Ctrl+G: open the prompt in the editor"),
        ("Paste image", "image", TOOL, "hold", "v", ("ctrl",), "Ctrl+V: paste an image from the clipboard"),
        ("History", "search", SESSION, "hold", "r", ("ctrl",), "Ctrl+R: search earlier prompts"),
        ("Background", "arrow-down-to-line", SESSION, "keys", [("b", ("ctrl",)), ("b", ("ctrl",))], (),
         "Ctrl+B twice: send a running command to the background (tmux needs two)"),
        ("Clear chat", "eraser", DANGER, "text", "/clear", (), "types /clear; press Confirm to start a new chat"),
        ("tmux keys", "square-terminal", WINDOW, "profile", TMUX_ID, (), "switch the Keypad to the tmux profile"),
    ]),
]

# Dialpad: four buttons (control 0-3). The dial and roller stay unassigned (the owner's
# choice, 9 Dec 2026). Options+ shows which physical button is which control.
DIAL_BUTTONS = [
    ("Zoom pane", "maximize-2", PANE, "prefix", "z", (), "resize-pane -Z (toggle)"),
    ("Next pane", "square-dashed-mouse-pointer", PANE, "prefix", "o", (), "select-pane -t :.+"),
    ("Pick window", "layout-list", WINDOW, "prefix", "w", (), "choose-tree -Zw"),
    ("Pick session", "layers", SESSION, "prefix", "s", (), "choose-tree -Zs"),
]

# ---------------------------------------------------------------- images
KEY_PX = 192
PREVIEW_PX = 116


def argb(hex_rgb: str, alpha: int = 255) -> int:
    return (alpha << 24) | int(hex_rgb.lstrip("#"), 16)


TRACE_SCALE = 20  # px per Lucide unit when tracing (24 units -> 480 px)
TRACE_PAD = 2     # units of empty margin, so every traced outline closes


def lucide_svg(name: str) -> str:
    return (LUCIDE / f"{name}.svg").read_text()


def _rdp(points: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker simplification of an open polyline."""
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dx, dy = x2 - x1, y2 - y1
    norm = (dx * dx + dy * dy) ** 0.5 or 1e-9
    worst, idx = 0.0, 0
    for i in range(1, len(points) - 1):
        x0, y0 = points[i]
        d = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / norm
        if d > worst:
            worst, idx = d, i
    if worst <= eps:
        return [points[0], points[-1]]
    return _rdp(points[: idx + 1], eps)[:-1] + _rdp(points[idx:], eps)


_OUTLINES: dict[str, str] = {}


def icon_svg(name: str) -> str:
    """The Lucide icon with its strokes turned into filled outline shapes.

    Options+ draws key icons with a renderer that fills shapes and ignores strokes, so a
    stroke-only Lucide icon turns into solid blocks or vanishes. Logitech's own icons are
    filled outlines (fill-rule evenodd). This renders the icon large, traces the edge of
    the lines with contourpy and writes the result as one evenodd path.
    """
    if name in _OUTLINES:
        return _OUTLINES[name]
    import numpy as np
    import contourpy

    size = (24 + 2 * TRACE_PAD) * TRACE_SCALE
    src = lucide_svg(name).replace("currentColor", "#FFFFFF")
    src = src.replace('viewBox="0 0 24 24"', f'viewBox="{-TRACE_PAD} {-TRACE_PAD} {24 + 2 * TRACE_PAD} {24 + 2 * TRACE_PAD}"')
    png = subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size)],
                         input=src.encode(), capture_output=True, check=True).stdout
    alpha = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))[:, :, 3].astype(float) / 255
    lines = contourpy.contour_generator(z=alpha, line_type="Separate").lines(0.5)
    parts = []
    for ring in lines:
        pts = [(float(x), float(y)) for x, y in ring]
        if len(pts) < 4:
            continue
        # A closed ring starts and ends on the same point, which RDP cannot measure
        # against, so simplify its two halves separately.
        mid = len(pts) // 2
        pts = _rdp(pts[: mid + 1], 0.35)[:-1] + _rdp(pts[mid:], 0.35)
        if len(pts) < 4:
            continue
        coords = [f"{x / TRACE_SCALE - TRACE_PAD:.2f} {y / TRACE_SCALE - TRACE_PAD:.2f}" for x, y in pts]
        parts.append("M" + " L".join(coords) + " Z")
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none">\n'
           f'<path fill-rule="evenodd" clip-rule="evenodd" fill="#FFFFFF" d="{" ".join(parts)}"/>\n</svg>\n')
    _OUTLINES[name] = svg
    return svg


def render_icon(name: str, colour: str, px: int) -> Image.Image:
    """Render the outline version, so the previews show what the Keypad gets."""
    svg = icon_svg(name).replace("#FFFFFF", colour)
    png = subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px)],
                         input=svg.encode(), capture_output=True, check=True).stdout
    return Image.open(io.BytesIO(png)).convert("RGBA")


def render_key(label: str, icon: str, colour: str, px: int = KEY_PX) -> Image.Image:
    """Key image in the Options+ style: black, label on top, icon below."""
    img = Image.new("RGBA", (px, px), (0, 0, 0, 255))
    d = ImageDraw.Draw(img)
    size = round(px * 0.15)
    font = ImageFont.truetype(FONT, size)
    while d.textlength(label, font=font) > px * 0.94 and size > 8:
        size -= 1
        font = ImageFont.truetype(FONT, size)
    d.text((px / 2, px * 0.105), label, font=font, fill="white", anchor="mm")
    ic = render_icon(icon, colour, round(px * 0.62))
    img.alpha_composite(ic, (round((px - ic.width) / 2), round(px * 0.27)))
    return img


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def ict(label: str, icon: str, colour: str) -> str:
    """Editable icon layout, as Options+ writes it (areas are in percent)."""
    return json.dumps({
        "backgroundColor": argb("#000000"),
        "items": [
            {"$type": "Loupedeck.Service.ActionIconImageItem, LoupedeckShared",
             "image": base64.b64encode(icon_svg(icon).encode()).decode(),
             "imageFileName": f"{icon}.svg", "imageColor": argb(colour), "imageRotation": "None",
             "isVisible": True, "itemType": "Image",
             "area": {"x": 19, "y": 27, "width": 62, "height": 62}},
            {"$type": "Loupedeck.Service.ActionIconTextItem, LoupedeckShared",
             "text": label, "textColor": argb("#FFFFFF"), "fontSize": 5,
             "fontName": "Brown Logitech Pan Light", "isVisible": True, "itemType": "Text",
             "area": {"x": 0, "y": 0, "width": 100, "height": 21}},
        ],
    }, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- profile JSON
DICT_T = ("System.Collections.Generic.Dictionary`2[[System.String, System.Private.CoreLib],"
          "[System.String, System.Private.CoreLib]], System.Private.CoreLib")
KEY_DESC = ("Activate a keyboard shortcut with a single press or hold down for continuous use "
            "like a keyboard key")


def uid() -> str:
    return uuid.uuid4().hex.upper()


TEXT_PAUSE_MS = 150  # lets Claude Code's slash-command menu settle before Return


def macro(name: str, label: str, steps: list[tuple[str, object]]) -> dict:
    """A macro of steps: ("key", keyboardKey string), ("text", str) or ("sleep", ms)."""
    actions, cmds = [], []
    for kind, value in steps:
        if kind == "sleep":
            actions.append(f"$@Generic___@Sleep___{value}")
            continue
        n = uid()
        actions.append(n)
        if kind == "key":
            template, params = "$@Generic___@KeyboardKey", {"$type": DICT_T, "keyboardKey": value}
        else:
            template, params = "$@Generic___@SendText", {"$type": DICT_T, "text": value, "useClipboard": "false"}
        cmds.append({"$type": "Loupedeck.Service.MacroActionEditorCommand, LoupedeckService",
                     "name": n, "templateName": template, "actionParameters": params})
    return {
        "$type": "Loupedeck.Service.ApplicationProfileMacroCommand, LoupedeckService",
        "isCommand": True, "name": name, "displayName": label, "description": "",
        "groupName": "", "superGroupName": "@macro", "supportedOs": "All",
        "supportedModes": ["main"], "showAsSingleAction": False, "isMultiState": False,
        "actions": actions, "actionEditorCommands": cmds,
    }


def macro_steps(kind: str, key, mods: tuple) -> list[tuple[str, object]]:
    if kind == "prefix":
        return [("key", PREFIX), ("sleep", PREFIX_PAUSE_MS), ("key", keyboard_key(key, *mods))]
    if kind == "keys":
        steps: list[tuple[str, object]] = []
        for k, m in key:
            if steps:
                steps.append(("sleep", PREFIX_PAUSE_MS))
            steps.append(("key", keyboard_key(k, *m)))
        return steps
    if kind == "text":
        steps = [("text", key)]
        if "submit" in mods:
            steps += [("sleep", TEXT_PAUSE_MS), ("key", keyboard_key("return"))]
        return steps
    raise ValueError(kind)


def change_profile(name: str, label: str, profile_id: str) -> dict:
    return {
        "$type": "Loupedeck.Service.ApplicationProfileCommand, LoupedeckService",
        "isCommand": True, "name": name, "templateActionName": "$@Generic___@ChangeProfile",
        "actionParameters": {
            "$type": "Loupedeck.ActionEditorActionParameters, PluginApi",
            "parameters": {"$type": "Loupedeck.StringDictionaryNoCase, PluginApi",
                           "deviceType": KEYPAD, "applicationName": APP_BUNDLE,
                           "profileName": profile_id},
            "count": 3},
        "displayName": label, "description": "Switches current device profile to selected one",
        "groupName": "", "superGroupName": "@navigation", "isProfileAction": True,
        "isMultiState": False, "isResetCommand": False, "adjustmentName": None, "states": None,
    }


def profile_action(name: str, label: str, key: str, mods: tuple) -> dict:
    return {
        "$type": "Loupedeck.Service.ApplicationProfileCommand, LoupedeckService",
        "isCommand": True, "name": name, "templateActionName": "$@Generic___@KeyboardKey",
        "actionParameters": {
            "$type": "Loupedeck.ActionEditorActionParameters, PluginApi",
            "parameters": {"$type": "Loupedeck.StringDictionaryNoCase, PluginApi",
                           "keyboardKey": keyboard_key(key, *mods)},
            "count": 1},
        "displayName": label, "description": KEY_DESC, "groupName": "",
        "superGroupName": "@macro", "isProfileAction": True, "isMultiState": False,
        "isResetCommand": False, "adjustmentName": None, "states": None,
    }


class Actions:
    """Collects the actions, macros and icon files of one profile."""

    def __init__(self) -> None:
        self.macros: list[dict] = []
        self.actions: list[dict] = []
        self.files: dict[str, bytes] = {}

    def press(self, label, icon, colour, kind, key, mods, key_image=True) -> tuple[str, Image.Image]:
        if kind in ("prefix", "keys", "text"):
            short = uid()
            ref = f"$@Generic___@Macro___{short}"
            self.macros.append(macro(short, label, macro_steps(kind, key, mods)))
        elif kind == "profile":
            ref = f"$@Generic___@ProfileAction___{uid()}"
            self.actions.append(change_profile(ref, label, key))
        else:
            ref = f"$@Generic___@ProfileAction___{uid()}"
            self.actions.append(profile_action(ref, label, key, mods))
        img = render_key(label, icon, colour)
        if key_image:  # only the Keypad has screens; the Dialpad keeps the editable icon
            self.files[f"ActionImages/{ref}.png"] = png_bytes(img)
        self.files[f"ActionIcons/{ref}.ict"] = ict(label, icon, colour).encode()
        return ref, img


def control(cid: int, press: str | None = None, rotate: str | None = None) -> dict:
    return {"$type": "Loupedeck.Service.Devices.Loupedeck7Devices.ProfileLayoutControl7, LoupedeckService",
            "controlId": cid, "pressAction": press, "rotateAction": rotate}


def page(title: str, controls: list[dict]) -> dict:
    return {"$type": "Loupedeck.Service.Devices.Loupedeck7Devices.ProfileLayoutPage7, LoupedeckService",
            "name": uid(), "displayName": title, "description": None, "controls": controls}


def preview_entry(cid: int, ref: str, label: str, img: Image.Image | None) -> dict:
    entry = {"controlId": cid, "actionName": ref, "displayName": label, "description": KEY_DESC}
    if img is not None:
        small = img.resize((PREVIEW_PX, PREVIEW_PX), Image.LANCZOS)
        entry["image"] = base64.b64encode(png_bytes(small)).decode()
    else:
        entry["description"] = None
    return entry


def package(out: Path, device: str, profile_id: str, default_id: str, display_name: str,
            description: str, acts: Actions, press_pages: list[dict], rotate_pages: list[dict],
            preview: dict) -> Path:
    """Write one .lp5 file in the layout of Options+'s own exports.

    default_id names the app's default profile: the tmux profile, for both Keypad files.
    """
    workspace_id = uid()
    layout = {
        "$type": "Loupedeck.Service.Devices.Loupedeck7Devices.ProfileLayout7, LoupedeckService",
        "deviceType": device, "profileFlags": "None",
        "layoutModes": [{
            "$type": "Loupedeck.Service.Devices.Loupedeck7Devices.ProfileLayoutMode7, LoupedeckService",
            "deviceType": device, "modeName": "main", "parentModeName": None, "actions": None,
            "dynamicButtonPages": None, "dynamicEncoderPages": None,
            "workspaces": [{
                "$type": "Loupedeck.Service.Devices.Loupedeck7Devices.ProfileLayoutWorkspace7, LoupedeckService",
                "name": workspace_id, "displayName": "Workspace 1", "description": None,
                "pressPages": press_pages, "rotatePages": rotate_pages}],
            "homeWorkspaceName": workspace_id}],
    }
    profile = {
        "$type": "Loupedeck.Service.ApplicationProfile, LoupedeckService",
        "name": profile_id, "profileFlags": "None", "displayName": display_name,
        "description": description,
        "deviceType": device, "applicationName": APP_BUNDLE, "nativePluginName": None,
        "hasNativePlugin": False, "additionalNativePluginNames": [],
        "lastModifiedTimeUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f0Z"),
        "profileSettings": {"$type": "Loupedeck.DictionaryNoCase`1[[System.String, System.Private.CoreLib]], PluginApi"},
        "actionImages90": None, "actionImages60": None, "wheelImages": None, "actionColors": None,
        "layout": layout, "macroCommands": acts.macros, "macroAdjustments": [],
        "profileCommands": [], "profileAdjustments": [], "conversionHistory": None,
        "profileActions": acts.actions,
    }
    app = {
        "$type": "Loupedeck.Service.SupportedApplicationInfo, LoupedeckService",
        "name": APP_BUNDLE, "displayName": APP_NAME, "description": None, "deviceType": device,
        "nativePluginName": None, "hasNativePlugin": False, "processOrBundleName": APP_BUNDLE,
        "modes": [{"$type": "Loupedeck.Service.ApplicationMode, LoupedeckService",
                   "name": "main", "parentModeName": None, "displayName": "Main"}],
        "defaultProfileName": default_id, "isEnabled": True,
    }
    yaml = (f"type: Profile5\nname: {profile_id}\ndisplayName: {display_name}\n"
            "version: 1.0.0.0\ndescription: tmux navigation for WezTerm\nauthor: \n"
            "copyright: \nlicense: \nlicenseUrl: \nhomePageUrl: \nsupportPageUrl: \n"
            "moreContentUrl: \nicon16x16: \nicon32x32: \nicon48x48: \nicon256x256: \n"
            "minimumLoupedeckVersion: \nfilePath: \n")
    ordered = {
        "ApplicationInfo.json": json.dumps(app, indent=2).encode(),
        "ProfileInfo.json": json.dumps(profile, indent=2, ensure_ascii=False).encode(),
    }
    if WEZTERM_ICNS.exists():
        tmp = out / ".appicon.png"
        subprocess.run(["sips", "-s", "format", "png", "-Z", "256", str(WEZTERM_ICNS),
                        "--out", str(tmp)], capture_output=True, check=True)
        ordered["ApplicationIcon.png"] = tmp.read_bytes()
        tmp.unlink()
    ordered.update(acts.files)
    ordered["metadata/LoupedeckPackage.yaml"] = yaml.encode()
    ordered["metadata/ProfilePreview.json"] = json.dumps(preview, indent=2).encode()
    ordered["metadata/AdvancedInfo.json"] = json.dumps({"additionalPluginNames": []}, indent=2).encode()

    lp5 = out / f"{display_name}.lp5"
    with zipfile.ZipFile(lp5, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in ordered.items():
            z.writestr(name, data)
    return lp5


KEYPAD_PROFILES = [
    {"name": PROFILE_NAME, "id": TMUX_ID, "pages": lambda: PAGES, "short": "tmux",
     "description": "Navigate tmux windows, panes and sessions from the Keypad. "
                    "Ctrl+B is the prefix; resize keys repeat while held.",
     "legend": [("Panes", PANE), ("Windows", WINDOW), ("Create", CREATE), ("Resize (hold)", RESIZE),
                ("Sessions", SESSION), ("Tools", TOOL), ("Close / detach", DANGER), ("Claude", CLAUDE)]},
    {"name": CLAUDE_PROFILE_NAME, "id": CLAUDE_ID, "pages": lambda: CLAUDE_PAGES, "short": "Claude",
     "description": "Claude Code in the active WezTerm pane: answer prompts, run slash "
                    "commands and toggle views.",
     "legend": [("Choose", PANE), ("Confirm", CREATE), ("Stop / clear", DANGER), ("Mode", RESIZE),
                ("Slash commands", SLASH), ("Views", SESSION), ("Input", TOOL), ("tmux", WINDOW)]},
]


def build_keypad(out: Path, spec: dict) -> Path:
    acts = Actions()
    pages, preview, key_images = [], [], []
    page_list = spec["pages"]()
    for p_index, (title, keys) in enumerate(page_list):
        controls, imgs = [], []
        for cid, (label, icon, colour, kind, key, mods, _doc) in enumerate(keys):
            ref, img = acts.press(label, icon, colour, kind, key, mods)
            imgs.append(img)
            controls.append(control(cid, press=ref))
            if p_index == 0:
                preview.append(preview_entry(cid, ref, label, img))
        key_images.append(imgs)
        pages.append(page(title, controls))
    lp5 = package(out, KEYPAD, spec["id"], TMUX_ID, spec["name"], spec["description"],
                  acts, pages, [], {"buttonPages": preview, "encoderPages": []})
    write_previews(out, spec, page_list, key_images)
    return lp5


def build_dialpad(out: Path) -> Path:
    acts = Actions()
    buttons, button_preview, button_imgs = [], [], []
    for cid, (label, icon, colour, kind, key, mods, _doc) in enumerate(DIAL_BUTTONS):
        ref, img = acts.press(label, icon, colour, kind, key, mods, key_image=False)
        buttons.append(control(cid, press=ref))
        button_preview.append(preview_entry(cid, ref, label, img))
        button_imgs.append(img)
    # The dial (control 0) and roller (control 1) keep no action.
    lp5 = package(out, DIALPAD, DIALPAD_ID, DIALPAD_ID, f"{PROFILE_NAME} Dialpad",
                  "tmux from the Dialpad: the four buttons zoom, cycle panes and pick "
                  "windows or sessions. The dial and roller have no action.",
                  acts, [page("Page (1)", buttons)], [page("Dial Page", [control(0), control(1)])],
                  {"buttonPages": button_preview, "encoderPages": []})
    write_dialpad_preview(out, button_imgs)
    return lp5


# ---------------------------------------------------------------- preview screens
def keypad(title: str, page_no: int, n_pages: int, imgs: list[Image.Image], key_px: int = 150) -> Image.Image:
    """Mock-up of the Keypad: 3x3 LCD keys, page title and page dots."""
    gap, pad, head = 22, 34, 70
    w = pad * 2 + key_px * 3 + gap * 2
    h = head + pad + key_px * 3 + gap * 2 + 74
    img = Image.new("RGBA", (w, h), (24, 24, 27, 255))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, w - 8, h - 8), 36, fill=(44, 44, 48, 255), outline=(70, 70, 76, 255), width=2)
    f_title = ImageFont.truetype(FONT, 30)
    d.text((w / 2, 44), f"Page {page_no} · {title}", font=f_title, fill="white", anchor="mm")
    mask = Image.new("L", (key_px, key_px), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, key_px - 1, key_px - 1), 18, fill=255)
    for i, k in enumerate(imgs):
        r, c = divmod(i, 3)
        x, y = pad + c * (key_px + gap), head + r * (key_px + gap)
        d.rounded_rectangle((x - 5, y - 5, x + key_px + 5, y + key_px + 5), 22, fill=(18, 18, 20, 255))
        img.paste(k.resize((key_px, key_px), Image.LANCZOS), (x, y), mask)
    # Page buttons and dots along the bottom, as on the device.
    by = h - 52
    f_btn = ImageFont.truetype(FONT, 26)
    for x, ch in ((pad + 40, "‹"), (w - pad - 40, "›")):
        d.rounded_rectangle((x - 34, by - 20, x + 34, by + 20), 14, fill=(30, 30, 33, 255))
        d.text((x, by - 2), ch, font=f_btn, fill=(200, 200, 205, 255), anchor="mm")
    n = n_pages
    for i in range(n):
        cx = w / 2 + (i - (n - 1) / 2) * 26
        d.ellipse((cx - 6, by - 6, cx + 6, by + 6), fill="white" if i == page_no - 1 else (90, 90, 96, 255))
    return img


def write_previews(out: Path, spec: dict, page_list: list, key_images: list[list[Image.Image]]) -> None:
    shots = []
    for i, ((title, _), imgs) in enumerate(zip(page_list, key_images), start=1):
        shot = keypad(title, i, len(page_list), imgs)
        shot.convert("RGB").save(out / f"{spec['short']} - Page {i} - {title.replace('&', 'and')}.png")
        shots.append(shot)
    # Overview: all pages side by side, with a colour legend.
    sw, sh = shots[0].size
    gap = 30
    legend_h = 70
    rows = (len(shots) + 1) // 2
    sheet = Image.new("RGB", (sw * 2 + gap * 3, sh * rows + gap * (rows + 1) + legend_h), (16, 16, 18))
    for i, s in enumerate(shots):
        r, c = divmod(i, 2)
        sheet.paste(s.convert("RGB"), (gap + c * (sw + gap), gap + r * (sh + gap)))
    d = ImageDraw.Draw(sheet)
    f = ImageFont.truetype(FONT, 24)
    items = spec["legend"]
    f = ImageFont.truetype(FONT, 22)
    x, y = gap + 10, sheet.height - legend_h + 10
    for name, col in items:
        d.rounded_rectangle((x, y + 6, x + 26, y + 32), 6, fill=col)
        d.text((x + 36, y + 19), name, font=f, fill="white", anchor="lm")
        x += 50 + d.textlength(name, font=f) + 8
    sheet.save(out / f"{spec['short']} - Overview.png")


def write_dialpad_preview(out: Path, button_imgs: list[Image.Image]) -> None:
    """Schematic of the Dialpad: four buttons; the roller and dial have no action."""
    w, h, k = 900, 520, 150
    img = Image.new("RGB", (w, h), (16, 16, 18))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((10, 10, w - 10, h - 10), 40, fill=(44, 44, 48), outline=(70, 70, 76), width=2)
    f_title, f, f_small = (ImageFont.truetype(FONT, s) for s in (30, 24, 19))
    d.text((w / 2, 46), "Dialpad · tmux", font=f_title, fill="white", anchor="mm")
    mask = Image.new("L", (k, k), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, k - 1, k - 1), 18, fill=255)
    for i, b in enumerate(button_imgs):
        r, c = divmod(i, 2)
        x, y = 50 + c * (k + 24), 100 + r * (k + 44)
        img.paste(b.resize((k, k), Image.LANCZOS), (x, y), mask)
        d.text((x + k / 2, y + k + 16), f"Button {i + 1}", font=f_small, fill=(170, 170, 176), anchor="mm")
    # Roller
    rx = 430
    d.rounded_rectangle((rx, 110, rx + 46, 420), 22, fill=(28, 28, 31), outline=(90, 90, 96), width=2)
    for yy in range(130, 405, 14):
        d.line((rx + 10, yy, rx + 36, yy), fill=(70, 70, 76), width=2)
    grey = (120, 120, 128)
    d.text((rx + 23, 95), "Roller", font=f_small, fill=grey, anchor="mb")
    d.text((rx + 23, 438), "no action", font=f_small, fill=grey, anchor="mt")
    # Dial
    cx, cy, rr = 690, 265, 150
    d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(30, 30, 33), outline=(120, 120, 128), width=4)
    d.ellipse((cx - rr + 26, cy - rr + 26, cx + rr - 26, cy + rr - 26), outline=(70, 70, 76), width=2)
    d.text((cx, cy - 12), "Dial", font=f, fill=grey, anchor="mm")
    d.text((cx, cy + 22), "no action", font=f_small, fill=grey, anchor="mm")
    d.text((w / 2, h - 32), "Button numbers follow the controls in Options+; check which physical button is which.",
           font=f_small, fill=(150, 150, 156), anchor="mm")
    img.save(out / "Dialpad.png")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=HERE / "build")
    out = ap.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    for spec in KEYPAD_PROFILES:
        print(build_keypad(out, spec))
    print(build_dialpad(out))


if __name__ == "__main__":
    main()
