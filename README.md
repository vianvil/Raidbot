# RaidBot

Daily rewards and Demon Lord Clan Boss for Raid: Shadow Legends, on Windows.

**Heads up:** Plarium's terms don't allow automation tools, and accounts can be banned for using them.

## Start

1. Right-click `RaidBot.zip` → **Extract All...** (don't run it from inside the zip).
2. Open the extracted folder and double-click **`start.bat`**.
   - If Windows says "Windows protected your PC", click **More info → Run anyway**.
   - No Python? It offers to download and install it for you (one time, about 25 MB).
   - It installs its add-ons, offers a desktop shortcut, then opens the RaidBot window.
3. The **Setup** tab lists every step with a tick when it's done. Each step's **Open** button
   takes you to where it's done: game window, accounts, Clan Boss on/off, home-screen captures,
   reward buttons, Clan Boss routes, damage reading, a test run, and the daily schedule.

## The window

| Tab | What's there |
|---|---|
| Run | Run everything / Rewards only / Clan Boss only, Stop (F10), live activity, today's Clan Boss damage |
| Setup | the checklist |
| Debug | which window is the game, what the bot sees, detailed log, debug report, updates |
| Accounts | add, edit, reorder accounts; record how to switch to each in Plarium Play; which one is logged in now |
| Buttons | home-screen captures and reward buttons with thumbnails; **Show what the bot sees** |
| Clan Boss | on/off, record and replay routes, damage box and digits |
| Settings | game window and size, start command, daily schedule, advanced options |

The command line still works for anything (`start.bat run`, `python main.py -h`), and the
daily scheduled run uses it.

## Daily rewards: the sweep

Rewards move around with every event, so there's no fixed path. You teach RaidBot what
reward things LOOK like, and it finds them anywhere on screen:

| Kind | Examples |
|---|---|
| badge | the red dot / "!" on an icon or tab |
| collect | the words Collect, Claim, Collect all, Get, Free, OK, Tap to continue |
| close | X buttons |
| avoid (optional) | gem icon, price, Buy: a button next to one is never pressed |

Each run it opens everything with a badge, presses every safe Collect-type button it sees
(also on tabs with a badge), closes the window, and moves on. No badges, no clicks.
It skips greyed-out buttons, gives up on buttons that do nothing, and stops at
`rewards.max_clicks` clicks.

A new event with a new-looking button? **Buttons** tab → **+ Add sample**, and check with
**Show what the bot sees** (green = it'll press, grey = it'll skip, with the reason).

## Demon Lord Clan Boss: buttons found on screen

The bot finds each Demon Lord button by its picture and clicks it, just like the reward sweep.
None of your own clicks are recorded, so a jumpy trackpad can't spoil anything.

On the **Clan Boss** tab, capture each button once: go to that screen in the game, press **Capture**,
and drag a box round the button on the screenshot. Fine-tune the box with the **arrow keys**
(**Shift + arrows** resizes, **Ctrl** moves 10 px), then press **Enter**. Tick *Capture 5 seconds
after pressing* if you need time to open a menu first. **Find** shows whether the bot can see a button.

| Button | Where |
|---|---|
| Battle | home screen |
| Clan Boss | the Battle map (the bot scrolls the map to find it) |
| Demon Lord | Clan Boss screen |
| your difficulty | Demon Lord page (the bot scrolls the list to find it) |
| Battle | Demon Lord page |
| Start | team screen |
| results marker | results screen, e.g. its title |
| leave results | results screen: the button back to the Demon Lord page |

Box the **whole** difficulty button, not just its name: "NIGHTMARE" alone also appears in
"ULTRA-NIGHTMARE". The Capture dialog warns you if a box looks like something else on the screen.
If the game doesn't react to a click, the bot clicks again. If it's out of keys, it stops.

**Check all buttons** (Clan Boss tab) walks from the home screen to the Demon Lord page for each
difficulty you use, without fighting, and shows how well every button matched: OK, Weak (capture it
again soon) or Problem (capture it again). Run it after a Raid update. Start, the results screen and
leaving it only appear in a fight, so the check shows how they matched on your last real run.
Double-click a row to capture that button again.

## Routes (the old way)

Still there if you prefer them (Clan Boss tab, *Use: Recorded routes*).

These menus don't move, so you play each one once while RaidBot records it:
clicks, drags and scrolls, with a small snapshot of each spot. On replay it waits for each
snapshot to appear before clicking, so slow loading and scrolled menus are fine.

Record them on the **Clan Boss** tab. While recording: **F9** undoes the last step, **F8** stops.

If the game changes a menu, re-record just that route: `python main.py record cb_fight`
(`python main.py routes` lists them, `python main.py play NAME` replays one to check it).
Routes are tied to the game window size you recorded at.

## Switching accounts (Plarium Play, no passwords)

RaidBot never stores logins. It uses the accounts you've already logged in to **Plarium Play**:

1. Log each account in to Plarium Play yourself, so you can switch between them there.
2. On the **Accounts** tab, pick an account and press **Record switch to this account**.
   Do the clicks you normally would (e.g. open Plarium Play, your profile, pick the account, Play)
   and press **F8** after the last one. Clicks anywhere on screen are recorded, not just in the game.
3. Press **Test switch** to watch it replay. After the last click the bot waits for the game to load.

Record one switch per account, starting each time from a *different* account. Only needed with
more than one account. From the command line: `python main.py record switch_alt1`.
If Plarium Play's layout changes, re-record the switch. Older versions saved passwords in Windows
Credential Manager; RaidBot deletes those the first time this version opens.

After that, start it from the desktop shortcut or `start.bat`.
Move the mouse to the top-left corner of the screen to stop the bot at any time.

## Files

| Path | What |
|---|---|
| `start.bat` | double-click to start (sets everything up the first time) |
| `app.py`, `raidbot/app.py` | the RaidBot window |
| `main.py` | menu and commands (`python main.py -h`) |
| `raidbot/wizard.py` | setup wizard |
| `raidbot/runner.py` | the routines and route playback |
| `raidbot/vision.py` | screenshots and finding buttons |
| `raidbot/window.py` | finding, sizing and focusing the game window |
| `raidbot/recorder.py`, `routes.py` | recording and storing routes |
| `raidbot/targets.py` | reward buttons: badges, Collect, X, avoid |
| `raidbot/catalog.py` | the few single captures still needed |
| `raidbot/ocr.py`, `tools.py` | reading damage numbers, capture helpers |
| `raidbot/configgen.py`, `tally.py` | settings file, daily damage tally |
| `config.yaml` | your settings (created on first run) |
| `recordings/`, `templates/`, `glyphs/`, `state/`, `logs/` | your routes, captures, learned digits, progress, logs |

Top-chest damage targets aren't preset. Enter yours from the in-game chest table in setup step 3.

## Updates

RaidBot checks GitHub for a newer version when it opens (also **Debug → Check for updates**).
Updating replaces only the program files. Your `config.yaml`, captures (`templates/`),
recordings, taught digits, logs and `state/` are never touched.
If Git for Windows is installed it updates with git, which also works for a private repository
(Git asks you to sign in to GitHub once). Without git, it downloads the zip, which needs the repository to be public.

## When something goes wrong: the Debug tab

- **Windows**: every window that could be the game, and which one the bot uses. Pick the right one and
  press *Use selected window as the game* if it's wrong.
- **Show what the bot sees**: the bot's screenshot of the game, with where it finds your captures and the match scores.
- **Check mouse lines up**: moves the mouse round the game's corners, to spot display-scaling problems.
- **Detailed messages**: shows debug lines in the Activity log. Full details always go to `logs/debug.log`.
- **Save debug report**: a zip of logs, settings, failure screenshots and system info, to look at or share.

## Tests

`python tests/run_all.py` runs the automated tests (simulated game screens, no Raid needed).
`tests/gui_screens.py` takes screenshots of the window; it needs a display.
