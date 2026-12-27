// ===============================================================
//  로봇 얼굴 v0.2  (표정 4개 + 소리 + PC가 보낸 목소리)
//
//  Tools 설정: ESP32S3 Dev Module / USB CDC On Boot: Enabled / Flash Size: 4MB
//  라이브러리: LovyanGFX
//
//  BOOT 버튼: 누를 때마다 다음 표정 (켜진 뒤에 누르세요)
//
//  시리얼 명령 (115200). 나중에 PC 프로그램도 같은 글자를 보내면 됩니다.
//    idle  평소          find  찾는 중 (다른 명령이 올 때까지 계속)
//    ok    성공          no    없어요        ding  소리만
//    vol 40              소리 크기 0~100
//    pcm 바이트수        이어서 목소리(22050Hz, 16비트, 모노)를 2048바이트씩 받음. 받을 준비가 되면 + 로 답함
//    inv / rgb / rot     색 반전 / 빨강-파랑 바꾸기 / 화면 돌리기
//  vol, inv, rgb, rot 값은 보드에 저장되어 전원을 꺼도 남습니다.
// ===============================================================
#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <ESP_I2S.h>
#include <Preferences.h>
#include <freertos/stream_buffer.h>
#include <math.h>

#define PIN_LCD_SCLK 12
#define PIN_LCD_MOSI 11
#define PIN_LCD_CS   10
#define PIN_LCD_DC    9
#define PIN_LCD_RST   8
#define PIN_LCD_BL    7
#define PIN_I2S_BCLK  4
#define PIN_I2S_LRC   5
#define PIN_I2S_DIN   6
#define PIN_BOOT      0

#define COL_BG   0x000000
#define COL_EYE  0xC6FF3D   // 라임
#define COL_NO   0xFF5A3C   // 없어요 표정
#define REACT_MS 2600       // 성공, 없어요 표정을 보여 주는 시간

class LGFX : public lgfx::LGFX_Device {
  lgfx::Panel_ST7789 _panel;
  lgfx::Bus_SPI _bus;
  lgfx::Light_PWM _light;
public:
  LGFX() {
    { auto cfg = _bus.config();
      cfg.spi_host = SPI2_HOST;
      cfg.spi_mode = 0;
      cfg.freq_write = 40000000;
      cfg.freq_read = 16000000;
      cfg.spi_3wire = true;
      cfg.use_lock = true;
      cfg.dma_channel = SPI_DMA_CH_AUTO;
      cfg.pin_sclk = PIN_LCD_SCLK;
      cfg.pin_mosi = PIN_LCD_MOSI;
      cfg.pin_miso = -1;
      cfg.pin_dc = PIN_LCD_DC;
      _bus.config(cfg);
      _panel.setBus(&_bus); }
    { auto cfg = _panel.config();
      cfg.pin_cs = PIN_LCD_CS;
      cfg.pin_rst = PIN_LCD_RST;
      cfg.pin_busy = -1;
      cfg.memory_width = 240;  cfg.memory_height = 320;
      cfg.panel_width = 240;   cfg.panel_height = 240;
      cfg.offset_x = 0;        cfg.offset_y = 0;
      cfg.offset_rotation = 0;
      cfg.readable = false;
      cfg.invert = false;
      cfg.rgb_order = false;
      cfg.bus_shared = false;
      _panel.config(cfg); }
    { auto cfg = _light.config();
      cfg.pin_bl = PIN_LCD_BL;
      cfg.invert = false;
      cfg.freq = 44100;
      cfg.pwm_channel = 7;
      _light.config(cfg);
      _panel.setLight(&_light); }
    setPanel(&_panel);
  }
};

enum Face { FACE_IDLE, FACE_FIND, FACE_OK, FACE_NO, FACE_COUNT };
enum Sound { SND_FIND, SND_OK, SND_NO, SND_DING, SND_PCM };

LGFX lcd;
LGFX_Sprite canvas(&lcd);
I2SClass i2s;
Preferences prefs;
QueueHandle_t soundQueue = nullptr;

int face = FACE_IDLE;
uint32_t faceStart = 0;
bool lcdInvert = false;
bool swapRB = false;
int rotation = 0;
volatile int volumePct = 25;

const int PCM_CHUNK = 2048, PCM_BUF = 32768;      // 목소리 버퍼 (약 0.7초)
StreamBufferHandle_t pcmBuf = nullptr;
volatile int pcmLeft = 0;                         // 아직 PC에서 안 온 바이트
volatile bool pcmDone = false, speaking = false;
volatile float mouth = 0;                         // 입 크기 0~1
bool pcmStarted = false, pcmNeedAck = false;
uint32_t pcmLastRx = 0;

uint32_t nextBlink = 2000, blinkStart = 0;
uint32_t nextLook = 3000;
float lookX = 0, lookTarget = 0;

// ---------------------------------------------------------------
//  소리 (화면이 멈추지 않도록 따로 돌아갑니다)
// ---------------------------------------------------------------
const int SOUND_RATE = 22050;

void playNote(float f0, float f1, int ms, float decay) {
  static int16_t buf[256];
  int total = (int)((long)SOUND_RATE * ms / 1000), n = 0;
  float phase = 0;
  for (int i = 0; i < total; i++) {
    float t = (float)i / SOUND_RATE;
    float k = (float)i / total;
    phase += 2 * PI * (f0 + (f1 - f0) * k) / SOUND_RATE;
    if (phase > 2 * PI) phase -= 2 * PI;
    float env = expf(-decay * t);
    if (t < 0.004f) env *= t / 0.004f;                  // 시작과 끝을 부드럽게
    float left = (float)(total - i) / SOUND_RATE;
    if (left < 0.008f) env *= left / 0.008f;
    float v = (0.75f * sinf(phase) + 0.25f * sinf(2 * phase)) * env;
    buf[n++] = (int16_t)(v * 30000.0f * volumePct / 100.0f);
    if (n == 256) { i2s.write((uint8_t *)buf, sizeof(buf)); n = 0; }
  }
  if (n > 0) i2s.write((uint8_t *)buf, n * sizeof(int16_t));
}

void playSilence(int ms) {
  static int16_t zero[256];
  memset(zero, 0, sizeof(zero));
  int blocks = (int)((long)SOUND_RATE * ms / 1000 / 256) + 1;
  for (int i = 0; i < blocks; i++) i2s.write((uint8_t *)zero, sizeof(zero));
}

// PC가 보낸 목소리 재생
void playPcm() {
  static int16_t buf[256];
  speaking = true;
  for (;;) {
    size_t n = xStreamBufferReceive(pcmBuf, buf, sizeof(buf), pdMS_TO_TICKS(40)) / 2;
    if (n == 0) {
      if (pcmLeft == 0 && xStreamBufferIsEmpty(pcmBuf)) break;
      continue;
    }
    float gain = min(0.8f, volumePct * 0.025f), sum = 0;
    for (size_t i = 0; i < n; i++) {
      sum += (float)buf[i] * buf[i];
      buf[i] = (int16_t)(buf[i] * gain);
    }
    mouth = min(1.0f, sqrtf(sum / n) / 9000.0f);
    i2s.write((uint8_t *)buf, n * 2);
  }
  mouth = 0;
  speaking = false;
  playSilence(120);
  pcmDone = true;
}

void soundTask(void *) {
  int s;
  for (;;) {
    if (xQueueReceive(soundQueue, &s, portMAX_DELAY) != pdTRUE) continue;
    if (s == SND_PCM) { playPcm(); continue; }
    if (s == SND_FIND) { playNote(1175, 1175, 70, 4); playSilence(50); playNote(1568, 1568, 90, 4); }
    else if (s == SND_OK) { playNote(1047, 1047, 90, 3); playNote(1319, 1319, 90, 3); playNote(1568, 1568, 260, 6); }
    else if (s == SND_NO) { playNote(520, 440, 170, 1); playSilence(60); playNote(415, 300, 330, 2); }
    else playNote(1568, 1568, 800, 5);
    playSilence(180);
  }
}

void sound(int s) { if (soundQueue) xQueueSend(soundQueue, &s, 0); }

// ---------------------------------------------------------------
//  얼굴 그리기
// ---------------------------------------------------------------
uint16_t C(uint32_t hex) {
  uint8_t r = (hex >> 16) & 0xFF, g = (hex >> 8) & 0xFF, b = hex & 0xFF;
  if (swapRB) { uint8_t t = r; r = b; b = t; }
  return lcd.color888(r, g, b);
}

// 가운데(cx, cy)에 둥근 눈
void eyeBox(float cx, float cy, float w, float h, uint16_t c) {
  if (h < 10) h = 10;
  int r = (int)(min(w, h) / 2);
  canvas.fillRoundRect((int)(cx - w / 2), (int)(cy - h / 2), (int)w, (int)h, r, c);
}

void thickLine(float x0, float y0, float x1, float y1, int r, uint16_t c) {
  int n = (int)(max(fabsf(x1 - x0), fabsf(y1 - y0)) / 2) + 1;
  for (int i = 0; i <= n; i++) canvas.fillCircle((int)(x0 + (x1 - x0) * i / n), (int)(y0 + (y1 - y0) * i / n), r, c);
}

// 웃는 눈 (위로 볼록한 곡선)
void happyEye(float cx, float cy, uint16_t c) {
  for (int d = 200; d <= 340; d += 3) {
    float a = d * PI / 180.0f;
    canvas.fillCircle((int)(cx + 28 * cosf(a)), (int)(cy + 18 + 34 * sinf(a)), 8, c);
  }
}

void drawFace(uint32_t now) {
  uint32_t el = now - faceStart;
  float t = el / 1000.0f;
  canvas.fillScreen(C(COL_BG));
  uint16_t eye = C(COL_EYE);
  const float EYE_L = 74, EYE_R = 166, EYE_Y = 116;

  if (face == FACE_IDLE) {
    if (now >= nextLook) { lookTarget = (float)random(-14, 15); nextLook = now + 1500 + random(2500); }
    lookX += (lookTarget - lookX) * 0.18f;
    if (now >= nextBlink) { blinkStart = now; nextBlink = now + 2400 + random(2600); }
    float h = 84;
    uint32_t b = now - blinkStart;
    if (blinkStart > 0 && b < 180) h = 84 * fabsf((float)b - 90) / 90.0f;
    eyeBox(EYE_L + lookX, EYE_Y, 46, h, eye);
    eyeBox(EYE_R + lookX, EYE_Y, 46, h, eye);
  } else if (face == FACE_FIND) {
    float dx = 24 * sinf(t * 2.6f);
    eyeBox(EYE_L + dx, EYE_Y, 46, 56, eye);
    eyeBox(EYE_R + dx, EYE_Y, 46, 56, eye);
    int k = (el / 350) % 4;                             // 아래 점 3개
    for (int i = 0; i < 3; i++) canvas.fillCircle(96 + i * 24, 200, 5, C(i < k ? COL_EYE : 0x2A3410));
  } else if (face == FACE_OK) {
    float dy = t < 1.0f ? -12 * fabsf(sinf(t * 9.4f)) * (1.0f - t) : 0;
    happyEye(EYE_L, EYE_Y + dy, eye);
    happyEye(EYE_R, EYE_Y + dy, eye);
  } else if (face == FACE_NO) {
    uint16_t c = C(COL_NO);
    float dx = t < 1.3f ? 20 * sinf(t * 14.5f) * (1.0f - t / 1.3f) : 0;   // 고개 젓기
    const float e[2] = {EYE_L, EYE_R};
    for (int i = 0; i < 2; i++) {
      thickLine(e[i] + dx - 22, EYE_Y - 22, e[i] + dx + 22, EYE_Y + 22, 7, c);
      thickLine(e[i] + dx + 22, EYE_Y - 22, e[i] + dx - 22, EYE_Y + 22, 7, c);
    }
  }
  static float open = 0;                                // 말할 때 입
  open += (mouth - open) * 0.5f;
  if (speaking && face != FACE_FIND) eyeBox(120, 196, 44 - 10 * open, 10 + 34 * open, C(face == FACE_NO ? COL_NO : COL_EYE));
  canvas.pushSprite(0, 0);
}

void setFace(int f) {
  const char *names[FACE_COUNT] = {"idle", "find", "ok", "no"};
  face = f;
  faceStart = millis();
  if (f == FACE_FIND) sound(SND_FIND);
  else if (f == FACE_OK) sound(SND_OK);
  else if (f == FACE_NO) sound(SND_NO);
  Serial.printf("[face] %s\n", names[f]);
}

// ---------------------------------------------------------------
//  명령
// ---------------------------------------------------------------
void ackPcm() {
  if (xStreamBufferSpacesAvailable(pcmBuf) < (size_t)PCM_CHUNK) { pcmNeedAck = true; return; }
  pcmNeedAck = false;
  pcmLastRx = millis();
  Serial.println("+");
}

void beginPcm(int bytes) {
  if (!soundQueue || !pcmBuf || pcmLeft > 0 || speaking || bytes < 2 || bytes > 3000000) { Serial.println("[pcm] no"); return; }
  pcmStarted = pcmDone = false;
  pcmLeft = bytes & ~1;
  ackPcm();
}

void receivePcm() {
  static uint8_t chunk[PCM_CHUNK];
  static int got = 0;
  if (pcmNeedAck) { ackPcm(); return; }
  int need = min(PCM_CHUNK, (int)pcmLeft);
  int n = min((int)Serial.available(), need - got);
  if (n > 0) { got += Serial.readBytes(chunk + got, n); pcmLastRx = millis(); }
  if (got == need) {
    xStreamBufferSend(pcmBuf, chunk, need, 0);
    got = 0;
    pcmLeft = pcmLeft - need;
    if (pcmLeft > 0) ackPcm();
  } else if (millis() - pcmLastRx > 1500) {             // PC가 멈추면 포기
    got = 0;
    pcmLeft = 0;
    Serial.println("[pcm] timeout");
  }
  if (!pcmStarted && (pcmLeft == 0 || xStreamBufferBytesAvailable(pcmBuf) >= 13000)) { pcmStarted = true; sound(SND_PCM); }
}

void handleSerial() {
  if (pcmDone) { pcmDone = false; Serial.println("[pcm] end"); }
  if (pcmLeft > 0) { receivePcm(); return; }
  if (!Serial.available()) return;
  String line = Serial.readStringUntil('\n');
  line.trim();
  if (line.length() == 0) return;
  if (line == "idle") setFace(FACE_IDLE);
  else if (line == "find") setFace(FACE_FIND);
  else if (line == "ok") setFace(FACE_OK);
  else if (line == "no") setFace(FACE_NO);
  else if (line == "ding") sound(SND_DING);
  else if (line.startsWith("pcm ")) beginPcm(line.substring(4).toInt());
  else if (line.startsWith("vol ")) {
    volumePct = constrain(line.substring(4).toInt(), 0, 100);
    prefs.putInt("vol", volumePct);
    Serial.printf("[vol] %d\n", (int)volumePct);
    sound(SND_DING);
  }
  else if (line == "inv") {
    lcdInvert = !lcdInvert;
    lcd.invertDisplay(lcdInvert);
    prefs.putBool("inv", lcdInvert);
    Serial.printf("[inv] %d\n", lcdInvert);
  }
  else if (line == "rgb") {
    swapRB = !swapRB;
    prefs.putBool("rgb", swapRB);
    Serial.printf("[rgb] %d\n", swapRB);
  }
  else if (line == "rot") {
    rotation = (rotation + 1) % 4;
    lcd.setRotation(rotation);
    prefs.putInt("rot", rotation);
    Serial.printf("[rot] %d\n", rotation);
  }
  else Serial.println("명령: idle | find | ok | no | ding | vol 0~100 | inv | rgb | rot");
}

void setup() {
  Serial.setRxBufferSize(8192);
  Serial.begin(115200);
  Serial.setTimeout(30);
  delay(300);
  Serial.println("\n=== 로봇 얼굴 v0.2 ===");
  pinMode(PIN_BOOT, INPUT_PULLUP);

  prefs.begin("face", false);
  lcdInvert = prefs.getBool("inv", false);
  swapRB = prefs.getBool("rgb", false);
  rotation = prefs.getInt("rot", 0);
  volumePct = prefs.getInt("vol", 25);

  lcd.init();
  lcd.setRotation(rotation);
  lcd.invertDisplay(lcdInvert);
  lcd.setBrightness(200);
  canvas.setColorDepth(16);
  if (!canvas.createSprite(240, 240)) Serial.println("[화면] 메모리 부족");

  i2s.setPins(PIN_I2S_BCLK, PIN_I2S_LRC, PIN_I2S_DIN);
  if (i2s.begin(I2S_MODE_STD, SOUND_RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO)) {
    pcmBuf = xStreamBufferCreate(PCM_BUF, 1);
    soundQueue = xQueueCreate(4, sizeof(int));
    xTaskCreatePinnedToCore(soundTask, "sound", 4096, nullptr, 2, nullptr, 0);
  } else Serial.println("[소리] I2S 시작 실패");

  setFace(FACE_OK);                                        // 켜지면 인사
  Serial.println("명령: idle | find | ok | no | ding | vol 0~100 | inv | rgb | rot");
}

void loop() {
  handleSerial();
  uint32_t now = millis();

  static bool wasDown = false;
  static uint32_t lastPress = 0;
  bool down = digitalRead(PIN_BOOT) == LOW;
  if (down && !wasDown && now - lastPress > 200) {      // 버튼: 평소 -> 찾는 중 -> 성공 -> 없어요
    lastPress = now;
    static int demo = FACE_IDLE;
    demo = (demo + 1) % FACE_COUNT;
    setFace(demo);
    now = millis();
  }
  wasDown = down;

  if ((face == FACE_OK || face == FACE_NO) && now - faceStart > REACT_MS) setFace(FACE_IDLE);

  static uint32_t lastDraw = 0;
  if (now - lastDraw >= (pcmLeft > 0 ? 66 : 33)) { lastDraw = now; drawFace(now); }
  delay(2);
}