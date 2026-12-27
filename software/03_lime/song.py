"""라임이 캐럴: 징글벨 가락(1857년)을 종소리로 연주하고, 사이사이 "메리 크리스마스!"를 외친다.
  python song.py        만들어서 얼굴 스피커로 들어 보기
"""
import os, sys
import numpy as np

RATE, BPM = 22050, 176
BEAT = 60 / BPM
INTRO, VERSE, GAP, END = 4, 64, 4, 8                    # 박자 수: 전주, 한 절, 절 사이, 마무리
LAST = INTRO + VERSE + GAP + VERSE                      # 트리 자세로 멈추는 박자
SHOUT = [INTRO + 28, INTRO + 62, INTRO + VERSE + GAP + 28]     # "메리 크리스마스!"를 외치는 박자
SAVE = os.path.expanduser("~/robotics/data/xmas.npy")
NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7}
CALL, COUNT, MERRY = "네! 트리 만들어 드릴게요!", "하나, 둘, 셋!", "메리 크리스마스!"

# 가락: (음, 박자)
J = [("E", 1), ("E", 1), ("E", 2)] * 2
L1 = J + [("E", 1), ("G", 1), ("C", 1.5), ("D", .5), ("E", 4)]
L2 = [("F", 1)] * 4 + [("F", 1), ("E", 1), ("E", 1), ("E", .5), ("E", .5)]
L3 = [("E", 1), ("D", 1), ("D", 1), ("E", 1), ("D", 2), ("G", 2)]
L4 = [("G", 1), ("G", 1), ("F", 1), ("D", 1), ("C", 4)]
TUNE = L1 + L2 + L3 + L1 + L2 + L4
CHORD = "CCCCFCDGCCCCFCGC"

def hz(n, octave=4):
    return 440 * 2 ** ((NOTE[n] - 9) / 12 + octave - 4)

def bell(f, sec, soft=1.0):
    t = np.arange(int(sec * RATE)) / RATE
    w = sum(a * np.sin(2 * np.pi * f * k * t) * np.exp(-d * t) for k, a, d in ((1, 1, 4), (2, .5, 7), (3, .25, 11), (6, .08, 18)))
    return soft * w * np.minimum(1, t / .002)

def sleigh(sec=.12):
    t = np.arange(int(sec * RATE)) / RATE
    n = np.random.default_rng(3).normal(0, 1, len(t))
    n = np.convolve(n, [1, -1.6, .9], "same")               # 높은 소리만
    return .10 * n * np.exp(-28 * t) * np.minimum(1, t / .004)

def put(out, at, w):
    i = int(at * RATE)
    w = w[:max(0, len(out) - i)]
    out[i:i + len(w)] += w

def supertonic(voice):
    """라임이 목소리로 읽어 주는 함수"""
    def talk(word):
        style = voice.tts.get_voice_style(voice_name=voice.name)
        w, _ = voice.tts.synthesize(word, voice_style=style, lang="ko", speed=1.05 / voice.pitch)
        w = np.asarray(w).squeeze()
        n = int(len(w) * RATE / (voice.tts.sample_rate * voice.pitch))
        W = np.fft.rfft(w)
        return np.fft.irfft(W[:n // 2 + 1], n)
    return talk

# ---------------- 전체 ----------------
def band(out, t0, beats, loud, chords=CHORD * 2, lead=0):
    """썰매 방울과 화음"""
    for b in range(beats):
        put(out, t0 + b * BEAT, sleigh() * (1.2 if b % 2 else .9) * loud)
        put(out, t0 + (b + .5) * BEAT, sleigh() * .5 * loud)
    table = {"C": [("C", 4), ("E", 5), ("G", 5)], "F": [("F", 4), ("C", 5), ("F", 5)], "G": [("G", 4), ("D", 5), ("G", 5)], "D": [("D", 4), ("F", 5), ("C", 5)]}
    for i, c in enumerate(chords[: (beats - lead) // 4]):
        for j, (n, o) in enumerate(table[c]):
            for k in (0, 2):
                put(out, t0 + (lead + i * 4 + k + (j > 0)) * BEAT, bell(hz(n, o), .6, .13 * loud))

def tune(out, t0, notes, loud):
    b = 0
    for n, d in notes:
        put(out, t0 + b * BEAT, bell(hz(n, 6), 1.0, loud))
        b += d

def finish(y):
    X = np.fft.rfft(y)                                       # 작은 스피커에 안 나오는 낮은 소리 빼기
    X[:int(180 * len(y) / RATE)] = 0
    y = np.fft.irfft(X, len(y))
    y = np.tanh(1.5 * y / np.percentile(np.abs(y), 99.5))
    return (y / np.abs(y).max() * 30000).astype("<i2").tobytes()

def speak(talk, text):
    c = talk(text) if talk else np.zeros(int(.3 * RATE))
    return np.r_[c / (np.abs(c).max() + 1e-9), np.zeros(int(.2 * RATE))]

def make(talk=None):
    """일어설 때 나오는 연주, 춤출 때 나오는 연주, 그 연주의 첫 박자 시각"""
    c = speak(talk, CALL)
    t0 = len(c) / RATE
    rise = np.zeros(int((t0 + 32 * BEAT + 1) * RATE))
    band(rise, t0, 32, 1.0)
    tune(rise, t0, L1 + L2 + L3, .34)
    put(rise, 0, c)

    c = speak(talk, COUNT)
    t0 = len(c) / RATE
    back = np.zeros(int((t0 + (LAST + END) * BEAT + 1.2) * RATE))
    band(back, t0, LAST, 1.0, lead=INTRO, chords=CHORD + "C" + CHORD)
    tune(back, t0 + INTRO * BEAT, TUNE, .34)
    tune(back, t0 + (INTRO + VERSE + GAP) * BEAT, TUNE, .34)
    for i, n in enumerate("CEGCEG"):
        put(back, t0 + (LAST + i * .5) * BEAT, bell(hz(n, 5 + i // 3), 1.2, .3))
    for n, o in (("C", 5), ("E", 5), ("G", 5), ("C", 6)):
        put(back, t0 + (LAST + 4) * BEAT, bell(hz(n, o), 2.0, .35))
    put(back, 0, c)
    if talk:
        m = speak(talk, MERRY)                               # 평소 말하는 목소리 그대로
        quiet = np.ones(len(back))
        for b in SHOUT:                                      # 외치는 동안 연주를 작게
            a, z = t0 + b * BEAT, t0 + b * BEAT + len(m) / RATE
            t = np.arange(len(back)) / RATE
            quiet = np.minimum(quiet, np.interp(t, [a - .15, a, z - .1, z + .2], [1, .3, .3, 1]))
        back *= quiet
        for b in SHOUT:
            put(back, t0 + b * BEAT, m)
    return {"rise": finish(rise), "song": finish(back), "t0": t0}

def load(voice=None):
    """한 번 만들면 저장해 두고 쓴다"""
    ok = bool(voice and voice.tts)
    if not ok:
        print("[목소리 없음] 종소리로만 연주합니다. voice.py가 되는지 확인하세요")
    key = f"{voice.name}/{voice.pitch}/4" if ok else "bell/4"
    try:
        d = np.load(SAVE, allow_pickle=True).item()
        if d["key"] == key:
            return d
    except (OSError, ValueError, KeyError):
        pass
    print("노래를 만드는 중 (처음 한 번만, 1분쯤)", flush=True)
    d = {**make(supertonic(voice) if ok else None), "key": key}
    os.makedirs(os.path.dirname(SAVE), exist_ok=True)
    np.save(SAVE, d)
    return d

if __name__ == "__main__":
    from face import Face
    from voice import Voice
    face = Face()
    pcm = load(Voice(face))["song"]
    print(f"{len(pcm) / 2 / RATE:.0f}초짜리 노래를 얼굴 스피커로 보냅니다")
    print("끝" if face.play(pcm) else "얼굴에서 소리를 못 냈어요. USB를 확인하세요")
