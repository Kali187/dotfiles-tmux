# tmux profile for the MX Creative Console

`build_profile.py` builds two Logi Options+ profiles, one for each half of the console:

- `build/tmux (WezTerm).lp5` for the Keypad (9 screen keys, 4 pages);
- `build/tmux (WezTerm) Dialpad.lp5` for the Dialpad (dial, roller and 4 buttons).

Both belong to WezTerm, so the console switches to them when WezTerm is the front app.

## Import

1. Run `python3 build_profile.py` (it needs `rsvg-convert` and Pillow).
2. In Logi Options+, open the MX Creative Console Keypad.
3. Open the profile menu and choose **Import profile**.
4. Pick `build/tmux (WezTerm).lp5`.
5. Do the same for the Dialpad with `build/tmux (WezTerm) Dialpad.lp5`.

`build/` is not in git. A copy of each file goes in iCloud Drive, `Logi Options - PRofiles`.

## How the keys work

- Most keys run a macro: Ctrl+B (the tmux prefix), a 40 ms pause, then the command key.
- The four **Grow** keys send Option+H/J/K/L, the tmux root bindings `M-h/j/k/l`.
  Hold one to keep resizing. WezTerm treats Left Option as Alt, so these keys reach tmux.
- **Close pane** and **Close window** ask y/n in tmux before they close anything.

## Pages

| Page | Keys (rows of three) |
| --- | --- |
| 1 Navigate | Prev window · Pane up · Next window / Pane left · Zoom pane · Pane right / Pick window · Pane down · Last pane |
| 2 Split & arrange | Split right · Split down · New window / Swap back · Even out · Swap on / To window · Rename win · Close pane |
| 3 Resize & copy | Copy mode · Grow up · Paste / Grow left · Pane numbers · Grow right / Sidebar · Grow down · Close window |
| 4 Sessions | Pick session · New session · Last session / Prev session · Command · Next session / Claude asks · Rename sess · Detach |

## Dialpad

| Control | Action |
| --- | --- |
| Dial | turn left: previous window · turn right: next window |
| Roller | roll up: pane above · roll down: pane below |
| Button 1 | Zoom pane |
| Button 2 | Next pane |
| Button 3 | Pick window |
| Button 4 | Pick session |

Each dial or roller step sends Ctrl+B and the key. Button numbers follow the control numbers
in Options+, which shows which physical button is which.

The preview PNGs in `build/` show each Keypad page and a Dialpad schematic.

## Changing it

Edit the `PAGES`, `DIAL_BUTTONS` and `DIAL_ROTATE` lists in `build_profile.py`: label, Lucide icon name, colour, kind, key and
modifiers. Icons come from the Lucide set in iCloud Drive (`-ASSETS-ICONS/lucide-icons`).
The bindings match `~/.config/tmux/tmux.conf` and its plugins (pain-control, sessionist,
sidebar). Change a binding there, and change it here too.
