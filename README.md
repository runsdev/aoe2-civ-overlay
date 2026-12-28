# Civ Overlay for Twitch

Viewers of an Age of Empires II: Definitive Edition stream can hover a player's civ emblem to see the civ's bonuses, and click it for the full tech tree with costs and stats.

![A viewer hovers a civ emblem in the score and a card with the civ's bonuses opens](listing/screenshot-1-hover.png)

This repo holds Civ Overlay, the small Windows program the streamer runs. It finds the civ emblems on the streamer's screen, in the game's score or in Capture Age. The streamer's own browser then passes the civs and their positions to the Twitch extension. Viewers install nothing.

**[Download the latest version](https://github.com/runsdev/aoe2-civ-overlay/releases/latest)** (`civ-overlay-for-streamers.zip`)

The Twitch extension, "AOE2 Civ Tech Tree Overlay", is still being tested. Until Twitch has reviewed and released it, only accounts on its tester list can install it or see the overlay.

## Set it up once

1. Extract the whole zip. The program doesn't run from inside it.
2. Install the extension on your Twitch channel and activate it as an overlay.

## Every stream

1. Open "Civ Overlay". Windows may ask whether you trust it, because the program isn't signed.
2. Press "Open the setup page", then "Configure".
3. Press "Connect to Civ Overlay". A small window opens. If your browser blocks it, allow pop-ups for the page.
4. Keep the setup page and the small window open until your stream ends. You can minimise both.

## What it needs

- Windows 10 or 11 and the Steam version of the game.
- A browser on the same PC as the game. Chrome and Edge are tested.
- AoE2 or Capture Age visible on the screen, with the score showing.

## What it reads and sends

It looks at the top bar and the score of the game window every 2 seconds, and reads the civs from your newest AoE2 recording. It sends the civs and the emblem positions, and no pictures or player names. The program itself only talks to your browser, on your own PC.

## Check the download

From version 0.0.2 on, GitHub builds the zip from the code in this repo and signs a record of it. To check your copy, install [GitHub's command-line tool](https://cli.github.com) and run this in your download folder:

```
gh attestation verify civ-overlay-for-streamers.zip -R runsdev/aoe2-civ-overlay
```

If anyone changed the zip after GitHub built it, the check fails. The steps of the build are in [build.yml](.github/workflows/build.yml).

The only `.exe` in the zip is Python's own, signed by the Python Software Foundation. Civ Overlay's own code sits next to it as readable text, in `app\program`.

## Build the zip yourself

On Windows, with Python 3.13:

```
python -m pip install -r requirements.txt
python -X utf8 package_streamer.py
```

The zip has its own copy of Python. It contains no files from the game: the program reads the emblems from the streamer's own installation.

## License

The code is under the [MIT license](LICENSE). The game pictures in the screenshot belong to Microsoft and aren't part of it. Python, NumPy and Pillow come in the zip under their own licenses, which are in `app\licenses`.

## Notice

Age of Empires II: Definitive Edition © Microsoft Corporation. Civ Overlay was created under Microsoft's ["Game Content Usage Rules"](https://www.xbox.com/en-US/developers/rules) using assets from Age of Empires II: Definitive Edition, and it is not endorsed by or affiliated with Microsoft.
