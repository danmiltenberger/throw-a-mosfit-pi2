from tam_frame import get_field_frame, show_frame_in_loop, overlap_frames, concat_frames
from tam_binocular import setup_left_right_cams, get_left_right_frames
from tam_vision import get_dual_camerastate
from tam_hsv import load_search_dict_from_csv
from tam_classes import get_settings
from tam_draw import draw_dualcamerastate_to_cam
from tam_switches import get_switch_status, TOGGLE_TEAM_COLOR, setup_switches


search_dict = load_search_dict_from_csv()
camL, camR = setup_left_right_cams()
setup_switches()





while True:

    if get_switch_status(TOGGLE_TEAM_COLOR) == True:
        settings = get_settings(our_team_is_orange= True)
    else:
        settings = get_settings(our_team_is_orange=False)

    frame_field_orig = get_field_frame(settings)

    frame_left, frame_right = get_left_right_frames(camL, camR)

    dual_cs = get_dual_camerastate(frame_left, frame_right, search_dict, settings)

    frame_cam = draw_dualcamerastate_to_cam(dual_cs, settings, frame_left, frame_right)

    frame_field = frame_field_orig.copy()

    frame_dashboard = concat_frames(frame_cam, frame_field)

    if show_frame_in_loop(frame_dashboard) == False:
        break


