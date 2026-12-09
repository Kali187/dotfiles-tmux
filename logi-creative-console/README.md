# tmux profile for the MX Creative Console

`build_profile.py` builds three Logi Options+ profiles:

- `build/tmux (WezTerm).lp5` for the Keypad (9 screen keys, 4 pages), the default;
- `build/Claude (WezTerm).lp5`, a second Keypad profile for Claude Code (3 pages);
- `build/tmux (WezTerm) Dialpad.lp5` for the Dialpad's 4 buttons.

All belong to WezTerm, so the console switches to them when WezTerm is the front app.
On the Keypad, **Claude keys** (tmux page 4) and **tmux keys** (bottom right on every
Claude page) switch between the two Keypad profiles. The profiles have fixed ids, so these
keys keep working after a rebuild.

## Import

1. Run `python3 build_profile.py` (it needs `rsvg-convert` and Pillow).
2. In Logi Options+, open the MX Creative Console Keypad.
3. Open the profile menu and choose **Import profile**.
4. Pick `build/tmux (WezTerm).lp5`.
5. Import `build/Claude (WezTerm).lp5` on the Keypad too.
6. Do the same for the Dialpad with `build/tmux (WezTerm) Dialpad.lp5`.

Before re-importing, delete the older copy of a profile in Options+, so no duplicate is left.

`build/` is not in git. A copy of each file goes in iCloud Drive, `Logi Options - PRofiles`.

## How the keys work

- Most keys run a macro: Ctrl+B (the tmux prefix), a 40 ms pause, then the command key.
- **Grow up**, **Grow left** and **Grow down** send Option+K/H/J, the tmux root bindings
  `M-k/h/j`. Hold one to keep resizing. WezTerm treats Left Option as Alt, so these keys reach tmux.
- **Grow right** sends prefix L instead (resize by 5 cells per press). WezTerm binds Option+L to
  its launcher, so `M-l` never reaches tmux.
- **Close pane** and **Close window** ask y/n in tmux before they close anything.

## Pages

| Page | Keys (rows of three) |
| --- | --- |
| 1 Navigate | Prev window · Pane up · Next window / Pane left · Zoom pane · Pane right / Pick window · Pane down · Last pane |
| 2 Split & arrange | Split right · Split down · New window / Swap back · Even out · Swap on / To window · Rename win · Close pane |
| 3 Resize & copy | Copy mode · Grow up · Paste / Grow left · Pane numbers · Grow right / Sidebar · Grow down · Close window |
| 4 Sessions | Pick session · New session · Last session / Prev session · Command · Next session / Claude asks · Rename sess · Detach |

## Claude profile

| Page | Keys (rows of three) |
| --- | --- |
| 1 Answer | Choice up · Confirm · Choice down / Stop / No · Mode · New line / Claude asks · Clear input · tmux keys |
| 2 Session | Compact · Context · Usage / Model · Resume · Rewind / Transcript · Tasks · tmux keys |
| 3 Tools | Wrap up · Code review · Simplify / Edit prompt · Paste image · History / Background · Clear chat · tmux keys |

- Permission prompts: **Choice up/down** move between the options, **Confirm** (Return) picks
  one, and **Stop / No** (Esc) declines. Esc also interrupts Claude while it works.
- **Mode** is Shift+Tab, which cycles the permission modes. **New line** is Ctrl+J, which
  works inside tmux, unlike Shift+Enter.
- Slash-command keys type the command, wait 150 ms for the menu, then press Return.
  **Clear chat** types `/clear` without Return; press **Confirm** to run it.
- **Background** sends Ctrl+B twice, because tmux takes the first one as its prefix.
- The keys follow the Claude Code docs (interactive mode and commands pages, 9 Dec 2026).

## Icons

Options+ draws key icons with a renderer that fills shapes and ignores strokes. Lucide icons
are stroke-only, so `icon_svg()` renders each one large, traces the line edges with
contourpy and stores one filled outline path, as Logitech's own icons are built.

## Dialpad

| Control | Action |
| --- | --- |
| Button 1 | Zoom pane |
| Button 2 | Next pane |
| Button 3 | Pick window |
| Button 4 | Pick session |

The dial and roller have no action in this profile. Button numbers follow the control numbers
in Options+, which shows which physical button is which.

The preview PNGs in `build/` show each Keypad page per profile, an overview per profile
and a Dialpad schematic.

## Changing it

Edit the `PAGES`, `CLAUDE_PAGES` and `DIAL_BUTTONS` lists in `build_profile.py`: label, Lucide icon name, colour, kind, key and
modifiers. Icons come from the Lucide set in iCloud Drive (`-ASSETS-ICONS/lucide-icons`).
The bindings match `~/.config/tmux/tmux.conf` and its plugins (pain-control, sessionist,
sidebar). Change a binding there, and change it here too.
