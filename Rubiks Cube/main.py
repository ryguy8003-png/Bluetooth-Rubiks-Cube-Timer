# Import standard libraries
import asyncio
import threading
import time
import json
import random
from flask import Flask, Response, render_template
import os

# Force Bleak to use the Windows backend
os.environ["BLEAK_BACKEND"] = "win32"

# Import BLE library
from bleak import BleakClient
from bleak import BleakScanner

# Create Flask app
app = Flask(__name__)

import logging
log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)

# Bluetooth address of the cube and RX characteristic UUID
ADDRESS = "F6:28:80:B6:2B:73"
RX_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

# Map raw BLE move codes to human-readable moves
move_map = {
    0x00: "B",
    0x01: "B'",
    0x02: "F",
    0x03: "F'",
    0x04: "U",
    0x05: "U'",
    0x06: "D",
    0x07: "D'",
    0x08: "R",
    0x09: "R'",
    0x0A: "L",
    0x0B: "L'",
}

# Global state dictionary for scramble, timer, and move tracking
state = {
    "scramble": "",
    "scramble_moves_original": [],   # immutable scramble
    "scramble_moves_display": [],    # mutable for UI
    "scramble_index": 0,
    "move_statuses": [],
    "wrong_stack": [],
    "in_scramble_phase": True,

    "timer_running": False,
    "solve_moves_started": False,
    "start": 0.0,
    "last": 0.0,

    "solve_just_finished": False,
}

# All possible moves used in scrambles
moves = [
    "U", "U'",
    "R", "R'",
    "F", "F'",
    "D", "D'",
    "L", "L'",
    "B", "B'",
]

# Generate a random scramble of a given length
def generate_scramble(length=20):
    scramble = []
    last_face = ""
    for _ in range(length):
        move = random.choice(moves)
        # Avoid consecutive moves on the same face
        while move[0] == last_face:
            move = random.choice(moves)
        scramble.append(move)
        last_face = move[0]
    return " ".join(scramble)

# Reset virtual cube state.
def reset_cube():
    global cube
    cube = {
        "U": ["U"] * 9,
        "L": ["L"] * 9,
        "F": ["F"] * 9,
        "R": ["R"] * 9,
        "B": ["B"] * 9,
        "D": ["D"] * 9,
    }

# Checks if the virtual cube is solved
def is_solved():
    return all(len(set(face)) == 1 for face in cube.values())

# Face rotation helper
def rotate_face(face):
    f = cube[face]
    cube[face] = [
        f[6], f[3], f[0],
        f[7], f[4], f[1],
        f[8], f[5], f[2],
    ]

# Sticker cycles for each face turn
# Each entry is a list of (face, index) positions that rotate in a cycle.
cycles = {
    "U": [
        ("F",0),("F",1),("F",2),
        ("R",0),("R",1),("R",2),
        ("B",0),("B",1),("B",2),
        ("L",0),("L",1),("L",2),
    ],
    "D": [
        ("F",6),("F",7),("F",8),
        ("L",6),("L",7),("L",8),
        ("B",6),("B",7),("B",8),
        ("R",6),("R",7),("R",8),
    ],
    "F": [
        ("L",8),("L",5),("L",2),
        ("D",2),("D",1),("D",0),
        ("R",0),("R",3),("R",6),
        ("U",6),("U",7),("U",8),
    ],
    "B": [
        ("R",2),("R",5),("R",8),
        ("D",8),("D",7),("D",6),
        ("L",6),("L",3),("L",0),
        ("U",0),("U",1),("U",2),
    ],
    "R": [
        ("U",2),("U",5),("U",8),
        ("F",2),("F",5),("F",8),
        ("D",2),("D",5),("D",8),
        ("B",6),("B",3),("B",0),
    ],
    "L": [
        ("U",0),("U",3),("U",6),
        ("B",8),("B",5),("B",2),
        ("D",0),("D",3),("D",6),
        ("F",0),("F",3),("F",6),
    ],
}

# Applies a move to the cube
def apply_base_move(face):
    # Rotate the face itself
    rotate_face(face)
    # Rotate the ring of stickers
    cyc = cycles[face]
    vals = [cube[f][i] for (f,i) in cyc]
    vals = vals[3:] + vals[:3]
    for (f,i), v in zip(cyc, vals):
        cube[f][i] = v

# Parse raw BLE data into a move string using move_map
def parse_move(data: bytes):
    # Basic validation of packet length and header bytes
    if len(data) < 7:
        return None
    if data[0] != 0x2A or data[1] != 0x06:
        return None
    # The move code is in data[3]
    return move_map.get(data[3])

# Return the inverse of a move
def inverse(move):
    if move.endswith("'"):
        return move[:-1]
    else:
        return move + "'"

def apply_move(move):
    face = move[0]
    if move.endswith("'"):
        for _ in range(3):
            apply_base_move(face)
    else:
        apply_base_move(face)

def handle(sender, data):
    move = parse_move(data)
    if not move:
        return

    print("Move:", move)

    # -----------------------------
    # SCRAMBLE PHASE
    # -----------------------------
    if state["in_scramble_phase"] and state["scramble_moves_original"]:
        idx = state["scramble_index"]

        # Guard against index overflow
        if idx < len(state["scramble_moves_original"]):
            expected = state["scramble_moves_original"][idx]

            # CASE 1: Undoing wrong moves
            if state["wrong_stack"]:
                needed = inverse(state["wrong_stack"][-1])

                if move == needed:
                    # Undo successful
                    state["wrong_stack"].pop()
                    state["move_statuses"][idx] = "pending"

                    # Update display move
                    if state["wrong_stack"]:
                        state["scramble_moves_display"][idx] = inverse(state["wrong_stack"][-1])
                    else:
                        state["scramble_moves_display"][idx] = expected
                else:
                    # Another wrong move
                    state["wrong_stack"].append(move)
                    state["scramble_moves_display"][idx] = inverse(move)
                    state["move_statuses"][idx] = "wrong"

            # CASE 2: No wrong moves yet
            else:
                if move == expected:
                    state["move_statuses"][idx] = "correct"
                    state["scramble_index"] += 1
                else:
                    # First wrong move
                    state["wrong_stack"] = [move]
                    state["scramble_moves_display"][idx] = inverse(move)
                    state["move_statuses"][idx] = "wrong"

        # Check if scramble is complete
        if (
            state["scramble_index"] >= len(state["scramble_moves_original"])
            and not state["wrong_stack"]
        ):
            state["in_scramble_phase"] = False
            state["solve_moves_started"] = False

    # Apply the move to the cube model
    apply_move(move)

    # -----------------------------
    # SOLVE PHASE
    # -----------------------------
    if not state["in_scramble_phase"]:

        # First real solve-phase move
        if not state["solve_moves_started"]:
            state["solve_moves_started"] = True
        else:
            # Start timer on second solve-phase move
            if not state["timer_running"]:
                state["timer_running"] = True
                state["start"] = time.time()

        # Check for solve
        if is_solved():
            state["last"] = time.time() - state["start"]
            state["timer_running"] = False
            print("SOLVED:", state["last"])
            save_solve(state["last"], state["scramble"])

            # Prepare next scramble
            new_scramble = generate_scramble()
            state["scramble"] = new_scramble
            state["scramble_moves_original"] = new_scramble.split()
            state["scramble_moves_display"] = list(state["scramble_moves_original"])
            state["move_statuses"] = ["pending"] * len(state["scramble_moves_original"])
            state["scramble_index"] = 0
            state["wrong_stack"] = []
            state["in_scramble_phase"] = True
            state["solve_moves_started"] = False
            state["solve_just_finished"] = True

            reset_cube()

def save_solve(solve_time, scramble):
    import sqlite3
    DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "solves.db"))
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # get last 4 solves for ao5
    c.execute("SELECT time FROM solves ORDER BY id DESC LIMIT 4")
    last4 = [row[0] for row in c.fetchall()]

    # get last 11 solves for ao12
    c.execute("SELECT time FROM solves ORDER BY id DESC LIMIT 11")
    last11 = [row[0] for row in c.fetchall()]

    # compute ao5
    ao5 = None
    if len(last4) == 4:
        arr = sorted(last4 + [solve_time])
        ao5 = sum(arr[1:-1]) / 3

    # compute ao12
    ao12 = None
    if len(last11) == 11:
        arr = sorted(last11 + [solve_time])
        ao12 = sum(arr[1:-1]) / 10

    # save everything
    c.execute(
        "INSERT INTO solves (time, scramble, ao5, ao12) VALUES (?, ?, ?, ?)",
        (solve_time, scramble, ao5, ao12)
    )

    conn.commit()
    conn.close()

# Main BLE loop: connect to cube, set up notifications, and keep listening
async def ble_loop():
    while True:
        try:
            print("Resetting BLE scanner...")
            try:
                # Quick scan to reset BLE state
                await BleakScanner.discover(timeout=1.0)
            except:
                # Ignore scanner errors
                pass

            print("Connecting to cube...")
            client = BleakClient(ADDRESS)
            # Try to connect with a timeout
            await asyncio.wait_for(client.connect(), timeout=10.0)
            print("BLE connected")

            # Initialize scramble and state for a new session
            new_scramble = generate_scramble()
            state["scramble"] = new_scramble
            state["scramble_moves_original"] = new_scramble.split()
            state["scramble_moves_display"] = list(state["scramble_moves_original"])
            state["move_statuses"] = ["pending"] * len(state["scramble_moves_original"])
            state["scramble_index"] = 0
            state["wrong_stack"] = []
            state["in_scramble_phase"] = True
            state["timer_running"] = False
            state["solve_moves_started"] = False
            state["last"] = 0.0
            state["solve_just_finished"] = False
            reset_cube()

            await asyncio.sleep(1.0)

            for _ in range(100):
                if client.services and client.services.get_characteristic(RX_UUID):
                    print("Characteristic found!")
                    break
                await asyncio.sleep(0.1)
            else:
                print("ERROR: Characteristic not found.")
                await client.disconnect()
                continue

            await client.start_notify(RX_UUID, handle)
            print("Notifications started.")

            while True:
                await asyncio.sleep(0.1)

        except asyncio.TimeoutError:
            print("Connection timeout — retrying...")
            await asyncio.sleep(3)

        except Exception as e:
            print("BLE error:", e)
            await asyncio.sleep(1)

# Root route: serve the main HTML page and ensure a scramble exists
@app.route("/")
def index():
    if state["scramble"] == "":
        new_scramble = generate_scramble()
        state["scramble"] = new_scramble
        state["scramble_moves_original"] = new_scramble.split()
        state["scramble_moves_display"] = list(state["scramble_moves_original"])
        state["move_statuses"] = ["pending"] * len(state["scramble_moves_original"])
        state["scramble_index"] = 0
        state["wrong_stack"] = []
        state["in_scramble_phase"] = True
        state["timer_running"] = False
        state["solve_moves_started"] = False
        state["last"] = 0.0
        state["solve_just_finished"] = False
        reset_cube()
    return render_template("RubiksApp.html")

@app.route("/stream")
def stream():
    last_sent_statuses = []
    last_sent_display = []
    last_sent_index = -1
    last_sent_solve_flag = False

    def event_stream():
        nonlocal last_sent_statuses, last_sent_display, last_sent_index, last_sent_solve_flag

        while True:
            changed = False

            if state["move_statuses"] != last_sent_statuses:
                last_sent_statuses = list(state["move_statuses"])
                changed = True

            if state["scramble_moves_display"] != last_sent_display:
                last_sent_display = list(state["scramble_moves_display"])
                changed = True

            if state["scramble_index"] != last_sent_index:
                last_sent_index = state["scramble_index"]
                changed = True

            if state["solve_just_finished"] != last_sent_solve_flag:
                last_sent_solve_flag = state["solve_just_finished"]
                changed = True

            if changed:
                payload = {
                    "scramble": state["scramble"],
                    "scramble_index": state["scramble_index"],
                    "scramble_moves": state["scramble_moves_display"],
                    "move_statuses": state["move_statuses"],
                    "solve_just_finished": state["solve_just_finished"],
                }

                yield "data: " + json.dumps(payload) + "\n\n"

                state["solve_just_finished"] = False

            time.sleep(0.05)

    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache"}
    )

# SSE route for streaming timer updates to the frontend
@app.route("/timer")
def timer_stream():
    def event_stream():
        while True:
            if state["timer_running"]:
                value = time.time() - state["start"]
            else:
                value = state["last"]
            yield f"data: {value:.2f}\n\n"
            time.sleep(0.01)
    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache"}
    )

# SSE route for streaming the current scramble string to the frontend
@app.route("/scramble")
def scramble_stream():
    def event_stream():
        while True:
            yield f"data: {state['scramble']}\n\n"
            time.sleep(1)
    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache"}
    )

@app.route("/reset", methods=["POST"])
def reset_session():
    # Reset scramble
    new_scramble = generate_scramble()
    state["scramble"] = new_scramble
    state["scramble_moves_original"] = new_scramble.split()
    state["scramble_moves_display"] = list(state["scramble_moves_original"])
    state["move_statuses"] = ["pending"] * len(state["scramble_moves_original"])
    state["scramble_index"] = 0
    state["wrong_stack"] = []

    # Reset solve/timer state
    state["timer_running"] = False
    state["last"] = 0.0
    state["in_scramble_phase"] = True
    state["solve_moves_started"] = False
    state["solve_just_finished"] = False

    # Reset cube model
    reset_cube()

    return "OK"

@app.route("/solves")
def get_solves():
    import sqlite3
    DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "solves.db"))
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, time, scramble, timestamp, ao5, ao12 FROM solves ORDER BY id DESC")
    rows = c.fetchall()
    conn.close()
    return {"solves": rows}

# Main entry point: start BLE thread and run Flask app
if __name__ == "__main__":
    # Wrap BLE loop in its own thread with proper event loop handling
    def start_ble_thread():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(ble_loop())
        except Exception:
            import traceback
            traceback.print_exc()
        finally:
            loop.close()

    # Start BLE thread
    t = threading.Thread(target=start_ble_thread)
    t.start()

    # Run Flask app (no reloader, threaded)
    app.run(debug=False, threaded=True, use_reloader=False)

    # Wait for BLE thread to finish (normally it runs indefinitely)
    t.join()
