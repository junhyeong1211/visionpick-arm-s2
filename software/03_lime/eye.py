"""라임이 눈: C920으로 물건을 찾아 로봇 좌표로 바꾼다.  화면은 브라우저 http://localhost:8000
  python eye.py see           화면만 보기 (카메라 자리 맞출 때)
  python eye.py calib 큐브     로봇이 큐브를 15곳에 놓아 보며 눈을 맞춘다
  python eye.py finish 큐브    전에 본 곳들을 그대로 쓰고, 한 곳만 확인해서 마무리한다
  python eye.py learn 귤      물건의 색을 다시 배우기 (조명이 바뀌었을 때)
  python eye.py pick 귤 1.0   흰 선 안 아무 데나 놓은 물건 집기
"""
import csv, glob, json, os, sys, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import cv2
import numpy as np

DATA = os.path.expanduser("~/robotics/data")
EYE, TOUCH, LOOKS, LOG, POINTS = [f"{DATA}/{n}" for n in ("eye.json", "touch.json", "looks.json", "eye_log.csv", "eye_points.json")]
ROUND = ("귤",)                                          # 둥근 물건은 손을 돌려 맞출 필요가 없다
BIG = 56                                                # 이보다 굵으면(mm) 손에 안 들어간다

# ---------------- 로봇 팔 계산 (SO-101 URDF 치수, m) ----------------
X0, R0, Z0 = 0.0388353, 0.0303992, 0.1166         # 1번 축, 어깨 축 위치
L1, A1 = np.hypot(0.11257, 0.028), np.degrees(np.arctan2(0.028, 0.11257))
L2, A2 = np.hypot(0.1349, 0.0052), 90 - np.degrees(np.arctan2(0.0052, 0.1349))
L3 = 0.0611 + 0.136                               # 손목에서 손끝까지 (혼에서 손끝 136mm)
ARM = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
ZERO = {"shoulder_lift": 0.0, "elbow_flex": 0.0, "wrist_flex": 0.0}      # 관절 0점 차이 (calib에서 찾음)
LIMIT = {"shoulder_pan": 80, "shoulder_lift": 98, "elbow_flex": 95, "wrist_flex": 95, "wrist_roll": 150}     # calib에서 실제 범위로 바꾼다

def leg(length, deg):
    return length * np.array([np.sin(np.radians(deg)), np.cos(np.radians(deg))])

def tilt(q):
    """손이 향하는 방향. 90 = 똑바로 아래"""
    return sum(q[k] + ZERO[k] for k in ZERO)

def fk(q):
    """관절 각도 -> 손끝 (x 앞, y 왼쪽, z 위)"""
    s = q["shoulder_lift"] + ZERO["shoulder_lift"]
    e = s + q["elbow_flex"] + ZERO["elbow_flex"]
    r, z = np.array([R0, Z0]) + leg(L1, s + A1) + leg(L2, e + A2) + leg(L3, tilt(q) + 90)
    p = np.radians(q["shoulder_pan"])
    return np.array([X0 + r * np.cos(p), -r * np.sin(p), z])

def ik(r, pan, z, t, roll):
    """거리 r, 방향 pan, 높이 z, 손 기울기 t -> 관절 각도. 못 가면 None"""
    w = np.array([r - R0, z - Z0]) - leg(L3, t + 90)
    d = np.hypot(*w)
    if not L2 - L1 + 0.03 < d < L1 + L2 - 0.003:
        return None
    s = np.degrees(np.arctan2(*w) - np.arccos((L1**2 + d**2 - L2**2) / (2 * L1 * d))) - A1
    e = np.degrees(np.arctan2(*(w - leg(L1, s + A1)))) - A2 - s
    q = dict(zip(ARM, (pan, s, e, t - s - e, roll)))
    q = {k: float(v - ZERO.get(k, 0)) for k, v in q.items()}
    return q if all(abs(q[k]) <= LIMIT[k] for k in q) else None

def plan(xy, z, yaw, t):
    """xy 바로 위 -> 잡는 자리(높이 z). yaw = 위에서 본 손의 방향, t = 잡을 때 손 기울기"""
    r, pan = np.hypot(xy[0] - X0, xy[1]), -np.degrees(np.arctan2(xy[1], xy[0] - X0))
    grab = ik(r, pan, z, t, yaw + pan)
    for lean in range(0, -25, -3):                         # 위에서는 손목이 끝까지 꺾여서, 꼭 필요한 만큼만 손을 기울인다
        for up in (0.055, 0.05, 0.045, 0.04):
            over = ik(r, pan, z + up, t + lean, yaw + pan)
            if grab and over:
                return {"over": over, "grab": grab}
    return None

def fit_zero(raw):
    """손끝을 바닥에 댄 자세들로 관절 0점을 맞춘다. (바닥 높이, 가장 큰 오차 mm)"""
    keys, v = list(ZERO), np.zeros(4)
    def miss(v):
        ZERO.update(zip(keys, map(float, v[:3])))
        return np.r_[[fk(q)[2] * 1000 - v[3] for q in raw], [(tilt(q) - 90) / 8 for q in raw], v[:3] / (8, 4, 8)]
    v[3] = np.mean([fk(q)[2] for q in raw]) * 1000
    for _ in range(12):
        m = miss(v)
        J = np.array([miss(v + d) - m for d in np.eye(4) * 0.01]).T / 0.01
        v = v - np.linalg.lstsq(J, m, rcond=None)[0]
    return v[3] / 1000, np.abs(miss(v)[:len(raw)]).max()

# ---------------- 카메라 ----------------
def find(img, look, area=None, skip=()):
    """배운 색과 모양의 물건을 찾는다. (화면 x, y, 각도, 지름, 테두리) 또는 None"""
    h, sat, val = cv2.split(cv2.cvtColor(cv2.GaussianBlur(img, (5, 5), 0), cv2.COLOR_BGR2HSV))
    hue = np.array([255 if abs((i - look["h"] + 90) % 180 - 90) <= look["dh"] else 0 for i in range(256)], np.uint8)
    m = cv2.LUT(h, hue) & cv2.inRange(sat, look["s"], 255) & cv2.inRange(val, look["v"], 255)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    best, score = None, -1
    for c in cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        size = cv2.contourArea(c)
        if not 0.4 < size / look["size"] < 2.5:                          # 크기가 많이 다르면 아니다
            continue
        (x, y), (w, d), deg = cv2.minAreaRect(c)
        bx, by, bw, bh = cv2.boundingRect(c)
        full = cv2.countNonZero(m[by:by + bh, bx:bx + bw]) / size        # 고리 모양은 속이 비어 있다
        if min(w, d) < 0.6 * max(w, d) or size < 0.65 * w * d or full < 0.6:
            continue
        if look["round"]:
            k = cv2.moments(c)
            x, y, deg = k["m10"] / k["m00"], k["m01"] / k["m00"], 0.0
        if any(np.hypot(x - u, y - v) < 60 for u, v in skip):            # 로봇 몸의 같은 색 부품
            continue
        if area is not None and cv2.pointPolygonTest(area, (float(x), float(y)), True) > -40:
            size += 1e6                                                  # 닿는 곳에 있는 것 먼저
        if size > score:
            best, score = (x, y, deg, (w + d) / 2, c), size
    return best

VIEW = """<!doctype html><meta charset=utf-8><title>라임이 눈</title>
<body style="margin:0;background:#111;color:#fff;font:20px sans-serif">
<canvas id=c width=1280 height=720 style="display:block;margin:auto;max-width:100%;max-height:100vh"></canvas>
<div id=t style="position:fixed;top:12px;left:12px;background:#000;padding:4px 10px"></div>
<script>
const im = new Image(), g = c.getContext("2d"), next = () => { im.src = "/shot?" + Date.now() }
im.onload = () => { g.drawImage(im, 0, 0, c.width, c.height); t.textContent = ""; setTimeout(next, 25) }
im.onerror = () => { t.textContent = "프로그램이 꺼져 있어요. 켜면 저절로 다시 나와요"; setTimeout(next, 500) }
next()
</script>"""

class Camera:
    def __init__(self, focus=None):
        cams = sorted(glob.glob("/dev/v4l/by-id/*video-index0"))
        self.cap = cv2.VideoCapture(next((c for c in cams if "C920" in c or "046d" in c), 0))
        if not self.cap.isOpened():
            raise SystemExit("카메라를 못 열었습니다. 카메라를 쓰는 다른 창(see, see_cube.py)을 끄고 다시 실행하세요")
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        self.cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)            # 초점이 저절로 바뀌면 위치가 밀려 보인다
        self.focus = self.sharpen() if focus is None else focus
        self.cap.set(cv2.CAP_PROP_FOCUS, self.focus)
        self.seen, self.raw, self.count, self.jpg, self.note = None, None, 0, None, ""
        self.what, self.area, self.skip, self.alive = None, None, [], True     # what = 찾을 물건의 모습
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()
        self.serve()
        time.sleep(1.5)                                    # 밝기가 자리 잡게

    def sharpen(self):
        """초점을 0부터 100까지 바꿔 보고 가장 또렷한 값을 고른다"""
        best = (0, 0)
        for f in range(0, 101, 5):
            self.cap.set(cv2.CAP_PROP_FOCUS, f)
            for _ in range(6):
                ok, img = self.cap.read()
            if ok:
                best = max(best, (cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var(), f))
        return best[1]

    def loop(self):
        while self.alive:
            ok, img = self.cap.read()
            if not ok:
                self.seen = None
                time.sleep(0.05)
                continue
            self.raw = img.copy()
            self.seen = find(img, self.what, self.area, self.skip) if self.what else None
            self.count += 1
            h, w = img.shape[:2]
            cv2.drawMarker(img, (w // 2, h // 2), (255, 255, 255), cv2.MARKER_CROSS, 40, 2)
            if self.area is not None:
                cv2.polylines(img, [self.area], True, (255, 255, 255), 2)
            if self.seen:
                cv2.drawContours(img, [self.seen[4]], 0, (255, 90, 0), 4)
            cv2.putText(img, self.note, (30, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (255, 90, 0), 3)
            self.jpg = cv2.imencode(".jpg", img)[1].tobytes()

    def serve(self):
        cam = self
        class Page(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def do_GET(self):
                shot = self.path.startswith("/shot")           # 사진을 한 장씩 준다. 한 장이 깨져도 다음 장이 바로 나온다
                body = (cam.jpg if cam.alive else None) if shot else VIEW.encode()
                try:
                    self.send_response(200 if body else 503)
                    self.send_header("Content-Type", "image/jpeg" if shot else "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body or b"")))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body or b"")
                except OSError:
                    self.close_connection = True
        try:
            s = ThreadingHTTPServer(("127.0.0.1", 8000), Page)
            s.daemon_threads = True
            threading.Thread(target=s.serve_forever, daemon=True).start()
        except OSError:
            print("(8000번을 다른 창이 쓰고 있어 화면은 못 띄웁니다)")

    def look(self, n=12):
        """멈춰 있는 물건의 화면 (x, y, 각도, 지름). 안 보이거나 움직이면 None"""
        got, last, end = [], self.count + 3, time.time() + 2     # 조금 전 화면은 버린다
        while len(got) < n and time.time() < end:
            if self.count > last:
                last = self.count
                if self.seen:
                    got.append(self.seen[:4])
            time.sleep(0.005)
        if len(got) < n:
            return None
        g = np.array(got)
        if g[:, :2].std(axis=0).max() > 2:
            return None
        return (*np.median(g[:, :2], axis=0), mean90(g[:, 2]), float(np.median(g[:, 3])))

    def frame(self, n=10):
        """사진 여러 장의 평균"""
        got, last, end = [], self.count + 3, time.time() + 3
        while len(got) < n and time.time() < end:
            if self.count > last:
                last = self.count
                got.append(self.raw.astype(np.float32))
            time.sleep(0.005)
        return (sum(got) / len(got)).astype(np.uint8)

    def learn(self, name, where="흰 선 안"):
        """놓기 전과 놓은 뒤의 사진을 비교해서 물건의 색과 크기를 배운다"""
        self.what, self.skip = None, []
        input(f"\n[색 배우기] {name} 없이 합판을 비우고, 화면에서 손을 뺀 뒤 엔터 > ")
        a = self.frame()
        input(f"  이제 {name}을(를) {where}에 놓고, 손을 뺀 뒤 엔터 > ")
        b = self.frame()
        ab = lambda i: cv2.cvtColor(i, cv2.COLOR_BGR2LAB)[:, :, 1:].astype(np.float32)
        new = (np.linalg.norm(ab(a) - ab(b), axis=2) > 22).astype(np.uint8)     # 그림자는 색이 거의 안 바뀐다
        new = cv2.morphologyEx(new, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
        cs = cv2.findContours(new, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        c = max(cs, key=cv2.contourArea, default=None)
        if c is None or cv2.contourArea(c) < 400:
            print("  달라진 곳을 못 찾았습니다. 물건이 카메라 화면 안에 있는지 보세요")
            return False
        inside = np.zeros_like(new)
        cv2.drawContours(inside, [c], 0, 1, -1)
        px = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)[cv2.erode(inside, np.ones((5, 5), np.uint8)) > 0].astype(float)
        t = np.radians(px[:, 0] * 2)
        h = np.degrees(np.arctan2(np.sin(t).mean(), np.cos(t).mean())) / 2 % 180
        off = np.abs((px[:, 0] - h + 90) % 180 - 90)
        look = {"h": round(float(h), 1), "dh": round(float(np.clip(np.percentile(off, 90) + 4, 7, 14)), 1),
                "s": int(max(60, np.percentile(px[:, 1], 10) * 0.75)), "v": int(max(40, np.percentile(px[:, 2], 10) * 0.6)),
                "size": float(cv2.contourArea(c)), "round": name in ROUND}
        while True:                                        # 같은 색 로봇 부품은 기억해 두고 무시한다
            s = find(a, look, None, self.skip)
            if s is None:
                break
            self.skip.append(s[:2])
        self.what = look
        print(f"  배웠어요: 색 {look['h']:.0f}±{look['dh']:.0f}, 진하기 {look['s']}+, 밝기 {look['v']}+ / 무시할 같은 색 {len(self.skip)}개")
        if self.look() is None:
            print("  그런데 다시 찾아보니 안 보입니다. 이 화면과 http://localhost:8000 화면을 보내 주세요")
            return False
        looks = json.load(open(LOOKS)) if os.path.exists(LOOKS) else {}
        with open(LOOKS, "w") as f:
            json.dump({**looks, name: look}, f, indent=1, ensure_ascii=False)
        return True

    def close(self):
        self.alive = False
        self.th.join(1)
        self.cap.release()

# ---------------- 화면 -> 로봇 ----------------
def wrap(a):
    return (a + 45) % 90 - 45                              # 네모는 90도마다 같은 모양

def mean90(deg):
    a = np.radians(deg) * 4
    return float(np.degrees(np.arctan2(np.sin(a).mean(), np.cos(a).mean())) / 4)

def warp(H, uv):
    uv = np.atleast_2d(uv)
    p = np.c_[uv, np.ones(len(uv))] @ np.asarray(H).T
    return p[:, :2] / p[:, 2:]

def fit(uv, xy, kind):
    if kind == "affine":
        return np.vstack([np.linalg.lstsq(np.c_[uv, np.ones(len(uv))], xy, rcond=None)[0].T, [0, 0, 1]])
    return cv2.findHomography(uv, xy, 0)[0]

def left_out(uv, xy, kind):
    """한 점씩 빼고 맞춘 뒤, 뺀 점을 얼마나 틀리는지 (mm)"""
    i = np.arange(len(uv))
    return np.array([np.linalg.norm(warp(fit(uv[i != k], xy[i != k], kind), uv[k])[0] - xy[k]) for k in i])

def edge(H, u, v, deg):
    """화면 속 네모의 각도 -> 로봇 좌표 각도"""
    t = np.radians(deg)
    a, b = warp(H, [(u, v), (u + 20 * np.cos(t), v + 20 * np.sin(t))])
    return np.degrees(np.arctan2(b[1] - a[1], b[0] - a[0]))

class Eye:
    """눈 맞추기 결과로, 카메라에 보이는 물건을 집을 자세로 바꾼다"""
    def __init__(self, name):
        with open(EYE) as f:
            self.e = json.load(f)
        self.name = name
        ZERO.update(self.e["zero"])
        LIMIT.update(self.e["limit"])
        self.H, self.hull = np.array(self.e["H"]), np.array(self.e["hull"], np.float32)
        self.cam = Camera(self.e["focus"])
        self.cam.area = warp(np.linalg.inv(self.H), self.hull).astype(np.int32).reshape(-1, 1, 2)
        looks = json.load(open(LOOKS)) if os.path.exists(LOOKS) else {}
        self.cam.what = looks.get(name)

    def target(self, item):
        """물건을 찾아 (자세, 이유). 자세가 None이면 이유를 말해 준다"""
        s = self.cam.look()
        if s is None:
            self.cam.note = ""
            return None, "안 보여요"
        xy = warp(self.H, s[:2])[0]
        turn = 0.0 if self.name in ROUND else wrap(edge(self.H, *s[:3]) - self.e["phi"])
        a, b = warp(self.H, [(s[0] - s[3] / 2, s[1]), (s[0] + s[3] / 2, s[1])])
        width = np.linalg.norm(b - a)
        self.last = [round(float(v), 1) for v in (*s[:2], *xy, turn, width)]
        self.cam.note = f"x {xy[0]:.0f}  y {xy[1]:.0f}  size {width:.0f} mm"
        if cv2.pointPolygonTest(self.hull, (float(xy[0]), float(xy[1])), True) < -15:
            return None, "너무 멀어요"
        if width > BIG:
            return None, "너무 커요"
        z = fk(item["grab"])[2]
        if not 0.002 < z - self.e["floor"] < 0.03:
            print(f"  [주의] 티칭한 손끝 높이가 바닥에서 {(z - self.e['floor']) * 1000:.0f}mm입니다. 다시 티칭해 주세요")
            return None, "높이가 이상해요"
        p = plan(xy / 1000, z, self.e["yaw"] + turn, self.e["tilt"])     # 눈을 맞출 때와 같은 손 모양으로
        return p, "" if p else "거기는 손이 안 닿아요"

# ---------------- 눈 맞추기 ----------------
def touch(arm):
    """힘을 뺀 팔의 손끝을 합판에 대서 관절 0점과 바닥 높이를 찾는다"""
    from arm import OPEN
    if os.path.exists(TOUCH) and input("\n[1] 높이 맞추기: 지난번에 손끝을 대 본 결과를 쓸까요? (엔터 = 네, n = 다시) > ").strip().lower() != "n":
        d = json.load(open(TOUCH))
        ZERO.update(d["zero"])
        return d["floor"]
    print("\n[1] 높이 맞추기: 손끝을 합판에 살짝 대기만 하면 됩니다. 손은 똑바로 아래를 보게.")
    input("팔을 손으로 잡고 엔터. 팔의 힘이 풀립니다 > ")
    arm.loose()
    p = arm.bus.sync_read("Present_Position", ["gripper"], num_retry=3)
    arm.bus.sync_write("Goal_Position", {"gripper": float(p["gripper"])})
    arm.bus.enable_torque(["gripper"], num_retry=3)
    arm.grip(OPEN, 400, 1.0)
    while True:
        raw, spots = [], ("몸 쪽 가까이", "큐브 자리쯤", "거기서 3cm 더 멀리", "3cm 더 멀리")
        while len(raw) < 4:
            input(f"  [{len(raw) + 1}/4] {spots[len(raw)]}: 손끝을 합판에 대고 엔터 > ")
            r = [arm.now() for _ in range(5)]
            q = {m: sum(x[m] for x in r) / 5 for m in ARM}
            if raw and max(abs(q[m] - raw[-1][m]) for m in ARM) < 3:
                print("    팔이 아까와 같은 자리에 있어요. 옮기고 다시 엔터")
                continue
            raw.append(q)
        ZERO.update(dict.fromkeys(ZERO, 0.0))
        floor, worst = fit_zero(raw)
        reach = [np.hypot(p[0] - X0, p[1]) * 1000 for p in map(fk, raw)]
        print("  거리 " + ", ".join(f"{v:.0f}" for v in reach) + f" mm / 높이 오차 최대 {worst:.1f}mm / 0점 " + ", ".join(f"{v:+.1f}°" for v in ZERO.values()))
        if worst < 3 and max(reach) - min(reach) > 40:
            break
        print("  다시 해 볼게요. 네 곳을 더 넓게 벌리고, 손끝이 꼭 닿게 해 주세요.")
    with open(TOUCH, "w") as f:
        json.dump({"zero": ZERO, "floor": float(floor), "raw": raw}, f, indent=1)
    input("팔을 대기 자세로 접고 엔터 > ")
    arm.loose()
    return floor

def calib(name, quick=False):
    """로봇이 스스로 자리를 잡고, 큐브를 15곳에 놓아 보며 카메라와 짝짓는다. 티칭은 필요 없다"""
    from arm import Arm, Halt, OPEN, FILE
    arm, cam = Arm(), None
    try:
        if not arm.m["common"].get("rest"):
            print("대기 자세가 없습니다. 먼저 python arm.py teach 큐브")
            return
        for m, c in arm.bus.calibration.items():           # 관절이 실제로 갈 수 있는 끝에서 1도 안쪽까지만
            if m in LIMIT:
                half = (c.range_max - c.range_min) * 180 / 4095 - 1
                LIMIT[m] = min(LIMIT[m], half) if m in ("shoulder_pan", "wrist_roll") else half
        print("카메라 초점을 맞추는 중 (약 10초)", flush=True)
        cam = Camera()
        floor = touch(arm)
        rest = arm.m["common"]["rest"]
        t, yaw = 88.0, rest["wrist_roll"]                  # 손은 거의 똑바로 아래
        r0, gap = 0.18, 0.008                              # 손끝이 원판에서 8mm 위: 큐브를 더 깊이 쥔다
        def layout():
            z = floor + gap
            home = plan(np.array([X0 + r0, 0.0]), z, yaw, t)
            spots = []
            for i, (r, w) in enumerate(((0.15, 20), (0.185, 24), (0.22, 26))):      # 큐브가 원판 끝에 걸리지 않는 곳만
                for da in np.array((-w, -w / 2, 0, w / 2, w)) * (1 if i % 2 == 0 else -1):
                    a = np.radians(da)
                    p = np.array([X0 + r * np.cos(a), r * np.sin(a)])
                    g, up = plan(p, z, yaw, t), plan(p, z + 0.002, yaw, t)       # 놓을 때는 2mm 위에서
                    if g and up:
                        spots.append((p * 1000, g, up["grab"]))
            return z, home, spots
        z, home, spots = layout()
        before = None
        if quick:
            with open(POINTS) as f:
                before = json.load(f)
        if not home or len(spots) < 6:
            print(f"  놓을 수 있는 곳이 {len(spots)}곳뿐입니다. 아래 줄까지 보내 주세요")
            print("  ", {k: round(float(v), 1) for k, v in {**LIMIT, **ZERO, "floor": floor * 1000}.items()}, "home", bool(home))
            return
        arm.ready()
        def move(job):
            try:
                with arm.key:
                    job()
                return True
            except (Halt, KeyboardInterrupt) as e:
                arm.halted(str(e) or "Ctrl+C")
                return False
        if not move(lambda: arm.go(rest, 0.5, None, fix=False)):
            return
        if not cam.learn(name, "원판 위, 로봇 앞쪽"):
            return
        print("\n[큐브 쥐여 주기] 로봇이 원판 앞에서 손을 벌리고 멈춥니다.")
        print("  팔이 접히고 펴질 때 손끝이 높이 40cm, 앞으로 31cm까지 갑니다. 카메라와 거치대가 그 밖에 있는지 보세요.")
        input("  큐브를 치우고, 키보드에 손을 올리고 엔터. 아무 키 = 멈춤 > ")
        def down():
            arm.grip(OPEN, 400, 0)
            arm.go(home["over"], 0.8, tag="over")
            arm.go(home["grab"], 0.25, home["over"], tag="grab")
        if not move(down):
            return
        for _ in range(3):
            a = input(f"  손끝과 원판 사이 틈을 자로 재서 mm로 적어 주세요 ({gap * 1000:.0f}mm면 그냥 엔터) > ").lower().replace("mm", "").strip()
            try:
                real = float(a) / 1000 if a else gap
            except ValueError:
                continue
            if abs(real - gap) <= 0.0015:
                break
            if not 0 <= real < 0.04:
                print("  0~40 사이 숫자로 적어 주세요")
                continue
            floor += gap - real                             # 바닥 높이를 실제 값으로 고치고 다시 맞춘다
            z, home, spots = layout()
            if not home or len(spots) < 6 or not move(lambda: arm.go(home["grab"], 0.25, home["over"], tag="grab")):
                return
        with open(TOUCH, "w") as f:                       # 다음에 또 할 때는 높이를 그대로 쓴다
            json.dump({"zero": ZERO, "floor": float(floor)}, f, indent=1)
        input(f"  {name}를 두 손가락 사이 한가운데에 놓고, 손을 빼고 엔터 > ")
        item = {k: dict(v) for k, v in home.items()}
        if os.path.exists(FILE):
            old = FILE.replace(".json", "_board.json")
            if not os.path.exists(old):
                with open(old, "w") as f:
                    json.dump(arm.m, f, indent=2, ensure_ascii=False)       # 합판에서 쓰던 자세
        arm.m["items"][name] = item
        with open(FILE, "w") as f:
            json.dump(arm.m, f, indent=2, ensure_ascii=False)
        uv, xy, ang, S, held = [], [], [], 1.2, [False]
        arm.settle = 15
        def lift(p):
            arm.close(name)
            arm.go(p["over"], S * 0.7, p["over"], tag="lift")
            held[0] = arm.holding()
        def pick(p):
            arm.grip(OPEN, 400, 0)
            arm.go(p["over"], S, tag="over")
            arm.go(p["grab"], S * 0.6, p["over"], tag="grab")
            lift(p)
        def put(p, down, fold=True):
            arm.go(p["over"], S, tag="lift")
            arm.go(down, S * 0.6, p["over"], tag="put")
            arm.grip(OPEN, 400, 0.6)
            arm.go(p["over"], S * 0.7, p["over"], tag="over")
            if fold:
                arm.go(rest, S, None, fix=False)
        def sure():
            """놓쳤으면 처음부터 하지 않고, 다시 쥐여 받아서 이어 간다. 멈춤 키를 누르면 False"""
            while not held[0]:
                if input("  큐브가 손에서 빠진 것 같습니다. 아직 쥐고 있으면 y, 떨어졌으면 그냥 엔터 > ").strip().lower() == "y":
                    held[0] = True
                    break
                def away():
                    arm.grip(OPEN, 400, 0.4)
                    arm.go(rest, S, None, fix=False)
                if not move(away):
                    return False
                input("  큐브를 주워 들고 엔터. 로봇이 다시 손을 벌리고 멈춥니다 > ")
                if not move(down):
                    return False
                input("  두 손가락 사이 한가운데에 놓고, 손을 빼고 엔터 (하던 데부터 이어서 합니다) > ")
                if not move(lambda: lift(home)):
                    return False
                if held[0] and side and not move(center):     # 손으로 놓은 만큼 어긋나니 다시 한가운데로
                    return False
            return True
        c = np.array([X0 + r0, 0.0])
        side = plan(c, z, yaw + 90, t) or plan(c, z, yaw - 90, t)
        def center():                                      # 손을 90도 돌려 한 번 더 잡으면 큐브가 손 한가운데로 온다
            put(home, home["grab"], fold=False)
            pick(side)
            if held[0]:
                put(side, side["grab"], fold=False)
                pick(home)
        if not move(lambda: lift(home)) or (held[0] and side and not move(center)) or not sure():
            return
        if quick:
            spots = [(np.array([X0 + r0, 0.0]) * 1000, home, home["grab"])]
        for i, (p, g, dn) in enumerate(spots):
            if not move(lambda: (put(g, dn), arm.wait(0.3))):
                return
            q = cam.look()
            print(f"  [{i + 1}/{len(spots)}] 로봇 ({p[0]:.0f}, {p[1]:.0f}) mm ->", "안 보임" if q is None else f"화면 ({q[0]:.0f}, {q[1]:.0f})")
            if q is not None:
                uv.append(q[:2]); xy.append(p); ang.append(q[2])
            if not move(lambda: pick(g)) or not sure():
                return
        if not move(lambda: put(home, home["grab"])):
            return
        if quick:
            if not uv:
                print("큐브가 안 보입니다. 이 화면을 보내 주세요")
                return
            H = fit(np.array(before["uv"]), np.array(before["xy"]), "homography")
            miss = float(np.linalg.norm(warp(H, uv[0])[0] - xy[0]))
            print(f"\n전에 본 것과 비교: {miss:.1f}mm 차이")
            if miss > 8:
                print("  많이 다릅니다. 카메라가 움직인 것 같아요. python eye.py calib 큐브 로 처음부터 다시 봐 주세요")
                return
            ang = [None] * len(before["uv"]) + ang
            uv, xy = [*before["uv"], *uv], [*before["xy"], *xy]
        if len(uv) < 6:
            print(f"{len(uv)}곳만 보였습니다. 6곳은 보여야 해요. 카메라를 옮기고 다시 해 주세요")
            return
        uv, xy = np.array(uv, float), np.array(xy, float)
        err = {k: left_out(uv, xy, k) for k in ("affine", "homography")}
        kind = min(err, key=lambda k: err[k].mean())
        H, e = fit(uv, xy, kind), err[kind]
        seen = [(u, a) for u, a in zip(uv, ang) if a is not None]
        phi = mean90([edge(H, *u, a) for u, a in seen])
        spin = max(abs(wrap(edge(H, *u, a) - phi)) for u, a in seen)
        if not quick:
            with open(POINTS, "w") as f:
                json.dump({"uv": uv.tolist(), "xy": xy.tolist()}, f)
        print(f"\n눈 맞추기 끝 ({kind}). 오차 평균 {e.mean():.1f}mm, 최대 {e.max():.1f}mm, 각도 흔들림 {spin:.0f}°")
        if e.max() > 8:
            print("  오차가 커서 저장하지 않았습니다. 이 화면을 보내 주세요.")
            return
        print("  저장했습니다. 최대 5mm 아래면 좋아요.")
        with open(EYE, "w") as f:
            json.dump({"time": datetime.now().isoformat(timespec="seconds"), "item": name, "kind": kind,
                       "H": H.tolist(), "phi": phi, "yaw": yaw, "tilt": t, "floor": float(floor), "zero": ZERO, "limit": LIMIT, "focus": cam.focus,
                       "hull": cv2.convexHull(xy.astype(np.float32)).reshape(-1, 2).tolist(),
                       "uv": uv.tolist(), "xy": xy.tolist(), "err": e.round(2).tolist()}, f, indent=1)
    finally:
        if cam:
            cam.close()
        arm.end()

def pick(name, speed):
    from arm import Arm
    eye, arm, n, good = Eye(name), None, 0, 0
    try:
        if not eye.cam.what and not eye.cam.learn(name):
            return
        arm = Arm()
        if name not in arm.names():
            print(f"[{name}] 자세가 없습니다. 먼저 python arm.py teach {name}")
            return
        while input(f"\n흰 선 안 아무 데나 {name}을(를) 놓고 엔터, q = 끝 > ").strip().lower() != "q":
            at, why = eye.target(arm.m["items"][name])
            if not at:
                print("  못 집어요:", why)
                continue
            u, v, x, y, turn, width = eye.last
            print(f"  찾음: 화면 ({u:.0f}, {v:.0f}) -> 로봇 ({x:.0f}, {y:.0f}) mm, 굵기 약 {width:.0f}mm, 손 돌리기 {turn:.0f}°")
            r = arm.run(name, speed, at=at)
            print("결과:", {"ok": "잡아서 옮김", "miss": "놓침", "stop": "멈춤", "error": "통신 문제"}[r])
            if r == "error":
                break
            if r != "stop":
                n, good = n + 1, good + (r == "ok")
                print(f"  {n}번 중 {good}번 성공")
            new = not os.path.exists(LOG)
            with open(LOG, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "item", "speed", "u", "v", "x_mm", "y_mm", "turn", "width_mm", "result"])
                w.writerow([datetime.now().isoformat(timespec="seconds"), name, speed, *eye.last, r])
    finally:
        eye.cam.close()
        if arm:
            arm.end()

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["see"]:
        cam = Camera()
        input("브라우저에서 http://localhost:8000 을 여세요. 끝내기 = 엔터 > ")
        cam.close()
    elif len(a) < 2 or a[0] not in ("calib", "finish", "learn", "pick"):
        sys.exit(__doc__)
    elif a[0] == "learn":
        cam = Camera(json.load(open(EYE))["focus"] if os.path.exists(EYE) else None)
        cam.learn(a[1])
        cam.close()
    elif a[0] in ("calib", "finish"):
        calib(a[1], a[0] == "finish")
    elif not os.path.exists(EYE):
        sys.exit(f"먼저 python eye.py calib 큐브")
    else:
        pick(a[1], float(a[2]) if len(a) > 2 else 1.0)
