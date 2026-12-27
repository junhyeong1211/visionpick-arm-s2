"""라임이 크리스마스: 큐브를 들고 기다리다가, 일어서서 별을 달면 노래하며 춤추는 트리가 된다. 움직일 때 아무 키 = 멈춤
  python xmas.py pose     트리 자세를 손으로 만들어 저장 (처음 한 번)
  python xmas.py slow     소리 없이 절반 속도로 연습
  python xmas.py          노래와 함께 (말로 시키려면 python talk.py)
"""
import json, os, re, sys, threading, time
import numpy as np
from arm import Arm, Halt, ARM, KOR, OPEN, STOP_ERR, J1_LIMIT, DATA
from song import BEAT, INTRO, LAST, load

ITEM, TREE = "큐브", f"{DATA}/tree.json"
DONE = r"달았|됐|되었|다 했|완료|시작|오케이|꽂았"       # 별을 달았다는 말

def stream(face, pcm, stop, began):
    """노래를 얼굴로 보낸다. 얼굴이 없어도 춤은 계속된다."""
    try:
        face._open()
        if not face.s:
            return
        face.s.reset_input_buffer()
        face.s.write(f"pcm {len(pcm)}\n".encode())
        for i in range(0, len(pcm), 2048):
            end = time.time() + 3
            while not stop.is_set():
                line = face.s.readline().decode("utf-8", "ignore").strip()
                if line == "+":
                    break
                if line.startswith(("명령", "[pcm]")) or time.time() > end:
                    print("  [노래가 끊겼어요] 얼굴 USB를 확인하세요")
                    return
            if stop.is_set():
                time.sleep(2.2)                             # 얼굴이 스스로 멈출 때까지
                return
            face.s.write(pcm[i:i + 2048])
            if i == 2048 * 6:
                began.append(time.time())                   # 이때부터 소리가 난다
        end = time.time() + 5
        while time.time() < end and face.s.readline().decode("utf-8", "ignore").strip() != "[pcm] end":
            pass
    except Exception as e:                                  # 얼굴이 빠져도 팔은 안전하게 끝까지
        print(f"  [얼굴 연결 끊김] {type(e).__name__}")
        face.s = None

def sway(b):
    """b 박자에 트리 자세에서 얼마나 벗어날지 (도). 마지막에는 0"""
    win = lambda a, z: float(np.clip((b - a) / 2, 0, 1) * np.clip((z - b) / 2, 0, 1))
    s = lambda beats: float(np.sin(2 * np.pi * b / beats))
    soft, wave, twist, spin, all_ = win(1, 36), win(36, 68), win(68, 92), win(92, 116), win(116, LAST - 1)
    return {"shoulder_pan": 8 * soft * s(4) + 20 * twist * s(8) + 8 * spin * s(4) + 14 * all_ * s(8),
            "shoulder_lift": (5 * wave + 4 * all_) * s(4),
            "elbow_flex": -(8 * wave + 5 * all_) * s(4),
            "wrist_flex": (4 * soft + 12 * wave + 8 * all_) * s(4),
            "wrist_roll": 12 * soft * s(4) - 25 * twist * s(8) + 45 * spin * s(16) + 15 * all_ * s(4)}

def dance(arm, beat):
    """트리 자세를 가운데 두고 박자에 맞춰 흔든다"""
    base, off = dict(arm.pose), dict(arm.off)
    ends = {m: (c.range_max - c.range_min) * 180 / 4095 - 1 for m, c in arm.bus.calibration.items() if m in ARM}
    ends["shoulder_pan"] = min(ends["shoulder_pan"], J1_LIMIT)
    b0, bad = beat(), None
    while True:
        if arm.key.hit():
            raise Halt("멈춤 키")
        b = beat()
        ease = min(1.0, max(0.0, (b - b0) / 3))
        d = sway(b)
        arm.pose = {m: max(-ends[m], min(ends[m], base[m] + ease * d[m])) for m in ARM}
        cmd = {m: arm.pose[m] + off[m] for m in ARM}
        arm.bus.sync_write("Goal_Position", cmd)
        now = arm.now()
        worst = max(ARM, key=lambda m: abs(now[m] - cmd[m]))
        gap = abs(now[worst] - cmd[worst])
        arm.lag = max(arm.lag, gap)
        if gap <= STOP_ERR:
            bad = None
        else:
            bad = bad or time.time()
            if time.time() - bad > 0.3:
                raise Halt(f"관절 [{KOR[ARM.index(worst)]}]이(가) 막혔습니다")
        if b >= LAST:
            return
        time.sleep(0.015)

def guard(arm, job):
    """움직임 하나를 멈춤 키와 함께 실행한다. 'ok'가 아니면 큐브를 놓은 것으로 본다"""
    try:
        arm.ready()
        try:
            r = job()
        except (Halt, KeyboardInterrupt) as e:
            arm.halted(str(e) or "Ctrl+C")
            r = "stop"
    except ConnectionError as e:
        print(f"\n통신이 끊겼습니다: {str(e)[:150]}\n팔을 받치고 전원 스위치를 끄세요.")
        r = "error"
    if r != "ok":
        arm.cube = False
    return r

def has_cube(arm):
    pos, load_ = arm.hand()
    return pos >= 1.2 or load_ >= 60

def hold(arm, S=1.6):
    """큐브를 집어 들고 대기 자세로 돌아온다"""
    it, rest = arm.m["items"][ITEM], arm.m["common"]["rest"]
    arm.settle, arm.read_log = 15, []
    arm.width.setdefault(ITEM, 2.0)
    def job():
        with arm.key:
            print("큐브를 집습니다. 멈추려면 아무 키나 누르세요.", flush=True)
            arm.grip(OPEN, 400, 0)
            arm.go(it["over"], S, tag=(ITEM, "over"))
            t = time.time()
            while arm.hand()[0] < OPEN - 8 and time.time() - t < 1.5:
                arm.wait(0.05)
            arm.go(it["grab"], S * 0.6, it["over"], tag=(ITEM, "grab"))
            arm.close(ITEM)
            arm.go(it["over"], S * 0.7, it["over"], tag=(ITEM, "lift"))
            ok = arm.holding()
            if not ok:
                arm.grip(OPEN, 400, 0.5)
            arm.go(rest, S * 0.8, None, fix=False)
            arm.cube = ok and has_cube(arm)
        return "ok" if arm.cube else "miss"
    return guard(arm, job)

def put_back(arm, S=1.2):
    """들고 있던 큐브를 원래 자리에 내려놓는다"""
    it, rest = arm.m["items"][ITEM], arm.m["common"]["rest"]
    def job():
        with arm.key:
            print("큐브를 내려놓습니다.", flush=True)
            arm.go(it["over"], S, None, tag=(ITEM, "lift"))
            arm.go(it["grab"], S * 0.6, it["over"], tag=(ITEM, "put"))
            arm.grip(OPEN, 400, 0.6)
            arm.go(it["over"], S * 0.7, it["over"], tag=(ITEM, "over"))
            arm.go(rest, S, None, fix=False)
        arm.cube = False
        return "ok"
    return guard(arm, job)

def wait_star(arm, ear):
    """별을 달 때까지 가만히 있는다. "달았어"라고 말하거나 엔터를 누르면 시작"""
    print("  별을 달고 \"다 달았어!\"라고 말하세요 (엔터도 됨)" if ear else "  별을 달고 엔터 (연습이면 별 없이)", flush=True)
    heard, over = [], threading.Event()
    def listen():
        while not over.is_set() and not heard:
            t = ear.listen(wait_sec=6, quiet_sec=0.5)
            if t:
                print("  들은 말 >", t)
            if re.search(DONE, t):
                heard.append(t)
            time.sleep(0.05)
    if ear:
        threading.Thread(target=listen, daemon=True).start()
    with arm.key:
        while not heard and not arm.key.hit():
            time.sleep(0.05)
    over.set()

def show(arm, face=None, voice=None, ear=None, slow=False):
    """큐브를 든 대기 자세에서 시작. 'ok' = 끝까지 함 (다시 큐브를 들고 대기), 'miss', 'stop', 'error'"""
    S = 0.8 if slow else 1.6
    if not getattr(arm, "cube", False):
        r = hold(arm, S)
        if r != "ok":
            return r
    rest = arm.m["common"]["rest"]
    with open(TREE) as f:
        tree = json.load(f)
    up = {**tree, "shoulder_pan": rest["shoulder_pan"]}              # 먼저 제자리에서 일어선 다음 돌아본다
    music = None if slow else load(voice)
    stop, arm.lag, arm.settle = threading.Event(), 0.0, 15
    def play(pcm):
        began = []
        t = threading.Thread(target=stream, args=(face, pcm, stop, began), daemon=True)
        t.start()
        return t, began, time.time()
    def job():
        t = None
        with arm.key:
            print("트리로 변신! 멈추려면 아무 키나 누르세요.", flush=True)
            if music and face:
                t, _, _ = play(music["rise"])
            arm.go(up, S * 0.7, None, tag="up")
            arm.go(tree, S * 0.7, up, tag="tree")
            while t and t.is_alive():
                arm.wait(0.05)
        print("라임이 > 별 달아 주세요!")
        if voice:
            voice.say("별 달아 주세요!")
        wait_star(arm, ear)
        with arm.key:
            if music:
                t, began, now = play(music["song"]) if face else (None, [], time.time())
                while t and not began and t.is_alive() and time.time() - now < 3:
                    arm.wait(0.01)
                zero = (began[0] if began else now) + music["t0"]
                dance(arm, lambda: (time.time() - zero) / BEAT)
            else:
                s0 = time.time()
                dance(arm, lambda: INTRO + 28 + (time.time() - s0) / (2 * BEAT))
        if t:
            t.join(12)
        arm.cube = has_cube(arm)                                     # 춤추다 떨어뜨리지 않았는지
        if arm.cube and face:
            face.send("ok")
        if arm.cube and voice:
            voice.say("메리 크리스마스!")
        input("\n트리 완성! 다 찍었으면 별을 빼고 엔터 (큐브를 든 채 대기 자세로) > ")
        with arm.key:
            arm.go(up, S * 0.6, up, tag="up")
            arm.go(rest, S * 0.6, None, fix=False)
        arm.check()
        return "ok" if arm.cube else "miss"
    try:
        return guard(arm, job)
    finally:
        stop.set()

SAY = {"ok": ("idle", ""), "miss": ("no", "앗, 블럭을 놓쳤어요."),
       "stop": ("idle", "멈췄어요."), "error": ("no", "팔이 이상해요.")}

def teach(arm):
    """사진처럼 세운 자세를 읽어서 저장한다"""
    input("별은 빼고, 팔을 두 손으로 잡고 엔터. 팔의 힘이 풀립니다 > ")
    arm.loose()
    while True:
        input("사진처럼 똑바로 세우고 나를 보게 맞춘 뒤, 잡은 채로 엔터 > ")
        r = [arm.now() for _ in range(5)]
        pose = {m: round(sum(x[m] for x in r) / 5, 2) for m in ARM}
        print("  " + "  ".join(f"{k}:{pose[m]:.0f}°" for k, m in zip(KOR, ARM)))
        if abs(pose["shoulder_pan"]) <= J1_LIMIT - 20:
            break
        print(f"  몸을 너무 돌렸어요. 1 회전이 ±{J1_LIMIT - 20}° 안에 오게 조금만 덜 돌려 주세요")
    with open(TREE, "w") as f:
        json.dump(pose, f, indent=1)
    input("저장했습니다. 팔을 대기 자세로 접고 엔터 > ")

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("", "pose", "slow"):
        sys.exit(__doc__)
    arm = Arm()
    arm.cube = False
    try:
        if mode == "pose":
            return teach(arm)
        if ITEM not in arm.names() or not os.path.exists(TREE):
            print(f"먼저 python xmas.py pose 로 트리 자세를 저장하세요 (큐브 티칭도 필요: {ITEM in arm.names()})")
            return
        face = voice = None
        if mode != "slow":
            from face import Face
            from voice import Voice
            face = Face()
            voice = Voice(face)
            load(voice)
        while True:
            q = "큐브를 든 채 대기 중. 엔터 = 시작, q = 끝 > " if arm.cube else "큐브를 티칭한 자리에 놓고 엔터 = 집고 대기, q = 끝 > "
            if input("\n" + q).strip().lower() == "q":
                break
            r = show(arm, face, voice, None, mode == "slow") if arm.cube else hold(arm, 0.8 if mode == "slow" else 1.6)
            print("결과:", {"ok": "성공", "miss": "놓침", "stop": "멈춤", "error": "통신 문제"}[r])
            if face and SAY[r][1]:
                face.send(SAY[r][0])
                voice.say(SAY[r][1])
            if r == "error":
                break
        if arm.cube:
            put_back(arm)
    finally:
        arm.end()

if __name__ == "__main__":
    main()
