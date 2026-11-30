from tam_arduino import send_command, open_bot_serial
from tam_binocular import setup_left_right_cams, get_left_right_frames
from tam_switches import setup_switches, get_switch_status, TOGGLE_MATCH_TYPE, TOGGLE_SEND_COMMANDS, TOGGLE_TEAM_COLOR
from tam_sonar import is_ball_ours, read_sonar_in
from tam_vision import get_dual_camerastate
from tam_classes import get_settings, Settings
from tam_hsv import load_search_dict_from_csv
from tam_arduino import BotCommand, send_command
from tam_constants import SCREEN_CENTER_X, BALL_RED, HAT_BLUE, HAT_FUCHSIA, HAT_GREEN, HAT_YELLOW
from tam_draw import draw_dualcamerastate_to_cam
from tam_frame import show_frame_in_loop
from tam_topdown import calc_angle_from_screen_center
from tam_lcd import write_lcd_lines
import math


SHOW_DEBUG_CAMERA : bool = True

DEFAULT_SPEED_PERCENT = 20

MIN_ROTATE_SPEED = 20


def print_and_lcd(lines : list[str]):
    for line in lines:
        print(line)

    write_lcd_lines(lines)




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

    while True:
        try:
            match_settings = update_match_settings()
            run_match(match_settings, cam_left, cam_right, ser_connection, search_dict)

        except KeyboardInterrupt:
            print("keyboard interrupt, closing")
            break

        finally:
            # one time closing
            # send stop command as final message
            print("sending stop command, program closed")
            lines = ["PROGRAM ENDED"]
            write_lcd_lines(lines)
            cmd_to_send : BotCommand = BotCommand("STOP")
            send_command(ser=ser_connection, cmd=cmd_to_send)



def run_match(match_settings: Settings, cam_left, cam_right, ser_connection, search_dict):

    if match_settings.our_team_is_orange == True:
        opponent_color = HAT_YELLOW
    else:
        opponent_color = HAT_BLUE

    search_list_for_ball = [opponent_color, BALL_RED]
    search_list_for_goal = [opponent_color, HAT_GREEN, HAT_FUCHSIA]
    search_list_all = [opponent_color, BALL_RED, HAT_GREEN, HAT_FUCHSIA]
    search_list = search_list_all


    # default lcd info
    status = "STATUS: UNDECIDED"
    sonar_dis = "SONAR IN: NA"


    while True:

        # break if stop sending commands
        if get_switch_status(TOGGLE_SEND_COMMANDS) == False:
            break

        # read and understand the frames
        frame_left, frame_right = get_left_right_frames(cam_left, cam_right)
        dual_cs = get_dual_camerastate(
            frame_left=frame_left, 
            frame_right=frame_right, 
            match_set=match_settings, 
            search_dict=search_dict,
            search_list=search_list)

        # default to brakes on, commands to be overwritten below
        cmd_to_send : BotCommand = BotCommand("STOP")

        # our bot is blind to the ball below the cameras, so sonar checks if we have the ball
        dis_in = read_sonar_in()
        if dis_in is None:
            dis_in = 999
        else:
            dis_in = round(dis_in,1)
            sonar_dis = f"SONAR IN: {dis_in}"

        # if we have the ball
        if dis_in <= 5:
            # look for the opponent goal!
            print("ball is ours!")
            status = "STATUS: LOOK FOR GOAL"
            search_list = search_list_for_goal

            
        # if the ball is in either camera frame, center our bot to the ball
        elif (dual_cs.left.ball_in_frame) or (dual_cs.right.ball_in_frame):

            if dual_cs.left.ball_in_frame:
                ball_pos_px = dual_cs.left.ball_pos_px
            else:
                ball_pos_px = dual_cs.right.ball_pos_px

            # stop rotation and focus on the ball
            cmd_to_send : BotCommand = BotCommand("STOP")

            # try and center the ball in the frame
            angle_from_bot = calc_angle_from_screen_center(ball_pos_px)
            degrees_from_center = math.degrees(angle_from_bot)

            # if the degree is like 20 (very far left on screen)
            if degrees_from_center >  5:
                #input("centering ball: hit enter to rotate left")
                print(f"centering ball: rotating left, sonar dis: {dis_in}")
                status = "STATUS: BALL LEFT"
                cmd_to_send = BotCommand("ROTATE", angle= 10, speed=MIN_ROTATE_SPEED)
            
            # if the degree is like -20 (very far right on screen)
            elif degrees_from_center < -5:
                #input("centering ball: hit enter to rotate right")
                print(f"centering ball: rotating right, sonar dis: {dis_in}")
                status = "STATUS: BALL RIGHT"
                cmd_to_send = BotCommand("ROTATE", angle= -10, speed=MIN_ROTATE_SPEED)

            # drive to the ball!
            else:
                #input("drive to ball? Hit enter to execute")
                print(f"driving toward ball, sonar dis: {dis_in}")
                status = "STATUS: CHASE BALL"
                cmd_to_send = BotCommand(kind="STRAFE", angle=90, speed=DEFAULT_SPEED_PERCENT)

        # if we don't have the ball and it's not in frame, look for it
        else:
            print(f"rotating to look for ball, sonar dis: {dis_in}")
            status = "STATUS: LOOK FOR BALL"
            slow_rotate_command = BotCommand(kind="ROTATE", angle= 30, speed=MIN_ROTATE_SPEED)
            cmd_to_send = slow_rotate_command

        send_command(ser=ser_connection, cmd=cmd_to_send)

        lines = [
            "MATCH BEGAN",
            status,
            sonar_dis
            ]
        write_lcd_lines(lines=lines)

        if SHOW_DEBUG_CAMERA:
            frame_cs = draw_dualcamerastate_to_cam(dual_cs, match_settings, frame_left, frame_right)
            if show_frame_in_loop(frame_cs) == False:
                break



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