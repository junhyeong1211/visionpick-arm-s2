import json, os, subprocess, tempfile
import numpy as np
import soundfile as sf
from face import Face

SAVE = os.path.expanduser("~/robotics/data/voice.json")
NAMES = [f"{s}{i}" for s in "FM" for i in range(1, 6)]

def to_pcm(x, rate, out=22050):
    """작은 스피커에 맞게 낮은 소리를 빼고 22050Hz 16비트로 바꾼다."""
    X = np.fft.rfft(x)
    X[:int(200 * len(x) / rate)] = 0
    n = int(len(x) * out / rate)
    y = np.fft.irfft(X[:n // 2 + 1], n)
    return (y / max(1e-6, np.abs(y).max()) * 31000).astype("<i2").tobytes()

class Voice:
    """글자를 한국어 목소리로 읽는다. 실패해도 프로그램은 멈추지 않는다."""
    def __init__(self, face=None):
        self.face, self.cache = face, {}
        self.name, self.pitch, self.tts = "F1", 1.15, None
        try:
            d = json.load(open(SAVE))
            self.name, self.pitch = d["name"], d["pitch"]
        except (OSError, ValueError, KeyError):
            pass
        try:
            from supertonic import TTS
            self.tts = TTS(auto_download=True)
            self.say(" 네.", play=False)          # 미리 한 번 만들어 두면 첫 대답이 빨라진다
        except Exception as e:
            print(f"[목소리 없음] {type(e).__name__}: {str(e)[:150]}")

    def say(self, text, play=True):
        if not self.tts:
            return
        try:
            text = text.replace("~", "!")                   # 물결표는 못 읽을 수 있다
            key = (self.name, self.pitch, text)              # 한 번 만든 말은 바로 나오게 기억한다
            if key not in self.cache:
                style = self.tts.get_voice_style(voice_name=self.name)
                self.cache[key], _ = self.tts.synthesize(text, voice_style=style, lang="ko", speed=1.05 / self.pitch)
            wav = self.cache[key]
            if play and self.face:
                if not self.face.play(to_pcm(wav.squeeze(), self.tts.sample_rate * self.pitch)):
                    print("  [얼굴에서 소리를 못 냈어요] USB와 펌웨어 v0.2를 확인하세요")
            elif play:
                with tempfile.NamedTemporaryFile(suffix=".wav") as f:
                    sf.write(f.name, wav.squeeze(), int(self.tts.sample_rate * self.pitch))
                    subprocess.run(["aplay", "-q", f.name], timeout=30)
        except Exception as e:
            print(f"[목소리 오류] {type(e).__name__}: {str(e)[:150]}")

    def save(self):
        os.makedirs(os.path.dirname(SAVE), exist_ok=True)
        json.dump({"name": self.name, "pitch": self.pitch}, open(SAVE, "w"))

if __name__ == "__main__":
    v = Voice(Face())
    print("F1~F5 여자, M1~M5 남자 / 숫자(0.9~1.4) 높이 / 아무 글자 = 읽기 / q = 저장하고 끝")
    while True:
        try:
            t = input(f"[{v.name}, 높이 {v.pitch}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if t.lower() == "q":
            break
        if t.upper() in NAMES:
            v.name = t.upper(); t = "네, 알겠어요! 귤 가져다드릴게요."
        else:
            try:
                v.pitch = min(1.4, max(0.9, float(t))); t = "네, 알겠어요! 귤 가져다드릴게요."
            except ValueError:
                pass
        if t:
            v.say(t)
    v.save()
    print("저장했습니다:", v.name, v.pitch)

# v2 적용
