# Bluetooth Rubik's Cube Timer

A local web app that turns a Bluetooth smart cube into a speedcubing timer. It reads your turns live, guides you through each scramble, times your solve and keeps your history.

## Features

- **Guided scrambles:** random 20-move scrambles that turn green as you go. A wrong turn turns red and shows the move that undoes it.
- **Automatic timing:** the app tracks the cube's state and stops the timer when it's solved. No spacebar needed.
- **Stats and history:** ao5, ao12, solve count and every past solve, saved in SQLite.
- **Custom look:** theme presets, color pickers and a left or right sidebar, saved in your browser.
- **Reset button:** abandon an attempt and get a new scramble.

## How it works

A Python backend connects to the cube over Bluetooth Low Energy using [Bleak](https://github.com/hbldh/bleak), decodes each turn and applies it to a virtual cube. [Flask](https://flask.palletsprojects.com/) serves the page and streams the scramble and timer to it with Server-Sent Events.

## Requirements

- Windows with Bluetooth
- Python 3
- A Bluetooth smart cube that uses the GoCube-style protocol

## Setup

1. Install the dependencies:

   ```
   pip install flask bleak
   ```

2. In `website/main.py`, set `ADDRESS` to your cube's Bluetooth address.

3. From the project root, create the solve database (only needed once):

   ```
   python -c "import sqlite3; sqlite3.connect('solves.db').execute('CREATE TABLE IF NOT EXISTS solves (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL NOT NULL, scramble TEXT NOT NULL, timestamp DATETIME DEFAULT CURRENT_TIMESTAMP, ao5 REAL, ao12 REAL)')"
   ```

4. Start the app:

   ```
   python website/main.py
   ```

5. Open http://127.0.0.1:5000 in your browser.

## Usage

1. Start with a solved cube.
2. Follow the on-screen scramble.
3. Solve it. The timer starts on your second turn after the scramble and stops when the cube is solved.
