"""라임이 팔: 저장한 동작을 이름으로 실행한다. 움직이는 동안 아무 키나 누르면 멈춘다.
  python arm.py teach 큐브      손으로 팔을 옮기며 동작 저장
  python arm.py run 큐브 0.5    절반 속도로 실행 (안 쓰면 1.0)
"""
import csv, glob, json, os, select, sys, termios, time, tty
from datetime import datetime
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
from lerobot.robots.so_follower.so_follower import SOFollower

DATA = os.path.expanduser("~/robotics/data")
FILE, LOG = f"{DATA}/motions.json", f"{DATA}/arm_log.csv"
ARM = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
KOR = ["1 회전", "2 어깨", "3 팔꿈치", "4 손목", "5 손목회전"]
OPEN, HOLD_LIMIT = 96, 130                       # 그리퍼 벌림(약 63mm), 잡는 힘 제한
MAX_SPEED, MAX_FIX, STOP_ERR = 45.0, 8.0, 30.0   # 도/초, 처짐 보정 한도, 막힘 판정
J1_LIMIT = 105                                   # 얼굴 모듈에 닿지 않게
TIPS = {
    "rest": ("대기 자세", "팔을 접어서, 손을 놓아도 안 넘어지는 자세"),
    "over": ("물건 위", "물건 바로 위 5cm쯤. 손가락이 아래를 보게"),
    "grab": ("잡는 자리", "물건이 두 손가락 가운데. 손끝은 바닥에서 5mm 이상 띄우기"),
    "give_over": ("내려놓을 자리 위", "내려놓을 자리 바로 위 5cm쯤"),
    "give": ("내려놓는 자리", "손끝이 바닥에서 5mm쯤"),
}

class Halt(Exception):
    pass

class StopKey:
    """움직이는 동안만 키보드를 지켜본다."""
    fd = None
    def __enter__(self):
        self.fd = sys.stdin.fileno() if sys.stdin.isatty() else None
        if self.fd is not None:
            self.old = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
            termios.tcflush(self.fd, termios.TCIFLUSH)
        return self
    def __exit__(self, *a):
        if self.fd is not None:
            termios.tcflush(self.fd, termios.TCIFLUSH)
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)
        self.fd = None
    def hit(self):
        return self.fd is not None and bool(select.select([self.fd], [], [], 0)[0])

class Arm:
    def __init__(self):
        port = sorted(glob.glob("/dev/serial/by-id/usb-1a86*"))
        if not port:
            raise ConnectionError("로봇 USB가 안 보입니다")
        self.bus = SOFollower(SOFollowerRobotConfig(port=port[0], id="visionpick")).bus
        self.bus.connect()
        self.on, self.key, self.back, self.read_log = False, StopKey(), None, []
        self.pose, self.off, self.settle = {}, dict.fromkeys(ARM, 0.0), 5
        self.trim, self.width, self.lag = {}, {}, 0.0      # 자세마다 배운 처짐 보정, 물건 폭, 최대 밀림
        self.m = {"common": {}, "items": {}}
        if os.path.exists(FILE):
            with open(FILE) as f:
                self.m = json.load(f)
        self.fit()

    def fit(self):
        """모터가 갈 수 있는 끝보다 바깥에서 티칭한 각도는 끝에 맞춘다."""
        for m, c in (getattr(self.bus, "calibration", None) or {}).items():
            if m in ARM:
                half = (c.range_max - c.range_min) * 180 / 4095 - 0.5
                for pose in (*self.m["common"].values(), *(p for it in self.m["items"].values() for p in it.values())):
                    pose[m] = max(-half, min(half, pose[m]))

    # ---- 읽기 ----
    def now(self):
        p = self.bus.sync_read("Present_Position", num_retry=3)
        return {m: float(p[m]) for m in ARM}

    def hand(self):
        """(벌림, 힘). 빈손은 약 0.5 / 36, 30mm 큐브는 약 2 / 84 이상이었다."""
        pos = float(self.bus.read("Present_Position", "gripper", num_retry=3))
        load = abs(int(self.bus.read("Present_Load", "gripper", normalize=False, num_retry=3))) % 1024
        return round(pos, 1), load

    def holding(self):
        got = []
        for _ in range(5):                                 # 힘 값은 순간순간 튀어서 다섯 번 재서 가운데 값을 쓴다
            got.append(self.hand())
            time.sleep(0.03)
        pos, load = (sorted(v)[2] for v in zip(*got))
        self.read_log += [pos, load]
        ok = pos >= 1.2 or load >= 60                      # 빈손 0.5 / 36, 30mm 큐브 1.6 / 84 이상
        print(f"  손: 벌림 {pos}, 힘 {load} -> {'잡고 있음' if ok else '빈손'}")
        return ok

    # ---- 움직이기 ----
    def wait(self, sec):
        end = time.time() + sec
        while time.time() < end:
            if self.key.hit():
                raise Halt("멈춤 키")
            time.sleep(0.02)

    def grip(self, target, limit, sec):
        self.bus.write("Torque_Limit", "gripper", limit, normalize=False, num_retry=3)
        self.bus.sync_write("Goal_Position", {"gripper": float(target)})
        self.wait(sec)

    def close(self, name):
        """폭을 아는 물건은 닿기 직전까지 빨리 닫고, 마지막만 살살 닫는다."""
        near = self.width.get(name, OPEN) + 25
        if near < OPEN - 5:
            self.grip(near, 300, 0)
            t0 = time.time()
            while self.hand()[0] > near + 3 and time.time() - t0 < 1.0:
                self.wait(0.02)
        self.grip(0, HOLD_LIMIT, 0.2)
        t0 = still = time.time()
        last = self.hand()[0]
        while time.time() - t0 < 5 and time.time() - still < 0.3:
            self.wait(0.05)
            p = self.hand()[0]
            if abs(p - last) > 0.5:
                last, still = p, time.time()

    def go(self, target, speed, back=None, fix=True, tag=None):
        """부드럽게 출발하고 멈춘다. back = 멈췄을 때 먼저 올라갈 안전한 자세"""
        self.back = back
        a, off0 = dict(self.pose), dict(self.off)
        off1 = self.trim.get(tag, off0) if fix else dict.fromkeys(ARM, 0.0)
        T = max(0.6, 1.5 * max(abs(target[m] - a[m]) for m in ARM) / (MAX_SPEED * speed))
        t0, bad, s = time.time(), None, 0.0
        while s < 1.0:
            if self.key.hit():
                raise Halt("멈춤 키")
            s = min(1.0, (time.time() - t0) / T)
            k = s * s * (3 - 2 * s)
            self.pose = {m: a[m] + (target[m] - a[m]) * k for m in ARM}
            self.off = {m: off0[m] + (off1[m] - off0[m]) * k for m in ARM}
            cmd = {m: self.pose[m] + self.off[m] for m in ARM}
            self.bus.sync_write("Goal_Position", cmd)
            now = self.now()
            worst = max(ARM, key=lambda m: abs(now[m] - cmd[m]))
            self.lag = max(self.lag, abs(now[worst] - cmd[worst]))
            if abs(now[worst] - cmd[worst]) <= STOP_ERR:
                bad = None
            else:
                bad = bad or time.time()
                if time.time() - bad > 0.3:
                    raise Halt(f"관절 [{KOR[ARM.index(worst)]}]이(가) 막혔습니다")
            time.sleep(0.015)
        for _ in range(0 if not fix else self.settle if tag in self.trim else 25):            # 무게로 처진 만큼 목표를 조금 더 준다
            self.wait(0.05)
            now = self.now()
            err = {m: target[m] - now[m] for m in ARM}
            if max(abs(e) for e in err.values()) < 0.5:
                break
            for m in ARM:
                self.off[m] = max(-MAX_FIX, min(MAX_FIX, self.off[m] + 0.25 * err[m]))
            self.bus.sync_write("Goal_Position", {m: target[m] + self.off[m] for m in ARM})
        if fix and tag:
            self.trim[tag] = dict(self.off)              # 다음부터는 처음부터 이만큼 보정

    # ---- 힘 켜고 끄기 ----
    def loose(self):
        self.bus.disable_torque(ARM + ["gripper"], num_retry=5)
        self.on = False

    def ready(self):
        """대기 자세인지 보고 힘을 켠다."""
        rest = self.m["common"]["rest"]
        while True:
            now = self.now()
            w = max(ARM, key=lambda m: abs(now[m] - rest[m]))
            if abs(now[w] - rest[w]) <= 20:
                break
            print(f"\n팔이 대기 자세와 다릅니다 ({KOR[ARM.index(w)]} {now[w] - rest[w]:+.0f}°).")
            input("팔을 손으로 받치고 엔터 (힘이 풀립니다) > ")
            self.loose()
            input("대기 자세로 접어 놓고 엔터 > ")
        if not self.on:
            p = self.bus.sync_read("Present_Position", ARM + ["gripper"], num_retry=3)
            self.bus.sync_write("Goal_Position", {m: float(p[m]) for m in ARM + ["gripper"]})
            self.bus.enable_torque(ARM + ["gripper"], num_retry=3)
            self.pose, self.off, self.on = self.now(), dict.fromkeys(ARM, 0.0), True

    def halted(self, why):
        """그 자리에 멈춘 뒤, 어떻게 할지 물어본다."""
        while True:
            now = self.now()
            keep = {m: now[m] + (0 if "막혔" in why else self.off[m]) for m in ARM}
            self.bus.sync_write("Goal_Position", keep)
            print(f"\n*** 멈췄습니다: {why} ***")
            if input("엔터 = 천천히 대기 자세로 / x = 힘 풀기 > ").strip().lower() == "x":
                input("팔을 두 손으로 받쳤으면 엔터 > ")
                self.loose()
                return
            self.pose = now
            if "막혔" in why:
                self.off = dict.fromkeys(ARM, 0.0)
            back = self.back
            try:
                with self.key:
                    if back:
                        self.go(back, 0.4, back)
                    self.go(self.m["common"]["rest"], 0.4, None, fix=False)
                input("물건을 잡고 있으면 받치고 엔터 (손을 폅니다) > ")
                self.grip(OPEN, 400, 0.5)
                return
            except (Halt, KeyboardInterrupt) as e:
                why = str(e) or "Ctrl+C"

    # ---- 동작 ----
    def names(self):
        return list(self.m["items"])

    def run(self, name, speed=1.0, on_give=None, at=None):
        """'ok' = 잡아서 옮김, 'miss' = 놓침, 'stop' = 멈춤, 'error' = 통신 문제"""
        c, it = self.m["common"], at or self.m["items"][name]     # at = 카메라가 찾은 자리
        self.settle = 15 if at else 5
        self.read_log, held, self.lag = [], False, 0.0
        try:
            self.ready()
            try:
                with self.key:
                    print("움직입니다. 멈추려면 아무 키나 누르세요.", flush=True)
                    self.grip(OPEN, 400, 0)                  # 가면서 손을 편다
                    self.go(it["over"], speed, tag=(name, "over"))
                    t0 = time.time()
                    while self.hand()[0] < OPEN - 5 and time.time() - t0 < 1.5:
                        self.wait(0.05)
                    self.go(it["grab"], speed * 0.6, it["over"], tag=(name, "grab"))
                    self.close(name)
                    held = self.holding()
                    self.go(it["over"], speed * 0.7, it["over"], tag=(name, "lift"))
                    held = self.holding() and held           # 들어 올린 뒤에도 잡고 있어야 성공
                    if held:
                        self.width[name] = self.read_log[0]
                        if at:                               # 시험해 본 길로만 지나가게
                            self.go(self.m["items"][name]["over"], speed, tag=(name, "via"))
                        self.go(c["give_over"], speed, tag=(name, "carry"))
                        self.go(c["give"], speed * 0.6, c["give_over"], tag=(name, "give"))
                        pos, load = self.hand()
                        held = pos >= 1.2 or load >= 60        # 오는 길에 떨어뜨리지 않았는지
                    if held:
                        if on_give:
                            on_give()                        # 웃는 눈 + "여기요~"
                            self.wait(0.4)                   # 효과음이 끝날 때쯤 손을 편다
                        self.grip(OPEN, 400, 0.5)
                        self.go(c["give_over"], speed, c["give_over"], tag=(name, "leave"))
                    else:
                        self.grip(OPEN, 400, 0.5)
                    self.go(c["rest"], speed, None, fix=False)
                self.check()
                return "ok" if held else "miss"
            except (Halt, KeyboardInterrupt) as e:
                self.halted(str(e) or "Ctrl+C")
                return "stop"
        except ConnectionError as e:
            print(f"\n통신이 끊겼습니다: {str(e)[:150]}\n팔을 받치고 전원 스위치를 끄세요.")
            return "error"

    def check(self):
        """얼마나 잘 따라왔는지, 모터가 뜨겁지 않은지 알려 준다."""
        try:
            hot = max(int(v) for v in self.bus.sync_read("Present_Temperature", normalize=False, num_retry=3).values())
        except Exception:
            hot = 0
        print(f"  (최대 밀림 {self.lag:.0f}° / 한도 {STOP_ERR:.0f}°, 모터 최고 {hot}°C)")
        if hot >= 55:
            print("  모터가 뜨거워요. 5분 쉬어 주세요.")

    def teach(self, name):
        steps = [("common", "rest"), ("item", "over"), ("item", "grab"), ("common", "give_over"), ("common", "give")]
        if len(self.m["common"]) == 3 and input("대기 자세와 내려놓는 자리는 전에 저장한 걸 쓸까요? (엔터 = 네, n = 다시) > ").strip().lower() != "n":
            steps = steps[1:3]
        input("\n팔을 손으로 잡고 엔터. 팔의 힘이 풀립니다 > ")
        self.loose()
        p = self.bus.sync_read("Present_Position", ["gripper"], num_retry=3)
        self.bus.sync_write("Goal_Position", {"gripper": float(p["gripper"])})
        self.bus.enable_torque(["gripper"], num_retry=3)
        self.grip(OPEN, 400, 1.0)
        got, i = {}, 0
        while i < len(steps):
            title, tip = TIPS[steps[i][1]]
            print(f"\n[{i + 1}/{len(steps)}] {title}: {tip}")
            if input("  맞추고 엔터 (앞 단계 다시 = r) > ").strip().lower() == "r":
                i = max(0, i - 1)
                continue
            r = [self.now() for _ in range(5)]
            pose = {m: round(sum(x[m] for x in r) / 5, 2) for m in ARM}
            if abs(pose["shoulder_pan"]) > J1_LIMIT:
                print(f"  1번 관절이 {pose['shoulder_pan']:.0f}°입니다. 얼굴에 닿을 수 있어요. 더 앞쪽으로 옮겨 주세요.")
                continue
            got[steps[i]] = pose
            print("  저장됨  " + "  ".join(f"{k[0]}:{pose[m]:.0f}°" for k, m in zip(KOR, ARM)))
            i += 1
        self.m["items"][name] = {k: v for (w, k), v in got.items() if w == "item"}
        self.m["common"].update({k: v for (w, k), v in got.items() if w == "common"})
        os.makedirs(DATA, exist_ok=True)
        with open(FILE, "w") as f:
            json.dump(self.m, f, indent=2, ensure_ascii=False)
        self.fit()
        input(f"\n[{name}] 저장 완료. 팔을 대기 자세로 접어 놓고 엔터 > ")

    def end(self):
        if self.on:
            input("\n팔을 손으로 받치고 엔터. 힘이 풀립니다 > ")
        self.bus.disconnect(disable_torque=True)
        print("연결을 끊었습니다.")

def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[0] not in ("teach", "run"):
        sys.exit(__doc__)
    name, speed = a[1], float(a[2]) if len(a) > 2 else 1.0
    if not 0.2 <= speed <= 2.0:
        sys.exit("속도는 0.2 ~ 2.0 사이로 넣어 주세요.")
    arm = Arm()
    try:
        if a[0] == "teach":
            arm.teach(name)
            return
        if name not in arm.names():
            print(f"[{name}] 동작이 없습니다. 먼저 python arm.py teach {name}")
            return
        n = good = same = 0
        while input(f"\n[{name}] 자리에 놓고 엔터 = 시작, q = 끝 > ").strip().lower() != "q":
            r = arm.run(name, speed)
            print("결과:", {"ok": "잡아서 옮김", "miss": "놓침", "stop": "멈춤", "error": "통신 문제"}[r])
            if r == "error":
                break
            if r == "stop":
                continue
            u = input("  눈으로 봐도 제대로 옮겨졌나요? (y / n) > ").strip().lower() == "y"
            n, good, same = n + 1, good + u, same + (u == (r == "ok"))
            print(f"  {n}번 중 {good}번 성공, 로봇 판단이 맞은 것 {same}번")
            new = not os.path.exists(LOG)
            with open(LOG, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "item", "speed", "pos_grab", "load_grab", "pos_lift", "load_lift", "robot", "user"])
                w.writerow([datetime.now().isoformat(timespec="seconds"), name, speed, *arm.read_log, int(r == "ok"), int(u)])
    finally:
        arm.end()

if __name__ == "__main__":
    main()

# v4 적용
