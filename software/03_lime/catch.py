"""도는 큐브를 라임이 팔로 집는다
  python catch.py 0.5          0.5rpm으로 도는 큐브 (처음은 이걸로)
  python catch.py practice     원판은 안 돌리고, 멈춘 큐브로 손만 확인
  python catch.py turn         팔 없이, 원판이 두 방향으로 고르게 도는지 재기 (약 2분 반)
순서: 멈춘 큐브로 한 번 연습 -> 한 바퀴 보고 배우기 -> 도는 큐브 집기 (되풀이)
화면은 브라우저 http://localhost:8000    움직이는 동안 아무 키 = 원판과 팔이 함께 멈춤
"""
import csv, json, os, sys, time
from collections import deque
from datetime import datetime
import cv2
import numpy as np
import serial
from eye import ARM, DATA, EYE, LIMIT, ZERO, edge, plan, wrap
from spin import DISC, LIME, RED, WHITE, Disc, Pace, Watch, learn_circle, pace, to_mm, to_px
from toy import feel, high, raised

LOG, FILM = f"{DATA}/catch_log.csv", f"{DATA}/catch"
GAP = 0.008                                             # 손끝을 원판에서 8mm 위에 둔다 (눈 맞출 때와 같게)
ASIDE = 24                                              # 큐브가 지나간 쪽으로 이만큼(도) 비켜서 기다린다
NEAR, FAR = 50, 72                                      # 큐브를 놓는 곳: 원판 중심에서 mm
SPARE = 0.35                                            # 다 내려간 뒤 닫기까지 남겨 두는 시간 (초)
SKEW = 20                                               # 큐브가 중심을 이보다 비스듬히 보면 다시 놓는다 (도)
WHY = {"1": "내려가다 침", "2": "닫다가 밀어냄", "3": "빈손", "4": "기타"}

def turn180(d):
    return (d + 90) % 180 - 90

# ---------------- 도는 큐브 따라가기 ----------------
class Chase:
    """큐브의 각도와 속도를 재고, 집을 자리까지 몇 초 남았는지 알려 준다. 팔이 화면에 들어와도 큐브 둘레만 본다"""
    def __init__(self, cam, m, pc, spot, sign, span):
        self.cam, self.m, self.pc, self.spot, self.sign, self.span = cam, m, pc, spot, sign, span
        self.near, self.fit, self.last, self.size, self.film = deque(maxlen=120), None, 0, None, []
        self.goal, self.closing = None, False
        a = np.linspace(0, 2 * np.pi, 90)
        self.ring = to_px(m["c"] + m["r"] * np.c_[np.cos(a), np.sin(a)], m).astype(np.int32).reshape(-1, 1, 2)
        self.round = 42 * np.c_[np.cos(a), np.sin(a)]
        cam.look_at(m)
    def xy(self, a, r):
        return self.m["c"] + r * np.array([np.cos(a), np.sin(a)])
    def forget(self):
        """속도를 바꾼 뒤에는 새로 잰다"""
        self.near.clear()
        self.fit = None
    def __call__(self, img, t, s):
        m, f = self.m, self.fit
        if s and not self.goal:                         # 손이 큐브 위로 가면 가려져서 틀리게 보인다. 그 전에 잰 속도로만 센다
            d = to_mm(s[:2], m)[0] - m["c"]
            a, r = np.arctan2(d[1], d[0]), np.hypot(*d)
            old = self.near[-1][1] if self.near else a
            a = old + np.angle(np.exp(1j * (a - old)))
            ok = abs(r - m["r"]) < 8
            if f and t - f[0] < 4 and self.size:                      # 있을 만한 자리가 아니거나 손에 가려 작게 보이면 버린다
                ok = ok and abs(a - f[1] - f[2] * (t - f[0])) * r < 7 and abs(s[3] / self.size - 1) < 0.12
            if ok:
                self.near.append((t, a, r))
                self.size = s[3] if self.size is None else 0.95 * self.size + 0.05 * s[3]
                self.last = t
        v = np.array([q for q in self.near if t - q[0] < self.span])
        if not self.goal and len(v) >= 6 and np.ptp(v[:, 0]) > 0.6 * self.span and t - v[-1, 0] < 0.2:
            w, a = np.polyfit(v[:, 0] - t, v[:, 1], 1)
            self.fit = f = (t, float(a), float(w), float(np.median(v[:, 2])))
        if f and t - self.last < 4:                     # 큐브 둘레만 본다
            hole = to_px(self.xy(f[1] + f[2] * (t - f[0]), f[3]) + self.round, m)
            mask = np.zeros((720, 1280), np.uint8)
            cv2.fillPoly(mask, [np.clip(hole, -2000, 3000).astype(np.int32)], 1)
            if mask.any():
                self.cam.mask = mask
        elif not self.goal and t - self.last > 1:
            self.cam.look_at(m)
        cv2.polylines(img, [self.ring], True, WHITE, 1, cv2.LINE_AA)
        x, y = (int(q) for q in to_px(self.xy(self.spot, m["r"]), m)[0])
        cv2.circle(img, (x, y), 40, RED if self.closing else LIME, 5, cv2.LINE_AA)
        if not self.film or t - self.film[-1][0] > 0.1:
            self.film.append((t, cv2.resize(img, (640, 360), interpolation=cv2.INTER_AREA)))
            self.film = self.film[-150:]
    def left(self):
        """집을 자리까지 남은 각도 (라디안). 안 보이면 None"""
        f = self.fit
        if not f or time.time() - f[0] > 1.5:
            return None
        return (self.spot - f[1] - f[2] * (time.time() - f[0])) * self.sign % (2 * np.pi)
    def eta(self):
        """집을 자리에 큐브가 올 때까지 몇 초. 지나갔으면 음수"""
        t, a, w, r = self.fit
        past = np.abs(self.pc.at(a - w * np.linspace(0, self.span, 9))).mean()
        k = np.clip(abs(w) / past, 0.75, 1.3)           # 배운 것보다 지금 빠르거나 느린 만큼
        go = np.arange(0, 361) * np.pi / 180
        speed = k * np.abs(self.pc.at(a + self.sign * go))
        need = np.r_[0, np.cumsum(np.diff(go) / speed[:-1])]
        rem = (self.spot - a) * self.sign % (2 * np.pi)
        if rem > np.radians(300):                       # 막 지나간 것
            return -(2 * np.pi - rem) / abs(w) - (time.time() - t)
        return float(np.interp(rem, go, need)) - (time.time() - t)
    def save(self, name):
        if len(self.film) < 5:
            return ""
        os.makedirs(FILM, exist_ok=True)
        path = f"{FILM}/{name}.mp4"
        v = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 360))
        for _, img in self.film:
            v.write(img)
        v.release()
        return path

# ---------------- 집기 ----------------
class Catch:
    def __init__(self, rpm):
        with open(EYE) as f:
            self.e = e = json.load(f)
        ZERO.update(e["zero"])
        LIMIT.update(e["limit"])
        self.rpm, self.H = rpm, np.array(e["H"])
        self.hull = np.array(e["hull"], np.float32)
        S = np.diag([640, 640, 1.0]); S[:2, 2] = 640, 360
        h = self.H @ S
        self.m = {"h": (h / h[2, 2]).ravel()[:8], "k": 0.0, "c": np.array([248.0, 25.0]), "r": 60.0}         # 배운 적이 없을 때만 쓰는 어림값
        self.pc, self.sign, self.skew, self.took = None, 1, 0.0, None      # took = 연습에서 잰 시간들
        self.disc = self.arm = self.cam = self.face = None
        self.rows = []
        self.early = 0.25                               # 손가락이 큐브에 실제로 닿는 때가 연습에서 잰 것보다 이만큼(초) 빠르다. 오차를 보고 고쳐 간다
        self.push = self.twist = 0.0                    # 도로 놓은 자리를 보고 배운 손의 치우침 (바깥쪽 mm, 도)
        self.recall()
    def recall(self):
        """눈을 맞춘 뒤에 같은 속도로 배운 적이 있고 속도가 고르면, 다시 배우지 않는다"""
        try:
            with open(DISC) as f:
                d = json.load(f)
            if d["time"] < self.e["time"]:
                return
            self.push, self.twist, self.early = float(d.get("push", 0)), float(d.get("twist", 0)), float(d.get("early", self.early))
            self.m = {"h": np.array(d["h"]), "k": d["k"], "c": np.array(d["c"]), "r": d["r"]}
            if d["rpm"] < 0:                            # 큐브가 카메라 쪽에서 다가오는 방향은 전에 찾은 대로
                self.rpm = -abs(self.rpm)
            if abs(abs(d["rpm"]) - abs(self.rpm)) > 0.01 or d["slow_deg"] >= 12 or (d.get("by") != "catch" and d["rpm"] > 0):
                return
            v = d["real_rpm"] * np.pi / 30
            self.pc, self.rpm = Pace(np.array([(a, v) for a in np.radians(np.arange(0, 360, 4))])), d["rpm"]
        except (OSError, ValueError, KeyError):
            pass
    # ---- 큐브 하나를 어떻게 집을지 ----
    def hand(self, xy, a, skew, sign):
        """자리 xy, 원판 중심에서 본 방향 a -> 손가락을 큐브가 가는 길 양옆으로 벌린 자세들. 못 가면 None"""
        z = self.e["floor"] + GAP
        t = turn180(np.degrees(a) - 90 + skew - self.e["phi"])
        for turn in sorted((t, t - 180 if t > 0 else t + 180), key=lambda v: abs(self.e["yaw"] + v)):
            p, up = plan(xy / 1000, z, self.e["yaw"] + turn, self.e["tilt"]), plan(xy / 1000, z + 0.002, self.e["yaw"] + turn, self.e["tilt"])
            if not p or not up:
                continue
            pan, roll = p["over"]["shoulder_pan"], p["over"]["wrist_roll"]
            p.update(put=up["grab"], high=high(pan, roll, self.e["floor"]), show=raised(pan, roll, self.e["floor"]),
                     side={**p["over"], "shoulder_pan": pan + sign * ASIDE}, far=high(pan + sign * ASIDE, roll, self.e["floor"]), xy=xy)
            if p["high"] and p["show"] and p["far"]:
                return p
        return None
    def seen(self):
        """멈춘 큐브의 (자리 mm, 중심에서 본 방향, 거리, 비스듬한 각도)"""
        s = self.cam.look()
        if s is None:
            return None
        xy = to_mm(s[:2], self.m)[0]
        d = xy - self.m["c"]
        a = np.arctan2(d[1], d[0])
        return xy, a, float(np.hypot(*d)), wrap(edge(self.H, *s[:3]) - np.degrees(a))
    # ---- 팔 ----
    def shut(self):
        """손을 닫는다. (큐브에 닿을 때까지, 다 멈출 때까지) 걸린 초"""
        from arm import HOLD_LIMIT
        arm, t0, log = self.arm, time.time(), []
        arm.grip(27, 300, 0)                            # 닿기 직전까지는 빨리
        while time.time() - t0 < 1.2:
            log.append((time.time() - t0, arm.hand()[0]))
            if log[-1][1] <= 30:
                break
            arm.wait(0.01)
        arm.grip(0, HOLD_LIMIT, 0)
        still, last = time.time(), 999.0
        while time.time() - t0 < 5 and time.time() - still < 0.3:
            arm.wait(0.02)
            p = arm.hand()[0]
            log.append((time.time() - t0, p))
            if abs(p - last) > 0.5:
                last, still = p, time.time()
        return next(t for t, p in log if p <= log[-1][1] + 2), time.time() - t0
    def grips(self):
        """쥐고 있나. 빈손은 0.5 / 36쯤, 도는 큐브는 1.2 / 64까지 낮게 나온 적이 있다"""
        pos, load = feel(self.arm)
        ok = pos >= 0.9 or load >= 50
        print(f"  손: 벌림 {pos}, 힘 {load} -> {'잡고 있음' if ok else '빈손'}")
        return ok
    def strike(self, p, chase=None, ask=False):
        """비켜선 자리에서 시작: 큐브 위 -> 내려가기 -> 닫기 -> 들기. chase가 있으면 큐브가 올 때에 맞춘다"""
        from arm import Halt
        arm, k = self.arm, self.took
        touch_in = k["touch"] - self.early if chase else 0
        if chase:
            while chase.eta() > k["over"] + k["down"] + SPARE + touch_in:
                arm.wait(0.01)
                if time.time() - chase.last > 6:
                    raise Halt("큐브가 6초 넘게 안 보였습니다")
            chase.goal = True
        t0 = time.time()
        arm.go(p["over"], 1.2, p["far"], tag="over")
        t1 = time.time()
        if ask:
            arm.key.__exit__()
            try:
                if input("  손이 큐브 바로 위에 있고, 손가락이 큐브의 안쪽과 바깥쪽(중심 쪽, 테두리 쪽)에 있나요? 엔터 = 내려가기, n = 취소 > ").strip().lower() == "n":
                    return None
            finally:
                arm.key.__enter__()
        t2 = time.time()
        arm.go(p["grab"], 0.9, p["over"], tag="grab")
        t3 = time.time()
        late = 0.0
        if chase:
            while chase.eta() > touch_in and time.time() - t3 < 5:
                arm.wait(0.005)
            late, chase.closing = touch_in - chase.eta(), True
        t4 = time.time()
        touch, total = self.shut()
        out = {"over": t1 - t0, "down": t3 - t2, "wait": t4 - t3, "touch": touch, "close": total, "late": late, "at": t4 + touch}
        arm.go(p["over"], 0.9, p["over"], tag="lift")
        out["held"] = self.grips()
        return out
    def home(self, p, held):
        """들고 있으면 보여 준 뒤 그 자리에 도로 놓고, 아니면 손을 펴고 돌아간다"""
        from arm import OPEN
        arm = self.arm
        if held:
            arm.go(p["show"], 1.0, p["high"], fix=False)
            held = self.grips()
            if self.face:
                self.face.send("ok" if held else "no")
            arm.wait(1.0)
            arm.go(p["high"], 1.0, p["high"], fix=False)
            arm.go(p["over"], 1.0, p["high"], tag="lift")
            arm.go(p["put"], 0.7, p["over"], tag="put")
        elif self.face:
            self.face.send("no")
        arm.grip(OPEN, 400, 0.6)
        arm.go(p["over"], 0.9, p["over"], fix=False)
        arm.go(p["high"], 1.2, p["high"], fix=False)
        arm.go(arm.m["common"]["rest"], 1.2, None, fix=False)
        return held
    def ready(self, p):
        """대기 자세 -> 비켜선 자리. 걸린 시간을 돌려준다"""
        from arm import OPEN
        t0 = time.time()
        self.arm.grip(OPEN, 400, 0)
        self.arm.go(p["far"], 1.2, None, fix=False)
        self.arm.go(p["side"], 1.0, p["far"], tag="side")
        return time.time() - t0
    # ---- 1단계: 멈춘 큐브 ----
    def practice(self):
        """멈춘 큐브를 같은 손 모양으로 한 번 집는다. 손의 자리와 걸리는 시간을 확인한다"""
        self.cam.draw = Place(self.cam, self.m, self.hull)
        while True:
            input("\n[1] 멈춘 큐브 연습. 화면의 흰 선 안, 라임색 두 동그라미 사이에 큐브를 놓아 주세요.\n    큐브의 한 면이 원판 가운데를 똑바로 보게 놓고, 손을 뺀 뒤 엔터 > ")
            s = self.seen()
            if not s:
                print("  큐브가 안 보여요. 손을 빼고 다시 엔터. 계속 안 보이면 화면을 찍어 보내 주세요")
                continue
            xy, a, r, skew = s
            print(f"  찾음: 로봇 좌표 ({xy[0]:.0f}, {xy[1]:.0f}) mm, 중심에서 {r / 10:.1f}cm, 비스듬한 정도 {skew:+.0f}도")
            if cv2.pointPolygonTest(self.hull, (float(xy[0]), float(xy[1])), True) < 0 or not NEAR <= r <= FAR:
                print("  흰 선 안, 두 동그라미 사이로 옮겨 주세요")
                continue
            if abs(skew) > SKEW:
                print("  너무 비스듬해요. 한 면이 원판 가운데를 똑바로 보게 돌려 주세요")
                continue
            p = self.hand(xy, a, skew, self.sign)
            if not p:
                print("  거기는 손이 안 닿아요. 조금 옮겨 주세요")
                continue
            break
        self.arm.ready()
        def job():
            print("  움직입니다. 멈추려면 아무 키나 누르세요", flush=True)
            pre = self.ready(p)
            out = self.strike(p, ask=True)
            if out is None:
                self.home(p, False)
                return "no"
            out["pre"] = pre
            held = self.home(p, out["held"])
            self.took = out if held else None
            return "ok" if held else "miss"
        r = self.guard(job)
        if r == "ok":
            self.arm.check()
            print("  -> 멈춘 큐브 집기 성공. 큐브는 그 자리에 두세요")
        elif r == "miss":
            print("  -> 멈춘 큐브를 놓쳤습니다. 도는 큐브로 넘어가지 않습니다. 이 화면을 보내 주세요")
        return r
    def guard(self, job):
        """움직이는 일을 멈춤 키와 함께 한다. 멈추면 원판부터 세운다"""
        from arm import Halt
        try:
            with self.arm.key:
                return job()
        except serial.SerialException:
            self.disc.off()
            self.arm.halted("원판 연결이 끊겼습니다")
        except ConnectionError as e:
            if self.disc:
                self.disc.off()
            print(f"\n팔 통신이 끊겼습니다: {str(e)[:150]}\n팔을 받치고 전원 스위치를 끄세요.")
            return "error"
        except (Halt, KeyboardInterrupt) as e:
            if self.disc:
                self.disc.off()
            self.arm.halted(str(e) or "Ctrl+C")
        return "stop"
    # ---- 2단계: 배우기 ----
    def learn(self):
        """한 바퀴를 보고 원판 중심, 구간별 속도, 큐브가 비스듬한 정도를 잰다"""
        from arm import Halt
        arm, cam, lap = self.arm, self.cam, 60 / abs(self.rpm)
        rec = []
        cam.look_at(self.m)
        cam.draw, cam.note = (lambda img, t, s: s and rec.append((t, *s[:3]))), "learning"
        def way():
            """요즘 2초 동안 돈 방향과 각도"""
            v = np.array(rec[-60:])
            d = to_mm(v[:, 1:3], self.m) - self.m["c"]
            a = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
            return a[-1] - a[0]
        self.disc.ask(f"{self.rpm:g}")
        arm.wait(5)
        if len(rec) < 60:
            raise Halt("큐브가 잘 안 보입니다. 화면을 찍어 보내 주세요")
        if way() < 0:                                   # 카메라가 있는 왼쪽에서 큐브가 다가와야 끝까지 보인다
            print("  큐브가 카메라 쪽에서 다가오게, 반대로 돌립니다")
            self.rpm = -self.rpm
            self.disc.ask(f"{self.rpm:g}")
            arm.wait(5)
        self.sign = 1 if way() > 0 else -1
        rec.clear()
        t0 = said = time.time()
        print(f"  배우기: 한 바퀴를 봅니다 (약 {lap * 1.1:.0f}초). 팔은 가만히 있습니다", flush=True)
        arm.wait(3)
        while True:
            v = np.array(rec)
            if len(v) < 6 * (time.time() - t0):
                raise Halt(f"큐브가 자주 안 보였습니다 (1초에 {len(v) / (time.time() - t0):.1f}번). 화면을 찍어 보내 주세요")
            d = to_mm(v[:, 1:3], self.m) - self.m["c"]
            gone = abs(np.unwrap(np.arctan2(d[:, 1], d[:, 0]))[[0, -1]] @ (-1, 1))
            if gone > 2 * np.pi * 1.04:
                break
            if time.time() - said > 15:
                said = time.time()
                print(f"    {np.degrees(gone):.0f}도 / 375도 ({said - t0:.0f}초, 큐브를 1초에 {len(v) / (said - t0):.0f}번 봄)", flush=True)
            if time.time() - t0 > lap * 2.2:
                raise Halt("한 바퀴를 다 못 돌았습니다. 바퀴가 헛도는지 봐 주세요")
            arm.wait(0.5)
        e = self.e
        self.m = m = learn_circle(v[:, 1:3], self.H, np.array(e["uv"], float), np.array(e["xy"], float))
        xy = to_mm(v[:, 1:3], m)
        self.pc = pc = Pace(pace(v[:, 0], xy, m["c"]))
        if pc.slow < 12:                                # 속도가 고르면 큐브를 어디로 옮겨도 그대로 쓸 수 있다
            pc.w[:] = pc.fast = float(np.median(pc.w))
        ang = np.degrees(np.arctan2(*(xy - m["c"]).T[::-1]))
        off = np.radians([wrap(edge(self.H, *q[1:4]) - b) for q, b in zip(v[::5], ang[::5])]) * 4
        self.skew = float(np.degrees(np.arctan2(np.sin(off).mean(), np.cos(off).mean())) / 4)
        print(f"  큐브는 중심에서 {m['r'] / 10:.1f}cm, 원판 속도 {pc.fast * 60 / (2 * np.pi):.2f}rpm, 느린 구간 " + (f"약 {pc.slow}도" if pc.slow >= 12 else "없음") + f", 비스듬한 정도 {self.skew:+.0f}도")
        with open(DISC, "w") as f:
            json.dump({"time": datetime.now().isoformat(timespec="seconds"), "rpm": self.rpm, "real_rpm": pc.fast * 60 / (2 * np.pi), "slow_deg": pc.slow, "ok": True, "by": "catch", "push": self.push, "twist": self.twist, "early": self.early,
                       **{k: np.asarray(q).tolist() for k, q in m.items()}}, f, indent=1)
    def choose(self):
        """집을 자리: 로봇 앞에서, 큐브가 다가오는 동안 속도가 가장 고른 곳. (방향, 자세)"""
        best, c, no = None, self.m["c"], []
        home = np.arctan2(-c[1], 38.8 - c[0])
        for d in range(-30, 31, 5):
            a = home + np.radians(d)
            xy = c + (self.m["r"] + self.push) * np.array([np.cos(a), np.sin(a)])
            if cv2.pointPolygonTest(self.hull, (float(xy[0]), float(xy[1])), True) < 4:
                no.append(f"{d}도: 흰 선 밖")
                continue
            p = self.hand(xy, a, self.skew + self.twist, self.sign)
            if not p:
                no.append(f"{d}도: 손이 안 닿음 ({xy[0]:.0f}, {xy[1]:.0f})")
                continue
            w = np.abs(self.pc.at(a - self.sign * np.linspace(0, self.pc.fast * 8, 20)))
            score = np.ptp(w) / w.mean() + 0.004 * abs(d)
            if best is None or score < best[0]:
                best = (score, a, p)
        if not best:
            print("  [까닭]", ", ".join(no))
        return best[1:] if best else None
    # ---- 3단계: 도는 큐브 ----
    def attempt(self):
        """도는 큐브 한 번. (결과, 기록)"""
        from arm import Halt
        arm, cam, k, info = self.arm, self.cam, self.took, {}
        cam.note = ""
        if self.face:
            self.face.send("find")
        def job():
            if self.pc is None:
                self.learn()
            else:                                       # 원판은 이미 안다. 큐브가 어디에 어떻게 놓였는지만 본다
                s = self.seen()
                if not s or not NEAR <= s[2] <= FAR:
                    info["say"] = f"큐브가 중심에서 {s[2] / 10:.1f}cm예요. 라임색 두 동그라미 사이로 옮겨 주세요" if s else "큐브가 안 보여요. 손을 빼고 다시 해 주세요"
                    return "again"
                self.m["r"], self.skew = s[2], s[3]
                print(f"  큐브는 중심에서 {s[2] / 10:.1f}cm, 비스듬한 정도 {s[3]:+.0f}도. 배우기는 건너뜁니다", flush=True)
            if abs(self.skew) > SKEW:
                self.disc.ask("0")
                self.moved()
                info["say"] = "큐브가 너무 비스듬해요. 한 면이 원판 가운데를 똑바로 보게 돌려 주세요"
                return "again"
            got = self.choose()
            if not got:
                self.disc.ask("0")
                self.moved()
                info["say"] = "집을 만한 자리가 없어요. 큐브를 두 동그라미 가운데쯤에 놓아 주세요"
                return "again"
            spot, p = got
            w = self.pc.fast
            span = 2.0 if abs(self.rpm) < 1.5 else 1.0
            self.chase = ch = cam.draw = Chase(cam, self.m, self.pc, spot, self.sign, span)
            lead = (k["pre"] + k["over"] + k["down"] + SPARE + k["touch"] + 4) * w          # 이만큼 앞에 있을 때 팔이 나선다
            fast = 2.0 * np.sign(self.rpm)
            self.disc.ask(f"{self.rpm:g}")
            arm.wait(abs(self.rpm) + 0.3)               # 속도가 붙을 때까지
            ch.forget()
            def left():
                t0 = time.time()
                while ch.left() is None:
                    arm.wait(0.05)
                    if time.time() - t0 > 12:
                        raise Halt("큐브가 안 보입니다. 화면을 찍어 보내 주세요")
                return ch.left()
            def wait_for(ok):
                """큐브가 알맞은 자리에 올 때까지. 두 바퀴가 지나도 안 되면 멈춘다"""
                t0 = said = time.time()
                while not ok():
                    arm.wait(0.02)
                    if time.time() - said > 10:
                        said = time.time()
                        print(f"    집을 자리까지 {np.degrees(left()):.0f}도 남음", flush=True)
                    if time.time() - t0 > 120 / abs(self.rpm):
                        raise Halt("큐브가 알맞은 자리에 안 옵니다. 이 화면을 보내 주세요")
            far = left()
            if ch.fit[2] * self.sign < 0:
                self.pc = None
                raise Halt("원판이 배운 것과 반대로 돕니다. 다음 번에 다시 배웁니다")
            slow_at = lead + (span + 2.5) * w + np.radians(12)
            if abs(self.rpm) < 1.5 and not lead < far < slow_at + np.radians(25):
                print("  큐브를 다가오는 쪽까지 2rpm으로 옮깁니다", flush=True)
                ch.forget()
                ch.span = 0.6
                self.disc.ask(f"{fast:g}")
                arm.wait(1.5)
                wait_for(lambda: slow_at < left() < slow_at + np.radians(25))
                self.disc.ask(f"{self.rpm:g}")
                arm.wait(2.0)
                ch.forget()
                ch.span = span
            wait_for(lambda: lead - np.radians(20) < left() <= lead)
            print("  팔이 비켜선 자리로 갑니다", flush=True)
            self.ready(p)
            out = self.strike(p, ch)
            self.disc.off()                             # 다음 번을 위해, 집은 뒤 원판이 얼마나 더 돌았는지 센다
            info.update(out, spot=spot, r=self.m["r"], turned=(time.time() - out["at"]) * w)
            held = self.home(p, out["held"])
            k.update(over=out["over"], down=out["down"])     # 방금 걸린 시간으로 다음 번을 맞춘다
            return "ok" if held else "miss"
        r = self.guard(job)
        self.disc.off()
        return r, info
    def keep(self):
        try:
            with open(DISC) as f:
                d = json.load(f)
            d.update(push=self.push, twist=self.twist, early=self.early)
            with open(DISC, "w") as f:
                json.dump(d, f, indent=1)
        except (OSError, ValueError):
            pass
    def moved(self):
        """큐브를 옮겼거나 밀렸을 때: 느린 구간이 있는 원판이면 다시 배운다"""
        if self.pc is not None and self.pc.slow >= 12:
            self.pc = None
    def after(self, r, info):
        """놓아 둔 큐브로 오차를 재고, 다음 번에 쓸 속도표를 맞춘다"""
        self.cam.look_at(self.m)
        self.cam.draw = Guide(self.cam, self.m)
        err = None
        s = self.seen() if r == "ok" else None
        if s:
            self.push = float(np.clip(self.push - 0.5 * (s[2] - info["r"]), -6, 6))           # 놓을 때마다 한쪽으로 밀리지 않게
            self.twist = float(np.clip(self.twist - 0.5 * wrap(s[3] - self.skew), -10, 10))
            err = float(np.angle(np.exp(1j * (s[1] - info["spot"]))) * self.sign * info["r"])      # + = 큐브가 지나간 뒤에 닫음
            self.early = float(np.clip(self.early - 0.4 * err / (info["r"] * self.pc.fast), -0.3, 0.9))      # 다음에는 그만큼 늦게 / 일찍
            self.keep()
        if r == "ok" and s and abs(s[2] - info["r"]) < 8:
            if self.pc.slow >= 12:
                self.pc.w = self.pc.at(self.pc.a + self.sign * info["turned"])
        else:
            self.moved()
        return err
    def write(self, r, info, err, why, film):
        new = not os.path.exists(LOG)
        g = lambda k: round(float(info[k]), 2) if k in info else ""
        with open(LOG, "a", newline="") as f:
            c = csv.writer(f)
            if new:
                c.writerow(["time", "rpm", "r_mm", "down_s", "wait_s", "touch_s", "close_s", "late_s", "error_mm", "robot", "user", "why", "film"])
            c.writerow([datetime.now().isoformat(timespec="seconds"), self.rpm, g("r"), g("down"), g("wait"), g("touch"), g("close"), g("late"),
                        "" if err is None else round(err, 1), r, int(why == ""), why, os.path.basename(film)])

class Guide:
    """큐브를 놓아도 되는 곳을 화면에 그리고, 지금 큐브가 중심에서 몇 cm인지 보여 준다"""
    def __init__(self, cam, m):
        self.cam, self.m = cam, m
        a = np.linspace(0, 2 * np.pi, 90)
        self.rings = [to_px(m["c"] + r * np.c_[np.cos(a), np.sin(a)], m).astype(np.int32).reshape(-1, 1, 2) for r in (NEAR, FAR)]
        self.mid = tuple(int(v) for v in to_px(m["c"], m)[0])
    def __call__(self, img, t, s):
        for ring in self.rings:
            cv2.polylines(img, [ring], True, LIME, 2, cv2.LINE_AA)
        cv2.drawMarker(img, self.mid, WHITE, cv2.MARKER_CROSS, 30, 3)
        r = float(np.linalg.norm(to_mm(s[:2], self.m)[0] - self.m["c"])) if s else None
        self.cam.note = f"{r / 10:.1f} cm " + ("OK" if NEAR <= r <= FAR else "-> between circles") if s else "no cube"

class Place(Guide):
    """큐브를 놓을 곳: 두 동그라미와 흰 선"""
    def __init__(self, cam, m, hull):
        super().__init__(cam, m)
        self.area = to_px(hull, m).astype(np.int32).reshape(-1, 1, 2)
    def __call__(self, img, t, s):
        super().__call__(img, t, s)
        cv2.polylines(img, [self.area], True, WHITE, 3, cv2.LINE_AA)

def turn(rpm=1.0, most=75):
    """큐브를 올려 두고 두 방향으로 돌리며, 구간마다 진짜 속도가 명령의 몇 %인지 잰다. 팔은 안 쓴다"""
    from spin import Keys, Stop
    with open(EYE) as f:
        e = json.load(f)
    H, c = np.array(e["H"]), np.array([248.0, 25.0])
    m = {"h": (H @ np.array([[640, 0, 640], [0, 640, 360], [0, 0, 1.0]])), "k": 0.0, "c": c, "r": 70.0}
    m["h"] = (m["h"] / m["h"][2, 2]).ravel()[:8]
    disc = cam = None
    try:
        disc = Disc()
        cam = Watch(e["focus"])
        cam.look_at(m)
        cam.draw = Guide(cam, m)
        print("화면: http://localhost:8000  팔은 접혀 있어야 합니다")
        input("큐브를 두 동그라미 사이에 놓고 손을 뺀 뒤 엔터 (도는 동안 아무 키 = 멈춤) > ")
        for v, name in ((rpm, "앞으로 (+)"), (-rpm, "반대로 (-)")):
            print(f"\n[{name}] {rpm:g}rpm으로 돌립니다", flush=True)
            with Keys() as key:
                print("  보드:", disc.ask(f"{v:g}"))
                key.wait(2)
                cam.trail.clear()
                t0 = time.time()
                for i in range(1, most // 15 + 1):
                    key.wait(15)
                    d = to_mm(np.array(cam.trail)[:, 1:], m) - c if len(cam.trail) > 5 else np.zeros((2, 2))
                    a = np.degrees(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))
                    print(f"  {i * 15}초: {abs(a[-1] - a[0]):.0f}도 돌았음 (제대로면 {rpm * 6 * (time.time() - t0):.0f}도), 1초에 {len(d) / (time.time() - t0):.0f}번 봄", flush=True)
            disc.ask("0")
            r = np.array(cam.trail)
            d = to_mm(r[:, 1:], m) - c
            a = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
            line = []
            for k in range(0, 360, 30):                 # 큐브가 그 방향에 있을 때의 속도
                i = (np.degrees(a) % 360 // 30 * 30) == k
                j = np.flatnonzero(i[1:] & i[:-1] & (np.diff(r[:, 0]) < 0.5))
                sec = (r[j + 1, 0] - r[j, 0]).sum()
                line.append(f"{k}도 " + (f"{abs((a[j + 1] - a[j]).sum()) / sec / (rpm * np.pi / 30) * 100:.0f}%" if sec > 0.5 else "못 봄"))
            print("  구간별 속도:", ", ".join(line))
            time.sleep(2)
        print("\n이 화면을 그대로 붙여 주세요")
    except Stop as x:
        print("\n멈춤:", x)
    finally:
        if disc:
            disc.off()
        if cam:
            cam.close()

def main(rpm):
    if not os.path.exists(EYE):
        raise SystemExit("눈 맞추기 기록이 없습니다. python eye.py calib 큐브 가 먼저입니다")
    from arm import Arm
    from face import Face
    c = Catch(rpm or 0.5)
    print(f"눈 맞추기: {c.e['time'][:16].replace('T', ' ')}, 오차 평균 {np.mean(c.e['err']):.1f}mm, 최대 {max(c.e['err']):.1f}mm")
    n = good = 0
    if rpm and os.path.exists(LOG):
        with open(LOG) as f:
            old = [q for q in csv.DictReader(f) if q["time"][:10] == f"{datetime.now():%Y-%m-%d}" and abs(abs(float(q["rpm"])) - abs(rpm)) < 0.01]
        n, good = len(old), sum(q["user"] == "1" for q in old)
        if n:
            print(f"오늘 {n}번 중 {good}번 성공한 것에 이어서 셉니다")
    if rpm and c.pc is not None:
        print("원판 속도는 전에 배운 것을 씁니다")
    try:
        if rpm:
            c.disc = Disc()
            print("원판 연결됨")
        c.arm = Arm()
        print("팔 연결됨")
        c.face = Face()
        print("얼굴", "연결됨" if c.face.send("idle") else "연결 안 됨 (없어도 계속합니다)")
        c.cam = Watch(c.e["focus"])
        c.cam.look_at(c.m)
        print("카메라 켜짐. 화면: http://localhost:8000")
        while True:
            r = c.practice()
            if r == "error" or r == "miss":
                return
            if r == "ok" or input("  다시 해 볼까요? 엔터 = 네, q = 끝 > ").strip().lower() == "q":
                break
        if not rpm or r != "ok":
            return
        c.cam.draw = Guide(c.cam, c.m)
        while True:
            if input(f"\n[2] 도는 큐브 {n + 1}번째 ({rpm:g}rpm). 손을 빼고 엔터 = 시작, q = 끝 > ").strip().lower() == "q":
                break
            c.arm.ready()
            r, info = c.attempt()
            if r == "error":
                break
            if r == "again":
                print(" ", info["say"])
                continue
            if r == "stop":
                c.moved()
                c.cam.look_at(c.m)
                c.cam.draw = Guide(c.cam, c.m)
                continue
            err = c.after(r, info)
            film = c.chase.save(f"{datetime.now():%m%d_%H%M%S}_{r}")
            print(f"  로봇 판단: {'잡음' if r == 'ok' else '놓침'} / 내려가기 {info['down']:.1f}초, 기다림 {info['wait']:.1f}초, 닫기 {info['close']:.1f}초"
                  + (f" / 큐브가 손 가운데에서 {abs(err):.1f}mm {'늦게' if err > 0 else '일찍'} 잡힘" if err is not None else ""))
            tell, yes = "(1 내려가다 침 / 2 닫다가 밀어냄 / 3 빈손 / 4 기타)", "" if r == "ok" else "y"
            while True:                                 # 놓쳤을 때는 그냥 엔터로 넘어가지 않는다
                a = input(f"  눈으로 본 결과는? 성공 = {'엔터' if r == 'ok' else 'y'}, 실패면 까닭 번호 {tell} > ").strip().lower()
                if a == yes or a in WHY:
                    break
            why = "" if a == yes else WHY[a]
            n, good = n + 1, good + (why == "")
            c.write(r, info, err, why, film)
            c.rows.append((r, why, err))
            print(f"  {n}번 중 {good}번 성공" + (f". 영상: {film}" if film else ""))
            if r != "ok":
                print("  큐브를 두 동그라미 사이에 다시 놓아 주세요. 한 면이 원판 가운데를 보게요")
    except KeyboardInterrupt:
        print("\n멈춤: Ctrl+C")
    except ConnectionError as e:
        print(f"\n연결 문제: {str(e)[:150]}")
    finally:
        if c.disc:
            c.disc.off()
        if c.cam:
            c.cam.close()
        if c.rows:
            print(f"\n오늘의 도는 큐브: {n}번 중 {good}번 성공 ({rpm:g}rpm)")
            for i, (r, why, err) in enumerate(c.rows, n - len(c.rows)):
                print(f"  {i + 1}번째: {'성공' if not why else '실패, ' + why}" + (f", 오차 {err:+.1f}mm" if err is not None else ""))
        if c.arm:
            c.arm.end()
        if c.disc:
            print("원판을 멈췄습니다. 다 썼으면 원판 상자 스위치를 OFF로 하세요")

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    if a[0] == "practice":
        main(0)
    elif a[0] == "turn":
        turn()
    else:
        try:
            v = float(a[0])
        except ValueError:
            raise SystemExit("속도는 숫자로 적어 주세요. 예) python catch.py 0.5")
        if not 0.3 <= abs(v) <= 2:
            raise SystemExit("속도는 0.3 ~ 2 사이로 해 주세요")
        main(v)
