import os
import time
import json
import csv
import threading
from datetime import datetime

from flask import Flask, jsonify, render_template, request
import serial

# ----------------------------
# Serial port setup
# ----------------------------
BAUD = 115200
# Default to your detected port on macOS
SERIAL_PORT = os.getenv("ARDUINO_PORT", "/dev/cu.usbmodem101")
READ_TIMEOUT_S = 1.0

app = Flask(__name__)

# Global data structure
latest_data = {
    "temp": 0.0,
    "occupied": False,
    "help": False,
    "critical": False,
    "connected": True,
    "last_update": None
}

serial_lock = threading.Lock()
serial_port = None
stop_reader = False

# CSV logging
log_dir = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(log_dir, exist_ok=True)
log_path = os.path.join(log_dir, "data_log.csv")


def open_serial(port_name: str, baud: int):
    """try opening the serial port, return object or None"""
    try:
        s = serial.Serial(port_name, baud, timeout=READ_TIMEOUT_S)
        print(f"[Serial] Connected to {port_name}")
        return s
    except Exception as e:
        print(f"[Serial] Could not open {port_name}: {e}")
        return None


def append_csv_row(ts, data):
    """append sensor data row to CSV log file"""
    newfile = not os.path.exists(log_path)
    with open(log_path, "a", newline="") as f:
        w = csv.writer(f)
        if newfile:
            w.writerow(["timestamp", "temp_c", "occupied", "help", "critical"])
        w.writerow([ts, data["temp"], data["occupied"], data["help"], data["critical"]])


def reader_thread():
    """background thread: read JSON lines from Arduino serial"""
    global serial_port, latest_data
    print("[Serial] Reader thread started")
    while not stop_reader:
        try:
            if serial_port is None or not serial_port.is_open:
                serial_port = open_serial(SERIAL_PORT, BAUD)
                if serial_port is None:
                    time.sleep(2)
                    continue

            line = serial_port.readline().decode("utf-8", errors="ignore").strip()
            if not line:
                continue

            if line.startswith("{"):
                try:
                    data = json.loads(line)
                    now_iso = datetime.now().isoformat(timespec="seconds")
                    data["connected"] = True
                    data["last_update"] = now_iso
                    with serial_lock:
                        latest_data.update(data)
                    append_csv_row(now_iso, latest_data)
                except Exception as je:
                    print("[Serial] JSON parse error:", je)
        except Exception as e:
            print("[Serial] Error:", e)
            try:
                if serial_port:
                    serial_port.close()
            except:
                pass
            serial_port = None
            time.sleep(2)

    print("[Serial] Reader thread exiting")


# ----------------------------
# Flask routes
# ----------------------------

@app.route("/")
def index():
    """main dashboard page"""
    return render_template("dashboard.html")


@app.route("/data")
def data():
    """return latest JSON data"""
    with serial_lock:
        return jsonify(latest_data)


@app.route("/reset", methods=["POST"])
def reset():
    """send reset command to Arduino"""
    try:
        if serial_port and serial_port.is_open:
            serial_port.write(b"R")
        return jsonify({"status": "ok"})
    except Exception as e:
        return jsonify({"status": "error", "error": str(e)}), 500


@app.route("/connect", methods=["POST"])
def connect_bed():
    with serial_lock:
        latest_data["connected"] = True
    return jsonify({"status": "connected"})


@app.route("/disconnect", methods=["POST"])
def disconnect_bed():
    with serial_lock:
        latest_data["connected"] = False
    return jsonify({"status": "disconnected"})


# ----------------------------
# Main entry
# ----------------------------
if __name__ == "__main__":
    serial_port = open_serial(SERIAL_PORT, BAUD)
    t = threading.Thread(target=reader_thread, daemon=True)
    t.start()

    try:
        app.run(host="127.0.0.1", port=5000, debug=True)
    finally:
        stop_reader = True
        time.sleep(0.3)
        try:
            if serial_port and serial_port.is_open:
                serial_port.close()
        except:
            pass
