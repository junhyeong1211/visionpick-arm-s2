"""라임이가 카메라로 보고 이름을 맞힌다 (Claude). 팔과 얼굴은 안 쓴다
  python look.py
화면은 브라우저 http://localhost:8000    기록은 ~/robotics/data/look
"""
import base64, csv, glob, json, os, time
from datetime import datetime
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from eye import Camera, DATA, EYE

KEY, OUT = os.path.expanduser("~/.robot_key"), f"{DATA}/look"
MODEL = "claude-haiku-5-5"
LIME, NAVY = (198, 255, 61), (10, 15, 30)
RULES = """너는 책상 위 작은 로봇팔 라임이다. 위에서 내려다본 카메라 사진을 본다.
- items: 둥근 원판 위에 놓인 물건만 하나씩 적는다. 원판, 책상, 로봇 몸, 전선, 테이프는 빼고 사람이 올려놓은 물건만 적는다.
- name: 한국어 이름. 캐릭터면 캐릭터 이름을 적는다. 확실하지 않으면 지어내지 말고 보이는 대로 적는다 (예: 파란 인형).
- sure: 이름이 확실하면 true, 짐작이면 false.
- x1, y1, x2, y2: 물건을 딱 감싸는 네모의 왼쪽 위와 오른쪽 아래 (사진의 픽셀. 사진은 가로 1280, 세로 720).
- cutest: items 중 네가 보기에 제일 귀여운 것의 순서 번호 (첫 번째가 0). 물건이 없으면 -1.
- why: 귀여운 까닭을 짧은 존댓말 한 문장으로."""
NUM = {"type": "integer"}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["items", "cutest", "why"], "properties": {
    "items": {"type": "array", "items": {"type": "object", "additionalProperties": False,
              "required": ["name", "sure", "x1", "y1", "x2", "y2"],
              "properties": {"name": {"type": "string"}, "sure": {"type": "boolean"}, "x1": NUM, "y1": NUM, "x2": NUM, "y2": NUM}}},
    "cutest": NUM, "why": {"type": "string"}}}

def font(size):
    for p in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", *glob.glob("/usr/share/fonts/**/Nanum*Bold.ttf", recursive=True),
              *glob.glob("/usr/share/fonts/**/*CJK*", recursive=True)):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return None

def tag(text, f):
    """이름표 그림 (BGR)"""
    l, t, r, b = f.getbbox(text)
    im = Image.new("RGB", (r - l + 28, b - t + 20), NAVY)
    ImageDraw.Draw(im).text((14 - l, 10 - t), text, font=f, fill=LIME)
    return np.array(im)[:, :, ::-1]

class View(Camera):
    """찾은 물건에 네모와 이름표를 붙여 보여 주는 카메라"""
    labels, zone, marks = (), None, ()                    # (네모, 이름표), 팔이 닿는 곳, 손가락이 내려갈 자리
    def loop(self):
        while self.alive:
            ok, img = self.cap.read()
            if not ok:
                time.sleep(0.05)
                continue
            self.raw, self.count = img.copy(), self.count + 1
            if self.zone is not None:
                cv2.polylines(img, [self.zone.reshape(-1, 1, 2)], True, (255, 255, 255), 2, cv2.LINE_AA)
            for q in self.marks:
                cv2.polylines(img, [q.reshape(-1, 1, 2)], True, (255, 160, 60), 3, cv2.LINE_AA)
            for (x1, y1, x2, y2), pic in self.labels:
                cv2.rectangle(img, (x1, y1), (x2, y2), LIME[::-1], 4)
                h, w = pic.shape[:2]
                x, y = min(max(x1, 0), 1280 - w), y1 - h - 6 if y1 - h - 6 >= 0 else min(y2 + 6, 720 - h)
                img[y:y + h, x:x + w] = pic
            cv2.putText(img, self.note, (30, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.4, LIME[::-1], 3, cv2.LINE_AA)
            self.jpg = cv2.imencode(".jpg", img)[1].tobytes()

class Look:
    def __init__(self):
        import anthropic
        with open(KEY) as f:
            self.ai = anthropic.Anthropic(api_key=f.read().strip(), timeout=20, max_retries=0)
    def __call__(self, img, hint=""):
        """사진 -> Claude의 답. 이상한 답이면 오류를 낸다"""
        pic = base64.b64encode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()).decode()
        ask = "뭐가 보여?" + (f" (원판 위 물건은 이 중에 있다: {hint})" if hint else "")
        r = self.ai.messages.create(
            model=MODEL, max_tokens=2000, system=RULES,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": pic}},
                {"type": "text", "text": ask}]}])
        d = json.loads(next(b.text for b in r.content if b.type == "text"))
        good = []
        for i, o in enumerate(d["items"]):
            o["best"] = i == d["cutest"]
            o["box"] = [min(max(int(o[k]), 0), m) for k, m in (("x1", 1279), ("y1", 719), ("x2", 1279), ("y2", 719))]
            if o["box"][2] - o["box"][0] > 5 and o["box"][3] - o["box"][1] > 5:
                good.append(o)
        return good, d["why"], (r.usage.input_tokens, r.usage.output_tokens)

def main():
    if not os.path.exists(KEY):
        raise SystemExit("키가 없습니다 (~/.robot_key)")
    os.makedirs(OUT, exist_ok=True)
    focus = None
    if os.path.exists(EYE):
        with open(EYE) as f:
            focus = json.load(f)["focus"]
    look, f, hint, n = Look(), font(38), "", 0
    if not f:
        print("(한글 글꼴이 없어 화면에는 번호만 나옵니다)")
    cam = View(focus)
    print("화면: http://localhost:8000\n원판 위에 물건만 두고, 팔과 손은 화면에서 빼 주세요. 사진은 Claude로 보내집니다")
    try:
        while True:
            t = input("\n엔터 = 뭐가 보여? / 힌트 이름,이름 = 이름 알려 주기 / 힌트 = 지우기 / q = 끝 > ").strip()
            if t.lower() == "q":
                break
            if t.startswith("힌트"):
                hint = t[2:].strip()
                print("  힌트:", hint or "없음")
                continue
            cam.labels, cam.note = (), ""
            img, t0 = cam.frame(5), time.time()
            try:
                items, why, tok = look(img, hint)
            except Exception as e:
                print(f"  [오류] {type(e).__name__}: {str(e)[:200]}")
                continue
            sec, n = time.time() - t0, n + 1
            if f:
                cam.labels = [(o["box"], tag(o["name"], f)) for o in items]
            else:
                cam.labels = [(o["box"], np.zeros((1, 1, 3), np.uint8)) for o in items]
            print(f"  라임이가 본 것 {len(items)}개 ({sec:.1f}초, 힌트 {'있음' if hint else '없음'})")
            for i, o in enumerate(items):
                print(f"    {i + 1}. {o['name']}" + ("" if o["sure"] else "  (짐작)") + ("   <- 제일 귀여움" if o["best"] else ""))
            print("  이유:", why)
            ok = input("  이름이 맞은 건 몇 개예요? (숫자) > ").strip()
            name = datetime.now().strftime("%m%d_%H%M%S")
            cv2.imwrite(f"{OUT}/{name}.jpg", img)
            log, new = f"{OUT}/look_log.csv", not os.path.exists(f"{OUT}/look_log.csv")
            with open(log, "a", newline="") as g:
                w = csv.writer(g)
                if new:
                    w.writerow(["photo", "hint", "sec", "names", "boxes", "cutest", "why", "right", "tokens_in", "tokens_out"])
                w.writerow([name, hint, round(sec, 2), "/".join(o["name"] for o in items), json.dumps([o["box"] for o in items]),
                            next((o["name"] for o in items if o["best"]), ""), why, ok, *tok])
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        cam.close()
        print(f"{n}번 봤습니다. 사진과 기록: {OUT}")

if __name__ == "__main__":
    main()
