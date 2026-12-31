"""흰 접시 위의 검정 초밥(블록)을 라임이 팔로 집는다
  python sushi.py see      팔 없이, 카메라가 블록을 잘 찾는지만 본다 (처음은 이걸로)
  python sushi.py height   손이 내려가는 높이를 눈으로 보며 정해 저장한다 (접시를 치면 이걸로)
  python sushi.py          멈춘 블록 1 ~ 4번을 하나씩 집는다. 원판은 안 돈다
  python sushi.py 0.5      0.5rpm으로 도는 블록을 집는다 (멈춘 것이 다 된 다음에)
화면은 브라우저 http://localhost:8000    움직이는 동안 아무 키 = 멈춤
"""
import builtins, csv, json, os, sys, time
from datetime import datetime
import cv2
import numpy as np
import catch
import spin
from catch import NEAR, FAR, SKEW, Catch, Place
from eye import DATA, EYE, edge, warp
from spin import WHITE, Watch, to_mm
from toy import feel

LOG, SET, SPIN = f"{DATA}/sushi_still.csv", f"{DATA}/sushi.json", f"{DATA}/sushi_spin.csv"
HELD = 0.65, 42                                         # 이 벌림이나 힘 이상이면 잡은 것. 빈손 0.5 / 36까지, 낮은 3번 블록은 0.7 / 44였다 (12/31)
LOW, TOP = 6, 24                                        # 손끝 높이를 정할 수 있는 범위 (원판에서 mm, 계산값)
BLOCK = {1: "기준 52x30x28", 2: "넓은 52x34x28", 3: "낮은 52x30x22", 4: "짧은 44x30x28"}
FEEL = {"": "이상적", "2": "불안하게 성공", "3": "실패"}
WORDS = (("손가락이 큐브의 안쪽과 바깥쪽(중심 쪽, 테두리 쪽)에", "손가락 두 개가 블록의 긴 옆면 양쪽에"), ("큐브가", "블록이"), ("큐브를", "블록을"), ("큐브는", "블록은"), ("큐브", "블록"), ("한 면이 원판 가운데를 똑바로 보게", "긴 쪽이 도는 방향을 보게"), ("한 면이 원판 가운데를 보게", "긴 쪽이 도는 방향을 보게"))

def say(text):
    for a, b in WORDS:
        text = text.replace(a, b)
    return text

# ---------------- 검정 블록 찾기 ----------------
def spot_black(img, mask, size):
    """둘레보다 훨씬 어두운 네모. (화면 x, y, 짧은 쪽의 각도, 지름, 테두리) 또는 None. size = 1350mm2가 차지할 넓이(px)"""
    x0, y0, w, h = cv2.boundingRect(mask)
    on = mask[y0:y0 + h, x0:x0 + w] > 0
    g = cv2.GaussianBlur(img[y0:y0 + h, x0:x0 + w], (5, 5), 0).max(axis=2)          # 가장 밝은 색으로 봐야 짙은 색과 검정이 갈린다
    v = g[::4, ::4][on[::4, ::4]]
    lo, hi = np.percentile(v, 1.5), np.median(v)
    if lo > 0.6 * hi:
        return None
    m = ((g < min(lo + 0.42 * (hi - lo), 110)) & on).astype(np.uint8)
    m = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8)), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    best, score = None, 0
    for c in cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        a = cv2.contourArea(c)
        (x, y), (p, q), deg = cv2.minAreaRect(c)
        if 0.7 < a / size < 3.6 and 0.4 < min(p, q) / max(p, q, 1) and a > 0.74 * p * q and a > score:
            best, score = (x + x0, y + y0, deg if p <= q else deg + 90, (p + q) / 2, c + [x0, y0]), a
    return best

class Eyes(Watch):
    def look(self, n=12):
        """멈춘 블록의 화면 (x, y, 짧은 쪽의 각도, 지름). 네모가 180도마다 같으므로 큐브와 다르게 평균 낸다"""
        got, last, end = [], self.count + 3, time.time() + 2
        while len(got) < n and time.time() < end:
            if self.count > last:
                last = self.count
                if self.seen:
                    got.append(self.seen[:4])
            time.sleep(0.005)
        g = np.array(got)
        if len(got) < n or g[:, :2].std(axis=0).max() > 2:
            return None
        t = np.radians(g[:, 2]) * 2
        return (*np.median(g[:, :2], axis=0), float(np.degrees(np.arctan2(np.sin(t).mean(), np.cos(t).mean())) / 2), float(np.median(g[:, 3])))

class Area(Place):
    """멈춘 블록을 놓을 곳: 흰 선만"""
    def __call__(self, img, t, s):
        cv2.polylines(img, [self.area], True, WHITE, 3, cv2.LINE_AA)
        self.cam.note = "OK" if s else "no block"

class Sushi(Catch):
    block, felt = 1, (0.0, 0)
    def grips(self):
        self.felt = pos, load = feel(self.arm)
        ok = pos >= HELD[0] or load >= HELD[1]
        print(f"  손: 벌림 {pos}, 힘 {load} -> {'잡고 있음' if ok else '빈손'}" + (" (아슬아슬한 값)" if ok and pos < 0.9 and load < 50 else ""))
        return ok
    def seen(self):
        """멈춘 블록의 (자리 mm, 중심에서 본 방향, 거리, 비스듬한 각도). 짧은 쪽이 원판 중심을 보면 0도, 긴 쪽이 보면 90도"""
        s = self.cam.look()
        if s is None:
            return None
        xy = to_mm(s[:2], self.m)[0]
        d = xy - self.m["c"]
        a = np.arctan2(d[1], d[0])
        return xy, a, float(np.hypot(*d)), catch.turn180(edge(self.H, *s[:3]) - np.degrees(a))
    def size(self):
        """화면에서 잰 (짧은 쪽, 긴 쪽) mm. 옆면이 함께 보여 진짜보다 조금 크다"""
        s = self.cam.seen
        if not s:
            return 0, 0
        p = warp(self.H, cv2.boxPoints(cv2.minAreaRect(s[4])))
        return sorted((float(np.linalg.norm(p[0] - p[1])), float(np.linalg.norm(p[1] - p[2]))))
    def wrong(self, s, free=False):
        """놓은 자리가 안 되면 까닭. free = 멈춘 블록: 흰 선 안이면 어디든, 어느 각도든 된다"""
        if not s:
            return "블록이 안 보여요. 흰 접시 위에 놓고 손을 뺀 뒤 다시 해 주세요"
        if free:
            if cv2.pointPolygonTest(self.hull, (float(s[0][0]), float(s[0][1])), True) < 0:
                return "화면의 흰 선 밖이라 팔이 안 닿아요. 흰 선 안의 접시로 옮겨 주세요"
            return "" if self.hand(s[0], s[1], s[3], self.sign) else "이 각도로는 손목이 안 돌아가요. 블록을 조금 돌려 주세요"
        if abs(s[3]) > 45:
            return "긴 쪽이 원판 가운데를 보고 있어요. 접시를 90도 돌려서, 긴 쪽이 도는 방향을 보게 해 주세요"
        if abs(s[3]) > SKEW:
            return f"{s[3]:+.0f}도 비스듬해요. 긴 쪽이 도는 방향을 똑바로 보게 돌려 주세요"
        if not NEAR <= s[2] <= FAR:
            return f"중심에서 {s[2] / 10:.1f}cm예요. 블록이 라임색 두 동그라미 사이(5.0 ~ 7.2cm)에 오게 접시를 옮겨 주세요"
        return ""
    def place(self, text, free=False):
        """놓을 때까지 묻는다. (집을 자세, 본 것) 또는 None"""
        self.cam.look_at(self.m)
        self.cam.draw = Area(self.cam, self.m, self.hull) if free else Place(self.cam, self.m, self.hull)
        while True:
            if input(text).strip().lower() == "q":
                return None
            s = self.seen()
            why = self.wrong(s, free)
            if not why:
                xy, a, r, skew = s
                w, l = self.size()
                print(f"  찾음: 로봇 좌표 ({xy[0]:.0f}, {xy[1]:.0f}) mm, 중심에서 {r / 10:.1f}cm, 비스듬한 정도 {skew:+.0f}도, 화면에서 잰 크기 {l:.0f} x {w:.0f}mm")
                if cv2.pointPolygonTest(self.hull, (float(xy[0]), float(xy[1])), True) < 0:
                    why = "흰 선 밖이에요. 로봇 쪽으로 조금 돌려 놓아 주세요"
                else:
                    p = self.hand(xy, a, skew, self.sign)
                    if p:
                        return p, s
                    why = "거기는 손이 안 닿아요. 조금 옮겨 주세요"
            print(" ", why)
    def practice(self):
        """도는 블록을 하기 전에 멈춘 블록을 한 번 집어 자리와 시간을 잰다"""
        got = self.place("\n[1] 멈춘 블록 연습. 접시와 블록을 화면의 흰 선 안에 놓고, 손을 뺀 뒤 엔터 > ")
        if not got:
            return "no"
        self.arm.ready()
        r, out = self.once(got[0], True)
        if r == "ok":
            self.took = out
            self.arm.check()
            print("  -> 멈춘 블록 집기 성공. 블록은 그 자리에 두세요")
        elif r == "miss":
            print("  -> 멈춘 블록을 놓쳤습니다. 도는 블록으로 넘어가지 않습니다. 이 화면을 보내 주세요")
        return r
    def once(self, p, ask):
        """멈춘 블록 한 번. (결과, 잰 것)"""
        got = {}
        def job():
            print("  움직입니다. 멈추려면 아무 키나 누르세요", flush=True)
            pre = self.ready(p)
            out = self.strike(p, ask=ask)
            if out is None:
                self.home(p, False)
                return "no"
            got.update(out, pre=pre, pos=self.felt[0], load=self.felt[1])
            return "ok" if self.home(p, out["held"]) else "miss"
        return self.guard(job), got
    def height(self):
        """블록 위에서 2mm씩 내려가며 손끝 높이를 정한다. 저장했으면 mm, 아니면 None"""
        got = self.place("\n접시에 1번 블록을 올려 화면의 흰 선 안에 놓고, 손을 뺀 뒤 엔터, q = 끝 > ", True)
        if not got:
            return None
        self.arm.ready()
        (xy, a, _, skew), p, out = got[1], got[0], {}
        steps = {}
        for g in range(LOW, TOP + 1):
            catch.GAP = g / 1000
            q = self.hand(xy, a, skew, self.sign)
            if q and max(abs(q["grab"][j] - p["grab"][j]) for j in ("shoulder_pan", "wrist_roll")) < 1:
                steps[g] = q["grab"]
        if TOP not in steps:
            print("  이 자리에서는 높이를 못 바꿔요. 접시를 흰 선 가운데 쪽으로 옮겨 주세요")
            return None
        def job():
            arm, g = self.arm, TOP
            print("  움직입니다. 멈추려면 아무 키나 누르세요", flush=True)
            self.ready(p)
            arm.go(p["over"], 0.8, p["far"], tag="over")
            arm.go(steps[g], 0.4, p["over"], tag="grab")
            while True:
                arm.key.__exit__()
                try:
                    v = input(f"  지금 {g}mm. 엔터 = 2mm 내리기, u = 2mm 올리기, s = 이 높이로 저장, q = 취소 > ").strip().lower()
                finally:
                    arm.key.__enter__()
                if v in ("s", "q"):
                    out["mm"] = g if v == "s" else None
                    break
                n = g + (2 if v == "u" else -2 if v == "" else 0)
                if n not in steps:
                    print("  더는 못 가요")
                    continue
                if n != g:
                    g = n
                    arm.go(steps[g], 0.3, p["over"], tag="grab")
            self.home(p, False)
            return "ok"
        return out.get("mm") if self.guard(job) == "ok" else None
    def attempt(self):
        while True:
            v = input(f"  지금 올려 둔 블록 번호는? (1 ~ 4, 엔터 = {self.block}번) > ").strip()
            if v in ("", "1", "2", "3", "4"):
                self.block = int(v or self.block)
                break
        why = self.wrong(self.seen())                   # 돌리기 전에 놓은 모양부터 본다
        return ("again", {"say": why}) if why else super().attempt()

    def write(self, r, info, err, why, film):
        super().write(r, info, err, why, film)
        new = not os.path.exists(SPIN)
        with open(SPIN, "a", newline="") as f:
            c = csv.writer(f)
            if new:
                c.writerow(["time", "rpm", "block", "r_mm", "skew_deg", "error_mm", "robot", "user", "why", "pos", "load", "gap_mm"])
            c.writerow([datetime.now().isoformat(timespec="seconds"), self.rpm, self.block, round(info["r"], 1), round(self.skew, 1), "" if err is None else round(err, 1),
                        r, int(why == ""), why, *self.felt, round(catch.GAP * 1000)])

def note(n, r, out, s, how):
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="") as f:
        c = csv.writer(f)
        if new:
            c.writerow(["time", "block", "robot", "user", "r_mm", "skew_deg", "touch_s", "close_s", "pos", "load"])
        c.writerow([datetime.now().isoformat(timespec="seconds"), n, r, how, round(s[2], 1), round(s[3], 1), *(round(float(out.get(k, 0)), 2) for k in ("touch", "close", "pos", "load"))])

def see():
    """카메라만 켜고 블록을 찾아 본다"""
    c = Sushi(0.5)
    c.cam = Eyes(c.e["focus"])
    try:
        c.cam.look_at(c.m)
        c.cam.draw = Area(c.cam, c.m, c.hull)
        print("화면: http://localhost:8000  파란 테두리가 검정 블록을 딱 맞게 두르면 잘 찾은 것입니다")
        for n in BLOCK:
            if input(f"\n{n}번 블록({BLOCK[n]}, 점 {n}개)을 흰 접시에 올리고 손을 뺀 뒤 엔터, q = 끝 > ").strip().lower() == "q":
                break
            s = c.seen()
            path = f"{DATA}/sushi_see_{n}.jpg"
            with open(path, "wb") as f:
                f.write(c.cam.jpg)
            if not s:
                print(f"  못 찾았어요. 이 사진을 보내 주세요: {path}")
                continue
            w, l = c.size()
            print(f"  찾음: 화면에서 잰 크기 {l:.0f} x {w:.0f}mm, 중심에서 {s[2] / 10:.1f}cm, 비스듬한 정도 {s[3]:+.0f}도")
            print("  ->", c.wrong(s, True) or "팔이 집을 수 있는 자리예요", f"(사진: {path})")
    except KeyboardInterrupt:
        pass
    finally:
        c.cam.close()

def tune():
    """손끝 높이 정하기"""
    from arm import Arm
    c = Sushi(0.5)
    try:
        c.arm = Arm()
        c.cam = Eyes(c.e["focus"])
        print("팔과 카메라 연결됨. 화면: http://localhost:8000")
        mm = c.height()
        if mm:
            with open(SET, "w") as f:
                json.dump({"gap": mm / 1000, "time": datetime.now().isoformat(timespec="seconds")}, f)
            print(f"  저장했습니다: {mm}mm. 다음은 python sushi.py")
        else:
            print("  저장하지 않았습니다")
    except KeyboardInterrupt:
        print("\n멈춤: Ctrl+C")
    except ConnectionError as e:
        print(f"\n연결 문제: {str(e)[:150]}")
    finally:
        if c.cam:
            c.cam.close()
        if c.arm:
            c.arm.end()

def still():
    """멈춘 블록 1 ~ 4번을 하나씩"""
    from arm import Arm
    c = Sushi(0.5)
    rows, asked = [], False
    try:
        c.arm = Arm()
        print(f"팔 연결됨. 손끝 높이 {catch.GAP * 1000:.0f}mm")
        c.cam = Eyes(c.e["focus"])
        print("카메라 켜짐. 화면: http://localhost:8000")
        n = 1
        while n in BLOCK:
            got = c.place(f"\n[{n}번 블록] {BLOCK[n]} (윗면 점 {n}개). 화면의 흰 선 안에 있는 접시에 아무 데나, 아무 각도로 놓고, 손을 뺀 뒤 엔터, q = 끝 > ", True)
            if not got:
                break
            c.arm.ready()
            r, out = c.once(got[0], not asked)
            if r == "error":
                break
            if r in ("no", "stop"):
                continue
            asked = True
            while True:
                a = input(f"  로봇 판단: {'잡음' if r == 'ok' else '놓침'}. 눈으로 본 결과는? 엔터 = 이상적, 2 = 불안하게 성공, 3 = 실패 > " if r == "ok"
                          else "  로봇 판단: 놓침. 눈으로 본 결과는? 1 = 사실은 이상적으로 잡음, 2 = 불안하게 성공, 3 = 실패 > ").strip()
                if a in FEEL and (a or r == "ok"):
                    break
                if a == "1":
                    a = ""
                    break
            note(n, r, out, got[1], FEEL[a])
            rows.append((n, FEEL[a], out))
            n += 1
        c.arm.check()
    except KeyboardInterrupt:
        print("\n멈춤: Ctrl+C")
    except ConnectionError as e:
        print(f"\n연결 문제: {str(e)[:150]}")
    finally:
        if c.cam:
            c.cam.close()
        if rows:
            print(f"\n멈춘 블록: {len(rows)}개 중 {sum(h != '실패' for _, h, _ in rows)}개 성공")
            for n, h, o in rows:
                print(f"  {n}번 {BLOCK[n]}: {h}, 벌림 {o['pos']}, 힘 {o['load']}, 닿기까지 {o['touch']:.1f}초")
        if c.arm:
            c.arm.end()

# 도는 큐브 프로그램을 그대로 쓰되, 찾는 눈과 말만 블록으로 바꾼다
spin.spot_cube = spot_black
catch.Catch, catch.Watch = Sushi, Eyes
catch.GAP = 0.014                                       # 손끝 높이 (원판에서). 10mm로는 접시를 쳤다 (12/31). height로 정한 값이 있으면 그걸 쓴다
if os.path.exists(SET):
    with open(SET) as f:
        catch.GAP = json.load(f)["gap"]
catch.LOG, catch.FILM = f"{DATA}/sushi_log.csv", f"{DATA}/sushi"
catch.print = lambda *a, **k: builtins.print(*(say(v) if isinstance(v, str) else v for v in a), **k)
catch.input = lambda t="": builtins.input(say(t))

if __name__ == "__main__":
    a = sys.argv[1:]
    if not os.path.exists(EYE):
        raise SystemExit("눈 맞추기 기록이 없습니다. python eye.py calib 큐브 가 먼저입니다")
    if not a:
        still()
    elif a[0] == "see":
        see()
    elif a[0] == "height":
        tune()
    else:
        try:
            v = float(a[0])
        except ValueError:
            raise SystemExit(__doc__)
        if not 0.3 <= abs(v) <= 2:
            raise SystemExit("속도는 0.3 ~ 2 사이로 해 주세요")
        catch.main(v)
