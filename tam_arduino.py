"""
BotCommand dataclass + serial sender for the Arduino Mega mecanum robot sketch (robot_test_v6.ino).

Requires: pip install pyserial

Wire formats (newline-terminated, 115200 baud):
    MOTOR   <LF|RF|LB|RB|ALL>_<speed%>_<seconds>     e.g. LF_100_10
    STRAFE  STRAFE_<speed%>_<angle>[_<seconds>]       e.g. STRAFE_50_90   (angle +CCW from east)
    ROTATE  ROTATE_<speed%>_<degrees>[_<seconds>]     e.g. ROTATE_60_90   (+CCW)
    STOP    STOP
    TEST    TEST
    IR      IR                                        (one reading; see monitor_ir)
    ROTAB   ROTAB_<radius_in>_<degrees>[_<speed%>]    e.g. ROTAB_7_180 (+CCW around a point 7 in ahead)

Run this file directly for an interactive prompt (type ? at any prompt for help).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import serial  # pyserial

VALID_MOTORS = ("LF", "RF", "LB", "RB", "ALL")


def _fmt(x: float) -> str:
    """Format a number compactly: 100.0 -> '100', 2.5 -> '2.5'."""
    return f"{x:g}"


@dataclass
class BotCommand:
    """
    One command for the robot.

    kind     : "MOTOR", "STRAFE", "ROTATE", "ROTAB", "STOP", "TEST", or "IR"
    motor    : "LF", "RF", "LB", "RB" or "ALL" (MOTOR only)
    speed    : percent. MOTOR: -100..100 (negative = reverse). STRAFE/ROTATE: 0..100
    angle    : STRAFE: degrees +CCW from east (90 = forward).
               ROTATE: degrees, positive = CCW, negative = CW
    seconds  : run time. Required for MOTOR. Optional for STRAFE (omitted = until STOP)
               and ROTATE (omitted = firmware estimates time from degrees).
               ROTAB has no seconds: the firmware computes the time from the angle.
    radius   : ROTAB only. Inches from the robot's center straight ahead to the pivot point
               (0 = spin in place). The angle field holds the degrees to sweep (+CCW, -CW).
    """
    kind: str
    motor: Optional[str] = None
    speed: float = 0.0
    angle: float = 0.0
    seconds: Optional[float] = None
    radius: Optional[float] = None
    turn: float = 0.0

    # ---- convenience constructors ----
    @classmethod
    def motor_cmd(cls, motor: str, speed: float, seconds: float) -> "BotCommand":
        return cls(kind="MOTOR", motor=motor, speed=speed, seconds=seconds)

    @classmethod
    def strafe(cls, speed: float, angle: float, seconds: Optional[float] = None) -> "BotCommand":
        return cls(kind="STRAFE", speed=speed, angle=angle, seconds=seconds)

    @classmethod
    def rotate(cls, speed: float, degrees: float, seconds: Optional[float] = None) -> "BotCommand":
        return cls(kind="ROTATE", speed=speed, angle=degrees, seconds=seconds)

    @classmethod
    def rotab(cls, radius: float, degrees: float, speed: float = 50.0) -> "BotCommand":
        """Arc around a point `radius` inches ahead of the robot, sweeping `degrees` (+CCW)."""
        return cls(kind="ROTAB", radius=radius, angle=degrees, speed=speed)

    @classmethod
    def stop(cls) -> "BotCommand":
        return cls(kind="STOP")

    @classmethod
    def test(cls) -> "BotCommand":
        return cls(kind="TEST")

    @classmethod
    def ir(cls) -> "BotCommand":
        """Ask the Arduino for one reading of both IR sensors."""
        return cls(kind="IR")

    # ---- validation ----
    def __post_init__(self) -> None:
        self.kind = self.kind.upper()
        if self.motor is not None:
            self.motor = self.motor.upper()

        if self.kind == "MOTOR":
            if self.motor not in VALID_MOTORS:
                raise ValueError(f"motor must be one of {VALID_MOTORS}, got {self.motor!r}")
            if not -100 <= self.speed <= 100:
                raise ValueError("MOTOR speed must be between -100 and 100")
            if self.seconds is None or self.seconds <= 0:
                raise ValueError("MOTOR requires seconds > 0")

        elif self.kind == "STRAFE":
            if not 0 <= self.speed <= 100:
                raise ValueError("STRAFE speed must be between 0 and 100")
            if self.seconds is not None and self.seconds <= 0:
                raise ValueError("seconds must be > 0 (or None for until STOP)")

        elif self.kind == "ROTATE":
            if not 0 < self.speed <= 100:
                raise ValueError("ROTATE speed must be between 0 (exclusive) and 100")
            if self.angle == 0:
                raise ValueError("ROTATE degrees must be non-zero")
            if self.seconds is not None and self.seconds <= 0:
                raise ValueError("seconds must be > 0 (or None to estimate from degrees)")

        elif self.kind == "ROTAB":
            if self.radius is None or self.radius < 0:
                raise ValueError("ROTAB radius must be 0 or more (inches)")
            if self.angle == 0:
                raise ValueError("ROTAB degrees must be non-zero")
            if not 0 < self.speed <= 100:
                raise ValueError("ROTAB speed must be between 0 (exclusive) and 100")

        elif self.kind == "DRIVE":
            if not 0 <= self.speed <= 100:
                raise ValueError("DRIVE speed must be between 0 and 100")
            if not -100 <= self.turn <= 100:
                raise ValueError("DRIVE turn must be between -100 and 100")
            if self.speed == 0 and self.turn == 0:
                raise ValueError("DRIVE needs a non-zero speed or turn")

        elif self.kind in ("STOP", "TEST", "IR"):
            pass

        else:
            raise ValueError(f"Unknown command kind: {self.kind!r}")

    # ---- serialization ----
    def to_wire(self) -> str:
        """Return the command string WITHOUT the trailing newline."""
        if self.kind == "MOTOR":
            if self.seconds is None:  # already rejected in __post_init__; narrows the type
                raise ValueError("MOTOR requires seconds")
            return f"{self.motor}_{_fmt(self.speed)}_{_fmt(self.seconds)}"

        if self.kind in ("STRAFE", "ROTATE"):
            parts = [self.kind, _fmt(self.speed), _fmt(self.angle)]
            if self.seconds is not None:
                parts.append(_fmt(self.seconds))
            return "_".join(parts)

        if self.kind == "ROTAB":
            if self.radius is None:  # already rejected in __post_init__; narrows the type
                raise ValueError("ROTAB requires a radius")
            return f"ROTAB_{_fmt(self.radius)}_{_fmt(self.angle)}_{_fmt(self.speed)}"

        if self.kind == "DRIVE":
            parts = ["DRIVE", _fmt(self.speed), _fmt(self.angle), _fmt(self.turn)]
            if self.seconds is not None:
                parts.append(_fmt(self.seconds))
            return "_".join(parts)

        return self.kind  # STOP / TEST / IR


def open_bot_serial(port: str = "/dev/ttyACM0", baud: int = 115200, boot_wait: float = 2.0) -> serial.Serial:
    """
    Open the serial port. Opening it resets an Arduino Mega, so wait for it to boot
    and discard the startup banner.
    """
    ser = serial.Serial(port, baud, timeout=0.2)
    time.sleep(boot_wait)
    ser.reset_input_buffer()
    return ser


def send_command(
    ser: serial.Serial,
    cmd: BotCommand,
    read_reply: bool = True,
    reply_timeout: float = 0.5,
) -> List[str]:
    """
    Send a BotCommand to the Arduino, newline-terminated.

    If read_reply is True, collect the lines the Arduino prints back until it has been
    quiet for reply_timeout seconds, and return them (empty list if none).
    """
    line = cmd.to_wire() + "\n"
    ser.write(line.encode("ascii"))
    ser.flush()

    replies: List[str] = []
    if read_reply:
        last_rx = time.monotonic()
        while time.monotonic() - last_rx < reply_timeout:
            raw = ser.readline()
            if raw:
                replies.append(raw.decode("ascii", errors="replace").strip())
                last_rx = time.monotonic()
    return replies


# ---------------------------------------------------------------------------
# Interactive prompting
# ---------------------------------------------------------------------------

MENU_HELP = """
Commands:
  1  motor   Run one wheel (or ALL) at a set speed for a set time
  2  strafe  Drive in any direction (mecanum). Angle is +CCW from east:
               0 = right, 90 = forward, 180 = left, 270 = back
  3  rotate  Spin in place. Positive degrees = CCW, negative = CW
  4  stop    Brake all motors immediately
  5  test    Run the built-in automatic motor test sequence
  6  ir      Live IR sensor monitor:  L : ### B  R: ### W  (B/G/W = black/gray/white)
               Press Ctrl+C to stop monitoring
  7  rotab   Arc around a point in front of the robot (radius in inches, +CCW)
  q  quit    Exit

Type ? at any prompt to see help for that prompt.
"""


def _ask_number(
    prompt: str,
    help_text: str,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    optional: bool = False,
    nonzero: bool = False,
    min_exclusive: bool = False,
) -> Optional[float]:
    """(Internal) Ask for a number, re-prompting until valid. '?' shows help; blank returns None if optional."""
    while True:
        raw = input(f"{prompt}{' (optional, Enter to skip)' if optional else ''}: ").strip()

        if raw == "?":
            print(f"  {help_text}")
            continue
        if raw == "" and optional:
            return None

        try:
            value = float(raw)
        except ValueError:
            print("  Please enter a number (or ? for help).")
            continue

        if nonzero and value == 0:
            print("  Value cannot be zero.")
        elif min_val is not None and (value < min_val or (min_exclusive and value == min_val)):
            print(f"  Value must be {'greater than' if min_exclusive else 'at least'} {_fmt(min_val)}.")
        elif max_val is not None and value > max_val:
            print(f"  Value must be at most {_fmt(max_val)}.")
        else:
            return value


def _ask_float(
    prompt: str,
    help_text: str,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    nonzero: bool = False,
    min_exclusive: bool = False,
) -> float:
    """Ask for a required number. Always returns a float."""
    value = _ask_number(prompt, help_text, min_val, max_val, False, nonzero, min_exclusive)
    assert value is not None  # optional=False never returns None
    return value


def _ask_optional_float(
    prompt: str,
    help_text: str,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    nonzero: bool = False,
    min_exclusive: bool = False,
) -> Optional[float]:
    """Ask for an optional number. Blank input returns None."""
    return _ask_number(prompt, help_text, min_val, max_val, True, nonzero, min_exclusive)


def _ask_motor() -> str:
    while True:
        raw = input("Motor [LF/RF/LB/RB/ALL]: ").strip().upper()
        if raw == "?":
            print("  LF = left front, RF = right front, LB = left back, RB = right back, "
                  "ALL = all four at once.")
        elif raw in VALID_MOTORS:
            return raw
        else:
            print(f"  Choose one of {', '.join(VALID_MOTORS)} (or ? for help).")


def prompt_for_command() -> Optional[BotCommand]:
    """
    Interactively build a BotCommand, with help text at every step.
    Returns None if the user chooses to quit.
    """
    print(MENU_HELP)
    while True:
        choice = input("Command [1-7, q, ?]: ").strip().lower()

        if choice in ("?", "h", "help"):
            print(MENU_HELP)

        elif choice in ("q", "quit", "exit"):
            return None

        elif choice in ("1", "motor"):
            motor = _ask_motor()
            speed = _ask_float(
                "Speed % (-100 to 100)",
                "Percent of full power. Negative runs the motor in reverse.",
                -100, 100)
            seconds = _ask_float(
                "Seconds",
                "How long to run, in seconds. Decimals allowed (e.g. 2.5).",
                0, None, min_exclusive=True)
            return BotCommand.motor_cmd(motor, speed, seconds)

        elif choice in ("2", "strafe"):
            speed = _ask_float(
                "Speed % (0 to 100)",
                "Duty of the fastest wheel; the others are scaled to match.",
                0, 100)
            angle = _ask_float(
                "Angle in degrees",
                "Direction of travel, +CCW from the robot's east (right): "
                "0 = right, 90 = forward, 180 = left, 270 = back. Any angle works, e.g. 45.")
            seconds = _ask_optional_float(
                "Seconds",
                "How long to strafe. Skip to keep going until you send STOP.",
                0, None, min_exclusive=True)
            return BotCommand.strafe(speed, angle, seconds)

        elif choice in ("3", "rotate"):
            speed = _ask_float(
                "Speed % (greater than 0, up to 100)",
                "Duty applied to every wheel while spinning.",
                0, 100, min_exclusive=True)
            degrees = _ask_float(
                "Degrees (+CCW, -CW)",
                "Sign sets the direction: positive = counterclockwise, negative = clockwise. "
                "If you give seconds, only the sign is used; if you skip seconds, the "
                "firmware estimates run time from the size of this number.",
                nonzero=True)
            seconds = _ask_optional_float(
                "Seconds",
                "How long to spin. Skip to let the robot estimate the time from the degrees.",
                0, None, min_exclusive=True)
            return BotCommand.rotate(speed, degrees, seconds)

        elif choice in ("4", "stop"):
            return BotCommand.stop()

        elif choice in ("5", "test"):
            return BotCommand.test()

        elif choice in ("6", "ir"):
            return BotCommand.ir()

        elif choice in ("7", "rotab"):
            radius = _ask_float(
                "Radius in inches (0 or more)",
                "Distance from the center of the wheel X straight ahead to the point the robot "
                "circles. 0 spins in place.",
                0, None)
            degrees = _ask_float(
                "Degrees to sweep (+CCW, -CW)",
                "How far around the point to travel. Positive = counterclockwise, "
                "negative = clockwise. The firmware works out the run time.",
                nonzero=True)
            speed = _ask_optional_float(
                "Speed % (Enter for 50)",
                "Duty of the fastest wheel, greater than 0 up to 100. Skipping uses 50.",
                0, 100, min_exclusive=True)
            return BotCommand.rotab(radius, degrees, 50.0 if speed is None else speed)

        else:
            print("  Unrecognized choice. Enter 1-7, q to quit, or ? for help.")


# ---------------------------------------------------------------------------
# Live IR monitor
# ---------------------------------------------------------------------------

# Matches the Arduino's reply, e.g.  "Left | A0 raw: 123 | D0: 0 | BLACK"
_IR_LINE = re.compile(r"^(Left|Right)\s*\|\s*A0 raw:\s*(\d+)\s*\|\s*D0:\s*\d+\s*\|\s*(.+)$")
_CLASS_LETTER = {"BLACK": "B", "GRAY": "G", "WHITE": "W"}


def read_ir_once(ser: serial.Serial, timeout: float = 0.6) -> Tuple[Dict[str, Tuple[int, str]], List[str]]:
    """
    Send one IR command and parse the reply.

    Returns (readings, other_lines) where readings maps "Left"/"Right" to
    (raw_value, letter) with letter being B, G, W (or ? if uncalibrated), and
    other_lines holds any unrelated lines the Arduino printed (e.g. perimeter-retreat messages).
    """
    ser.write((BotCommand.ir().to_wire() + "\n").encode("ascii"))
    ser.flush()

    readings: Dict[str, Tuple[int, str]] = {}
    others: List[str] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and len(readings) < 2:
        raw = ser.readline()
        if not raw:
            continue
        line = raw.decode("ascii", errors="replace").strip()
        match = _IR_LINE.match(line)
        if match:
            side, value, label = match.groups()
            readings[side] = (int(value), _CLASS_LETTER.get(label.strip().upper(), "?"))
        elif line:
            others.append(line)
    return readings, others


def monitor_ir(ser: serial.Serial) -> None:
    """
    Continually poll the IR sensors and show them on one updating line:

        L :  123 B   R:  845 W

    (raw value, then B = black, G = gray, W = white). Press Ctrl+C to stop.
    """
    print("Monitoring IR sensors. Press Ctrl+C to stop.")
    try:
        while True:
            readings, others = read_ir_once(ser)

            # Show any other messages from the Arduino on their own line
            for line in others:
                print(f"\r{' ' * 40}\r{line}")

            if "Left" in readings and "Right" in readings:
                lv, ll = readings["Left"]
                rv, rl = readings["Right"]
                print(f"\rL : {lv:>4} {ll}   R: {rv:>4} {rl}   ", end="", flush=True)
            else:
                print("\rNo reply from Arduino...        ", end="", flush=True)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    # Change the port for your system (e.g. "COM3" on Windows,
    # "/dev/ttyACM0" on Linux, "/dev/cu.usbmodem1101" on macOS).
    PORT = "/dev/ttyACM0"

    with open_bot_serial(PORT) as bot:
        try:
            while True:
                command = prompt_for_command()
                if command is None:
                    break
                if command.kind == "IR":
                    monitor_ir(bot)
                    continue
                print(">>", command.to_wire())
                for reply in send_command(bot, command):
                    print("<<", reply)
                print()
        except (KeyboardInterrupt, EOFError):
            print()
        finally:
            # Make sure the robot isn't left driving when the script exits
            send_command(bot, BotCommand.stop(), read_reply=False)
            print("Sent STOP. Goodbye.")