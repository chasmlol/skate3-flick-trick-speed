import argparse
import atexit
import ctypes
import json
import math
import os
import struct
import sys
import time
from pathlib import Path

import psutil


PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_QUERY_INFORMATION = 0x0400
ERROR_ALREADY_EXISTS = 183
CTRL_C_EVENT = 0
CTRL_BREAK_EVENT = 1
CTRL_CLOSE_EVENT = 2
CTRL_LOGOFF_EVENT = 5
CTRL_SHUTDOWN_EVENT = 6

PREFERRED_RPCS3 = Path(os.environ["SKATE3_RPCS3_PATH"]).resolve() if os.environ.get("SKATE3_RPCS3_PATH") else None

XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE = 7849
XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE = 8689
ERROR_SUCCESS = 0


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_animation_options_json():
    base_dir = get_base_dir()
    candidates = [
        base_dir / "native_animation_options.json",
        Path(getattr(sys, "_MEIPASS", "")) / "native_animation_options.json",
        Path.cwd() / "native_animation_options.json",
    ]
    for candidate in candidates:
        if candidate and candidate.exists():
            return candidate
    return candidates[0]


def install_console_cleanup(cleanup_fn):
    global _console_cleanup_handler

    @PHANDLER_ROUTINE
    def handler(ctrl_type):
        if ctrl_type in (
            CTRL_C_EVENT,
            CTRL_BREAK_EVENT,
            CTRL_CLOSE_EVENT,
            CTRL_LOGOFF_EVENT,
            CTRL_SHUTDOWN_EVENT,
        ):
            try:
                cleanup_fn()
            finally:
                os._exit(0)
        return 0

    _console_cleanup_handler = handler
    if not SetConsoleCtrlHandler(_console_cleanup_handler, 1):
        raise ctypes.WinError(ctypes.get_last_error())


class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", ctypes.c_uint32),
        ("Gamepad", XINPUT_GAMEPAD),
    ]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
OpenProcess = kernel32.OpenProcess
ReadProcessMemory = kernel32.ReadProcessMemory
WriteProcessMemory = kernel32.WriteProcessMemory
CloseHandle = kernel32.CloseHandle
CreateMutexW = kernel32.CreateMutexW
ReleaseMutex = kernel32.ReleaseMutex
SetConsoleCtrlHandler = kernel32.SetConsoleCtrlHandler

OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
OpenProcess.restype = ctypes.c_void_p
CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
CreateMutexW.restype = ctypes.c_void_p
ReleaseMutex.argtypes = [ctypes.c_void_p]
ReleaseMutex.restype = ctypes.c_int
PHANDLER_ROUTINE = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint32)
SetConsoleCtrlHandler.argtypes = [PHANDLER_ROUTINE, ctypes.c_int]
SetConsoleCtrlHandler.restype = ctypes.c_int

ReadProcessMemory.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
ReadProcessMemory.restype = ctypes.c_int

WriteProcessMemory.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
WriteProcessMemory.restype = ctypes.c_int
_console_cleanup_handler = None


def load_xinput():
    for dll_name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
        try:
            dll = ctypes.WinDLL(dll_name)
            fn = dll.XInputGetState
            fn.argtypes = [ctypes.c_uint32, ctypes.POINTER(XINPUT_STATE)]
            fn.restype = ctypes.c_uint32
            return dll, fn
        except OSError:
            continue
    raise RuntimeError("Could not load an XInput DLL.")


def normalize_axis(value, deadzone):
    if abs(value) <= deadzone:
        return 0.0
    span = 32767 - deadzone
    if value > 0:
        return min(1.0, (value - deadzone) / span)
    return max(-1.0, (value + deadzone) / span)


def get_stick_vector(state, stick):
    gp = state.Gamepad
    if stick == "left":
        return (
            normalize_axis(gp.sThumbLX, XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE),
            normalize_axis(gp.sThumbLY, XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE),
        )
    if stick == "right":
        return (
            normalize_axis(gp.sThumbRX, XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE),
            normalize_axis(gp.sThumbRY, XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE),
        )
    left = (
        normalize_axis(gp.sThumbLX, XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE),
        normalize_axis(gp.sThumbLY, XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE),
    )
    right = (
        normalize_axis(gp.sThumbRX, XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE),
        normalize_axis(gp.sThumbRY, XINPUT_GAMEPAD_RIGHT_THUMB_DEADZONE),
    )
    return right if math.hypot(*right) >= math.hypot(*left) else left


def open_target_process():
    matches = []
    for proc in psutil.process_iter(["pid", "name", "exe"]):
        if (proc.info["name"] or "").lower() != "rpcs3.exe":
            continue
        exe = Path(proc.info["exe"] or "")
        if PREFERRED_RPCS3 is not None:
            if exe.resolve() == PREFERRED_RPCS3:
                matches.append(proc)
        else:
            matches.append(proc)
    if not matches:
        if PREFERRED_RPCS3 is not None:
            raise RuntimeError(f"RPCS3 is not running from {PREFERRED_RPCS3}")
        raise RuntimeError("RPCS3 is not running.")
    proc = sorted(matches, key=lambda p: p.info["pid"])[-1]
    access = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION
    handle = OpenProcess(access, 0, proc.info["pid"])
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return proc.info["pid"], handle


def write_f32_be(handle, address, value):
    raw = struct.pack(">f", float(value))
    buf = (ctypes.c_ubyte * 4).from_buffer_copy(raw)
    written = ctypes.c_size_t()
    ok = WriteProcessMemory(handle, ctypes.c_void_p(address), buf, 4, ctypes.byref(written))
    if not ok or written.value != 4:
        raise ctypes.WinError(ctypes.get_last_error())


def load_animation_addresses():
    rows = json.loads(get_animation_options_json().read_text(encoding="utf-8-sig"))
    addresses = []
    for row in rows:
        address = int(row["Address"])
        if address != 0:
            addresses.append((row["Name"], address))
    return addresses


def clamp(value, lo, hi):
    return lo if value < lo else hi if value > hi else value


def map_velocity_to_scalar(velocity, min_velocity, max_velocity, min_scalar, max_scalar, curve_power=1.0):
    if velocity <= min_velocity:
        return min_scalar
    if velocity >= max_velocity:
        return max_scalar
    t = (velocity - min_velocity) / (max_velocity - min_velocity)
    if curve_power != 1.0:
        t = t ** curve_power
    return min_scalar + (max_scalar - min_scalar) * t


def main():
    parser = argparse.ArgumentParser(
        description="Drive Skate 3 trick animation speed from analog-stick flick velocity."
    )
    parser.add_argument("--controller", type=int, default=0, help="XInput controller index.")
    parser.add_argument("--stick", choices=["right", "left", "max"], default="right")
    parser.add_argument("--poll-ms", type=int, default=2)
    parser.add_argument("--neutral-threshold", type=float, default=0.18)
    parser.add_argument("--release-threshold", type=float, default=0.42)
    parser.add_argument("--trigger-threshold", type=float, default=0.72)
    parser.add_argument("--min-velocity", type=float, default=45.0)
    parser.add_argument("--max-velocity", type=float, default=82.0)
    parser.add_argument("--min-scalar", type=float, default=0.5)
    parser.add_argument("--max-scalar", type=float, default=1.2)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    mutex = CreateMutexW(None, 1, "Skate3_Flick_Trick_Speed_Helper")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        print("Another live_flick_trick_speed.py instance is already running.")
        CloseHandle(mutex)
        return

    animation_options_json = get_animation_options_json()
    if not animation_options_json.exists():
        raise RuntimeError(f"Missing {animation_options_json}. Run export_native_animation_options.ps1 first.")

    _, xinput_get_state = load_xinput()
    pid, handle = open_target_process()
    trick_addresses = load_animation_addresses()
    base_scalar = 1.0
    sleep_s = max(args.poll_ms, 1) / 1000.0

    print(f"PID={pid}")
    print(f"Controller={args.controller} stick={args.stick}")
    print(f"TrickAddresses={len(trick_addresses)}")
    print(
        f"VelocityMap min={args.min_velocity:.2f} max={args.max_velocity:.2f} "
        f"scalar={args.min_scalar:.2f}..{args.max_scalar:.2f}"
    )

    def restore_defaults():
        try:
            for _, address in trick_addresses:
                write_f32_be(handle, address, base_scalar)
        except Exception:
            pass
        try:
            ReleaseMutex(mutex)
        except Exception:
            pass
        try:
            CloseHandle(mutex)
        except Exception:
            pass

    atexit.register(restore_defaults)
    install_console_cleanup(restore_defaults)

    prev_vec = (0.0, 0.0)
    prev_mag = 0.0
    prev_time = time.perf_counter()
    initialized = False
    armed = True
    peak_velocity = 0.0
    active_scalar = base_scalar
    last_write_scalar = None

    try:
        while True:
            now = time.perf_counter()
            state = XINPUT_STATE()
            if xinput_get_state(args.controller, ctypes.byref(state)) != ERROR_SUCCESS:
                if last_write_scalar != base_scalar:
                    for _, address in trick_addresses:
                        write_f32_be(handle, address, base_scalar)
                    last_write_scalar = base_scalar
                time.sleep(0.1)
                continue

            vec = get_stick_vector(state, args.stick)
            mag = math.hypot(*vec)
            if not initialized:
                prev_vec = vec
                prev_mag = mag
                prev_time = now
                initialized = True
                time.sleep(sleep_s)
                continue

            dt = max(now - prev_time, sleep_s)
            delta = math.hypot(vec[0] - prev_vec[0], vec[1] - prev_vec[1])
            velocity = delta / dt

            if mag <= args.release_threshold:
                armed = True
                peak_velocity = 0.0
            elif armed:
                peak_velocity = max(peak_velocity, velocity)

            if armed and mag >= args.trigger_threshold:
                active_scalar = clamp(
                    map_velocity_to_scalar(
                        peak_velocity if peak_velocity > 0.0 else velocity,
                        args.min_velocity,
                        args.max_velocity,
                        args.min_scalar,
                        args.max_scalar,
                    ),
                    args.min_scalar,
                    args.max_scalar,
                )
                armed = False
                print(
                    f"flick mag={mag:.3f} vel={velocity:.3f} peakVel={peak_velocity:.3f} scalar={active_scalar:.3f} "
                    f"vec=({vec[0]:.3f},{vec[1]:.3f})"
                )

            target_scalar = active_scalar
            if last_write_scalar != target_scalar:
                for _, address in trick_addresses:
                    write_f32_be(handle, address, target_scalar)
                last_write_scalar = target_scalar
                if args.verbose:
                    print(f"write scalar={target_scalar:.3f}")

            prev_vec = vec
            prev_mag = mag
            prev_time = now
            time.sleep(sleep_s)
    except KeyboardInterrupt:
        print("stopped")
    finally:
        restore_defaults()
        CloseHandle(handle)


if __name__ == "__main__":
    main()
