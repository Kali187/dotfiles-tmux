#!/usr/bin/env python3
"""Build Logi Options+ profiles (.lp5) for the MX Creative Console that drive tmux.

The profile is tied to WezTerm (com.github.wez.wezterm), so the Keypad switches to it
whenever WezTerm is the front app. Most keys run a macro: the tmux prefix (Ctrl+B), a short
pause, then the command key. The resize keys send Option+H/J/K/L directly (tmux root
bindings M-h/j/k/l), so holding them keeps resizing.

The .lp5 format follows the owner's own exported vscode.lp5: a zip holding
ApplicationInfo.json, ProfileInfo.json, ActionImages/*.png (192 px key images),
ActionIcons/*.ict (editable icon layouts) and metadata/*. The dial and roller use
the MacroAdjustment format of Logitech's own Figma Dialpad profile (actionsLeft/Right).

Usage: build_profile.py [--out DIR]
Writes "tmux (WezTerm).lp5" (Keypad) and "tmux (WezTerm) Dialpad.lp5", plus a
preview PNG per Keypad page, an overview sheet and a Dialpad schematic.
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
}
# Logi's cross-platform key names (Windows virtual-key style).
CODE = {"-": "OemMinus", "[": "Oem4", "]": "Oem6", ";": "Oem1", ",": "OemComma",
        "tab": "Tab", "space": "Space"}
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
    label = key.upper() if len(key) == 1 else key.capitalize()
    disp = "+".join([MODS[m][1] for m in disp_order] + [label])
    flags = sum(MODS[m][2] for m in mods)
    if "ctrl" in mods and key.isalpha():
        chars = chr(ord(key) - 96)  # control character, e.g. Ctrl+B -> \x02
    elif "opt" in mods:
        chars = OPTION.get(key, "")
    elif "shift" in mods:
        chars = SHIFTED.get(key, key.upper())
    else:
        chars = {"tab": "\t", "space": " "}.get(key, key)
    return f"{code}___{LCID}___{disp}___mac-{KC[key]}{SEP}{flags}{SEP}{chars}{SEP}{LAYOUT}"


PREFIX = keyboard_key("b", "ctrl")

# ---------------------------------------------------------------- the layout
# Colours (RGB) by kind of action.
PANE, WINDOW, CREATE, RESIZE, SESSION, DANGER, TOOL = (
    "#4FC3F7", "#FFB74D", "#81C784", "#B39DDB", "#4DB6AC", "#EF5350", "#ECEFF1")

# Each key: (label, lucide icon, colour, kind, key, mods, tmux action for the docs)
#   kind "prefix" = Ctrl+B then key; "hold" = single shortcut, repeats while held.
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
        ("Grow right", "arrow-right-from-line", RESIZE, "hold", "l", ("opt",), "resize-pane -R 1 (M-l), hold"),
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
        ("Rename sess", "pencil-line", SESSION, "prefix", "4", ("shift",), "rename-session prompt (prefix $)"),
        ("Detach", "log-out", DANGER, "prefix", "d", (), "detach-client"),
    ]),
]

# Dialpad: four buttons (control 0-3) and two rotating controls (0 = dial, 1 = roller).
# Options+ shows which physical button is which control; the preview is a schematic.
DIAL_BUTTONS = [
    ("Zoom pane", "maximize-2", PANE, "prefix", "z", (), "resize-pane -Z (toggle)"),
    ("Next pane", "square-dashed-mouse-pointer", PANE, "prefix", "o", (), "select-pane -t :.+"),
    ("Pick window", "layout-list", WINDOW, "prefix", "w", (), "choose-tree -Zw"),
    ("Pick session", "layers", SESSION, "prefix", "s", (), "choose-tree -Zs"),
]
# (label, icon, colour, left turn (key, mods), right turn (key, mods), docs)
DIAL_ROTATE = [
    ("Windows", "chevrons-left-right", WINDOW, ("p", ()), ("n", ()), "turn: previous-window / next-window"),
    ("Panes", "chevrons-up-down", PANE, ("k", ()), ("j", ()), "roll: select-pane -U / -D"),
]

# ---------------------------------------------------------------- images
KEY_PX = 192
PREVIEW_PX = 116


def argb(hex_rgb: str, alpha: int = 255) -> int:
    return (alpha << 24) | int(hex_rgb.lstrip("#"), 16)


def icon_svg(name: str) -> str:
    return (LUCIDE / f"{name}.svg").read_text()


def render_icon(name: str, colour: str, px: int) -> Image.Image:
    svg = icon_svg(name).replace("currentColor", colour)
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


def macro(name: str, label: str, key: str, mods: tuple) -> dict:
    a, b = uid(), uid()
    return {
        "$type": "Loupedeck.Service.ApplicationProfileMacroCommand, LoupedeckService",
        "isCommand": True, "name": name, "displayName": label, "description": "",
        "groupName": "", "superGroupName": "@macro", "supportedOs": "All",
        "supportedModes": ["main"], "showAsSingleAction": False, "isMultiState": False,
        "actions": [a, f"$@Generic___@Sleep___{PREFIX_PAUSE_MS}", b],
        "actionEditorCommands": [
            {"$type": "Loupedeck.Service.MacroActionEditorCommand, LoupedeckService", "name": n,
             "templateName": "$@Generic___@KeyboardKey",
             "actionParameters": {"$type": DICT_T, "keyboardKey": k}}
            for n, k in ((a, PREFIX), (b, keyboard_key(key, *mods)))
        ],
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
        self.adjustments: list[dict] = []
        self.actions: list[dict] = []
        self.files: dict[str, bytes] = {}

    def press(self, label, icon, colour, kind, key, mods, key_image=True) -> tuple[str, Image.Image]:
        if kind == "prefix":
            short = uid()
            ref = f"$@Generic___@Macro___{short}"
            self.macros.append(macro(short, label, key, mods))
        else:
            ref = f"$@Generic___@ProfileAction___{uid()}"
            self.actions.append(profile_action(ref, label, key, mods))
        img = render_key(label, icon, colour)
        if key_image:  # only the Keypad has screens; the Dialpad keeps the editable icon
            self.files[f"ActionImages/{ref}.png"] = png_bytes(img)
        self.files[f"ActionIcons/{ref}.ict"] = ict(label, icon, colour).encode()
        return ref, img

    def rotate(self, label, icon, colour, left, right) -> str:
        """A dial or roller: each tick left or right sends Ctrl+B and a key."""
        short = uid()
        ref = f"$@Generic___@MacroAdjustment___{short}"
        cmds, sides = [], []
        for key, mods in (left, right):
            a, b = uid(), uid()
            cmds += [{"$type": "Loupedeck.Service.MacroActionEditorCommand, LoupedeckService",
                      "name": n, "templateName": "$@Generic___@KeyboardKey",
                      "actionParameters": {"$type": DICT_T, "keyboardKey": k}}
                     for n, k in ((a, PREFIX), (b, keyboard_key(key, *mods)))]
            sides.append([a, b])
        self.adjustments.append({
            "$type": "Loupedeck.Service.ApplicationProfileMacroAdjustment, LoupedeckService",
            "isCommand": False, "name": short, "displayName": label, "description": "",
            "groupName": "", "superGroupName": "@macro", "supportedOs": "All",
            "supportedModes": ["main"], "showAsSingleAction": False,
            "actionEditorCommands": cmds, "actionsBefore": [""],
            "actionsLeft": sides[0], "actionsRight": sides[1], "actionsReset": []})
        self.files[f"ActionIcons/{ref}.ict"] = ict(label, icon, colour).encode()
        return ref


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


def package(out: Path, device: str, display_name: str, description: str, acts: Actions,
            press_pages: list[dict], rotate_pages: list[dict], preview: dict) -> Path:
    """Write one .lp5 file in the layout of Options+'s own exports."""
    profile_id, workspace_id = uid(), uid()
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
        "layout": layout, "macroCommands": acts.macros, "macroAdjustments": acts.adjustments,
        "profileCommands": [], "profileAdjustments": [], "conversionHistory": None,
        "profileActions": acts.actions,
    }
    app = {
        "$type": "Loupedeck.Service.SupportedApplicationInfo, LoupedeckService",
        "name": APP_BUNDLE, "displayName": APP_NAME, "description": None, "deviceType": device,
        "nativePluginName": None, "hasNativePlugin": False, "processOrBundleName": APP_BUNDLE,
        "modes": [{"$type": "Loupedeck.Service.ApplicationMode, LoupedeckService",
                   "name": "main", "parentModeName": None, "displayName": "Main"}],
        "defaultProfileName": profile_id, "isEnabled": True,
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


def build_keypad(out: Path) -> Path:
    acts = Actions()
    pages, preview, key_images = [], [], []
    for p_index, (title, keys) in enumerate(PAGES):
        controls, imgs = [], []
        for cid, (label, icon, colour, kind, key, mods, _doc) in enumerate(keys):
            ref, img = acts.press(label, icon, colour, kind, key, mods)
            imgs.append(img)
            controls.append(control(cid, press=ref))
            if p_index == 0:
                preview.append(preview_entry(cid, ref, label, img))
        key_images.append(imgs)
        pages.append(page(title, controls))
    lp5 = package(out, KEYPAD, PROFILE_NAME,
                  "Navigate tmux windows, panes and sessions from the Keypad. "
                  "Ctrl+B is the prefix; resize keys repeat while held.",
                  acts, pages, [], {"buttonPages": preview, "encoderPages": []})
    write_previews(out, key_images)
    return lp5


def build_dialpad(out: Path) -> Path:
    acts = Actions()
    buttons, button_preview, button_imgs = [], [], []
    for cid, (label, icon, colour, kind, key, mods, _doc) in enumerate(DIAL_BUTTONS):
        ref, img = acts.press(label, icon, colour, kind, key, mods, key_image=False)
        buttons.append(control(cid, press=ref))
        button_preview.append(preview_entry(cid, ref, label, img))
        button_imgs.append(img)
    rotates, rotate_preview = [], []
    for cid, (label, icon, colour, left, right, _doc) in enumerate(DIAL_ROTATE):
        ref = acts.rotate(label, icon, colour, left, right)
        rotates.append(control(cid, rotate=ref))
        rotate_preview.append(preview_entry(cid, ref, label, render_key(label, icon, colour)))
    lp5 = package(out, DIALPAD, f"{PROFILE_NAME} Dialpad",
                  "tmux from the Dialpad: the dial steps through windows, the roller "
                  "through panes, and the four buttons zoom and pick.",
                  acts, [page("Page (1)", buttons)], [page("Dial Page", rotates)],
                  {"buttonPages": button_preview, "encoderPages": rotate_preview})
    write_dialpad_preview(out, button_imgs)
    return lp5


# ---------------------------------------------------------------- preview screens
def keypad(title: str, page_no: int, imgs: list[Image.Image], key_px: int = 150) -> Image.Image:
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
    n = len(PAGES)
    for i in range(n):
        cx = w / 2 + (i - (n - 1) / 2) * 26
        d.ellipse((cx - 6, by - 6, cx + 6, by + 6), fill="white" if i == page_no - 1 else (90, 90, 96, 255))
    return img


def write_previews(out: Path, key_images: list[list[Image.Image]]) -> None:
    shots = []
    for i, ((title, _), imgs) in enumerate(zip(PAGES, key_images), start=1):
        shot = keypad(title, i, imgs)
        shot.convert("RGB").save(out / f"Page {i} - {title.replace('&', 'and')}.png")
        shots.append(shot)
    # Overview: all pages side by side, with a colour legend.
    sw, sh = shots[0].size
    gap = 30
    legend_h = 70
    sheet = Image.new("RGB", (sw * 2 + gap * 3, sh * 2 + gap * 3 + legend_h), (16, 16, 18))
    for i, s in enumerate(shots):
        r, c = divmod(i, 2)
        sheet.paste(s.convert("RGB"), (gap + c * (sw + gap), gap + r * (sh + gap)))
    d = ImageDraw.Draw(sheet)
    f = ImageFont.truetype(FONT, 24)
    items = [("Panes", PANE), ("Windows", WINDOW), ("Create", CREATE), ("Resize (hold)", RESIZE),
             ("Sessions", SESSION), ("Tools", TOOL), ("Close / detach", DANGER)]
    x, y = gap + 10, sheet.height - legend_h + 10
    for name, col in items:
        d.rounded_rectangle((x, y + 6, x + 26, y + 32), 6, fill=col)
        d.text((x + 36, y + 19), name, font=f, fill="white", anchor="lm")
        x += 50 + d.textlength(name, font=f) + 20
    sheet.save(out / "Overview - all pages.png")


def write_dialpad_preview(out: Path, button_imgs: list[Image.Image]) -> None:
    """Schematic of the Dialpad: four buttons, the roller and the dial."""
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
    roll = DIAL_ROTATE[1]
    d.text((rx + 23, 95), "▲ " + "Pane up", font=f_small, fill=roll[2], anchor="mb")
    d.text((rx + 23, 438), "▼ " + "Pane down", font=f_small, fill=roll[2], anchor="mt")
    # Dial
    cx, cy, rr = 690, 265, 150
    d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(30, 30, 33), outline=(120, 120, 128), width=4)
    d.ellipse((cx - rr + 26, cy - rr + 26, cx + rr - 26, cy + rr - 26), outline=(70, 70, 76), width=2)
    dial = DIAL_ROTATE[0]
    ic = render_icon(dial[1], dial[2], 84)
    img.paste(ic, (cx - 42, cy - 70), ic)
    d.text((cx, cy + 34), "Dial", font=f, fill="white", anchor="mm")
    d.text((cx, cy + 66), "◀ Prev window · Next window ▶", font=f_small, fill=dial[2], anchor="mm")
    d.text((w / 2, h - 32), "Button numbers follow the controls in Options+; check which physical button is which.",
           font=f_small, fill=(150, 150, 156), anchor="mm")
    img.save(out / "Dialpad.png")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=HERE / "build")
    out = ap.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    print(build_keypad(out))
    print(build_dialpad(out))


if __name__ == "__main__":
    main()
