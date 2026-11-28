/*
  Dual IR Reflectance Sensor Test: White / Gray / Black

  Wiring (Arduino Uno/Nano):
    Both sensors: VCC -> 5V, GND -> GND

    Sensor 1:  A0 -> Arduino A0,  D0 -> Arduino A1
    Sensor 2:  A0 -> Arduino A2,  D0 -> Arduino A3

  (The analog pins A1 and A3 are used here as plain digital inputs.)

  Open Serial Monitor at 9600 baud, holding each sensor ~3-10 mm above the surface.

  CALIBRATION (do this per sensor, since they won't read identically):
  1. Point the sensor at WHITE and note the raw value.
  2. Point it at BLACK and note the raw value.
  3. Enter them in the whiteValue / blackValue fields below.
*/

struct IRSensor {
  const char* name;
  int analogPin;
  int digitalPin;
  int whiteValue;   // raw reading over white
  int blackValue;   // raw reading over black
};

IRSensor sensors[] = {
  // name,      analog, digital, white, black
  { "Sensor 1", A0,     A1,      100,   800 },
  { "Sensor 2", A2,     A3,      100,   800 }
};

const int NUM_SENSORS = sizeof(sensors) / sizeof(sensors[0]);
const int NUM_SAMPLES = 10;  // averaging to reduce noise

int readAveraged(int pin) {
  long sum = 0;
  for (int i = 0; i < NUM_SAMPLES; i++) {
    sum += analogRead(pin);
    delay(2);
  }
  return sum / NUM_SAMPLES;
}

const char* classify(const IRSensor& s, int value) {
  long span = (long)s.blackValue - s.whiteValue;
  if (span == 0) return "CHECK CALIBRATION";

  // Position between white (0%) and black (100%)
  long pct = ((long)(value - s.whiteValue) * 100) / span;

  if (pct < 33) return "WHITE";
  if (pct < 66) return "GRAY";
  return "BLACK";
}

void setup() {
  Serial.begin(9600);
  for (int i = 0; i < NUM_SENSORS; i++) {
    pinMode(sensors[i].digitalPin, INPUT);
  }
  Serial.println("Dual IR reflectance test started");
}

void loop() {
  for (int i = 0; i < NUM_SENSORS; i++) {
    int raw = readAveraged(sensors[i].analogPin);
    int d = digitalRead(sensors[i].digitalPin);

    Serial.print(sensors[i].name);
    Serial.print(" | A0 raw: ");
    Serial.print(raw);
    Serial.print(" | D0: ");
    Serial.print(d);
    Serial.print(" | ");
    Serial.print(classify(sensors[i], raw));
    Serial.print("      ");
  }
  Serial.println();
  delay(200);
}
