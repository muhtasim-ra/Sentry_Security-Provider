import cv2
import dlib
import numpy as np
import threading
import winsound
import time
import os
import atexit
import ctypes
from pynput import mouse, keyboard

# --- IMPORT MODELS DIRECTLY ---
import face_recognition_models

# --- CONFIGURATION ---
GRACE_PERIOD = 5  # Seconds to identify before alarm
MATCH_TOLERANCE = 0.5  # Sensitivity
MEMORY_DURATION = 3.0  # How long it remembers you
LOCK_TIMEOUT = 10  # Seconds of alarm before it Locks the PC completely

# --- GLOBAL VARIABLES ---
sentry_active = False
alarm_mode = False
safe_exit = False
owner_descriptor = None
input_trigger = False

# Controller to "Jam" the mouse
mouse_controller = mouse.Controller()

# --- SETUP DLIB ---
print("Loading AI Models...")
detector = dlib.get_frontal_face_detector()
predictor_path = face_recognition_models.pose_predictor_model_location()
sp = dlib.shape_predictor(predictor_path)
face_rec_path = face_recognition_models.face_recognition_model_location()
facerec = dlib.face_recognition_model_v1(face_rec_path)
print(">> Models Loaded.")


# --- HELPER FUNCTIONS ---
def get_encoding(frame):
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    dets = detector(rgb_frame, 1)
    if len(dets) == 0: return None, None
    shape = sp(rgb_frame, dets[0])
    face_descriptor = facerec.compute_face_descriptor(rgb_frame, shape)
    return np.array(face_descriptor), dets[0]


def lock_workstation():
    # Kicks the user out to the Windows Login Screen
    print("!!! BANISHING INTRUDER !!!")
    ctypes.windll.user32.LockWorkStation()


# --- HARDWARE LISTENERS ---
def on_input(x, y=None):
    global input_trigger
    if sentry_active:
        input_trigger = True


def start_input_listener():
    m_listener = mouse.Listener(on_move=on_input, on_click=on_input)
    k_listener = keyboard.Listener(on_press=on_input)
    m_listener.start()
    k_listener.start()


def emergency_lockdown():
    # If script dies without safe exit, Sleep the PC
    if not safe_exit and sentry_active:
        print("!!! UNAUTHORIZED KILL DETECTED !!!")
        winsound.Beep(3000, 500)
        os.system("rundll32.exe powrprof.dll,SetSuspendState 0,1,0")


atexit.register(emergency_lockdown)


# --- MAIN PROGRAM ---
def start_lockdown_sentry():
    global sentry_active, alarm_mode, owner_descriptor, safe_exit, input_trigger

    start_input_listener()
    cap = cv2.VideoCapture(0)

    # --- PHASE 1: SETUP ---
    print("---------------------------------------------")
    print("   SETUP: Look at camera & Press SPACE")
    print("---------------------------------------------")
    while True:
        ret, frame = cap.read()
        if not ret: continue
        cv2.imshow("Sentry Setup", frame)
        if cv2.waitKey(1) == 32:
            enc, box = get_encoding(frame)
            if enc is not None:
                owner_descriptor = enc
                print(">> OWNER REGISTERED!")
                winsound.Beep(1000, 200)
                cv2.destroyWindow("Sentry Setup")
                break

    # --- PHASE 2: ARMING ---
    print("Arming in 5 seconds... Step away.")
    time.sleep(5)
    input_trigger = False
    sentry_active = True
    print("*** SENTRY ACTIVE - LOCKDOWN READY ***")

    # Create the Window and force it to be "Always On Top"
    cv2.namedWindow("Sentry HUD", cv2.WND_PROP_FULLSCREEN)
    cv2.setWindowProperty("Sentry HUD", cv2.WND_PROP_TOPMOST, 1)

    trigger_timer = 0
    alarm_start_time = 0
    warning_issued = False
    frame_count = 0
    last_owner_seen_time = 0

    while True:
        ret, frame = cap.read()
        frame_count += 1

        # A. INTELLIGENT FACE CHECK (Every 5 frames)
        found_owner = False
        found_unknown = False
        if frame_count % 5 == 0:
            current_enc, box = get_encoding(frame)
            if current_enc is not None:
                dist = np.linalg.norm(owner_descriptor - current_enc)
                l, t, r, b = box.left(), box.top(), box.right(), box.bottom()
                if dist < MATCH_TOLERANCE:
                    found_owner = True
                    cv2.rectangle(frame, (l, t), (r, b), (0, 255, 0), 2)
                else:
                    found_unknown = True
                    cv2.rectangle(frame, (l, t), (r, b), (0, 0, 255), 2)

        # B. LOGIC & MEMORY
        if found_owner:
            last_owner_seen_time = time.time()
            alarm_mode = False
            warning_issued = False
            trigger_timer = 0
            input_trigger = False
            alarm_start_time = 0  # Reset lockdown timer

        # SAFE ZONE
        if time.time() - last_owner_seen_time < MEMORY_DURATION:
            cv2.putText(frame, "ACCESS GRANTED", (50, 50), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
            cv2.rectangle(frame, (0, 0), (frame.shape[1], frame.shape[0]), (0, 255, 0), 10)

        # THREAT ZONE
        else:
            reason = ""
            if found_unknown:
                reason = "UNKNOWN FACE"
            elif input_trigger:
                reason = "MOUSE/KEYBOARD"

            if reason:
                # 1. Start Warning
                if not warning_issued:
                    warning_issued = True
                    trigger_timer = time.time()
                    print(f"\n[WARNING] Triggered by: {reason}")

                elapsed = time.time() - trigger_timer

                # 2. Check Timers
                if elapsed > GRACE_PERIOD:
                    if not alarm_mode:
                        alarm_mode = True
                        alarm_start_time = time.time()  # Start the lockdown clock
                else:
                    # COUNTDOWN
                    remaining = GRACE_PERIOD - elapsed
                    cv2.putText(frame, f"IDENTIFYING... {int(remaining)}s", (50, 100), cv2.FONT_HERSHEY_SIMPLEX, 1,
                                (0, 165, 255), 3)

                    # JAMMING: Even during the "Identifying" phase, we annoy them a little
                    # to prevent them from closing the window quickly.
                    if int(remaining) < 2:
                        mouse_controller.position = (0, 0)

        # C. ALARM & LOCKDOWN
        if alarm_mode:
            cv2.putText(frame, "!!! SECURITY BREACH !!!", (50, 250), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)
            winsound.Beep(2000, 100)

            # --- SECURITY MEASURE 1: MOUSE TRAP ---
            # We continuously force the mouse to the top-left corner (0,0)
            # This makes it impossible to click anything.
            mouse_controller.position = (0, 0)

            # --- SECURITY MEASURE 2: WINDOW LOCK ---
            # Force our window to stay on top
            cv2.setWindowProperty("Sentry HUD", cv2.WND_PROP_TOPMOST, 1)

            # --- SECURITY MEASURE 3: BANISHMENT ---
            # If they persist for more than 10 seconds... LOCK WINDOWS.
            if time.time() - alarm_start_time > LOCK_TIMEOUT:
                lock_workstation()
                # We break here because locking the station usually pauses the script anyway
                break

        cv2.imshow("Sentry HUD", frame)

        # D. SAFE EXIT
        k = cv2.waitKey(1)
        if k == ord('q'):
            if time.time() - last_owner_seen_time < MEMORY_DURATION:
                safe_exit = True
                print("System Deactivated by Owner.")
                break
            else:
                print("CANNOT EXIT - OWNER NOT RECOGNIZED")

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    start_lockdown_sentry()