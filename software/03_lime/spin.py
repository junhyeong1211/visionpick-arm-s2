"""도는 큐브 집기 예행: 큐브를 아무 데나 놓으면 한 바퀴 보고 배운 뒤, 팔 없이 집는 연습을 한다
  python spin.py 큐브 2        2rpm으로. 그 자리가 어려우면 스스로 속도를 낮춘다
켜는 순서: 12V 꽂기 -> 상자 스위치 ON -> 원판 USB -> 이 프로그램
화면은 브라우저 http://localhost:8000    도는 동안 아무 키 = 원판 멈춤
"""
import csv, glob, json, os, select, sys, termios, threading, time, tty
from collections import deque
from datetime import datetime
import cv2
import numpy as np
import serial
from eye import Camera, warp, DATA, EYE

DISC, LOG, PRACTICE = f"{DATA}/disc.json", f"{DATA}/spin_log.csv", f"{DATA}/practice.csv"
AHEAD = 2.0                                             # 몇 초 뒤를 맞힐지 (팔이 내려가는 데 쓸 시간)
NEAR, FAR = 45, 90                                      # 큐브를 놓아도 되는 곳: 원판 중심에서 mm
PASS = 5.0                                              # 이만큼(mm) 안쪽이면 집을 수 있다고 본다
LIME, WHITE, BLUE, RED = (61, 255, 198), (255, 255, 255), (255, 90, 0), (60, 60, 255)

class Stop(Exception):
    pass

class Keys:
    """도는 동안 아무 키나 누르면 Stop"""
    def __enter__(self):
        self.old = termios.tcgetattr(sys.stdin) if sys.stdin.isatty() else None
        if self.old:
            tty.setcbreak(sys.stdin)
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
        return self
    def __exit__(self, *a):
        if self.old:
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self.old)
    def wait(self, sec):
        end = time.time() + sec
        while time.time() < end:
            if self.old and select.select([sys.stdin], [], [], 0.05)[0]:
                raise Stop("키를 눌러 멈췄습니다")
            time.sleep(0.01)

class Disc:
    """원판 모터 (ESP32). 숫자 = rpm, s = 바로 멈춤"""
    def __init__(self):
        ports = sorted(glob.glob("/dev/serial/by-id/*CP210*") + glob.glob("/dev/serial/by-id/*Silicon_Labs*"))
        if not ports:
            raise SystemExit("원판 보드를 못 찾았습니다. 상자의 USB를 이 컴퓨터에 꽂았는지 보세요 (충전 전용 케이블은 안 됩니다)")
        try:
            self.s = serial.Serial()
            self.s.port, self.s.baudrate, self.s.timeout, self.s.write_timeout = ports[0], 115200, 0.5, 1
            self.s.dtr = self.s.rts = False
            self.s.exclusive = True                     # 다른 창이 쓰고 있으면 바로 알려 준다
            self.s.open()
        except PermissionError:
            raise SystemExit("USB 권한이 없습니다. sudo usermod -aG dialout $USER 를 치고 컴퓨터를 다시 켜세요")
        except serial.SerialException as e:
            raise SystemExit(f"원판 보드를 못 열었습니다. 다른 터미널 창에서 쓰고 있으면 끄세요 (pkill -f spin.py): {e}")
        for _ in range(4):
            time.sleep(1.2)                             # 보드가 다시 켜지는 시간
            if "속도" in self.ask("?"):
                return
        raise SystemExit("원판 보드가 대답하지 않습니다. 원판 USB를 뺐다가 5초 뒤에 꽂고 다시 해 보세요")
    def ask(self, text):
        self.s.reset_input_buffer()
        self.s.write((text + "\n").encode())
        return self.s.readline().decode("utf-8", "ignore").strip()
    def off(self):
        for _ in range(2):
            try:
                self.s.write(b"\ns\n")
                self.s.flush()
            except (serial.SerialException, OSError):
                print("[주의] 원판에 멈춤을 못 보냈습니다. 상자의 스위치를 OFF로 하세요")
                return

# ---------------- 큐브 찾기 ----------------
TABLE = np.log(np.arange(256, dtype=np.float32) + 12)

def spot_cube(img, mask, size):
    """원판 색과 견줘 라임색인 네모를 찾는다. 밝기가 아니라 색의 비율만 봐서 그림자와 조명에 덜 흔들린다
    mask = 원판에서 볼 곳, size = 큐브가 차지할 넓이(px). (화면 x, y, 각도, 지름, 테두리) 또는 None"""
    x0, y0, w, h = cv2.boundingRect(mask)
    on = mask[y0:y0 + h, x0:x0 + w] > 0
    b, g, r = (cv2.LUT(c, TABLE) for c in cv2.split(cv2.GaussianBlur(img[y0:y0 + h, x0:x0 + w], (5, 5), 0)))
    gr, gb = g - r, g - b
    few = on[::4, ::4]
    s = (gr - np.median(gr[::4, ::4][few])) * 0.5 + gb - np.median(gb[::4, ::4][few])
    v = s[::4, ::4][few]
    top, noise = np.percentile(v, 99.3), np.median(np.abs(v)) * 1.48
    if top < 0.12:
        return None
    cut = top / 2
    for _ in range(2):                                  # 원판과 큐브의 한가운데 값에서 자른다
        lime = s[on & (s > cut * 0.8)]
        if len(lime) < 50:
            return None
        cut = float(np.median(lime)) / 2
    if cut < max(0.06, 4 * noise):
        return None
    m = ((s > cut) & on).astype(np.uint8)
    m = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    best, score = None, 0
    for c in cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        a = cv2.contourArea(c)
        (x, y), (p, q), deg = cv2.minAreaRect(c)
        if 0.45 < a / size < 2.8 and min(p, q) > 0.55 * max(p, q) and a > 0.62 * p * q and a > score:
            best, score = (x + x0, y + y0, deg, (p + q) / 2, c + [x0, y0]), a
    return best

class Watch(Camera):
    """본 시각을 함께 기록하는 카메라"""
    def __init__(self, focus):
        self.trail, self.draw, self.mask, self.size = deque(maxlen=9000), None, None, 0
        super().__init__(focus)
    def look_at(self, m):
        """원판 중심에서 125mm 안쪽만 본다"""
        a = np.linspace(0, 2 * np.pi, 90)
        ring = to_px(m["c"] + 125 * np.c_[np.cos(a), np.sin(a)], m).astype(np.int32).reshape(-1, 1, 2)
        mask = np.zeros((720, 1280), np.uint8)
        cv2.fillPoly(mask, [ring], 1)
        self.size, self.mask = cv2.contourArea(ring) / (np.pi * 125**2) * 1350, mask       # 윗면과 옆면 조금
    def loop(self):
        while self.alive:
            ok, img = self.cap.read()
            t = time.time()
            if not ok:
                self.seen = None
                time.sleep(0.05)
                continue
            self.raw = img.copy()
            s = spot_cube(img, self.mask, self.size) if self.mask is not None else None
            self.seen, self.count = s, self.count + 1
            if s:
                self.trail.append((t, s[0], s[1]))
                cv2.drawContours(img, [s[4]], 0, BLUE, 3)
            if self.draw:
                self.draw(img, t, s)
            cv2.putText(img, self.note, (30, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.4, LIME, 3, cv2.LINE_AA)
            self.jpg = cv2.imencode(".jpg", img)[1].tobytes()

# ---------------- 계산 ----------------
def norm(uv, k):
    """화면 좌표를 -1 ~ 1로 바꾸고 렌즈 휨(k)을 편다"""
    p = (np.atleast_2d(uv) - (640, 360)) / 640
    return p * (1 + k * (p**2).sum(1, keepdims=True))

def to_mm(uv, m):
    return warp(np.r_[m["h"], 1].reshape(3, 3), norm(uv, m["k"]))

def to_px(xy, m):
    p = q = warp(np.linalg.inv(np.r_[m["h"], 1].reshape(3, 3)), xy)
    for _ in range(8):
        p = q / (1 + m["k"] * (p**2).sum(1, keepdims=True))
    return p * 640 + (640, 360)

def unpack(v):
    return {"h": v[:8], "k": v[8], "c": v[9:11], "r": v[11]}

def learn_circle(uv, H, cal_uv, cal_xy):
    """한 바퀴의 기록 -> 원판 중심과 더 정확한 화면->로봇 변환. 속도가 고르지 않아도 되게 동그라미 모양만 본다"""
    S = np.diag([640, 640, 1.0]); S[:2, 2] = 640, 360
    h = np.asarray(H) @ S
    xy = warp(H, uv)
    s = np.linalg.lstsq(np.c_[2 * xy, np.ones(len(xy))], (xy**2).sum(1), rcond=None)[0]        # 동그라미 어림
    v = np.r_[(h / h[2, 2]).ravel()[:8], 0.0, s[:2], np.sqrt(s[2] + s[:2] @ s[:2])]
    size = np.r_[np.maximum(np.abs(v[:8]) * 1e-3, 1e-5), 1e-3, 0.1, 0.1, 0.1]
    keep, wc = np.ones(len(uv), bool), np.sqrt(len(uv) / len(cal_uv)) * 0.6
    off = lambda m, p: np.linalg.norm(to_mm(p, m) - m["c"], axis=1) - m["r"]
    def miss(v):
        m = unpack(v)
        return np.r_[off(m, uv[keep]), ((to_mm(cal_uv, m) - cal_xy) * wc).ravel(), m["k"] * 20 * np.sqrt(len(uv))]
    for turn in range(3):
        lam, e = 1e-3, miss(v)
        for _ in range(25):
            J = np.array([miss(v + d) - e for d in np.diag(size)]).T
            JJ, g = J.T @ J, J.T @ e
            step = np.linalg.solve(JJ + lam * np.diag(np.diag(JJ) + 1e-9), -g) * size
            e2 = miss(v + step)
            if e2 @ e2 < e @ e:
                done = e @ e - e2 @ e2 < 1e-6 * (e @ e)
                v, e, lam = v + step, e2, lam / 5
                if done:
                    break
            else:
                lam *= 8
                if lam > 1e8:
                    break
        m = unpack(v)
        d = np.abs(off(m, uv))
        keep = d < max(3 * np.median(d), 1.5)           # 튀는 점은 빼고 다시
    m["err"] = float(np.sqrt((d[keep]**2).mean()))
    m["cal"] = float(np.linalg.norm(to_mm(cal_uv, m) - cal_xy, axis=1).max())
    return m

def pace(t, xy, c):
    """기록 -> 0.25초마다 (큐브 각도, 그때 1초 동안의 속도)"""
    a = np.unwrap(np.arctan2(*(xy - c).T[::-1]))
    out = []
    for q in np.arange(t[0] + 0.5, t[-1] - 0.5, 0.25):
        i = np.abs(t - q) <= 0.5
        if i.sum() >= 12:
            w, b = np.polyfit(t[i] - q, a[i], 1)
            out.append((b, w))
    return np.array(out)

class Pace:
    """원판이 어느 구간에서 느려지는지: 큐브 각도 -> 속도. 한 바퀴 보고 배운다"""
    def __init__(self, p):
        self.a = np.radians(np.arange(0, 360, 4))
        d = np.abs(np.angle(np.exp(1j * (self.a[:, None] - p[:, 0]))))
        k = np.exp(-(d / np.radians(4))**2) + 1e-9
        self.w = (k * p[:, 1]).sum(1) / k.sum(1)
        v = np.abs(self.w)
        self.fast = float(np.percentile(v, 70))
        self.slow = 4 * int((v < 0.8 * self.fast).sum())          # 느린 구간의 크기 (도)
    def at(self, a):
        return np.interp(np.asarray(a) % (2 * np.pi), self.a, self.w, period=2 * np.pi)
    def go(self, a, w, sec, step=0.05):
        """각도 a, 요즘 속도 w에서 시작해 sec초 동안 지나갈 각도들"""
        k = np.clip(w / self.at(a - w / 2), 0.6, 1.4)              # 배운 것보다 지금 빠르거나 느린 만큼
        out = [a]
        for _ in range(int(round(sec / step))):
            out.append(out[-1] + k * self.at(out[-1]) * step)
        return np.array(out)

class Guess:
    """큐브를 보면서 2초 뒤 자리를 찍고, 2초가 지나면 채점한다. 두 가지 방법을 함께 연습해 나은 쪽을 쓴다
    방법 0 = 바로 앞 1초의 속도 그대로, 방법 1 = 배운 구간별 속도"""
    def __init__(self, m, pace, hull, t0):
        self.m, self.pace, self.hull, self.t0 = m, pace, hull.astype(np.float32), t0
        self.near, self.wait, self.rows, self.use = deque(maxlen=60), deque(), [], 0
        self.spot, self.commit, self.done = None, None, None       # 집을 각도, 내려가기로 한 순간, 가상 집기 결과
        a = np.linspace(0, 2 * np.pi, 90)
        self.ring = to_px(m["c"] + m["r"] * np.c_[np.cos(a), np.sin(a)], m).astype(np.int32).reshape(-1, 1, 2)
        self.area = to_px(hull, m).astype(np.int32).reshape(-1, 1, 2)
        self.mid = tuple(int(v) for v in to_px(m["c"], m)[0])
    def xy(self, a, r):
        return self.m["c"] + r * np.array([np.cos(a), np.sin(a)])
    def inside(self, p):
        return cv2.pointPolygonTest(self.hull, (float(p[0]), float(p[1])), True)
    def __call__(self, img, t, s):
        m = self.m
        cv2.polylines(img, [self.ring], True, WHITE, 1, cv2.LINE_AA)
        cv2.polylines(img, [self.area], True, WHITE, 2, cv2.LINE_AA)
        cv2.drawMarker(img, self.mid, WHITE, cv2.MARKER_CROSS, 24, 2)
        if self.spot is not None:
            self.hand(img, t)
        if not s:
            return
        here = to_mm(s[:2], m)[0]
        d = here - m["c"]
        a = np.arctan2(d[1], d[0])
        if self.near:                                   # 각도가 -180에서 180으로 튀지 않게 잇는다
            a = self.near[-1][1] + np.angle(np.exp(1j * (a - self.near[-1][1])))
        self.near.append((t, a, np.hypot(*d)))
        while self.wait and self.wait[0][0] <= t:       # 2초 전에 찍은 점과 지금 자리를 비교
            when, two, r, w = self.wait.popleft()
            if t - when < 0.06:
                q = [self.xy(b + w * (t - when), r) for b in two]
                self.rows.append((t - self.t0, *here, *q[self.use], *(float(np.linalg.norm(p - here)) for p in q), a, float(self.inside(here))))
        fresh = np.array([v for v in self.near if t - v[0] < 1.0])
        if len(fresh) < 12 or np.ptp(fresh[:, 0]) < 0.7:
            return
        w, a = np.polyfit(fresh[:, 0] - t, fresh[:, 1], 1)
        r = float(np.median(fresh[:, 2]))
        path = self.pace.go(a, w, 3.0)
        two = (a + w * AHEAD, path[int(AHEAD / 0.05)])
        self.wait.append((t + AHEAD, two, r, w))
        x, y = (int(v) for v in to_px(self.xy(two[self.use], r), m)[0])
        cv2.circle(img, (x, y), 26, LIME, 4, cv2.LINE_AA)
        cv2.drawMarker(img, (x, y), LIME, cv2.MARKER_CROSS, 24, 3)
        cv2.putText(img, f"+{AHEAD:.0f}s", (x + 32, y - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.9, LIME, 3, cv2.LINE_AA)
        if self.spot is not None and self.commit is None and self.done is None:
            if self.use == 0:
                left = (self.spot - a) * np.sign(w) % (2 * np.pi) / max(abs(w), 1e-3)
            else:
                gone = (path - a) * np.sign(w)
                left = np.interp((self.spot - a) * np.sign(w) % (2 * np.pi), gone, np.arange(len(path)) * 0.05, right=9)
            if AHEAD - 0.15 < left <= AHEAD:            # 큐브가 2초 뒤에 온다: 지금 내려가기로 정한다
                self.commit = (t, t + left, self.xy(self.spot, r))
    def hand(self, img, t):
        """가상 손: 정한 순간부터 내려가서, 큐브가 올 시각에 닫는다"""
        p = self.xy(self.spot, self.m["r"]) if self.commit is None else self.commit[2]
        x, y = (int(v) for v in to_px(p, self.m)[0])
        if self.done is not None:
            ok = self.done < PASS
            cv2.circle(img, (x, y), 40, LIME if ok else RED, 8, cv2.LINE_AA)
            return
        gap = 90
        if self.commit:
            t0, t1, _ = self.commit
            gap = int(40 + 50 * np.clip((t1 - t) / (t1 - t0), 0, 1))
            if t >= t1:
                v = np.array([q for q in self.near if abs(q[0] - t1) < 0.4])
                if len(v) >= 6 and np.ptp(v[:, 0]) > 0.15:
                    a = np.polyval(np.polyfit(v[:, 0] - t1, v[:, 1], 1), 0)
                    self.done = float(np.linalg.norm(self.xy(a, np.median(v[:, 2])) - p))
                elif t - t1 > 1:
                    self.commit = None                  # 그 순간 큐브를 못 봤다. 다음 바퀴에 다시
        cv2.circle(img, (x, y), gap, RED if self.commit else WHITE, 4, cv2.LINE_AA)
    def choose(self):
        """예행 기록에서 집을 자리를 고른다: 로봇이 닿는 곳 중 가장 잘 맞힌 곳. (각도, 그 근처의 가장 큰 오차)"""
        R = np.array(self.rows)
        R = R[R[:, 8] > 0]
        self.use = int(np.percentile(R[:, 6], 95) < np.percentile(R[:, 5], 95))
        home = np.arctan2(-self.m["c"][1], 38.8 - self.m["c"][0])          # 로봇 바로 앞
        e, a = R[:, 5 + self.use], home + np.angle(np.exp(1j * (R[:, 7] - home)))
        best = None
        for c in np.arange(a.min(), a.max(), np.radians(3)):
            i = np.abs(a - c) < np.radians(8)
            if i.sum() < 8 or self.inside(self.xy(c, self.m["r"])) < 4:
                continue
            far = abs(np.degrees(np.angle(np.exp(1j * (c - home)))))
            score = max(np.percentile(e[i], 95), 1) + 0.03 * far
            if best is None or score < best[0]:
                best = (score, c, float(np.percentile(e[i], 95)))
        return (best[1], best[2]) if best else (None, 99.0)

class Guide:
    """큐브를 놓아도 되는 곳을 화면에 그리고, 지금 큐브가 중심에서 몇 cm인지 보여 준다"""
    def __init__(self, cam, m):
        self.cam, self.m, self.r = cam, m, None
        a = np.linspace(0, 2 * np.pi, 90)
        self.rings = [to_px(m["c"] + r * np.c_[np.cos(a), np.sin(a)], m).astype(np.int32).reshape(-1, 1, 2) for r in (NEAR, FAR)]
    def __call__(self, img, t, s):
        for ring in self.rings:
            cv2.polylines(img, [ring], True, LIME, 2, cv2.LINE_AA)
        self.r = float(np.linalg.norm(to_mm(s[:2], self.m)[0] - self.m["c"])) if s else None
        self.cam.note = f"{self.r / 10:.1f} cm " + ("OK" if NEAR <= self.r <= FAR else "-> between circles") if s else "no cube"

def practice(e, H, hull, disc, cam, rpm):
    """한 바퀴 배우기 -> 예행 -> 가상 집기. 결과 dict"""
    cam.draw, lap = None, 60 / abs(rpm)
    with Keys() as key:
        print("   ", disc.ask(f"{rpm:g}"))
        key.wait(abs(rpm) + 2)
        cam.trail.clear()
        cam.note = "learning"
        t0 = time.time()
        print(f"  (1) 배우기: 한 바퀴를 봅니다 (약 {lap * 1.1:.0f}초)", flush=True)
        key.wait(lap * 0.9)
        while True:                                     # 느려지는 구간이 있어도 한 바퀴를 다 본다
            rec = np.array(cam.trail)
            if len(rec) < 6 * (time.time() - t0):
                raise Stop("큐브가 자주 안 보였습니다. 화면(http://localhost:8000)을 찍어 보내 주세요")
            d = warp(H, rec[:, 1:]) - (288.8, 0)
            if abs(np.unwrap(np.arctan2(d[:, 1], d[:, 0]))[[0, -1]] @ (-1, 1)) > 2 * np.pi * 1.04:
                break
            if time.time() - t0 > lap * 2.2:
                raise Stop(f"한 바퀴를 다 못 돌았습니다. 원판이 {rpm:g}rpm보다 많이 느려요. 바퀴를 봐 주세요")
            key.wait(0.5)
        m = learn_circle(rec[:, 1:], H, np.array(e["uv"], float), np.array(e["xy"], float))
        pc = Pace(pace(rec[:, 0], to_mm(rec[:, 1:], m), m["c"]))
        m["w"] = float(np.median(pc.w))
        real = pc.fast * 60 / (2 * np.pi)
        print(f"      큐브는 중심에서 {m['r'] / 10:.1f}cm, 원판 속도 {real:.2f}rpm, 느린 구간 " + (f"약 {pc.slow}도" if pc.slow >= 12 else "없음"))
        out = {"model": m, "r": m["r"], "real": real, "slow": pc.slow, "seen": len(rec) / (rec[-1, 0] - rec[0, 0]), "ok": False, "hit": None}
        g = Guess(m, pc, hull, t0)
        cam.note, cam.draw = "practice", g
        print("  (2) 예행: 2초 뒤 자리를 찍고 맞았는지 봅니다", flush=True)
        t1, been, was_in = time.time(), 0, True
        while True:                                     # 로봇 앞을 처음부터 끝까지 한 번 지나갈 때까지
            key.wait(0.2)
            now_in = bool(g.rows) and (g.rows[-1][8] > -3 if was_in else g.rows[-1][8] > 3)       # 테두리에서 왔다 갔다 하지 않게
            if now_in and not was_in:
                been = len(g.rows)
            if not now_in and was_in and been:
                break
            was_in = now_in or not g.rows
            if time.time() - t1 > lap * 3:
                raise Stop("큐브가 로봇이 집는 자리(흰 네모)를 안 지나갔습니다. 화면을 찍어 보내 주세요")
        a, worst = g.choose()
        out.update(rows=list(g.rows), use=g.use, worst=worst)
        if a is None or worst > PASS:
            print(f"      이 속도에서는 오차가 {worst:.1f}mm라 아직 못 집어요" if a is not None else "      집을 만한 자리를 못 찾았습니다")
            return out
        p = g.xy(a, m["r"])
        out.update(x=float(p[0]), y=float(p[1]))
        print(f"      집을 자리: 로봇 좌표 ({p[0]:.0f}, {p[1]:.0f}) mm, 거기서 오차 {worst:.1f}mm")
        print("  (3) 가상 집기: 큐브가 오기 2초 전에 손을 내리고, 도착할 때 닫습니다", flush=True)
        cam.note, g.spot, t1 = "virtual pick", a, time.time()
        while g.done is None:
            key.wait(0.2)
            if time.time() - t1 > lap * 3:
                raise Stop("가상 집기를 할 순간을 못 잡았습니다. 이 화면을 보내 주세요")
        out.update(hit=g.done, ok=g.done < PASS)
        cam.note = f"{'OK' if out['ok'] else 'miss'} {g.done:.1f} mm"
        print(f"      손이 닫힐 때 큐브와 {g.done:.1f}mm 차이 -> " + ("성공" if out["ok"] else "실패"))
        key.wait(2)
    return out

def save(rpm, o):
    now = datetime.now().isoformat(timespec="seconds")
    m = o["model"]
    with open(DISC, "w") as f:
        json.dump({"time": now, "rpm": rpm, "real_rpm": o["real"], "slow_deg": o["slow"], "ok": bool(o["ok"]), **{k: np.asarray(v).tolist() for k, v in m.items()}}, f, indent=1)
    for path, head, rows in ((PRACTICE, ["time", "rpm", "real_rpm", "r_mm", "slow_deg", "seen_per_s", "method", "worst_mm", "hit_mm", "ok"],
                              [[now, rpm, round(o["real"], 3), round(o["r"], 1), o["slow"], round(o["seen"], 1), o.get("use"), round(o.get("worst", 99), 2), None if o["hit"] is None else round(o["hit"], 2), int(o["ok"])]]),
                             (LOG, ["time", "rpm", "t", "x", "y", "guess_x", "guess_y", "error_mm", "in_reach"],
                              [[now, rpm, *np.round(r[:5], 2), round(r[5 + o.get("use", 0)], 2), int(r[8] > 0)] for r in o.get("rows", [])[::3]])):
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(head)
            w.writerows(rows)

def main(name, rpm):
    if name != "큐브":
        raise SystemExit("지금은 라임색 큐브만 됩니다. python spin.py 큐브 2")
    if not os.path.exists(EYE):
        raise SystemExit("눈 맞추기 기록이 없습니다. python eye.py calib 큐브 가 먼저입니다")
    with open(EYE) as f:
        e = json.load(f)
    H, hull = np.array(e["H"]), np.array(e["hull"], float)
    S = np.diag([640, 640, 1.0]); S[:2, 2] = 640, 360
    h = H @ S
    m = {"h": (h / h[2, 2]).ravel()[:8], "k": 0.0, "c": np.array([288.8, 0])}
    if os.path.exists(DISC):                            # 전에 본 원판 중심을 쓴다
        with open(DISC) as f:
            old = json.load(f)
        if np.linalg.norm(to_mm(e["uv"], old) - e["xy"], axis=1).max() < 5:       # 그 뒤로 눈을 다시 맞췄으면 버린다
            m = {"h": old["h"], "k": old["k"], "c": np.array(old["c"])}
    disc = cam = None
    done = []
    try:
        disc = Disc()
        print("원판 보드 연결됨. 카메라를 켜는 중")
        cam = Watch(e["focus"])
        cam.look_at(m)
        print("화면: http://localhost:8000\n\n로봇팔을 원판 밖으로 치워 주세요. 라임색 두 동그라미 사이면 큐브를 아무 데나 놓아도 됩니다")
        while True:
            guide = cam.draw = Guide(cam, m)
            if input(f"\n[{len(done) + 1}번째] 큐브를 놓고 손을 뺀 뒤 엔터 (바로 돕니다. 도는 동안 아무 키 = 멈춤), q = 끝 > ").strip().lower() == "q":
                break
            if not cam.look():
                print("  큐브가 안 보이거나 흔들려요. 손을 빼고 1초 뒤에 다시 엔터. 그래도 안 되면 화면을 찍어 보내 주세요")
                continue
            if guide.r and not NEAR <= guide.r <= FAR:
                print(f"  지금은 중심에서 {guide.r / 10:.1f}cm예요. 라임색 두 동그라미 사이({NEAR / 10:.1f}~{FAR / 10:.1f}cm)에 놓아 주세요")
                continue
            try:
                speed = rpm
                while True:
                    o = practice(e, H, hull, disc, cam, speed)
                    save(speed, o)
                    m = o["model"]
                    if o["ok"] or abs(speed) <= 0.5:
                        break
                    speed = max(abs(speed) / 2, 0.5) * np.sign(speed)
                    print(f"  -> {abs(speed):g}rpm으로 낮춰서 다시 해 볼게요")
                done.append((o["r"], speed, o["slow"], o["hit"], o["ok"]))
                disc.ask("0")
                cam.look_at(m)
                time.sleep(abs(speed) + 1)
            except Stop as x:
                disc.off()
                print("\n멈춤:", x)
    except KeyboardInterrupt:
        print("\n멈춤: Ctrl+C")
    finally:
        if disc:
            disc.off()
        if cam:
            cam.close()
        if done:
            print(f"\n오늘의 예행: {len(done)}번 중 {sum(d[4] for d in done)}번 성공")
            for i, (r, v, slow, hit, ok) in enumerate(done):
                print(f"  {i + 1}번째: 중심에서 {r / 10:.1f}cm, {abs(v):g}rpm, 느린 구간 {slow}도, " + (f"차이 {hit:.1f}mm" if hit is not None else "못 집음") + (" 성공" if ok else " 실패"))
        print("원판을 멈췄습니다. 다 썼으면 USB를 빼고 스위치를 OFF로 하세요")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    try:
        speed = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0
    except ValueError:
        raise SystemExit("속도는 숫자로 적어 주세요. 예) python spin.py 큐브 2")
    if not 0.5 <= abs(speed) <= 4:
        raise SystemExit("속도는 0.5 ~ 4 사이로 해 주세요")
    main(sys.argv[1], speed)
