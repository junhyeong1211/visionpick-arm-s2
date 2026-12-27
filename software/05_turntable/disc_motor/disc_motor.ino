// 라임이 원판 모터: ESP32 + TMC2209 + NEMA17
// 시리얼 모니터(115200)에 숫자를 치면 원판이 1분에 그만큼 돈다. 예) 2, 0(천천히 멈춤), -2(반대로), s(바로 멈춤), ?(지금 상태)
const int STEP = 25, DIR = 26, EN = 27;
const float STEPS = 200 * 8;             // 모터 한 바퀴 (스위치 3개 모두 0 = 8등분)
const float RATIO = 340.0 / 40.0;        // 원판 지름 / 바퀴 지름
const float MAX_RPM = 4, ACC = 1.0;      // 원판 기준: 최고 속도, 1초에 바뀌는 속도

float want = 0, now_ = 0;                // 원판 회전 속도 (바퀴/분)
long pos = 0;                            // 지금까지 간 스텝
uint32_t nextStep = 0, lastRamp = 0, stopAt = 0;
String line;

void setup() {
  pinMode(EN, OUTPUT); digitalWrite(EN, HIGH);        // 켜자마자 돌지 않게 힘을 빼 둔다
  pinMode(STEP, OUTPUT); pinMode(DIR, OUTPUT);
  Serial.begin(115200);
  delay(300);
  Serial.println("\n준비 끝. 숫자를 치고 엔터: 2 = 1분에 2바퀴, 0 = 멈춤, -2 = 반대로, s = 바로 멈춤, ? = 상태");
}

void command(String s) {
  s.trim();
  if (!s.length()) return;
  if (s == "?") {
    Serial.printf("속도 %.2f, 원판 %.1f도 (미끄러지지 않았다면)\n", now_, pos / STEPS / RATIO * 360);
    return;
  }
  char* end; float v = strtof(s.c_str(), &end);
  if (*end) {                                         // 숫자가 아니면 무조건 바로 멈춘다
    want = now_ = 0; digitalWrite(EN, HIGH);
    Serial.println("바로 멈췄어요. 다시 돌리려면 숫자를 치세요");
    return;
  }
  want = constrain(v, -MAX_RPM, MAX_RPM);
  if (want != 0) digitalWrite(EN, LOW);
  Serial.printf("원판 1분에 %.2f바퀴 (모터 %.1f바퀴)\n", want, want * RATIO);
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') { command(line); line = ""; }
    else if (line.length() < 20) line += c;
  }
  uint32_t ms = millis();
  if (ms - lastRamp >= 10) {                          // 천천히 빨라지고 천천히 느려진다
    lastRamp = ms;
    float d = ACC * 0.01;
    now_ += constrain(want - now_, -d, d);
    if (want == 0 && fabs(now_) < d) now_ = 0;
    if (now_ != 0) stopAt = ms;
    if (want == 0 && now_ == 0 && ms - stopAt > 1000) digitalWrite(EN, HIGH);   // 멈추고 1초 뒤 힘 빼기
  }
  float v = fabs(now_) * RATIO * STEPS / 60;          // 1초에 몇 스텝
  uint32_t us = micros();
  if (v < 5) { nextStep = us; return; }
  if ((int32_t)(us - nextStep) >= 0) {
    digitalWrite(DIR, now_ > 0);
    digitalWrite(STEP, HIGH); delayMicroseconds(3); digitalWrite(STEP, LOW);
    pos += now_ > 0 ? 1 : -1;
    nextStep += (uint32_t)(1e6 / v + 0.5);
    if ((int32_t)(us - nextStep) > 20000) nextStep = us;
  }
}
