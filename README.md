# Loopit Game Extractor

Loopit Game Extractor is a small local tool for extracting WebView mini-game bundles from the Loopit Android app cache.

It can:

- Pull Loopit app data from an Android emulator or device through `adb`.
- Find cached mini-game `index.html` URLs.
- Download the deployed `dist` bundle: HTML, JS, CSS, images, music, and sound effects.
- Generate a local preview page.
- Provide a Tkinter GUI for one-click extraction.

## Quick Start

Open Loopit in your emulator, scroll to the mini-game you want to inspect, and wait for it to fully load.

Then run the GUI:

```powershell
python tools\loopit_game_extractor_gui.py
```

Or double-click:

```text
run_loopit_extractor_gui.bat
```

Click `一键提取当前模拟器游戏`. The tool will pull app data, extract game bundles, and open a local preview page.

## CLI

Pull app data:

```powershell
python tools\loopit_game_extractor.py pull --adb "E:\MuMuPlayer\nx_main\adb.exe" --serial 127.0.0.1:16384 --out loopit_appdata --clean
```

Extract games:

```powershell
python tools\loopit_game_extractor.py extract --appdata loopit_appdata --out loopit_games
```

Serve locally:

```powershell
python tools\loopit_game_extractor.py serve --out loopit_games --port 8766
```

Then open:

```text
http://127.0.0.1:8766/
```

## Safety

The repository intentionally ignores APKs, screenshots, pulled app data, cookies, tokens, and extracted game bundles. Only the extractor tool and documentation should be committed.

See [tools/README_loopit_game_extractor.md](tools/README_loopit_game_extractor.md) for Chinese usage instructions.
