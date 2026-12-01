/*
  Stepper + DC motor test with serial command control (Arduino Mega)
  Libraries: AccelStepper, SparkFun TB6612FNG (SparkFun_TB6612.h)

  SERIAL COMMANDS (115200 baud, newline-terminated):
    <MOTOR>_<SPEED%>_<SECONDS>     e.g.  LF_100_10   left front, 100% speed, 10 s
                                         RB_-50_2.5  right back, 50% reverse, 2.5 s
    MOTOR: LF, RF, LB, RB, or ALL
    SPEED: -100 to 100 (negative = reverse)
    SECONDS: run time, decimals allowed

    STRAFE_<SPEED%>_<ANGLE>[_<SECONDS>]   mecanum drive (X roller layout)
        ANGLE is in degrees, +CCW from the robot's east (right):
          0 = right, 90 = forward, 180 = left, 270 = back
        e.g.  STRAFE_50_90      forward at 50% until STOP
              STRAFE_100_180_3  strafe left at 100% for 3 s
        SPEED % is the duty of the fastest wheel; the other wheels are scaled to match.

    ROTATE_<SPEED%>_<DEGREES>[_<SECONDS>]   spin in place
        DEGREES sign sets direction: positive = CCW, negative = CW (same +CCW
        convention as STRAFE). SPEED % is the duty of every wheel (0-100).
        If SECONDS is given, the robot spins for that long and the magnitude of
        DEGREES only supplies the direction.
        If SECONDS is omitted, run time is estimated from |DEGREES| using the
        DEG_PER_SEC_AT_100 calibration constant below (open loop, no heading sensor).
        e.g.  ROTATE_60_90        turn about 90 deg CCW at 60% (estimated time)
              ROTATE_80_-180_2    spin CW at 80% for 2 s

    ROTAB_<RADIUS_IN>_<DEGREES>[_<SPEED%>]   rotate about a point in front of the robot
        The robot follows an arc of the given radius (inches, measured from the center
        of the mecanum X straight ahead to the pivot point) while turning DEGREES
        (positive = CCW, negative = CW). Radius 0 = spin in place.
        SPEED % is the duty of the fastest wheel (default 50). Run time is estimated from
        DEGREES using DEG_PER_SEC_AT_100 and ROBOT_K_IN below (open loop).
        e.g.  ROTAB_7_180      swing 180 deg CCW around a point 7 in ahead
              ROTAB_7_-90_80   90 deg CW around the same point at 80%

    DRIVE_<SPEED%>_<ANGLE>_<TURN%>[_<SECONDS>]   strafe and rotate at the same time
        SPEED % and ANGLE work exactly like STRAFE (ANGLE +CCW from east, 90 = forward).
        TURN % is added rotation: positive = CCW (left), negative = CW (right), 0 = pure strafe.
        SPEED 0 with a TURN gives a spin in place. If any wheel would exceed 100%, all
        wheels are scaled down together so the motion keeps its shape.
        SECONDS is optional (omitted = until STOP). Handy for steering toward a target:
        e.g.  DRIVE_20_90_10      forward at 20% while curving left
              DRIVE_20_90_-8_0.25 forward while curving right, auto-stops after 0.25 s

    STOP    brake all motors immediately
    TEST    run the full automatic motor test sequence
    IR      print the current IR sensor readings once

  PERIMETER AVOIDANCE: the floor is black with a white perimeter. The IR sensors are on
  the front of the robot: Left = FRONT LEFT (A0 analog, A1 digital), Right = FRONT RIGHT (A2 analog, A3 digital).
  If a sensor reads WHITE while the robot is moving, it retreats briefly and then stops:
    - while a STRAFE is active: reverses the travel heading (heading + 180 deg)
    - otherwise: both sensors white -> back up (270), right only -> move left (180),
      left only -> move right (0)
  Tune ESCAPE_SPEED_PCT and ESCAPE_SECONDS below. If the robot is still on white after
  a retreat it retries (up to MAX_ESCAPE_TRIES), then stops. Any new serial command
  cancels a retreat in progress. (The blocking TEST sequence is not interrupted.)
  Calibrate whiteValue/grayValue/blackValue per sensor in irSensors[] below.

  Commands are non-blocking: each motor stops on its own timer.

  MOTOR MAPPING (edit motorNames[]/motors[] below if yours differs):
    Back driver  (Left-Back pins)   A = LB, B = RB
    Front driver (Right-Front pins) A = RF, B = LF

  IMPORTANT: for STRAFE to work, a POSITIVE speed must spin every wheel
  "forward" (robot moves forward). Set the per-motor offsets below so this is true.
*/

#include <AccelStepper.h>
#include <SparkFun_TB6612.h>

// IRSensor is defined up here (before any function) so the Arduino IDE's
// auto-generated function prototypes can see the type.
struct IRSensor {
  const char* name;
  int analogPin;
  int digitalPin;
  int whiteValue;   // raw reading over white
  int grayValue;    // raw reading over gray
  int blackValue;   // raw reading over black (readings rise as the surface gets darker)
};

// ---------------- Stepper pins ----------------
#define L_STEP_EN   22
#define L_STEP_STEP 24
#define L_STEP_DIR  26

#define R_STEP_EN   23
#define R_STEP_STEP 25
#define R_STEP_DIR  27

AccelStepper stepperL(AccelStepper::DRIVER, L_STEP_STEP, L_STEP_DIR);
AccelStepper stepperR(AccelStepper::DRIVER, R_STEP_STEP, R_STEP_DIR);

// ---------------- DC motor pins ----------------
// Left (Back) driver
#define LB_PWMA 7
#define LB_AIN2 12
#define LB_AIN1 11
#define LB_STBY 10
#define LB_BIN1 9
#define LB_BIN2 8
#define LB_PWMB 6

// Right (Front) driver
#define RF_PWMA 5
#define RF_AIN2 44
#define RF_AIN1 46
#define RF_STBY 48
#define RF_BIN1 50
#define RF_BIN2 52
#define RF_PWMB 4

// Offset: set to -1 for any motor that spins the wrong way
const int LB_A_offset = 1;
const int LB_B_offset = 1;
const int RF_A_offset = -1;
const int RF_B_offset = 1;

//             In1      In2      PWM      Offset   STBY
Motor motorLB_A(LB_AIN1, LB_AIN2, LB_PWMA, LB_A_offset, LB_STBY);
Motor motorLB_B(LB_BIN1, LB_BIN2, LB_PWMB, LB_B_offset, LB_STBY);
Motor motorRF_A(RF_AIN1, RF_AIN2, RF_PWMA, RF_A_offset, RF_STBY);
Motor motorRF_B(RF_BIN1, RF_BIN2, RF_PWMB, RF_B_offset, RF_STBY);

// ---------------- Motor name lookup ----------------
const int NUM_MOTORS = 4;
const char *motorNames[NUM_MOTORS] = {"LB", "RB", "RF", "LF"};
Motor *motors[NUM_MOTORS] = {&motorLB_A, &motorLB_B, &motorRF_A, &motorRF_B};

bool motorActive[NUM_MOTORS]         = {false, false, false, false};
bool motorTimed[NUM_MOTORS]          = {false, false, false, false};  // false = run until STOP
unsigned long motorEndMs[NUM_MOTORS] = {0, 0, 0, 0};

// Heading (deg, +CCW from east) of the active STRAFE, used to reverse out of the perimeter.
// headingValid is false for anything that isn't a plain strafe (single motors, rotate, stop).
float strafeHeadingDeg = 0;
bool headingValid = false;

// ---------------- Stepper helpers (not used in the test sequence) ----------------
void initSteppers() {
  stepperL.setEnablePin(L_STEP_EN);
  stepperR.setEnablePin(R_STEP_EN);
  // (directionInvert, stepInvert, enableInvert) -> enable is active LOW
  stepperL.setPinsInverted(false, false, true);
  stepperR.setPinsInverted(false, false, true);

  stepperL.setMaxSpeed(800);       // steps/sec
  stepperL.setAcceleration(400);   // steps/sec^2
  stepperR.setMaxSpeed(800);
  stepperR.setAcceleration(400);

  stepperL.disableOutputs();
  stepperR.disableOutputs();
}

void runStepperBlocking(AccelStepper &s, long steps) {
  s.move(steps);
  while (s.distanceToGo() != 0) {
    s.run();
  }
}

void testStepper(AccelStepper &s, const char *name, long steps) {
  Serial.print(F("Stepper "));
  Serial.print(name);
  Serial.println(F(": forward"));
  s.enableOutputs();
  runStepperBlocking(s, steps);
  delay(500);

  Serial.print(F("Stepper "));
  Serial.print(name);
  Serial.println(F(": reverse"));
  runStepperBlocking(s, -steps);
  delay(500);
  s.disableOutputs();
}

// ---------------- Non-blocking motor control ----------------
// Start motor idx at percent (-100..100). seconds <= 0 means run until stopped.
void startMotor(int idx, float percent, float seconds) {
  percent = constrain(percent, -100.0f, 100.0f);
  int speed = (int)(percent * 255.0f / 100.0f);

  motors[idx]->drive(speed);
  motorActive[idx] = true;
  motorTimed[idx] = (seconds > 0);
  if (motorTimed[idx]) {
    motorEndMs[idx] = millis() + (unsigned long)(seconds * 1000.0f);
  }

  Serial.print(F("Motor "));
  Serial.print(motorNames[idx]);
  Serial.print(F(": "));
  Serial.print(percent, 0);
  Serial.print(F("% "));
  if (motorTimed[idx]) {
    Serial.print(F("for "));
    Serial.print(seconds, 1);
    Serial.println(F(" s"));
  } else {
    Serial.println(F("until STOP"));
  }
}

void stopMotor(int idx) {
  motors[idx]->brake();
  motorActive[idx] = false;
}

void stopAllMotors() {
  for (int i = 0; i < NUM_MOTORS; i++) stopMotor(i);
  headingValid = false;
}

// Call every loop(): stops any timed motor whose timer has expired
void updateMotorTimers() {
  unsigned long now = millis();
  for (int i = 0; i < NUM_MOTORS; i++) {
    if (motorActive[i] && motorTimed[i] && (long)(now - motorEndMs[i]) >= 0) {
      stopMotor(i);
      Serial.print(F("Motor "));
      Serial.print(motorNames[i]);
      Serial.println(F(": done"));
    }
  }
}

// Returns motor index for a name, or -1 if not found
int findMotor(const char *name) {
  for (int i = 0; i < NUM_MOTORS; i++) {
    if (strcmp(name, motorNames[i]) == 0) return i;
  }
  return -1;
}

// ---------------- IR reflectance sensors ----------------
IRSensor irSensors[] = {
  // name,      analog, digital, white, gray, black   (white ~30, gray ~200 measured; black is a PLACEHOLDER - measure it)
  { "Left",     A0,     A1,      30,    200,  800 },   // front left
  { "Right",    A2,     A3,      30,    200,  800 }    // front right
};

const int NUM_IR_SENSORS = sizeof(irSensors) / sizeof(irSensors[0]);
const int IR_NUM_SAMPLES = 10;  // averaging to reduce noise

void initIRSensors() {
  for (int i = 0; i < NUM_IR_SENSORS; i++) {
    pinMode(irSensors[i].digitalPin, INPUT);
  }
}

int readIRAveraged(int pin) {
  long sum = 0;
  for (int i = 0; i < IR_NUM_SAMPLES; i++) {
    sum += analogRead(pin);
    delay(2);
  }
  return sum / IR_NUM_SAMPLES;
}

const char* classifyIR(const IRSensor& sensor, int value) {
  // Calibration points must be in order: white < gray < black
  if (sensor.whiteValue >= sensor.grayValue || sensor.grayValue >= sensor.blackValue) {
    return "CHECK CALIBRATION";
  }

  // Boundaries sit halfway between neighboring calibration points
  int whiteGrayCut = (sensor.whiteValue + sensor.grayValue) / 2;   // 115 with white=30, gray=200
  int grayBlackCut = (sensor.grayValue + sensor.blackValue) / 2;

  if (value < whiteGrayCut) return "WHITE";
  if (value < grayBlackCut) return "GRAY";
  return "BLACK";
}

bool anyMotorActive() {
  for (int i = 0; i < NUM_MOTORS; i++) {
    if (motorActive[i]) return true;
  }
  return false;
}

// Print the current reading of every IR sensor (IR command)
void printIRStatus() {
  for (int i = 0; i < NUM_IR_SENSORS; i++) {
    int raw = readIRAveraged(irSensors[i].analogPin);
    int d = digitalRead(irSensors[i].digitalPin);

    Serial.print(irSensors[i].name);
    Serial.print(F(" | A0 raw: "));
    Serial.print(raw);
    Serial.print(F(" | D0: "));
    Serial.print(d);
    Serial.print(F(" | "));
    Serial.println(classifyIR(irSensors[i], raw));
  }
}

// ---- Perimeter avoidance settings ----
const int IR_LEFT = 0;                 // index of front-left sensor in irSensors[]
const int IR_RIGHT = 1;                // index of front-right sensor in irSensors[]
const float ESCAPE_SPEED_PCT = 60.0f;  // retreat speed
const float ESCAPE_SECONDS = 0.6f;     // retreat duration (tune so it clears the white line)
const int MAX_ESCAPE_TRIES = 3;        // retreats attempted while still reading white

bool escaping = false;
unsigned long escapeEndMs = 0;
int escapeTries = 0;

bool irIsWhite(int i) {
  int raw = readIRAveraged(irSensors[i].analogPin);
  return strcmp(classifyIR(irSensors[i], raw), "WHITE") == 0;
}

// Call every loop(): if a sensor sees the white perimeter while moving, retreat from it
void checkIRSensors() {
  unsigned long now = millis();

  // Let a retreat in progress finish before looking at the sensors again
  if (escaping) {
    if ((long)(now - escapeEndMs) < 0) return;
    escaping = false;
  }

  bool leftWhite = irIsWhite(IR_LEFT);
  bool rightWhite = irIsWhite(IR_RIGHT);

  if (!leftWhite && !rightWhite) {
    escapeTries = 0;
    return;
  }

  // Standing still on white (and not mid-retry): nothing to do
  if (!anyMotorActive() && escapeTries == 0) return;

  // Retreated several times and still on white: give up and stop
  if (escapeTries >= MAX_ESCAPE_TRIES) {
    stopAllMotors();
    escapeTries = 0;
    Serial.println(F("IR: still on white after retreating, motors stopped"));
    return;
  }

  float angle;
  if (headingValid && escapeTries == 0) {
    angle = strafeHeadingDeg + 180.0f;        // reverse the direction of travel
    Serial.print(F("IR: white detected, reversing heading"));
  } else if (leftWhite && rightWhite) {
    angle = 270.0f;                            // both: back up
    Serial.print(F("IR: both white, backing up"));
  } else if (rightWhite) {
    angle = 180.0f;                            // right: move left
    Serial.print(F("IR: right white, moving left"));
  } else {
    angle = 0.0f;                              // left: move right
    Serial.print(F("IR: left white, moving right"));
  }

  while (angle >= 360.0f) angle -= 360.0f;
  while (angle < 0.0f) angle += 360.0f;
  Serial.print(F(" -> "));
  Serial.print(angle, 0);
  Serial.println(F(" deg"));

  headingValid = false;
  escapeTries++;
  escaping = true;
  escapeEndMs = now + (unsigned long)(ESCAPE_SECONDS * 1000.0f);
  driveAtAngle(ESCAPE_SPEED_PCT, angle, ESCAPE_SECONDS);
}

// ---------------- Mecanum strafe ----------------
/*
  Mecanum wheels in an X layout (viewed from above, rollers form an X).
  Angle is +CCW from the robot's east: vx = cos(angle) is rightward,
  vy = sin(angle) is forward.

    LF =  vy + vx        RF =  vy - vx
    LB =  vy - vx        RB =  vy + vx

  Check: 90 deg (forward)  -> all wheels forward
         0 deg (right)     -> LF, RB forward; RF, LB backward
         180 deg (left)    -> LF, RB backward; RF, LB forward

  Wheel values are scaled so the fastest wheel runs at speedPct.
  seconds <= 0 means run until STOP.
*/
void driveAtAngle(float speedPct, float angleDeg, float seconds) {
  float rad = angleDeg * PI / 180.0f;
  float vx = cos(rad);
  float vy = sin(rad);

  float lf = vy + vx;
  float rf = vy - vx;
  float lb = vy - vx;
  float rb = vy + vx;

  // lf^2 + rf^2 = 2, so the largest magnitude is always >= 1 (no divide by zero)
  float maxMag = max(fabs(lf), fabs(rf));
  float scale = speedPct / maxMag;

  Serial.print(F("DRIVE angle "));
  Serial.print(angleDeg, 1);
  Serial.print(F(" deg, speed "));
  Serial.print(speedPct, 0);
  Serial.println(F("%"));

  startMotor(findMotor("LF"), lf * scale, seconds);
  startMotor(findMotor("RF"), rf * scale, seconds);
  startMotor(findMotor("LB"), lb * scale, seconds);
  startMotor(findMotor("RB"), rb * scale, seconds);
}

// STRAFE command: drive at an angle and remember the heading for perimeter avoidance
void strafe(float speedPct, float angleDeg, float seconds) {
  strafeHeadingDeg = angleDeg;
  headingValid = true;
  driveAtAngle(speedPct, angleDeg, seconds);
}

// ---------------- Strafe + rotate combined ----------------
/*
  Translation uses the STRAFE math, scaled so the fastest wheel equals speedPct.
  Rotation is then added on top (CCW positive: left wheels back, right wheels forward):

    LF = trans_LF - turn     RF = trans_RF + turn
    LB = trans_LB - turn     RB = trans_RB + turn

  If the sum pushes any wheel past 100%, every wheel is scaled by the same factor so
  the direction and the strafe/turn ratio are preserved.
  seconds <= 0 means run until STOP.
*/
void driveMix(float speedPct, float angleDeg, float turnPct, float seconds) {
  speedPct = constrain(speedPct, 0.0f, 100.0f);
  turnPct = constrain(turnPct, -100.0f, 100.0f);

  if (speedPct == 0 && turnPct == 0) {
    Serial.println(F("DRIVE needs a non-zero speed or turn"));
    return;
  }

  float rad = angleDeg * PI / 180.0f;
  float vx = cos(rad);
  float vy = sin(rad);

  // fastest translation wheel = speedPct (the larger of these is always >= 1)
  float scale = speedPct / max(fabs(vy + vx), fabs(vy - vx));

  float lf = (vy + vx) * scale - turnPct;
  float rf = (vy - vx) * scale + turnPct;
  float lb = (vy - vx) * scale - turnPct;
  float rb = (vy + vx) * scale + turnPct;

  float peak = max(max(fabs(lf), fabs(rf)), max(fabs(lb), fabs(rb)));
  if (peak > 100.0f) {
    float k = 100.0f / peak;
    lf *= k;
    rf *= k;
    lb *= k;
    rb *= k;
  }

  // Remember the travel heading so perimeter avoidance can reverse it
  strafeHeadingDeg = angleDeg;
  headingValid = (speedPct > 0);

  Serial.print(F("DRIVE angle "));
  Serial.print(angleDeg, 1);
  Serial.print(F(" deg, speed "));
  Serial.print(speedPct, 0);
  Serial.print(F("%, turn "));
  Serial.print(turnPct, 0);
  Serial.println(F("%"));

  startMotor(findMotor("LF"), lf, seconds);
  startMotor(findMotor("RF"), rf, seconds);
  startMotor(findMotor("LB"), lb, seconds);
  startMotor(findMotor("RB"), rb, seconds);
}

// ---------------- Rotate in place ----------------
// CALIBRATE THIS: measured robot rotation rate (deg/sec) with all wheels at 100%.
// Only used to estimate run time when ROTATE is sent without a SECONDS value.
const float DEG_PER_SEC_AT_100 = 180.0f;

/*
  Spin in place. Positive degrees = CCW (viewed from above), negative = CW.
  CCW spin: left wheels backward, right wheels forward.

    LF = -w    LB = -w    RF = +w    RB = +w     (w = signed wheel duty)

  seconds <= 0 -> estimate time from |degrees| and DEG_PER_SEC_AT_100.
*/
void rotate(float speedPct, float degrees, float seconds) {
  headingValid = false;
  speedPct = constrain(fabs(speedPct), 0.0f, 100.0f);

  if (degrees == 0 || speedPct == 0) {
    Serial.println(F("ROTATE needs non-zero speed and degrees"));
    return;
  }

  float dir = (degrees > 0) ? 1.0f : -1.0f;   // +1 = CCW, -1 = CW
  float w = dir * speedPct;

  if (seconds <= 0) {
    float degPerSec = DEG_PER_SEC_AT_100 * speedPct / 100.0f;
    seconds = fabs(degrees) / degPerSec;
  }

  Serial.print(F("ROTATE "));
  Serial.print(dir > 0 ? F("CCW") : F("CW"));
  Serial.print(F(" at "));
  Serial.print(speedPct, 0);
  Serial.print(F("% for "));
  Serial.print(seconds, 2);
  Serial.println(F(" s"));

  startMotor(findMotor("LF"), -w, seconds);
  startMotor(findMotor("LB"), -w, seconds);
  startMotor(findMotor("RF"),  w, seconds);
  startMotor(findMotor("RB"),  w, seconds);
}

// ---------------- Rotate about a point in front of the robot ----------------
// CALIBRATE/MEASURE: lx + ly in inches, where lx = half the distance between left and
// right wheel centers and ly = half the distance between front and back wheel axles.
const float ROBOT_K_IN = 6.0f;
const float ROTAB_DEFAULT_SPEED_PCT = 50.0f;

/*
  Orbit a pivot point P that is radiusIn ahead of the robot center (robot frame:
  x right, y forward, P = (0, R)). Turning at angular rate w (CCW positive) about P
  moves the robot center at v = (w*R, 0), i.e. sideways, while it rotates. With the
  mecanum inverse kinematics (k = ROBOT_K_IN):

    LF = vy + vx - k*w  =  w*(R - k)        RF = vy - vx + k*w  = -w*(R - k)
    LB = vy - vx - k*w  = -w*(R + k)        RB = vy + vx + k*w  =  w*(R + k)

  Wheel values are scaled so the fastest wheel (LB/RB) runs at speedPct.
  R = 0 reduces to ROTATE (spin in place). Time = angle / w, where w comes from
  DEG_PER_SEC_AT_100 (the in-place spin rate) scaled by k / (R + k).
*/
void rotab(float radiusIn, float degrees, float speedPct) {
  headingValid = false;
  speedPct = constrain(fabs(speedPct), 0.0f, 100.0f);

  if (degrees == 0 || speedPct == 0 || radiusIn < 0) {
    Serial.println(F("ROTAB needs radius >= 0, non-zero degrees, and speed > 0"));
    return;
  }

  float dir = (degrees > 0) ? 1.0f : -1.0f;   // +1 = CCW, -1 = CW
  float k = ROBOT_K_IN;
  float denom = radiusIn + k;
  float front = (radiusIn - k) / denom;       // LF/RF magnitude relative to LB/RB

  float degPerSec = DEG_PER_SEC_AT_100 * (speedPct / 100.0f) * k / denom;
  float seconds = fabs(degrees) / degPerSec;

  Serial.print(F("ROTAB "));
  Serial.print(dir > 0 ? F("CCW") : F("CW"));
  Serial.print(F(" "));
  Serial.print(fabs(degrees), 0);
  Serial.print(F(" deg about point "));
  Serial.print(radiusIn, 1);
  Serial.print(F(" in ahead, "));
  Serial.print(speedPct, 0);
  Serial.print(F("%, ~"));
  Serial.print(seconds, 2);
  Serial.println(F(" s"));

  startMotor(findMotor("LF"),  dir * front * speedPct, seconds);
  startMotor(findMotor("RF"), -dir * front * speedPct, seconds);
  startMotor(findMotor("LB"), -dir * speedPct, seconds);
  startMotor(findMotor("RB"),  dir * speedPct, seconds);
}

// ---------------- Automatic test sequence (blocking) ----------------
void testMotor(Motor &m, const char *name, int speed = 150, int ms = 1000) {
  Serial.print(F("Motor "));
  Serial.print(name);
  Serial.println(F(": forward"));
  m.drive(speed, ms);
  m.brake();
  delay(300);

  Serial.print(F("Motor "));
  Serial.print(name);
  Serial.println(F(": reverse"));
  m.drive(-speed, ms);
  m.brake();
  delay(300);
}

void testAllMotors(int speed = 150, int ms = 1500) {
  Serial.println(F("All motors: forward"));
  for (int i = 0; i < NUM_MOTORS; i++) motors[i]->drive(speed);
  delay(ms);
  stopAllMotors();
  delay(500);

  Serial.println(F("All motors: reverse"));
  for (int i = 0; i < NUM_MOTORS; i++) motors[i]->drive(-speed);
  delay(ms);
  stopAllMotors();
  delay(500);
}

void testSteppersAndMotors() {
  // Stepper test skipped. Uncomment to re-enable:
  // testStepper(stepperL, "Left", 400);
  // testStepper(stepperR, "Right", 400);

  Serial.println(F("=== Testing DC motors individually ==="));
  for (int i = 0; i < NUM_MOTORS; i++) testMotor(*motors[i], motorNames[i]);

  Serial.println(F("=== Testing all DC motors together ==="));
  testAllMotors();

  Serial.println(F("=== Test complete ==="));
}

// ---------------- Serial command parser ----------------
void handleCommand(char *cmd) {
  // Uppercase
  for (char *p = cmd; *p; p++) *p = toupper(*p);

  // IR readings are read-only, so they must not cancel a perimeter retreat
  if (strcmp(cmd, "IR") == 0) {
    printIRStatus();
    return;
  }

  // Any new command cancels a perimeter retreat in progress
  escaping = false;
  escapeTries = 0;

  if (strcmp(cmd, "STOP") == 0) {
    stopAllMotors();
    Serial.println(F("All motors stopped"));
    return;
  }
  if (strcmp(cmd, "TEST") == 0) {
    stopAllMotors();
    testSteppersAndMotors();
    return;
  }

  char *name = strtok(cmd, "_");
  char *tok1 = strtok(NULL, "_");
  char *tok2 = strtok(NULL, "_");
  char *tok3 = strtok(NULL, "_");   // STRAFE/ROTATE: optional seconds; ROTAB: optional speed; DRIVE: turn
  char *tok4 = strtok(NULL, "_");   // DRIVE: optional seconds

  if (!name || !tok1) {
    Serial.println(F("Bad command. Use MOTOR_SPEED_SECONDS, STRAFE_SPEED_ANGLE, or ROTATE_SPEED_DEGREES"));
    return;
  }

  // ---- STRAFE_<speed>_<angle>[_<seconds>] ----
  if (strcmp(name, "STRAFE") == 0) {
    if (!tok2) {
      Serial.println(F("Bad command. Use STRAFE_SPEED_ANGLE[_SECONDS], e.g. STRAFE_50_90"));
      return;
    }
    float speedPct = atof(tok1);
    float angleDeg = atof(tok2);
    float seconds  = tok3 ? atof(tok3) : 0;   // 0 = until STOP
    strafe(speedPct, angleDeg, seconds);
    return;
  }

  // ---- ROTATE_<speed>_<degrees>[_<seconds>] ----
  if (strcmp(name, "ROTATE") == 0) {
    if (!tok2) {
      Serial.println(F("Bad command. Use ROTATE_SPEED_DEGREES[_SECONDS], e.g. ROTATE_60_90"));
      return;
    }
    float speedPct = atof(tok1);
    float degrees  = atof(tok2);
    float seconds  = tok3 ? atof(tok3) : 0;   // 0 = estimate from degrees
    rotate(speedPct, degrees, seconds);
    return;
  }

  // ---- ROTAB_<radius_in>_<degrees>[_<speed>] ----
  if (strcmp(name, "ROTAB") == 0) {
    if (!tok2) {
      Serial.println(F("Bad command. Use ROTAB_RADIUS_DEGREES[_SPEED], e.g. ROTAB_7_180"));
      return;
    }
    float radiusIn = atof(tok1);
    float degrees  = atof(tok2);
    float speedPct = tok3 ? atof(tok3) : ROTAB_DEFAULT_SPEED_PCT;
    rotab(radiusIn, degrees, speedPct);
    return;
  }

  // ---- DRIVE_<speed>_<angle>_<turn>[_<seconds>] ----
  if (strcmp(name, "DRIVE") == 0) {
    if (!tok2 || !tok3) {
      Serial.println(F("Bad command. Use DRIVE_SPEED_ANGLE_TURN[_SECONDS], e.g. DRIVE_20_90_10"));
      return;
    }
    float speedPct = atof(tok1);
    float angleDeg = atof(tok2);
    float turnPct  = atof(tok3);
    float seconds  = tok4 ? atof(tok4) : 0;   // 0 = until STOP
    driveMix(speedPct, angleDeg, turnPct, seconds);
    return;
  }

  // ---- <MOTOR>_<speed>_<seconds> ----
  if (!tok2) {
    Serial.println(F("Bad command. Use MOTOR_SPEED_SECONDS, e.g. LF_100_10"));
    return;
  }

  float speedPct = atof(tok1);
  float seconds  = atof(tok2);

  if (seconds <= 0) {
    Serial.println(F("Seconds must be greater than 0"));
    return;
  }

  headingValid = false;   // single-motor commands have no strafe heading
  if (strcmp(name, "ALL") == 0) {
    for (int i = 0; i < NUM_MOTORS; i++) startMotor(i, speedPct, seconds);
    return;
  }

  int idx = findMotor(name);
  if (idx < 0) {
    Serial.println(F("Unknown motor. Use LF, RF, LB, RB, ALL, STRAFE, ROTATE, ROTAB, or DRIVE"));
    return;
  }
  startMotor(idx, speedPct, seconds);
}

// Call every loop(): collects characters until newline, then runs the command
void readSerialCommands() {
  static char buf[32];
  static uint8_t len = 0;

  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (len > 0) {
        buf[len] = '\0';
        handleCommand(buf);
        len = 0;
      }
    } else if (len < sizeof(buf) - 1) {
      buf[len++] = c;
    } else {
      len = 0;  // overflow: discard
      Serial.println(F("Command too long"));
    }
  }
}

void setup() {
  Serial.begin(115200);
  initSteppers();   // keeps stepper outputs disabled
  initIRSensors();
  Serial.println(F("Ready. Commands: MOTOR_SPEED_SECONDS (LF_100_10), STRAFE_SPEED_ANGLE (STRAFE_50_90), ROTATE_SPEED_DEGREES (ROTATE_60_90), ROTAB_RADIUS_DEGREES (ROTAB_7_180), DRIVE_SPEED_ANGLE_TURN (DRIVE_20_90_10), STOP, TEST, IR"));
}

void loop() {
  readSerialCommands();
  checkIRSensors();
  updateMotorTimers();
}
