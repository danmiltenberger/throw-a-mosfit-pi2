from tam_arduino import send_command, open_bot_serial
from tam_binocular import setup_left_right_cams, get_left_right_frames
#from tam_switches import setup_switches, get_switches_status_dict
from tam_sonar import is_ball_ours
from tam_vision import get_dual_camerastate
from tam_classes import get_settings
from tam_hsv import load_search_dict_from_csv
from tam_arduino import BotCommand, send_command
from tam_constants import SCREEN_CENTER_X
from tam_draw import draw_dualcamerastate_to_cam
from tam_frame import show_frame_in_loop


DEFAULT_SPEED_PERCENT = 30


def main():

    # one time setup
    print("setting up serial connection")
    ser_connection = open_bot_serial()

    print("setting up cameras")
    cam_left, cam_right = setup_left_right_cams()
    #setup_switches()

    print("setting up match vars")
    match_settings = get_settings(our_team_is_orange=False)     # TODO tie this to switch

    print("setting up hsv search dictionary")
    search_dict = load_search_dict_from_csv()

    
    while True:
        #switch_status_dict = get_switches_status_dict()

        frame_left, frame_right = get_left_right_frames(cam_left, cam_right)

        dual_cs = get_dual_camerastate(frame_left=frame_left, frame_right=frame_right, match_set=match_settings, search_dict=search_dict)
        frame_cs = draw_dualcamerastate_to_cam(dual_cs, match_settings, frame_left, frame_right)


        # default to brakes on, commands to be overwritten below
        cmd_to_send : BotCommand = BotCommand("STOP")

        # our bot is blind to the ball below the cameras, so sonar checks if we have the ball
        if is_ball_ours():

            # look for the opponent goal!
            print("ball is ours!")
            break

        # if the ball is in either camera frame, center our bot to the ball
        elif (dual_cs.left.ball_in_frame) or (dual_cs.right.ball_in_frame):

            # stop rotation or whatever and focus on the ball
            cmd_to_send : BotCommand = BotCommand("STOP")



            if dual_cs.left.ball_in_frame:
                ball_pos_px = dual_cs.left.ball_pos_px
            else:
                ball_pos_px = dual_cs.right.ball_pos_px

            max_pixels_from_center = 50
            screen_center = SCREEN_CENTER_X

            print("found ball!")
            break

  

        # if we don't have the ball and it's not in frame, look for it
        else:
            print("rotating to look for ball")
            slow_rotate_command = BotCommand(kind="ROTATE", angle= 360, speed=15)
            cmd_to_send = slow_rotate_command

        # TODO - only allow sending to arduino if switched on

        send_command(ser=ser_connection, cmd=cmd_to_send)

        if show_frame_in_loop(frame_cs) == False:
            break

    # send stop command as final message
    cmd_to_send : BotCommand = BotCommand("STOP")
    send_command(ser=ser_connection, cmd=cmd_to_send)

        
            

if __name__ == "__main__":
    main()