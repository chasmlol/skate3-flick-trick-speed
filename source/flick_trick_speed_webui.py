import atexit
import atexit
import ctypes
import json
import math
import os
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from live_flick_trick_speed import (
    CloseHandle,
    CreateMutexW,
    ERROR_ALREADY_EXISTS,
    ERROR_SUCCESS,
    ReleaseMutex,
    XINPUT_STATE,
    clamp,
    get_animation_options_json,
    get_stick_vector,
    install_console_cleanup,
    load_animation_addresses,
    load_xinput,
    map_velocity_to_scalar,
    open_target_process,
    write_f32_be,
)

DEFAULT_CONFIG = {
    "controller": 0,
    "stick": "right",
    "poll_ms": 2,
    "release_threshold": 0.42,
    "trigger_threshold": 0.72,
    "min_velocity": 30.0,
    "max_velocity": 70.0,
    "min_scalar": 0.5,
    "max_scalar": 1.2,
    "curve_power": 1.0,
}


def get_app_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


SETTINGS_PATH = get_app_dir() / "Skate3FlickTrickSpeedWebUI.settings.json"


def load_saved_config():
    if not SETTINGS_PATH.exists():
        return normalize_config(DEFAULT_CONFIG)
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        merged = dict(DEFAULT_CONFIG)
        merged.update(saved)
        return normalize_config(merged)
    except Exception:
        return normalize_config(DEFAULT_CONFIG)


def persist_config(config):
    try:
        SETTINGS_PATH.write_text(json.dumps(normalize_config(config), indent=2), encoding="utf-8")
        return ""
    except Exception as exc:
        return str(exc)


HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Skate 3 Flick Trick Speed</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    :root {
      --paper: #e9ecef;
      --paper-2: #c9d0d6;
      --ink: #101316;
      --asphalt: #101215;
      --asphalt-2: #171b1f;
      --line: rgba(255, 255, 255, 0.08);
      --accent: #d7dde3;
      --accent-2: #b6c2cc;
      --success: #b8f272;
      --cream: #f5f7f8;
      --muted: #96a0a9;
      --panel-shadow: 0 18px 40px rgba(0, 0, 0, 0.28);
      --radius: 24px;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      color: var(--cream);
      font-family: Bahnschrift, "Trebuchet MS", "Arial Narrow", sans-serif;
      background:
        radial-gradient(circle at 50% 0%, rgba(255,255,255,0.04), transparent 34%),
        linear-gradient(180deg, rgba(255,255,255,0.02), rgba(255,255,255,0)),
        linear-gradient(180deg, #171b1f, #0f1114 62%);
    }
    .wrap {
      max-width: 1180px;
      margin: 0 auto;
      padding: 28px 22px 34px;
    }
    .grid {
      display: grid;
      grid-template-columns: minmax(340px, 430px) minmax(0, 1fr);
      gap: 18px;
      margin-top: 0;
      align-items: start;
    }
    .panel {
      background:
        linear-gradient(180deg, rgba(255,255,255,0.03), rgba(255,255,255,0.015)),
        linear-gradient(180deg, rgba(18,20,22,0.96), rgba(14,16,18,0.98));
      border: 1px solid var(--line);
      border-radius: var(--radius);
      padding: 20px;
      box-shadow: var(--panel-shadow);
    }
    .panel-title {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 16px;
    }
    .panel-title h2 {
      margin: 0;
      font-size: 20px;
      letter-spacing: 0.01em;
    }
    .tag {
      display: inline-flex;
      align-items: center;
      padding: 7px 11px;
      border-radius: 999px;
      background: rgba(184, 242, 114, 0.14);
      color: var(--success);
      font-size: 12px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }
    .tag.idle {
      background: rgba(255,255,255,0.08);
      color: var(--paper-2);
    }
    .meter {
      display: grid;
      grid-template-columns: 1fr auto;
      gap: 10px 16px;
      align-items: center;
      margin-bottom: 16px;
      padding: 14px 16px;
      border-radius: 20px;
      background: linear-gradient(135deg, rgba(255,255,255,0.05), rgba(255,255,255,0.02));
      border: 1px solid rgba(255,255,255,0.08);
    }
    .meter-label {
      font-size: 12px;
      letter-spacing: 0.11em;
      text-transform: uppercase;
      color: var(--muted);
      margin-bottom: 4px;
    }
    .meter-value {
      font-size: 30px;
      font-weight: 900;
      line-height: 1;
    }
    .subgrid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
    }
    .field {
      margin-bottom: 14px;
    }
    label {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      font-size: 12px;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--muted);
      margin-bottom: 8px;
    }
    .value {
      color: var(--cream);
      font-weight: 800;
      letter-spacing: 0.01em;
    }
    select {
      width: 100%;
      background: #101316;
      color: var(--cream);
      border: 1px solid rgba(255,255,255,0.08);
      border-radius: 14px;
      padding: 10px 12px;
      font: inherit;
    }
    input[type=range] {
      width: 100%;
      accent-color: var(--accent-2);
    }
    .actions {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
      margin-top: 18px;
    }
    button {
      appearance: none;
      border: 0;
      border-radius: 16px;
      padding: 14px 16px;
      font-family: inherit;
      font-size: 13px;
      font-weight: 900;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      cursor: pointer;
      transition: transform 120ms ease, filter 120ms ease;
      min-height: 58px;
    }
    button:hover {
      transform: translateY(-1px);
      filter: brightness(1.04);
    }
    button.primary {
      background: linear-gradient(135deg, var(--accent), #eef2f5);
      color: #101316;
    }
    button.secondary {
      background: linear-gradient(135deg, var(--accent-2), var(--accent));
      color: #101316;
    }
    .status-stack {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }
    .status-card {
      padding: 14px 15px;
      border-radius: 18px;
      background: linear-gradient(180deg, rgba(255,255,255,0.03), rgba(255,255,255,0.01));
      border: 1px solid rgba(255,255,255,0.06);
    }
    .status-card span {
      display: block;
      font-size: 11px;
      letter-spacing: 0.1em;
      text-transform: uppercase;
      color: var(--muted);
      margin-bottom: 8px;
    }
    .status-card strong {
      font-size: 18px;
      line-height: 1.2;
      word-break: break-word;
    }
    .mono {
      font-family: Consolas, "Courier New", monospace;
      font-size: 12px;
      line-height: 1.5;
      white-space: pre-wrap;
      background: rgba(8, 10, 12, 0.88);
      border: 1px solid rgba(255,255,255,0.08);
      border-radius: 18px;
      padding: 14px;
      max-height: 370px;
      overflow: auto;
    }
    .panel-wide {
      grid-column: 1 / -1;
    }
    .panel-note {
      color: var(--muted);
      font-size: 13px;
      margin: 0 0 14px;
      line-height: 1.45;
    }
    .help-note {
      margin: 10px 0 16px;
      padding: 12px 14px;
      border-radius: 16px;
      background: rgba(255,255,255,0.035);
      border: 1px solid rgba(255,255,255,0.06);
      color: var(--paper-2);
      font-size: 13px;
      line-height: 1.5;
    }
    @media (max-width: 920px) {
      .grid,
      .subgrid,
      .status-stack,
      .actions {
        grid-template-columns: 1fr;
      }
      .wrap { padding: 18px 14px 22px; }
    }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="grid">
      <section class="panel">
        <div class="panel-title">
          <h2>Settings</h2>
          <span class="tag" id="workerPill">Running</span>
        </div>
        <div class="meter">
          <div>
            <div class="meter-label">Last Flick Result</div>
            <div class="meter-value" id="lastScalarBig">1.000x</div>
          </div>
          <div class="tag idle" id="calibrationPill">Idle</div>
        </div>

        <div class="subgrid">
          <div class="field">
            <label for="controller"><span>Controller</span><span class="value" id="controllerValue">0</span></label>
            <select id="controller">
              <option value="0">0</option>
              <option value="1">1</option>
              <option value="2">2</option>
              <option value="3">3</option>
            </select>
          </div>
          <div class="field">
            <label for="stick"><span>Stick</span><span class="value" id="stickValue">Right</span></label>
            <select id="stick">
              <option value="right">Right</option>
              <option value="left">Left</option>
              <option value="max">Max</option>
            </select>
          </div>
        </div>

        <div class="field">
          <label for="minScalar"><span>Slowest Speed</span><span class="value" id="minScalarValue">0.50</span></label>
          <input id="minScalar" type="range" min="0.2" max="1.0" step="0.01" value="0.50">
        </div>
        <div class="field">
          <label for="maxScalar"><span>Fastest Speed</span><span class="value" id="maxScalarValue">1.20</span></label>
          <input id="maxScalar" type="range" min="1.0" max="2.5" step="0.01" value="1.20">
        </div>
        <div class="field">
          <label for="minVelocity"><span>Slow Flick Threshold</span><span class="value" id="minVelocityValue">30.0</span></label>
          <input id="minVelocity" type="range" min="0" max="180" step="0.1" value="30.0">
        </div>
        <div class="field">
          <label for="maxVelocity"><span>Fast Flick Threshold</span><span class="value" id="maxVelocityValue">70.0</span></label>
          <input id="maxVelocity" type="range" min="0" max="180" step="0.1" value="70.0">
        </div>
        <p class="help-note">Calibration: click <strong>Calibrate Slow</strong> or <strong>Calibrate Fast</strong> one at a time. After clicking, flick at that speed for 10 seconds until it calibrates automatically.<br><br>Credit: trick animation speed addresses and related animation-speed groundwork came from <strong>Skate 3 Native Menu</strong>.</p>

        <div class="actions">
          <button class="primary" id="resetBtn">Reset To Default</button>
          <button class="secondary" id="calSlowBtn">Calibrate Slow</button>
          <button class="secondary" id="calFastBtn">Calibrate Fast</button>
        </div>
      </section>

      <section class="panel">
        <div class="panel-title">
          <h2>Session Feed</h2>
          <span class="tag idle" id="lastFlick">No flick yet</span>
        </div>
        <div class="status-stack">
          <div class="status-card">
            <span>Live Scalar</span>
            <strong id="statusScalarCard">1.000x</strong>
          </div>
          <div class="status-card">
            <span>Calibration Window</span>
            <strong id="statusCalibrationCard">Idle</strong>
          </div>
        </div>
        <p class="panel-note">Raw worker state stays here for debugging. The recent flick log below is the main thing to watch while tuning.</p>
        <div class="mono" id="statusBox"></div>
      </section>

      <section class="panel panel-wide">
        <div class="panel-title">
          <h2>Recent Flick Log</h2>
          <button class="secondary" id="clearLogBtn">Clear Log</button>
        </div>
        <div class="mono" id="logBox"></div>
      </section>
    </div>
  </div>
  <script>
    const ids = [
      ["minScalar", "minScalarValue"],
      ["maxScalar", "maxScalarValue"],
      ["minVelocity", "minVelocityValue"],
      ["maxVelocity", "maxVelocityValue"],
    ];

    function getConfig() {
      return {
        controller: Number(document.getElementById("controller").value),
        stick: document.getElementById("stick").value,
        min_scalar: Number(document.getElementById("minScalar").value),
        max_scalar: Number(document.getElementById("maxScalar").value),
        min_velocity: Number(document.getElementById("minVelocity").value),
        max_velocity: Number(document.getElementById("maxVelocity").value),
      };
    }

    async function post(url, body) {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {})
      });
      return await res.json();
    }

    async function refresh() {
      const res = await fetch("/api/status");
      const data = await res.json();
      const logBox = document.getElementById("logBox");
      const logWasNearBottom = (logBox.scrollTop + logBox.clientHeight) >= (logBox.scrollHeight - 24);
      const runningText = data.running ? "Running" : "Stopped";
      document.getElementById("workerPill").textContent = runningText;
      document.getElementById("workerPill").className = data.running ? "tag" : "tag idle";
      document.getElementById("lastScalarBig").textContent = `${data.active_scalar.toFixed(3)}x`;
      document.getElementById("statusScalarCard").textContent = `${data.active_scalar.toFixed(3)}x`;
      document.getElementById("lastFlick").textContent = data.last_flick || "No flick yet";
      if (data.calibration && data.calibration.mode) {
        const calText = `${data.calibration.mode} ${data.calibration.seconds_left.toFixed(1)}s (${data.calibration.sample_count})`;
        document.getElementById("calibrationPill").textContent = calText;
        document.getElementById("calibrationPill").className = "tag";
        document.getElementById("statusCalibrationCard").textContent = calText;
      } else {
        document.getElementById("calibrationPill").textContent = "Idle";
        document.getElementById("calibrationPill").className = "tag idle";
        document.getElementById("statusCalibrationCard").textContent = "Idle";
      }
      document.getElementById("statusBox").textContent = JSON.stringify(data, null, 2);
      logBox.textContent = data.logs.join("\\n");
      if (logWasNearBottom) {
        logBox.scrollTop = logBox.scrollHeight;
      }
      if (data.config) {
        document.getElementById("controller").value = String(data.config.controller);
        document.getElementById("stick").value = data.config.stick;
        document.getElementById("controllerValue").textContent = String(data.config.controller);
        document.getElementById("stickValue").textContent = data.config.stick[0].toUpperCase() + data.config.stick.slice(1);
        document.getElementById("minScalar").value = data.config.min_scalar;
        document.getElementById("maxScalar").value = data.config.max_scalar;
        document.getElementById("minVelocity").value = data.config.min_velocity;
        document.getElementById("maxVelocity").value = data.config.max_velocity;
        ids.forEach(([src, dst]) => {
          const el = document.getElementById(src);
          const out = document.getElementById(dst);
          out.textContent = Number(el.value).toFixed(src.includes("Velocity") ? 1 : 2);
        });
      }
    }

    let pushTimer = null;
    function scheduleConfigPush() {
      clearTimeout(pushTimer);
      pushTimer = setTimeout(() => post("/api/config", getConfig()), 120);
    }

    ids.forEach(([src, dst]) => {
      const el = document.getElementById(src);
      const out = document.getElementById(dst);
      const update = () => out.textContent = Number(el.value).toFixed(src.includes("Velocity") ? 1 : 2);
      el.addEventListener("input", update);
      el.addEventListener("input", scheduleConfigPush);
      update();
    });
    document.getElementById("controller").addEventListener("change", () => {
      document.getElementById("controllerValue").textContent = document.getElementById("controller").value;
      scheduleConfigPush();
    });
    document.getElementById("stick").addEventListener("change", () => {
      const value = document.getElementById("stick").value;
      document.getElementById("stickValue").textContent = value[0].toUpperCase() + value.slice(1);
      scheduleConfigPush();
    });

    document.getElementById("resetBtn").onclick = async () => {
      await post("/api/reset-defaults");
      refresh();
    };
    document.getElementById("calSlowBtn").onclick = async () => {
      await post("/api/calibrate", { mode: "slow" });
      refresh();
    };
    document.getElementById("calFastBtn").onclick = async () => {
      await post("/api/calibrate", { mode: "fast" });
      refresh();
    };
    document.getElementById("clearLogBtn").onclick = async () => {
      await post("/api/clear-log");
      refresh();
    };
    setInterval(refresh, 700);
    refresh();
  </script>
</body>
</html>
"""


def percentile(values, frac):
    if not values:
        raise ValueError("No calibration samples.")
    if len(values) == 1:
        return float(values[0])
    ordered = sorted(float(v) for v in values)
    frac = 0.0 if frac < 0.0 else 1.0 if frac > 1.0 else frac
    pos = frac * (len(ordered) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    blend = pos - lo
    return ordered[lo] * (1.0 - blend) + ordered[hi] * blend


def normalize_config(config):
    normalized = dict(DEFAULT_CONFIG)
    normalized.update({k: v for k, v in dict(config).items() if k in normalized})
    normalized["min_velocity"] = float(normalized["min_velocity"])
    normalized["max_velocity"] = float(normalized["max_velocity"])
    if normalized["max_velocity"] <= normalized["min_velocity"] + 1.0:
        normalized["max_velocity"] = normalized["min_velocity"] + 1.0
    normalized["curve_power"] = 1.0
    return normalized


class FlickWorker:
    def __init__(self):
        self._lock = threading.RLock()
        self._thread = None
        self._stop_event = threading.Event()
        self._logs = []
        self._last_flick = ""
        self._active_scalar = 1.0
        self._running = False
        self._pid = None
        self._error = ""
        self._config = load_saved_config()
        self._mutex = None
        self._handle = None
        self._base_scalar = 1.0
        self._trick_addresses = []
        self._calibration = {"mode": None, "end_time": 0.0, "samples": []}

    def _log(self, message):
        stamp = time.strftime("%H:%M:%S")
        with self._lock:
            self._logs.append(f"[{stamp}] {message}")
            self._logs = self._logs[-120:]

    def clear_log(self):
        with self._lock:
            self._logs.clear()

    def status(self):
        with self._lock:
            seconds_left = max(0.0, self._calibration["end_time"] - time.time()) if self._calibration["mode"] else 0.0
            return {
                "running": self._running,
                "pid": self._pid,
                "active_scalar": self._active_scalar,
                "last_flick": self._last_flick,
                "error": self._error,
                "config": dict(self._config),
                "calibration": {
                    "mode": self._calibration["mode"],
                    "seconds_left": seconds_left,
                    "sample_count": len(self._calibration["samples"]),
                },
                "logs": list(self._logs),
            }

    def update_config(self, patch):
        with self._lock:
            merged = dict(self._config)
            merged.update(patch)
            self._config = normalize_config(merged)
            config_snapshot = dict(self._config)
            error_text = persist_config(config_snapshot)
            if error_text:
                self._error = f"Failed to save settings: {error_text}"
            else:
                self._error = ""
        self._log(f"Config updated: {json.dumps(config_snapshot)}")

    def reset_defaults(self):
        self.stop()
        with self._lock:
            self._config = normalize_config(DEFAULT_CONFIG)
            self._error = ""
            self._calibration = {"mode": None, "end_time": 0.0, "samples": []}
            error_text = persist_config(self._config)
            if error_text:
                self._error = f"Failed to save settings: {error_text}"
        self._log("Reset to default config.")
        self.start()

    def start_calibration(self, mode):
        if mode not in {"slow", "fast"}:
            raise ValueError(f"Unsupported calibration mode: {mode}")
        with self._lock:
            self._calibration = {
                "mode": mode,
                "end_time": time.time() + 10.0,
                "samples": [],
            }
        self._log(f"Calibration started: {mode}. Flick for 10 seconds.")

    def _finish_calibration_if_needed(self):
        with self._lock:
            mode = self._calibration["mode"]
            if not mode or time.time() < self._calibration["end_time"]:
                return
            samples = list(self._calibration["samples"])
            self._calibration = {"mode": None, "end_time": 0.0, "samples": []}
            config_snapshot = dict(self._config)

        if not samples:
            self._log(f"Calibration finished: {mode}. No samples captured.")
            return

        if mode == "slow":
            config_snapshot["min_velocity"] = round(percentile(samples, 0.9), 1)
        elif mode == "fast":
            config_snapshot["max_velocity"] = round(percentile(samples, 0.25), 1)

        with self._lock:
            self._config = normalize_config(config_snapshot)
            error_text = persist_config(self._config)
            if error_text:
                self._error = f"Failed to save settings: {error_text}"
            else:
                self._error = ""

        self._log(f"Calibration applied: {mode} from {len(samples)} samples.")

    def start(self, config_patch=None):
        if config_patch:
            self.update_config(config_patch)
        with self._lock:
            if self._running:
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self):
        self._stop_event.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        self._restore_defaults()
        with self._lock:
            self._running = False
            self._active_scalar = self._base_scalar
            self._last_flick = ""

    def _restore_defaults(self):
        try:
            if self._handle and self._trick_addresses:
                for _, address in self._trick_addresses:
                    write_f32_be(self._handle, address, self._base_scalar)
        except Exception:
            pass
        try:
            if self._mutex:
                ReleaseMutex(self._mutex)
        except Exception:
            pass
        try:
            if self._mutex:
                CloseHandle(self._mutex)
        except Exception:
            pass
        try:
            if self._handle:
                CloseHandle(self._handle)
        except Exception:
            pass
        self._mutex = None
        self._handle = None

    def _run(self):
        try:
            animation_options_json = get_animation_options_json()
            if not animation_options_json.exists():
                raise RuntimeError(f"Missing {animation_options_json}")

            self._mutex = CreateMutexW(None, 1, "Skate3_Flick_Trick_Speed_WebUI")
            if not self._mutex:
                raise RuntimeError("Could not create worker mutex.")
            if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
                raise RuntimeError("The web UI worker is already running.")

            self._pid, self._handle = open_target_process()
            self._trick_addresses = load_animation_addresses()
            _, xinput_get_state = load_xinput()

            with self._lock:
                self._running = True
                self._error = ""
            self._log(f"Attached to RPCS3 PID={self._pid}")

            prev_vec = (0.0, 0.0)
            prev_time = time.perf_counter()
            initialized = False
            armed = True
            peak_velocity = 0.0
            active_scalar = self._base_scalar
            last_write_scalar = None

            while not self._stop_event.is_set():
                with self._lock:
                    cfg = dict(self._config)

                self._finish_calibration_if_needed()
                now = time.perf_counter()
                state = XINPUT_STATE()
                if xinput_get_state(cfg["controller"], ctypes.byref(state)) != ERROR_SUCCESS:
                    if last_write_scalar != self._base_scalar:
                        for _, address in self._trick_addresses:
                            write_f32_be(self._handle, address, self._base_scalar)
                        last_write_scalar = self._base_scalar
                    time.sleep(0.1)
                    continue

                vec = get_stick_vector(state, cfg["stick"])
                mag = (vec[0] * vec[0] + vec[1] * vec[1]) ** 0.5
                if not initialized:
                    prev_vec = vec
                    prev_time = now
                    initialized = True
                    time.sleep(max(cfg["poll_ms"], 1) / 1000.0)
                    continue

                dt = max(now - prev_time, max(cfg["poll_ms"], 1) / 1000.0)
                delta = ((vec[0] - prev_vec[0]) ** 2 + (vec[1] - prev_vec[1]) ** 2) ** 0.5
                velocity = delta / dt

                if mag <= cfg["release_threshold"]:
                    armed = True
                    peak_velocity = 0.0
                elif armed:
                    peak_velocity = max(peak_velocity, velocity)

                if armed and mag >= cfg["trigger_threshold"]:
                    input_velocity = peak_velocity if peak_velocity > 0.0 else velocity
                    active_scalar = clamp(
                        map_velocity_to_scalar(
                            input_velocity,
                            cfg["min_velocity"],
                            cfg["max_velocity"],
                            cfg["min_scalar"],
                            cfg["max_scalar"],
                            cfg.get("curve_power", 1.0),
                        ),
                        cfg["min_scalar"],
                        cfg["max_scalar"],
                    )
                    armed = False
                    with self._lock:
                        if self._calibration["mode"]:
                            self._calibration["samples"].append(input_velocity)
                    message = (
                        f"flick mag={mag:.3f} vel={velocity:.3f} peakVel={peak_velocity:.3f} "
                        f"scalar={active_scalar:.3f} vec=({vec[0]:.3f},{vec[1]:.3f})"
                    )
                    with self._lock:
                        self._last_flick = message
                        self._active_scalar = active_scalar
                    self._log(message)

                if last_write_scalar != active_scalar:
                    for _, address in self._trick_addresses:
                        write_f32_be(self._handle, address, active_scalar)
                    last_write_scalar = active_scalar
                    with self._lock:
                        self._active_scalar = active_scalar

                prev_vec = vec
                prev_time = now
                time.sleep(max(cfg["poll_ms"], 1) / 1000.0)

        except Exception as exc:
            with self._lock:
                self._error = str(exc)
            self._log(f"ERROR: {exc}")
        finally:
            self._restore_defaults()
            with self._lock:
                self._running = False
                self._active_scalar = self._base_scalar


WORKER = FlickWorker()


class Handler(BaseHTTPRequestHandler):
    def _send(self, payload, status=HTTPStatus.OK):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path == "/api/status":
            self._send(WORKER.status())
            return
        self._send({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self):
        if self.path == "/api/start":
            WORKER.start(self._read_json())
            self._send(WORKER.status())
            return
        if self.path == "/api/stop":
            WORKER.stop()
            self._send(WORKER.status())
            return
        if self.path == "/api/config":
            WORKER.update_config(self._read_json())
            self._send(WORKER.status())
            return
        if self.path == "/api/reset-defaults":
            WORKER.reset_defaults()
            self._send(WORKER.status())
            return
        if self.path == "/api/calibrate":
            body = self._read_json()
            try:
                WORKER.start_calibration(body.get("mode", "slow"))
                self._send(WORKER.status())
            except ValueError as exc:
                self._send({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if self.path == "/api/clear-log":
            WORKER.clear_log()
            self._send(WORKER.status())
            return
        self._send({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def log_message(self, format, *args):
        return


def main():
    atexit.register(WORKER.stop)
    install_console_cleanup(WORKER.stop)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{server.server_port}/"
    WORKER.start()
    print(f"Web UI: {url}")
    threading.Thread(target=lambda: (time.sleep(0.4), webbrowser.open(url)), daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
