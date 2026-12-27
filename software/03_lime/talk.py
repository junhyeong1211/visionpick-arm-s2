"""라임이: 듣고, 생각하고, 대답하고, 집어 준다.   실행: python talk.py"""
import csv, json, os, re, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from face import Face
from voice import Voice
from hear import Ear

# 줄 수 있는 물건. arm.py teach 로 동작을 저장한 것만 실제로 집을 수 있다.
KNOWN = {"귤": "달달한 과일. 단 게 먹고 싶거나 당이 떨어졌을 때 준다"}
LINE = {"귤": "네, 달달한 거 드릴게요!"}
NONE, CHAT = "없는 물건", "대화"
SPEED = 1.6            # 팔 빠르기. 1.0 = 처음 속도, 2.0 = 최대
XMAS = "크리스마스"                                   # 캐럴 + 트리 춤 (xmas.py)
XMAS_WORDS = r"크리스마스|캐[럴롤]|트리|징글|산타"
GIVE = "여기요~"
WELCOME = "아유, 뭘요~"
THANKS = r"고마|고맙|감사|땡큐|잘\s*먹"
LOCAL = "qwen3:8b"
KEY = os.path.expanduser("~/.robot_key")
LOG = os.path.expanduser("~/robotics/data/talk_log.csv")

class Brain:
    """~/.robot_key 가 있으면 Claude API, 없으면 내 PC 안의 AI(Ollama)를 쓴다."""
    def __init__(self, items, party=False):
        self.items, self.ai, self.log = items, None, []
        self.acts = [*items, *([XMAS] if party else []), NONE, CHAT]
        x = items[0] if items else "귤"
        table = {n: KNOWN.get(n, "") for n in items}
        fun = f'- 크리스마스 기분, 연말 분위기, 노래, 춤을 보여 달라고 하면 "{XMAS}"를 고른다.\n' if party else ""
        self.rules = f"""너는 책상 위 작은 로봇팔이고 이름은 라임이다. 밝고 귀엽지만 말은 짧게 한다.
주인의 말을 듣고 action을 하나만 고른다.
지금 집을 수 있는 물건: {json.dumps(table, ensure_ascii=False)}
- 주인이 그 물건을 달라, 집어 달라, 먹고 싶다고 하면 그 이름을 고른다. 돌려 말해도 뜻을 헤아린다.
- 방금 것 말고 다른 것을 달라고 하면 다른 물건을 고르고, 다른 물건이 없으면 "{NONE}"을 고른다.
- 목록에 없는 것을 달라고 하면 "{NONE}"을 고른다.
- 물건을 달라는 말이 아니면 "{CHAT}"를 고른다. 물건 이름이 나와도 질문이면 "{CHAT}"다.
{fun}- say는 짧은 존댓말 한 문장. 너는 물건을 주는 쪽이라 "드릴게요", "드릴까요?"라고 말한다.
- 예: "아 라임아, 당 떨어진다" -> say "네, 달달한 거 드릴게요!", action {x}
- 예: "{x} 줄래?" -> say "네, {x} 드릴게요!", action {x}
- 예: "초밥 줘" -> say "초밥은 지금 없어요.", action {NONE}
- 예: "너 이름이 뭐야?" -> say "저는 라임이예요!", action {CHAT}"""
        self.schema = {"type": "object",
                       "properties": {"say": {"type": "string"},
                                      "action": {"type": "string", "enum": self.acts}},
                       "required": ["say", "action"], "additionalProperties": False}
        if os.path.exists(KEY):
            import anthropic
            self.ai = anthropic.Anthropic(api_key=open(KEY).read().strip(), timeout=8, max_retries=0)
            print("AI: Claude API")
        else:
            print("AI: 내 PC")
            try:
                self.local("준비됐니?", 120)
            except Exception as e:
                sys.exit(f"PC AI를 못 불렀습니다: {e}")

    def local(self, prompt, wait):
        body = {"model": LOCAL, "stream": False, "think": False, "keep_alive": "60m",
                "format": self.schema, "options": {"temperature": 0},
                "messages": [{"role": "system", "content": self.rules}, {"role": "user", "content": prompt}]}
        q = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(),
                                   {"Content-Type": "application/json"})
        with urllib.request.urlopen(q, timeout=wait) as r:
            return json.load(r)["message"]["content"]

    def claude(self, prompt):
        r = self.ai.messages.create(
            model="claude-haiku-5-5", max_tokens=1000, system=self.rules,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": self.schema}},
            messages=[{"role": "user", "content": prompt}])
        return next(b.text for b in r.content if b.type == "text")

    def think(self, text):
        """(할 말, 고른 것). 문제가 생기면 고른 것은 None이고 팔은 움직이지 않는다."""
        past = "\n".join(self.log[-8:]) or "(없음)"
        try:
            prompt = f"지난 대화:\n{past}\n\n주인의 말: {text}"
            d = json.loads(self.claude(prompt) if self.ai else self.local(prompt, 8))
            say, action = str(d["say"]).strip(), d["action"]
            if action not in self.acts:
                raise ValueError(action)
        except Exception as e:
            print(f"  [AI 오류] {type(e).__name__}: {str(e)[:200]}")
            return "잠깐 문제가 생겼어요.", None
        say = re.sub(r"(줄래|주실래)요?[?]?", "드릴까요?", say)          # 말과 행동이 어긋나지 않게
        if action in self.items:
            say = LINE.get(action, f"네, {action} 드릴게요!")
        elif action == NONE and re.search("드릴게|가져다|드릴까", say):
            say = "그건 지금 없어요."
        elif action == CHAT and "드릴게" in say:
            say = "뭘 드릴까요?"
        self.log += [f"주인: {text}", f"라임이: {say} (고른 것: {action})"]
        return say, action

def save(row):
    new = not os.path.exists(LOG)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "heard", "action", "result", "think_sec", "arm_sec"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), *row])

def connect_arm():
    try:
        from arm import Arm
        a = Arm()
        print("팔: 연결됨 / 집을 수 있는 것:", ", ".join(n for n in KNOWN if n in a.names()) or "없음 (python arm.py teach 귤)")
        return a
    except Exception as e:
        print(f"팔: 연결 안 됨 ({type(e).__name__}). 말만 합니다. 12V와 USB를 확인하세요")
        return None

def connect_eye():
    """눈을 맞춰 뒀으면 아무 데나, 아니면 티칭한 자리에서만 집는다."""
    try:
        from eye import EYE, Eye
        if not os.path.exists(EYE):
            print("눈: 아직 안 맞춤. 물건을 티칭한 자리에 놓으세요")
            return None
        e = Eye(list(KNOWN)[0])
        if e.cam.what or e.cam.learn(e.name):
            print("눈: 연결됨. 흰 선 안 아무 데나 놓으세요 (http://localhost:8000)")
            return e
        e.cam.close()
    except (Exception, SystemExit) as e:
        print(f"눈: 연결 안 됨 ({str(e)[:100]})")
    print("  물건을 티칭한 자리에 놓으세요")
    return None

def main():
    arm = connect_arm()
    eye = connect_eye() if arm else None
    try:
        face = Face()
        can = [n for n in KNOWN if arm and n in arm.names()]
        party = bool(arm) and "큐브" in arm.names() and os.path.exists(os.path.expanduser("~/robotics/data/tree.json"))
        brain, voice, ear = Brain(can, party), Voice(face), Ear()
        for w in (*LINE.values(), GIVE, WELCOME, "앗, 다시 할게요!", "앗, 놓쳤어요."):
            voice.say(w, play=False)                   # 미리 만들어 두면 바로 나온다
        if party:
            import xmas
            xmas.load(voice)                           # 노래를 미리 만들어 둔다
            arm.cube = False
            if input("큐브를 티칭한 자리에 놓고 엔터 = 집어 들고 대기, n = 그냥 시작 > ").strip().lower() != "n":
                print("큐브:", {"ok": "들고 대기 중", "miss": "놓쳤어요", "stop": "멈췄어요", "error": "통신 문제"}[xmas.hold(arm)])
            print('이제 "라임아, 트리 만들어 줘"라고 말하세요')
        mouth = ThreadPoolExecutor(1)                  # 팔이 움직이는 동안 말하는 담당
        print("\n엔터 = 마이크로 말하기 / 글자로 쳐도 됨 / q = 끝 / 팔이 움직일 때 아무 키 = 멈춤")
        while True:
            text = input("나 > ").strip()
            if text.lower() == "q":
                break
            if not text:
                text = ear.listen()
                print("들은 말 >", text or "(못 들었어요)")
            if not text:
                continue
            if re.search(THANKS, text) and not re.search(r"줘|주라|주세요|줄래|더 |또 ", text):
                print("라임이 >", WELCOME)
                voice.say(WELCOME)
                continue
            face.send("find")
            t = time.time()
            say, action = ("", XMAS) if party and re.search(XMAS_WORDS, text) else brain.think(text)
            think, moved, result = time.time() - t, 0.0, "-"
            if action == XMAS:
                print("라임이 > 네! 트리 만들어 드릴게요!")
                t = time.time()
                result = xmas.show(arm, face, voice, ear)
                emo, say = xmas.SAY[result]
                brain.log.append(f"주인: {text} / 결과: 캐럴 춤 {result}")
                face.send(emo)
                if say:
                    print("라임이 >", say)
                    voice.say(say)
                save([text, action, result, round(think, 1), round(time.time() - t, 1)])
                if result == "error":
                    break
                continue
            if party and arm.cube and action in can:       # 큐브를 든 손으로는 다른 걸 못 집는다
                say, action = "지금은 큐브를 들고 있어요.", None
            at = None
            if eye and action in can:                  # 말하기 전에 먼저 눈으로 확인
                at, why = eye.target(arm.m["items"][action])
                if not at:
                    say, action = f"{action}이 {why}." if why.startswith(("안", "너무")) else "거기는 손이 안 닿아요.", None
                    brain.log.append("결과: 못 줬다")
            print("라임이 >", say)
            if action in can:
                jobs = [mouth.submit(voice.say, say)]  # 말하면서 움직인다
                def thanks():                          # 팔이 돌아가는 동안 "고마워"를 기다린다
                    heard, end = "", time.time() + 8
                    while not heard and time.time() < end:     # 모터 소리에 끊기면 다시 듣는다
                        heard = ear.listen(wait_sec=6, quiet_sec=0.6)
                    print("들은 말 >", heard or "(못 들었어요)")
                    if re.search(THANKS, heard):
                        print("라임이 >", WELCOME)
                        face.send("ok")
                        voice.say(WELCOME)
                        brain.log.append(f"주인: {heard} / 라임이: {WELCOME}")
                def give():
                    print("라임이 >", GIVE)
                    jobs.extend([mouth.submit(face.send, "ok"), mouth.submit(voice.say, GIVE), mouth.submit(thanks)])
                t = time.time()
                result = arm.run(action, SPEED, give, at)
                if result == "miss" and eye:           # 놓치면 다시 보고 한 번 더
                    at, why = eye.target(arm.m["items"][action])
                    if at:
                        jobs.append(mouth.submit(voice.say, "앗, 다시 할게요!"))
                        result = arm.run(action, SPEED, give, at)
                moved = time.time() - t
                for j in jobs:
                    j.result()
                emo, say, note = {"ok": ("", "", "집어서 줬다"),
                                  "miss": ("no", "앗, 놓쳤어요.", "놓쳤다"),
                                  "stop": ("idle", "멈췄어요.", "주인이 멈췄다"),
                                  "error": ("no", "팔이 이상해요.", "팔 고장")}[result]
                brain.log.append(f"결과: {note}")
                if say:
                    print("라임이 >", say)
                if emo:
                    face.send(emo)
            else:
                face.send("idle" if action == CHAT else "no")
            if say:
                voice.say(say)
            save([text, action, result, round(think, 1), round(moved, 1)])
            if result == "error":
                break
        face.send("idle")
        if party and arm.cube:
            xmas.put_back(arm)
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        if eye:
            eye.cam.close()
        if arm:
            arm.end()

if __name__ == "__main__":
    main()

# v4 적용
