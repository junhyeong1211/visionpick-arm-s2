"""라임이가 피규어 셋을 알아보고, 고른 것을 집는다 (말하기 없이 손으로 시험)
  python toy.py            시험하기 (빠르기 1.5)
  python toy.py 2.0        더 빠르게 (1.0 ~ 2.5)
  python toy.py hand       손에 건네줄 자리를 정한다 (팔을 손으로 옮겨서 저장)
  python toy.py see        팔 없이 카메라만
화면은 브라우저 http://localhost:8000    팔이 움직일 때 아무 키 = 멈춤
"""
import base64, csv, json, os, sys, time
from datetime import datetime
import cv2
import numpy as np
from eye import DATA, EYE, LIMIT, X0, ZERO, fk, ik, plan, warp
from look import KEY, LIME, View, font, tag

TOYS = {"팽도리": "파란 아기 펭귄. 얼굴은 희고 부리는 노랗다",
        "뜨아거": "빨간 아기 악어. 얼굴은 희다",
        "트레이서": "사람 모양. 갈색 머리에 주황 고글을 쓰고 흰 총 두 자루를 들었다"}
UNKNOWN = "모름"
MODEL = "claude-haiku-5-5"
SAVE, LOG = f"{DATA}/toys.json", f"{DATA}/toy_runs2.csv"
PHOTO = f"{DATA}/toy_look"
DISC_C, DISC_R = np.array([288.8, 0.0]), 162             # 물건을 찾는 곳: 원판 중심에서 mm
BOARD = 0.0282                                          # 원판 윗면은 합판보다 이만큼 높다 (m)
OPENING, CLOSED, FREE = 63, 26, 42                      # 손을 폈을 때와 다 닫았을 때의 틈 (mm, 실측), 손가락이 틀 아래로 나온 길이 (도면)
HOLD = 150                                              # 피규어를 쥐는 힘 제한 (큐브는 130)
FINGER, FRAME = (20, 28), (130, 56)                     # 손가락 두께와 폭, 손가락 위 틀의 크기 (mm)
SPEED = 1.5                                             # 빈손으로 멀리 갈 때. 내려가기와 들고 가기는 따로 묶어 둔다

# ---------------- 보기 ----------------
TABLE = np.log(np.arange(256, dtype=np.float32) + 12)

def disc_only(img, around):
    """원판 색인 곳만 남긴다 (합판과 바깥은 뺀다)"""
    b, g, r = (cv2.LUT(c, TABLE) for c in cv2.split(cv2.GaussianBlur(img, (9, 9), 0)))
    on = around > 0
    mid = [np.median(a[on]) for a in (g - r, g - b, g)]
    m = ((np.hypot(g - r - mid[0], g - b - mid[1]) < 0.09) & (np.abs(g - mid[2]) < 0.2)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    c = max(cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0], key=cv2.contourArea, default=None)
    if c is None or cv2.contourArea(c) < 0.5 * np.count_nonzero(on):
        return around
    out = np.zeros_like(around)
    cv2.fillPoly(out, [cv2.convexHull(c)], 1)
    out = cv2.erode(cv2.copyMakeBorder(out, 1, 1, 1, 1, cv2.BORDER_CONSTANT), np.ones((25, 25), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=1)[1:-1, 1:-1]
    return out & around

def blobs(img, around):
    """원판과 색이 다른 덩어리들의 테두리. 그림자는 색의 비율이 거의 같아서 빠진다"""
    b, g, r = (cv2.LUT(c, TABLE) for c in cv2.split(cv2.GaussianBlur(img, (5, 5), 0)))
    mask = disc_only(img, around)
    on = mask > 0
    small = lambda a: cv2.resize(a, (160, 90), interpolation=cv2.INTER_AREA)
    def base(a):                                        # 자리마다 조금씩 다른 원판 색
        s, m = small(a), small(mask.astype(np.float32)) > 0.9
        s = np.where(m, s, np.median(s[m]))
        return cv2.resize(cv2.medianBlur((np.clip(s + 3, 0, 9) * 25).astype(np.uint8), 41).astype(np.float32) / 25 - 3, (a.shape[1], a.shape[0]))
    gr, gb = g - r, g - b
    color = np.hypot(gr - base(gr), gb - base(gb))
    light = g - base(g)
    m = (((color > 0.20) | (light > 0.20) | (light < -0.8)) & on).astype(np.uint8)
    m = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), cv2.MORPH_CLOSE, np.ones((13, 13), np.uint8))
    fat = cv2.distanceTransform(cv2.copyMakeBorder(m, 1, 1, 1, 1, cv2.BORDER_CONSTANT), cv2.DIST_L2, 5)[1:-1, 1:-1]
    cs = []
    for c in cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        if 1200 < cv2.contourArea(c) < 14000 and max(w, h) < 170 and fat[y:y + h, x:x + w].max() > 11:   # 얇은 띠(원판 가장자리)는 뺀다
            cs.append(c)
    return sorted(cs, key=lambda c: cv2.boundingRect(c)[0])

class Names:
    """번호를 붙인 사진을 Claude에게 보내 이름을 묻는다. 모르거나 이름이 겹치면 '모름'"""
    def __init__(self):
        import anthropic
        with open(KEY) as f:
            self.ai = anthropic.Anthropic(api_key=f.read().strip(), timeout=10, max_retries=0)
    def __call__(self, img, cs):
        x, y, w, h = cv2.boundingRect(np.vstack(cs))
        x0, y0, x1, y1 = max(0, x - 60), max(0, y - 60), min(img.shape[1], x + w + 60), min(img.shape[0], y + h + 60)
        pic = img[y0:y1, x0:x1].copy()
        k = min(3.0, 1500 / max(pic.shape[:2]))
        pic = cv2.resize(pic, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
        for i, c in enumerate(cs):
            a, b, p, q = cv2.boundingRect(c)
            at = (int((a - x0 - 6) * k), int((b - y0 - 6) * k))
            cv2.rectangle(pic, at, (int((a + p - x0 + 6) * k), int((b + q - y0 + 6) * k)), (0, 0, 0), 3)
            cv2.rectangle(pic, (at[0], at[1] - 52), (at[0] + 44, at[1]), (0, 0, 0), -1)
            cv2.putText(pic, str(i + 1), (at[0] + 8, at[1] - 10), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (255, 255, 255), 3, cv2.LINE_AA)
        num = [str(i + 1) for i in range(len(cs))]
        schema = {"type": "object", "additionalProperties": False, "required": num,
                  "properties": {n: {"type": "string", "enum": [*TOYS, UNKNOWN]} for n in num}}
        rule = "위에서 찍은 사진에서 번호가 붙은 네모 안의 피규어 이름을 고른다. 피규어는 돌아가 있거나 누워 있을 수 있다. 확실하지 않으면 모름.\n" + "\n".join(f"- {n}: {d}" for n, d in TOYS.items())
        r = self.ai.messages.create(
            model=MODEL, max_tokens=300, system=rule, thinking={"type": "disabled"},
            output_config={"format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()).decode()}},
                {"type": "text", "text": "번호마다 누구야?"}]}])
        d = json.loads(next(b.text for b in r.content if b.type == "text"))
        got = [d[n] if d[n] in TOYS else UNKNOWN for n in num]
        return [n if got.count(n) == 1 else UNKNOWN for n in got]

# ---------------- 어떻게 집을지 ----------------
def box(center, turn, size):
    """가운데, 방향(도), (가로, 세로) -> 네 꼭짓점"""
    t = np.radians(turn)
    u, v = np.array([np.cos(t), np.sin(t)]), np.array([-np.sin(t), np.cos(t)])
    return np.array([center + a * size[0] / 2 * u + b * size[1] / 2 * v for a, b in ((1, 1), (-1, 1), (-1, -1), (1, -1))], np.float32)

def hits(rect, shape, room):
    """네모가 다른 피규어에 room mm보다 가까운가"""
    if any(cv2.pointPolygonTest(rect.reshape(-1, 1, 2), (float(p[0]), float(p[1])), True) > -room for p in shape[::3]):
        return True
    return any(cv2.pointPolygonTest(shape.reshape(-1, 1, 2).astype(np.float32), (float(p[0]), float(p[1])), True) > -room for p in rect)

def choose(me, others, height, tall, across, pad=0.0):
    """손 방향을 고른다. me, others = 로봇 좌표(mm) 테두리, across = 손을 안 돌렸을 때 손가락이 벌어지는 방향(도)
    (가운데, 손 돌리기, 손끝 높이 mm, 잡는 폭, 손가락 네모들) 또는 이유(글자)"""
    (cx, cy), (a, b), deg = cv2.minAreaRect(me.astype(np.float32))
    thin = deg if a <= b else deg + 90                  # 가장 얇은 방향
    lo, hi, open_ = CLOSED - 2 * pad + 6, OPENING - 2 * pad - 12, OPENING - 2 * pad     # 다 닫힌 틈보다 넉넉히 두꺼워야 문다
    gap = max(8.0, height + 4 - FREE)                   # 키가 크면 틀에 닿지 않게 위쪽을 잡는다
    best, most, near = None, 0.0, False
    for off in range(-90, 90, 10):
        d = np.radians(thin + off)
        s = me @ np.array([np.cos(d), np.sin(d)])
        t = me @ np.array([-np.sin(d), np.cos(d)])
        width = float(np.ptp(s))
        most = max(most, width)
        if not lo <= width <= hi:
            continue
        c = np.array([np.cos(d), np.sin(d)]) * (s.max() + s.min()) / 2 + np.array([-np.sin(d), np.cos(d)]) * float(np.mean(t))
        fingers = [box(c + k * (open_ + FINGER[0] + pad) / 2 * np.array([np.cos(d), np.sin(d)]), thin + off, (FINGER[0] + pad, FINGER[1])) for k in (1, -1)]
        frame = box(c, thin + off, FRAME)
        if any(hits(f, o, 4) for f in fingers for o in others) or any(h + 4 > gap + FREE and hits(frame, o, 3) for o, h in zip(others, tall)):
            near = True
            continue
        turn = (thin + off - across + 90) % 180 - 90
        skew = min(abs(off), 90 - abs(off))              # 비스듬히 잡으면 피규어가 돌아간다
        cost = skew * 0.4 + abs(turn) * 0.1 + max(0, lo + 7 - width) * 4 + max(0, width - hi + 4) * 2
        if best is None or cost < best[0]:
            best = (cost, c, turn, gap, width, fingers)
    why = "옆 피규어가 너무 가까워요. 더 떨어뜨려 주세요" if near else f"가장 넓은 쪽도 약 {most:.0f}mm라 너무 얇아요. 손은 {CLOSED - 2 * pad:.0f}mm까지만 닫혀요" if most < lo else "손에 안 들어가는 크기예요"
    return best[1:] if best else why

def high(pan, roll, floor):
    """피규어 위를 지나갈 높은 자세 (원판에서 약 10cm 위)"""
    for h in (0.105, 0.1, 0.09, 0.08):
        for r in (0.19, 0.18, 0.2, 0.17):
            for t in range(75, 50, -5):
                q = ik(r, 0, floor + h, t, roll)
                if q:
                    return {**q, "shoulder_pan": float(pan)}
    return None

class Toys:
    """카메라 화면에서 피규어를 찾아 집는 자세까지 만든다"""
    def __init__(self):
        with open(EYE) as f:
            self.e = json.load(f)
        ZERO.update(self.e["zero"])
        LIMIT.update(self.e["limit"])
        self.H, self.hull = np.array(self.e["H"]), np.array(self.e["hull"], np.float32)
        self.names = Names()
        self.cam = View(self.e["focus"])
        self.font = font(38)
        self.info = {"across": 90.0, "height": {}, "pad": 0.0}        # 손을 안 돌리면 손가락은 로봇의 좌우로 벌어진다 (사진으로 확인)
        if os.path.exists(SAVE):
            with open(SAVE) as f:
                self.info.update(json.load(f))
        a = np.linspace(0, 2 * np.pi, 90)
        ring = warp(np.linalg.inv(self.H), DISC_C + DISC_R * np.c_[np.cos(a), np.sin(a)])
        self.mask = np.zeros((720, 1280), np.uint8)
        cv2.fillPoly(self.mask, [np.clip(ring, -4000, 4000).astype(np.int32)], 1)
        self.zone = warp(np.linalg.inv(self.H), self.hull).astype(np.int32)
        self.found = {}
    def save(self):
        with open(SAVE, "w") as f:
            json.dump(self.info, f, indent=1, ensure_ascii=False)
    def look(self):
        """{이름: 테두리(화면)}. 문제가 있으면 이유를 돌려준다"""
        self.cam.labels, self.cam.marks, self.found = (), (), {}
        img = self.cam.frame(5)
        os.makedirs(PHOTO, exist_ok=True)
        cv2.imwrite(f"{PHOTO}/{datetime.now():%m%d_%H%M%S}.jpg", img)
        cs = blobs(img, self.mask)
        if not cs:
            return "원판 위에 아무것도 안 보여요"
        if len(cs) > 6:
            return f"물건이 {len(cs)}개나 보여요. 화면을 확인해 주세요"
        names = self.names(img, cs)
        show = []
        for n, c in zip(names, cs):
            x, y, w, h = cv2.boundingRect(c)
            show.append(((x, y, x + w, y + h), tag(n, self.font) if self.font else np.zeros((1, 1, 3), np.uint8)))
            if n != UNKNOWN:
                self.found[n] = c
        self.cam.labels = show
        if UNKNOWN in names:
            return f"{names.count(UNKNOWN)}개는 누군지 모르겠어요"
        return ""
    def gone(self, name):
        """팔이 옆으로 비킨 뒤, 그 피규어가 원판에서 사라졌나. (사라짐, 낯선 자리에 뭔가 생김)"""
        mid = lambda c: warp(self.H, np.array([cv2.minAreaRect(c)[0]]))[0]
        now = [(mid(c), cv2.contourArea(c)) for c in blobs(self.cam.frame(5), self.mask)]
        me, size = mid(self.found[name]), cv2.contourArea(self.found[name])
        others = [mid(c) for n, c in self.found.items() if n != name]
        here = any(np.linalg.norm(q - me) < 30 and a > 0.4 * size for q, a in now)
        moved = any(a > 0.4 * size and all(np.linalg.norm(q - o) > 25 for o in [me, *others]) for q, a in now)
        return not here, moved
    def grasp(self, name):
        """집는 자세 {over, grab, high...} 또는 이유(글자)"""
        mm = {n: warp(self.H, c.reshape(-1, 2)) for n, c in self.found.items()}
        others = [n for n in mm if n != name]
        got = choose(mm[name], [mm[n] for n in others], self.info["height"][name], [self.info["height"].get(n, 47) for n in others], self.info["across"], self.info["pad"])
        if isinstance(got, str):
            return got
        c, turn, gap, width, fingers = got
        if cv2.pointPolygonTest(self.hull, (float(c[0]), float(c[1])), True) < -12:
            return "너무 멀어요. 흰 선 안으로 옮겨 주세요"
        z = self.e["floor"] + gap / 1000
        p = plan(c / 1000, z, self.e["yaw"] + turn, self.e["tilt"])
        if not p:
            return "거기는 손이 안 닿아요"
        p["high"] = high(p["over"]["shoulder_pan"], p["over"]["wrist_roll"], self.e["floor"])
        if not p["high"]:
            return "높이 지나갈 길을 못 찾았어요"
        p.update(xy=c, turn=turn, gap=gap, width=width)
        pts = [warp(np.linalg.inv(self.H), f).astype(np.int32) for f in fingers]
        self.cam.marks = pts                             # 손가락이 내려갈 자리를 화면에 보여 준다
        return p

# ---------------- 손에 건네주기 ----------------
CAMERA = 450                                            # 카메라 높이 (원판에서 mm)
ENTER, LEAVE, WAIT = 9000, 3000, 12                     # 손이 들어왔다 / 나갔다고 보는 넓이(화면 점), 기다리는 시간(초)

class Palm:
    """팔이 멈춘 뒤의 화면을 기억해 두고, 손끝 둘레에 뭔가 크게 들어왔는지 본다"""
    def __init__(self, toys, pose):
        g = fk(pose)
        p = warp(np.linalg.inv(toys.H), np.array([g[:2] * 1000]))[0]
        high_ = min(300.0, (g[2] - toys.e["floor"]) * 1000)
        self.at = np.array([640, 360]) + (p - [640, 360]) * CAMERA / (CAMERA - high_)      # 높이 있는 것은 화면 바깥쪽으로 밀려 보인다
        self.cam = toys.cam
        self.area = np.zeros((360, 640), np.uint8)
        cv2.circle(self.area, tuple(int(v / 2) for v in self.at), 135, 1, -1)
        self.shown = self.area.sum() / (np.pi * 135 ** 2)   # 손끝 둘레가 화면에 얼마나 보이나
        self.base, self.last = self.color(), None
    def color(self):
        img = cv2.GaussianBlur(cv2.resize(self.cam.frame(2), (640, 360), interpolation=cv2.INTER_AREA), (7, 7), 0)
        b, g, r = (cv2.LUT(c, TABLE) for c in cv2.split(img))
        return g - r, g - b, g
    def look(self):
        """(바뀐 넓이, 가만히 있나)"""
        d = [a - b for a, b in zip(self.color(), self.base)]
        d = [a - np.median(a) for a in d]                 # 카메라가 스스로 밝기를 바꾼 만큼은 뺀다
        m = (((np.hypot(d[0], d[1]) > 0.10) | (d[2] > 0.25)) & (self.area > 0)).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
        size = int(m.sum()) * 4
        still = self.last is not None and size > 0 and int((m ^ self.last).sum()) * 4 < max(1200, 0.12 * size)
        self.last = m
        return size, still

def hand_over(arm, toys, pose, on_give=None, on_wait=None):
    """멈춰 서서 손을 기다린다. 손이 들어와 가만히 있으면 놓는다. True = 줬다. 이 동안 팔 관절은 움직이지 않는다"""
    from arm import OPEN
    arm.wait(0.4)
    palm = Palm(toys, pose)
    print("  손바닥을 피규어 밑에 넣고 가만히 계세요", flush=True)
    if on_wait:
        on_wait()
    t0, since, most = time.time(), None, 0
    while time.time() - t0 < WAIT:
        arm.wait(0.05)
        size, still = palm.look()
        most = max(most, size)
        since = (since or time.time()) if size > ENTER and still else None
        if since and time.time() - since > 0.7:
            break
    else:
        print(f"  손이 안 보여서 도로 내려놓습니다 (가장 크게 보인 넓이 {most})")
        return False
    if on_give:
        on_give()
    arm.grip(OPEN, 400, 0.8)
    print(f"  놓았습니다 (손 넓이 {size}). 손을 빼면 팔이 돌아갑니다", flush=True)
    out, t0 = None, time.time()
    while not out or time.time() - out < 0.6:
        arm.wait(0.05)
        size, _ = palm.look()
        out = (out or time.time()) if size < LEAVE else None
        if time.time() - t0 > 8:
            print(f"  아직 손이 보입니다 (넓이 {size}). 손을 완전히 빼 주세요", flush=True)
            t0 = time.time()
    return True

def teach_hand(toys, arm):
    """건네줄 자리를 손으로 가르친다"""
    from arm import ARM, OPEN
    toys.cam.zone = toys.zone
    print("화면: http://localhost:8000")
    input("팔을 손으로 잡고 엔터. 팔의 힘이 풀립니다 > ")
    arm.loose()
    while True:
        input("  손끝이 아래를 보게 하고, 원판보다 10cm쯤 위, 카메라에 보이는 곳에 두고 엔터 > ")
        got = [arm.now() for _ in range(5)]
        q = {m: round(sum(x[m] for x in got) / 5, 2) for m in ARM}
        g = fk(q)
        up, far = (g[2] - toys.e["floor"]) * 1000, float(np.hypot(g[0] - X0, g[1])) * 1000
        palm = Palm(toys, q)
        bad = [w for no, w in ((abs(q["shoulder_pan"]) > 100, "받침이 너무 많이 돌아갔어요 (얼굴에 닿을 수 있어요)"), (up < 80, f"너무 낮아요 ({up:.0f}mm). 80mm보다 높게"),
                               (up > 200, f"너무 높아요 ({up:.0f}mm). 200mm보다 낮게"), (far > 240, f"팔을 너무 폈어요 ({far:.0f}mm). 240mm 안쪽으로"),
                               (palm.shown < 0.35, "카메라에 거의 안 보여요. 화면 안쪽으로")) if no]
        if not bad:
            break
        print("  다시요:", ", ".join(bad))
    toys.info["hand"] = q
    toys.save()
    print(f"  저장했습니다. 원판에서 {up:.0f}mm 위, 받침에서 {far:.0f}mm, 화면에 {palm.shown * 100:.0f}% 보임")
    input("  팔을 대기 자세로 접어 놓고 엔터 > ")

# ---------------- 집기 ----------------
def feel(arm):
    """손의 (벌림, 힘). 튀는 값이 있어서 다섯 번 재서 가운데 값을 쓴다"""
    got = []
    for _ in range(5):
        got.append(arm.hand())
        time.sleep(0.03)
    return tuple(sorted(v)[2] for v in zip(*got))

def pick(arm, name, p, toys, ask=True, on_give=None, speed=SPEED, give_hand=True, on_wait=None):
    """'ok' 잡아서 옮김 / 'miss' 놓침 / 'stop' 멈춤 / 'no' 사람이 취소 / 'error' 통신 문제"""
    import arm as body
    from arm import Halt, OPEN
    body.HOLD_LIMIT = HOLD
    c = arm.m["common"]
    rest, give = c["rest"], dict(c["give"])
    side = high(give["shoulder_pan"], give["wrist_roll"], toys.e["floor"])
    g = fk(give)
    low = ik(float(np.hypot(g[0] - X0, g[1])), 0, toys.e["floor"] - BOARD + (p["gap"] + 6) / 1000, 78, give["wrist_roll"])
    down = {**low, "shoulder_pan": give["shoulder_pan"]} if low else give       # 살짝만 띄워서 내려놓는다
    arm.settle, arm.read_log, arm.lag, held = 15, [], 0.0, False
    near, slow = min(speed, 1.2), min(speed, 1.5)         # 피규어 가까이 / 피규어를 들고 갈 때
    arm.width[name] = max(0.0, (p["width"] - CLOSED + 2 * toys.info["pad"]) / 0.39)  # 닿기 직전까지는 손을 빨리 닫는다
    try:
        arm.ready()
        try:
            with arm.key:
                print("  움직입니다. 멈추려면 아무 키나 누르세요", flush=True)
                arm.grip(OPEN, 400, 0)
                arm.go(p["high"], speed, None, fix=False)
                arm.go(p["over"], near, p["high"], tag="over")
                t0 = time.time()
                while arm.hand()[0] < OPEN - 5 and time.time() - t0 < 2:
                    arm.wait(0.05)
            if ask and input("  손이 피규어 바로 위에 있고, 손가락이 양옆에 있나요? 엔터 = 내려가기, n = 취소 > ").strip().lower() == "n":
                with arm.key:
                    arm.go(p["high"], near, p["high"], fix=False)
                    arm.go(rest, speed, None, fix=False)
                return "no"
            with arm.key:
                arm.go(p["grab"], near * 0.6, p["over"], tag="grab")
                arm.close(name)
                arm.go(p["over"], near * 0.7, p["over"], tag="lift")
                pos, load = feel(arm)
                arm.read_log = [pos, load]
                empty = pos < 0.7 and load < 42           # 빈손은 0.4 ~ 0.6 / 28 ~ 40
                print(f"  손: 벌림 {pos}, 힘 {load} -> {'빈손' if empty else '잡고 있음' if load >= 70 and pos >= 1.5 else '뭔가 잡음, 카메라로 확인합니다'}")
                arm.go(p["high"], near, p["high"], fix=False)
                if empty:
                    arm.grip(OPEN, 400, 0.5)
                else:
                    hand = toys.info.get("hand") if give_hand else None
                    if load >= 70 and pos >= 1.5:         # 손만으로도 확실하면 카메라는 안 본다
                        held = True
                    else:
                        far = hand and abs(hand["shoulder_pan"] - p["high"]["shoulder_pan"]) > 35
                        aside = (high(hand["shoulder_pan"], hand["wrist_roll"], toys.e["floor"]) if far else None) or side
                        arm.go(aside, slow, aside, fix=False)       # 집은 자리를 팔이 가리지 않는 곳에서 확인한다
                        arm.wait(0.3)
                        away, moved = toys.gone(name)
                        pos, load = feel(arm)
                        held = away and (load >= 42 or pos >= 0.7) and not (moved and load < 60)
                        print(f"  카메라: {'원판에서 사라짐' if away else '아직 원판에 있음'}{', 다른 자리에 뭔가 보임' if moved else ''} / 손: 벌림 {pos}, 힘 {load}")
                    gave = False
                    if held and hand:
                        up = high(hand["shoulder_pan"], hand["wrist_roll"], toys.e["floor"]) or side
                        arm.go(up, slow, up, fix=False)
                        arm.go(hand, slow * 0.7, up, fix=False)
                        pos, load = feel(arm)
                        held = load >= 42 or pos >= 0.7    # 오는 길에 떨어뜨리지 않았는지
                        gave = held and hand_over(arm, toys, hand, on_give, on_wait)
                        arm.go(up, near, up, fix=False)
                    if not gave:
                        arm.go(side, slow, side, fix=False)
                        arm.go(down, slow * 0.7, side, tag="down")
                        pos, load = feel(arm)
                        held = held and (load >= 42 or pos >= 0.7)
                        if held and on_give and not hand:
                            on_give()
                        arm.grip(OPEN, 400, 0.6)
                        arm.go(side, near, side, fix=False)
                arm.go(rest, speed, None, fix=False)
            arm.check()
            return "ok" if held else "miss"
        except (Halt, KeyboardInterrupt) as e:
            arm.halted(str(e) or "Ctrl+C")
            return "stop"
    except ConnectionError as e:
        print(f"\n통신이 끊겼습니다: {str(e)[:150]}\n팔을 받치고 전원 스위치를 끄세요.")
        return "error"

def raised(pan, roll, floor):
    """피규어를 들어 보여 주는 자세. 팔을 접은 채로 높이 든다"""
    for h in (0.18, 0.16, 0.14, 0.12):
        for r in (0.17, 0.18, 0.16):
            for t in range(60, 25, -5):
                q = ik(r, 0, floor + h, t, roll)
                if q:
                    return {**q, "shoulder_pan": float(pan)}
    return high(pan, roll, floor)

def guard(arm, job):
    """움직이는 일을 멈춤 키와 함께 한다. job()의 답, 또는 'stop' / 'error'"""
    from arm import Halt
    try:
        try:
            with arm.key:
                return job()
        except (Halt, KeyboardInterrupt) as e:
            arm.halted(str(e) or "Ctrl+C")
            return "stop"
    except ConnectionError as e:
        print(f"\n통신이 끊겼습니다: {str(e)[:150]}\n팔을 받치고 전원 스위치를 끄세요.")
        return "error"

def lift(arm, name, p, toys, speed=SPEED):
    """집어서 들고 있는다. 'ok'는 손이나 카메라로 확인했을 때만. p["show"] = 들고 있는 자세"""
    import arm as body
    from arm import OPEN
    body.HOLD_LIMIT = HOLD
    near, slow = min(speed, 1.2), min(speed, 1.5)
    arm.width[name] = max(0.0, (p["width"] - CLOSED + 2 * toys.info["pad"]) / 0.39)
    arm.settle, arm.read_log, arm.lag = 15, [], 0.0
    rest, roll, pan = arm.m["common"]["rest"], p["over"]["wrist_roll"], p["high"]["shoulder_pan"]
    def job():
        print("  움직입니다. 멈추려면 아무 키나 누르세요", flush=True)
        arm.grip(OPEN, 400, 0)
        arm.go(p["high"], speed, None, fix=False)
        arm.go(p["over"], near, p["high"], tag="over")
        t0 = time.time()
        while arm.hand()[0] < OPEN - 5 and time.time() - t0 < 2:
            arm.wait(0.05)
        arm.go(p["grab"], near * 0.6, p["over"], tag="grab")
        arm.close(name)
        arm.go(p["over"], near * 0.7, p["over"], tag="lift")
        pos, load = feel(arm)
        arm.read_log = [pos, load]
        print(f"  손: 벌림 {pos}, 힘 {load}")
        arm.go(p["high"], near, p["high"], fix=False)
        ok = load >= 70 and pos >= 1.5
        if not ok and (pos >= 0.7 or load >= 42):          # 애매하면 옆으로 비켜서 카메라로 본다
            side = min((pan - 50, pan + 50), key=abs)
            aside = high(side, roll, toys.e["floor"])
            if aside:
                arm.go(aside, slow, aside, fix=False)
                arm.wait(0.3)
                away, moved = toys.gone(name)
                pos, load = feel(arm)
                ok = away and (load >= 42 or pos >= 0.7) and not (moved and load < 60)
                print(f"  카메라: {'원판에서 사라짐' if away else '아직 원판에 있음'} / 손: 벌림 {pos}, 힘 {load}")
                arm.go(p["high"], slow, p["high"], fix=False)
        if ok:
            p["show"] = raised(pan, roll, toys.e["floor"])
            arm.go(p["show"], near, p["high"], fix=False)
            return "ok"
        arm.go(p["over"], near, p["high"], fix=False)      # 혹시 물려 있으면 낮은 곳에서 놓는다
        arm.grip(OPEN, 400, 0.4)
        arm.go(p["high"], near, p["high"], fix=False)
        arm.go(rest, speed, None, fix=False)
        return "miss"
    arm.ready()
    return guard(arm, job)

def put_back(arm, p, speed=SPEED):
    """들고 있던 것을 집었던 자리에 도로 놓고 대기 자세로 간다"""
    from arm import OPEN
    near = min(speed, 1.2)
    def job():
        arm.go(p["high"], near, p["high"], fix=False)
        arm.go(p["over"], near, p["high"], tag="over")
        arm.go(p["grab"], near * 0.6, p["over"], tag="grab")
        arm.grip(OPEN, 400, 0.6)
        arm.go(p["over"], near, p["over"], fix=False)
        arm.go(p["high"], near, p["high"], fix=False)
        arm.go(arm.m["common"]["rest"], speed, None, fix=False)
        return "ok"
    out = guard(arm, job)
    if out == "ok":
        arm.check()
    return out

def ask_height(toys, name):
    while name not in toys.info["height"]:
        t = input(f"  {name}의 높이는 몇 mm예요? (원판에 놓인 그대로, 바닥에서 꼭대기까지) > ").lower().replace("mm", "").strip()
        try:
            v = float(t)
        except ValueError:
            continue
        if 12 <= v <= 60:
            toys.info["height"][name] = v
            toys.save()
        else:
            print("  12 ~ 60 사이로 적어 주세요")

def main(hands=True, speed=SPEED, teach=False):
    for f, w in ((EYE, "눈 맞추기 기록이 없습니다. python eye.py calib 큐브"), (KEY, "키가 없습니다 (~/.robot_key)")):
        if not os.path.exists(f):
            raise SystemExit(w)
    with open(EYE) as f:
        e = json.load(f)
    print(f"눈 맞추기: {e['time'][:16].replace('T', ' ')}, {len(e['err'])}곳, 오차 평균 {np.mean(e['err']):.1f}mm, 최대 {max(e['err']):.1f}mm")
    if len(e["err"]) < 12:
        raise SystemExit("예전 눈 맞추기 기록입니다. 새 15곳 결과가 저장되지 않았어요. 이 줄을 보내 주세요")
    toys, arm, n, good, sure = Toys(), None, 0, 0, set()    # sure = 자리가 맞는 것을 한 번 본 피규어
    try:
        if hands:
            from arm import Arm
            arm = Arm()
        if teach:
            teach_hand(toys, arm)
            return
        toys.cam.zone = toys.zone
        print("건네주기:", "손 위에" if toys.info.get("hand") else "바닥에 (손에 받으려면 python toy.py hand)")
        while True:
            v = input(f"손가락 패드 두께는 한쪽에 몇 mm예요? (안 붙였으면 0, 그대로면 엔터 = {toys.info['pad']:g}) > ").lower().replace("mm", "").strip()
            try:
                v = float(v) if v else toys.info["pad"]
            except ValueError:
                continue
            if 0 <= v <= 8:
                toys.info["pad"] = v
                toys.save()
                break
        print("화면: http://localhost:8000  (흰 선 안에 놓으면 집을 수 있습니다)")
        while True:
            t = input("\n피규어를 놓고 손을 뺀 뒤, 집을 이름을 치세요 (그냥 엔터 = 보기만, q = 끝) > ").strip()
            if t.lower() == "q":
                break
            t0 = time.time()
            try:
                why = toys.look()
            except Exception as e:
                print(f"  [AI 오류] {type(e).__name__}: {str(e)[:200]}\n  팔은 움직이지 않습니다")
                continue
            sec = time.time() - t0
            print(f"  보임: {', '.join(toys.found) or '없음'} ({sec:.1f}초)" + (f" / {why}" if why else ""))
            if not t:
                continue
            if t not in toys.found:
                print(f"  {t}이(가) 안 보여서 움직이지 않습니다")
                continue
            for m in toys.found:
                ask_height(toys, m)
            p = toys.grasp(t)
            if isinstance(p, str):
                print("  못 집어요:", p)
                continue
            print(f"  {t}: 로봇 좌표 ({p['xy'][0]:.0f}, {p['xy'][1]:.0f}) mm, 잡는 폭 {p['width']:.0f}mm, 손 돌리기 {p['turn']:.0f}도, 손끝 높이 {p['gap']:.0f}mm")
            if not arm:
                continue
            t1 = time.time()
            r = pick(arm, t, p, toys, ask=t not in sure, speed=speed)
            took = time.time() - t1
            if r == "ok":
                sure.add(t)
            print("결과:", {"ok": "성공", "miss": "놓침", "stop": "멈춤", "no": "취소함", "error": "통신 문제"}[r])
            if r in ("ok", "miss"):
                n, good = n + 1, good + (r == "ok")
                print(f"  {n}번 중 {good}번 성공, 이번에 {took:.0f}초 (빠르기 {speed})")
            new = not os.path.exists(LOG)
            with open(LOG, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "name", "x_mm", "y_mm", "width", "turn", "gap", "see_sec", "speed", "took_sec", "lag", "grip", "force", "result"])
                w.writerow([datetime.now().isoformat(timespec="seconds"), t, *np.round(p["xy"], 1), round(p["width"], 1), round(p["turn"]), round(p["gap"], 1), round(sec, 2), speed, round(took, 1), round(arm.lag, 1), *(arm.read_log or ['', ''])[:2], r])
            if r == "error":
                break
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        toys.cam.close()
        if arm:
            arm.end()

if __name__ == "__main__":
    a = sys.argv[1:]
    v = SPEED
    if a and a[0] not in ("see", "hand"):
        try:
            v = float(a[0])
        except ValueError:
            sys.exit(__doc__)
        if not 1.0 <= v <= 2.5:
            sys.exit("빠르기는 1.0 ~ 2.5 사이로 넣어 주세요")
    main(a[:1] != ["see"], v, a[:1] == ["hand"])
