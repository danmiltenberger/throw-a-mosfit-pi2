from tam_arduino import send_command, open_bot_serial
from tam_binocular import setup_left_right_cams, get_left_right_frames
from tam_switches import setup_switches


def main():

    # one time setup
    ser_connection = open_bot_serial()
    cam_left, cam_right = setup_left_right_cams()

    setup_switches()

    

