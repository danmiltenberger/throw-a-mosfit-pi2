"""
Soccer bot main program (your updated main with the lost-ball / latency / safety changes).

Changes from your version:
  1. Ball vanishing while it was low in the frame = "close", so creep forward (blind push)
     until the sonar confirms the ball, instead of going back to searching.
  2. Short grace period before searching; the search spins toward the side the ball was last seen.
  3. Approach uses DRIVE (strafe + rotate) so the bot steers toward the ball while driving.
  4. Sonar "have ball" is debounced both ways (N consecutive readings to latch / to release).
  5. Search list returns to search_list_all when the ball is no longer ours (before, once the
     ball was ours the list stayed on goal-only, so the bot could not find the ball again).
  6. Commands no longer wait 0.5 s for an Arduino reply (read_reply=False), carry a firmware-side
     time limit, and are re-sent as a heartbeat only when they change or are about to expire.
  7. After the Arduino reports an "IR:" perimeter retreat, commands pause long enough for it to finish.
  8. LCD is only rewritten when the text changed (and not more often than LCD_MIN_INTERVAL).
  9. The robot is always sent STOP when a match ends or crashes; "PROGRAM ENDED" is only shown when
     the program actually exits (before, it was shown every time the START switch was turned off).

Assumes ball_pos_px is (x, y) in pixels with y increasing downward.
"""

from tam_arduino import send_command, open_bot_serial
from tam_binocular import setup_left_right_cams, get_left_right_frames
from tam_switches import setup_switches, get_switch_status, TOGGLE_MATCH_TYPE, TOGGLE_SEND_COMMANDS, TOGGLE_TEAM_COLOR
from tam_sonar import is_ball_ours, read_sonar_in
from tam_vision import get_dual_camerastate
from tam_classes import get_settings, Settings
from tam_hsv import load_search_dict_from_csv
from tam_arduino import BotCommand, send_command
from tam_constants import SCREEN_CENTER_X, BALL_RED, HAT_BLUE, GOALPOST_PURPLE, GOALPOST_GREEN, HAT_YELLOW
from tam_draw import draw_dualcamerastate_to_cam
from tam_frame import show_frame_in_loop
from tam_topdown import calc_angle_from_screen_center
from tam_lcd import write_lcd_lines
import math
import time


SHOW_DEBUG_CAMERA : bool = True

# ---- speeds ----
DEFAULT_SPEED_PERCENT = 20
BLIND_PUSH_SPEED_PERCENT = 15      # creep speed once the ball is below the cameras
MIN_ROTATE_SPEED = 20

# ---- centering / steering / search (TUNE) ----
CENTER_TOLERANCE_DEG = 5           # inside this, no steering correction
ROTATE_IN_PLACE_DEG = 25           # ball further off-axis than this: stop and turn on the spot first
TURN_GAIN = 1.5                    # DRIVE turn % per degree of bearing error
MAX_TURN_PERCENT = 30
SEARCH_ROTATE_DEG = 30

# ---- lost-ball handling (TUNE) ----
NEAR_BALL_Y_FRACTION = 0.75        # ball center lower than this fraction of frame height = "close"
BLIND_PUSH_MAX_SECONDS = 1.5       # max time to creep after the ball vanishes up close
LOST_GRACE_SECONDS = 0.4           # wait this long for the detector to re-acquire before searching

# ---- sonar capture ----
BALL_OURS_INCHES = 5               # sonar reading at or below this = ball is in the pocket
SONAR_CONFIRM_FRAMES = 3           # consecutive readings needed to latch / release "have ball"

# ---- serial / safety ----
CMD_TTL_SECONDS = 0.25             # firmware stops each drive command after this long
REFRESH_SECONDS = 0.12             # re-send interval (heartbeat) while a command persists
RETREAT_HOLD_SECONDS = 0.8         # pause sending after an IR retreat (firmware ESCAPE_SECONDS is 0.6)

# ---- LCD ----
LCD_MIN_INTERVAL = 0.3             # seconds between LCD writes


def print_and_lcd(lines : list[str]):
    for line in lines:
        print(line)

    write_lcd_lines(lines)


def drain_arduino(ser) -> bool:
    """
    Read and discard whatever the Arduino printed. Returns True if it reported a
    perimeter retreat (a line starting with "IR:").
    """
    retreat = False
    while ser.in_waiting:
        line = ser.readline().decode("ascii", errors="replace").strip()
        if line.startswith("IR:"):
            print("arduino:", line)
            retreat = True
    return retreat


def send_throttled(ser, cmd: BotCommand, sent: dict) -> None:
    """Send cmd only when it changed or the refresh interval has passed."""
    now = time.monotonic()
    wire = cmd.to_wire()
    if wire != sent["wire"] or now - sent["time"] >= REFRESH_SECONDS:
        send_command(ser=ser, cmd=cmd, read_reply=False)
        sent["wire"] = wire
        sent["time"] = now


def main():

    # one time setup
    print("setting up serial connection")
    ser_connection = open_bot_serial()

    print("setting up cameras")
    cam_left, cam_right = setup_left_right_cams()

    print("setting up switches")
    setup_switches()

    print("setting up match vars")
    match_settings = get_settings(our_team_is_orange=False)     # TODO tie this to switch

    print("setting up hsv search dictionary")
    search_dict = load_search_dict_from_csv()

    try:
        while True:
            match_settings = update_match_settings()
            run_match(match_settings, cam_left, cam_right, ser_connection, search_dict)

    except KeyboardInterrupt:
        print("keyboard interrupt, closing")

    finally:
        # one time closing: send stop command as final message
        print("sending stop command, program closed")
        write_lcd_lines(["PROGRAM ENDED"])
        send_command(ser=ser_connection, cmd=BotCommand("STOP"), read_reply=False)



def run_match(match_settings: Settings, cam_left, cam_right, ser_connection, search_dict):

    if match_settings.our_team_is_orange == True:
        opponent_color = HAT_YELLOW
    else:
        opponent_color = HAT_BLUE

    search_list_for_ball = [opponent_color, BALL_RED]
    search_list_for_goal = [opponent_color, GOALPOST_GREEN, GOALPOST_PURPLE]
    search_list_all = [opponent_color, BALL_RED, GOALPOST_GREEN, GOALPOST_PURPLE]
    search_list = search_list_all


    # default lcd info
    status = "STATUS: UNDECIDED"
    sonar_dis = "SONAR IN: NA"

    # ---- state carried between frames ----
    last_seen_time = -999.0
    last_ball_was_close = False
    search_dir = 1                  # +1 = rotate left (CCW), -1 = rotate right (CW)
    sonar_hits = 0
    sonar_misses = 0
    has_ball = False
    hold_until = 0.0                # no drive commands before this time (IR retreat in progress)
    sent = {"wire": None, "time": 0.0}
    last_state = ""
    last_lcd_lines = None
    last_lcd_time = 0.0

    try:
        while True:
            now = time.monotonic()

            # break if stop sending commands
            if get_switch_status(TOGGLE_SEND_COMMANDS) == False:
                break

            if drain_arduino(ser_connection):
                hold_until = now + RETREAT_HOLD_SECONDS

            # our bot is blind to the ball below the cameras, so sonar checks if we have the ball
            dis_in = read_sonar_in()
            if dis_in is None:
                dis_in = 999
            else:
                dis_in = round(dis_in, 1)
                sonar_dis = f"SONAR IN: {dis_in}"

            # debounce the sonar in both directions
            if dis_in <= BALL_OURS_INCHES:
                sonar_hits += 1
                sonar_misses = 0
            else:
                sonar_misses += 1
                sonar_hits = 0

            if sonar_hits >= SONAR_CONFIRM_FRAMES:
                has_ball = True
            elif sonar_misses >= SONAR_CONFIRM_FRAMES:
                has_ball = False

            # goal-only while we hold the ball; otherwise search for everything (incl. the ball)
            search_list = search_list_for_goal if has_ball else search_list_all

            # read and understand the frames
            frame_left, frame_right = get_left_right_frames(cam_left, cam_right)
            dual_cs = get_dual_camerastate(
                frame_left=frame_left,
                frame_right=frame_right,
                match_set=match_settings,
                search_dict=search_dict,
                search_list=search_list)

            # ---- update what we know about the ball ----
            ball_in_left = dual_cs.left.ball_in_frame
            ball_in_right = dual_cs.right.ball_in_frame
            ball_seen = (ball_in_left or ball_in_right) and not has_ball
            bearing_deg = 0.0

            if ball_seen:
                ball_pos_px = dual_cs.left.ball_pos_px if ball_in_left else dual_cs.right.ball_pos_px
                bearing_deg = math.degrees(calc_angle_from_screen_center(ball_pos_px))
                last_seen_time = now
                last_ball_was_close = ball_pos_px.y > NEAR_BALL_Y_FRACTION * frame_left.shape[0]
                search_dir = 1 if bearing_deg > 0 else -1

            if has_ball:
                last_ball_was_close = False     # it's in the pocket; no blind push needed

            since_seen = now - last_seen_time

            # ---- choose a command (default: brakes on) ----
            cmd_to_send : BotCommand = BotCommand("STOP")

            # if we have the ball
            if has_ball:
                # look for the opponent goal!  (TODO: goal-finding commands go here)
                state = "ball is ours!"
                status = "STATUS: LOOK FOR GOAL"

            # if the ball is in either camera frame, center our bot to the ball
            elif ball_seen:
                if abs(bearing_deg) > ROTATE_IN_PLACE_DEG:
                    # far off to the side: turn on the spot until it's roughly ahead
                    if bearing_deg > 0:
                        state = "centering ball: rotating left"
                        status = "STATUS: BALL LEFT"
                    else:
                        state = "centering ball: rotating right"
                        status = "STATUS: BALL RIGHT"
                    cmd_to_send = BotCommand("ROTATE", angle=10 if bearing_deg > 0 else -10,
                                             speed=MIN_ROTATE_SPEED, seconds=CMD_TTL_SECONDS)
                else:
                    # roughly ahead: drive forward while steering toward it
                    # (bearing > 0 = ball on the left = positive/CCW turn)
                    if abs(bearing_deg) <= CENTER_TOLERANCE_DEG:
                        turn = 0.0
                    else:
                        turn = max(-MAX_TURN_PERCENT, min(MAX_TURN_PERCENT, TURN_GAIN * bearing_deg))
                    state = "driving toward ball"
                    status = "STATUS: CHASE BALL"
                    cmd_to_send = BotCommand("DRIVE", angle=90, speed=DEFAULT_SPEED_PERCENT,
                                             turn=round(turn, 1), seconds=CMD_TTL_SECONDS)

            # ball dropped out of view while low in the frame: it's under/near the cameras, not lost
            elif last_ball_was_close and since_seen < BLIND_PUSH_MAX_SECONDS:
                state = "ball below cameras: blind push"
                status = "STATUS: BLIND PUSH"
                cmd_to_send = BotCommand("STRAFE", angle=90, speed=BLIND_PUSH_SPEED_PERCENT,
                                         seconds=CMD_TTL_SECONDS)

            # ball briefly missing: give the detector a moment before searching
            elif since_seen < LOST_GRACE_SECONDS:
                state = "ball briefly missing: waiting"
                status = "STATUS: BALL MISSING"

            # if we don't have the ball and it's not in frame, look for it
            else:
                state = "rotating to look for ball"
                status = "STATUS: LOOK FOR BALL"
                cmd_to_send = BotCommand("ROTATE", angle=SEARCH_ROTATE_DEG * search_dir,
                                         speed=MIN_ROTATE_SPEED, seconds=CMD_TTL_SECONDS)

            if state != last_state:
                print(f"{state}, sonar dis: {dis_in}")
                last_state = state

            # ---- send (unless an IR retreat is still in progress) ----
            if now >= hold_until:
                send_throttled(ser_connection, cmd_to_send, sent)

            # ---- LCD: only when the text changed, and not too often ----
            lines = [
                "MATCH BEGAN",
                status,
                sonar_dis
                ]
            if lines != last_lcd_lines and now - last_lcd_time >= LCD_MIN_INTERVAL:
                write_lcd_lines(lines=lines)
                last_lcd_lines = lines
                last_lcd_time = now

            if SHOW_DEBUG_CAMERA:
                frame_cs = draw_dualcamerastate_to_cam(dual_cs, match_settings, frame_left, frame_right)
                if show_frame_in_loop(frame_cs) == False:
                    break

    finally:
        # always leave the robot stopped when a match ends, even if the loop crashed
        send_command(ser=ser_connection, cmd=BotCommand("STOP"), read_reply=False)



def update_match_settings() -> Settings:
     while True:
    
        if get_switch_status(TOGGLE_TEAM_COLOR) == True:
            match_settings = get_settings(our_team_is_orange=True)
            team_info_line = "US: ORANGE GRE-PUR"

        else:
            match_settings = get_settings(our_team_is_orange=False)
            team_info_line = "US: YELLOW PUR-GRE"

        if get_switch_status(TOGGLE_MATCH_TYPE) == True:
            match_type_line = "MATCH: 1v1"
        else:
            match_type_line = "MATCH: PENALTY"



        if get_switch_status(TOGGLE_SEND_COMMANDS) == True:
            return match_settings
            

        lcd_lines = [
        "CHANGE SETTINGS",
        team_info_line,
        match_type_line,
        "switch START to go"
        ]

        write_lcd_lines(lcd_lines)

            

if __name__ == "__main__":
    main()