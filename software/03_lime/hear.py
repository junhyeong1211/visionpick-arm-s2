import re, subprocess, time
import numpy as np

RATE, CHUNK = 16000, 1600          # 0.1초씩 읽는다

def mics():
    """C920 마이크를 먼저, 안 되면 우분투 기본 마이크."""
    try:
        m = re.search(r"\[(\S+)\s*\]:.*C920", open("/proc/asound/cards").read())
    except OSError:
        m = None
    return ([f"plughw:CARD={m[1]},DEV=0"] if m else []) + ["default"]

def record(max_sec=10, wait_sec=6, quiet_sec=1.0):
    """말이 끝나고 조용해지면 멈춘다."""
    for dev in mics():
        p = subprocess.Popen(["arecord", "-q", "-D", dev, "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-t", "raw"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            p.stdout.read(CHUNK * 4)                       # 켜질 때 나는 잡음 버리기
            sound, low, talked, quiet = [], None, False, 0
            for i in range(int(max_sec * 10)):
                b = p.stdout.read(CHUNK * 2)
                if len(b) < CHUNK * 2:
                    break
                if i == 0:
                    print("  (듣는 중) 말하세요", flush=True)
                x = np.frombuffer(b, np.int16)
                sound.append(x)
                v = float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))
                low = v if low is None else min(low, v)
                if v > low * 2.5 + 100:
                    talked, quiet = True, 0
                else:
                    quiet += 1
                if (talked and quiet >= quiet_sec * 10) or (not talked and i >= wait_sec * 10):
                    break
            if sound:                                      # 아무도 말하지 않았으면 빈 소리
                return np.concatenate(sound if talked else [np.zeros(0, np.int16)]).astype(np.float32) / 32768
        finally:
            p.kill()
            p.wait()
    print("  [마이크 없음] C920이 꽂혀 있는지 보세요")
    return None

class Ear:
    def __init__(self, size="small"):
        from faster_whisper import WhisperModel
        self.ai = WhisperModel(size, device="cpu", compute_type="int8")

    def listen(self, **how):
        """들은 말을 글자로 돌려준다. 못 들었으면 빈 글자."""
        try:
            x = record(**how)
            if x is None or not len(x):
                return ""
            t = time.time()
            seg, _ = self.ai.transcribe(x, language="ko", vad_filter=True, condition_on_previous_text=False,
                                        initial_prompt="라임아, 트리 만들어 줘. 달달한 거 줘. 고마워.")
            text = " ".join(s.text.strip() for s in seg).strip()
            print(f"  (글자로 바꾸는 데 {time.time() - t:.1f}초)")
            return text
        except Exception as e:
            print(f"  [듣기 오류] {type(e).__name__}: {str(e)[:150]}")
            return ""

if __name__ == "__main__":
    ear = Ear()
    while input("엔터 = 말하기, q = 끝 > ").strip().lower() != "q":
        print("들은 말:", ear.listen() or "(못 들었어요)")
