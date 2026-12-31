"""라임이와 계속 대화하기: 보고, 스스로 고르고, 집어 들고, 이유를 말한다
  python show.py          엔터 없이 계속 듣는다. 글자로 쳐도 됨. q 엔터 = 끝
  python show.py talk     팔 없이 대화만
팔이 움직일 때 아무 키 = 멈춤.  화면: http://localhost:8000
"""
import csv, json, os, queue, re, select, subprocess, sys, threading, time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import cv2
import numpy as np
from eye import DATA
from face import Face
from hear import CHUNK, RATE, mics
from look import KEY
from toy import MODEL, SPEED, TOYS, Toys, ask_height, blobs, lift, put_back
from voice import Voice

# 라임이가 등수와 숫자를 말해도 되는 자료는 이것뿐이다. 출처를 직접 보고 적었다 (2026-12-28)
FACTS = """- 뜨아거 (일본): 게임 사이트 GameWith의 스칼렛·바이올렛 포켓몬 인기투표 2위. 약 15만 2천 명 참여, 비공식 투표, 2024년 1월 보도.
- 뜨아거 (한국): 등수 자료를 못 찾았다. 2022년에 나온 포켓몬이라 2021년 한국 투표에는 없었다.
- 팽도리 (한국): 포켓몬코리아가 2021년 5월에 한 신오지방 투표에서 3위. 1위는 아르세우스, 2위는 파치리스.
- 팽도리 (한국 전체): 2021년 10월 포켓몬코리아 왕중왕전 10위 안에는 없었다. 1위는 치코리타.
- 팽도리 (세계): 2020년 구글과 함께한 포켓몬 투표에서 신오지방 부문 4위, 34,680표.
- 트레이서: 오버워치 캐릭터. 등수를 확인한 인기투표 자료를 못 찾았다.
- 서로 다른 투표라서 등수를 딱 잘라 비교할 수는 없다."""
# 출처: nintendolife.com/news/2024/01/meowscarada-wins-pokemon-scarlet-and-violet-popularity-poll-in-japan
#       pokemonkorea.co.kr/pokemon_25th/menu118?number=2130&mode=view , ...number=2406&mode=view
#       bulbapedia.bulbagarden.net/wiki/Pokémon_of_the_Year
LOG = f"{DATA}/show_log.csv"
PICK, DOWN, SEE, CHAT, SKIP = "집기", "내려놓기", "보기", "대화", "무시"
THINKING, WELCOME, OOPS, SORRY = "음, 골라 볼게요!", "아유, 뭘요~", "앗, 놓쳤어요.", "잠깐 문제가 생겼어요."
HOLD_SEC = 60                                             # 이보다 오래 들고 있지 않는다 (어깨 모터 보호)
JUNK = r"시청해|구독|좋아요와|자막|MBC|뉴스 .*입니다|다음 (영상|시간)"      # 조용할 때 잘못 받아 적는 말

def ga(word):
    return word + ("이" if (ord(word[-1]) - 0xAC00) % 28 else "가")

def sino(n):
    """숫자를 한글로: 34680 -> 삼만 사천육백팔십"""
    def four(m):
        out = ""
        for u, d in zip(("천", "백", "십", ""), f"{m:04d}"):
            if d != "0":
                out += ("" if d == "1" and u else "영일이삼사오육칠팔구"[int(d)]) + u
        return out
    big, small = divmod(int(n), 10000)
    text = (("" if big == 1 else four(big)) + "만 " if big else "") + four(small)
    return text.strip() or "영"

def speak(text):
    """목소리가 읽기 쉽게 숫자를 한글로 바꾼다"""
    few = dict(zip("123456789", ("한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉")))
    text = re.sub(r"(?<!\d)([1-9])\s?(개|마리|번|가지)", lambda m: f"{few[m[1]]} {m[2]}", text)
    return re.sub(r"\d[\d,]*", lambda m: sino(m[0].replace(",", "")) + (" " if text[m.end():m.end() + 1] in ("등", "위", "년", "표", "명") else ""), text)

def numbers(text):
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*", text)}

class Ear:
    """마이크를 계속 켜 두고, 말이 끝나면 글자로 바꾼다. 라임이가 말하거나 움직이는 동안은 듣지 않는다"""
    def __init__(self, size="small"):
        from faster_whisper import WhisperModel
        self.ai = WhisperModel(size, device="cpu", compute_type="int8")
        self.q, self.deaf, self.alive, self.p = queue.Queue(), time.time() + 1, True, None
        threading.Thread(target=self.run, daemon=True).start()
    def run(self):
        while self.alive:
            for dev in mics():
                self.p = subprocess.Popen(["arecord", "-q", "-D", dev, "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-t", "raw"],
                                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                n = 0
                while self.alive:
                    b = self.p.stdout.read(CHUNK * 2)
                    if len(b) < CHUNK * 2:
                        break
                    n += 1
                    if time.time() > self.deaf:
                        self.q.put(np.frombuffer(b, np.int16))
                self.p.kill()
                self.p.wait()
                if n > 20 or not self.alive:
                    break
            else:
                print("  [마이크 없음] C920이 꽂혀 있는지 보세요. 글자로는 할 수 있어요", flush=True)
                time.sleep(5)
            time.sleep(0.2)
    def mute(self, sec=9999):
        self.deaf = time.time() + sec
        while not self.q.empty():
            self.q.get_nowait()
    def wait(self, stop):
        """말 한마디를 기다린다. stop()이 참이면 None"""
        self.mute(0.3)
        level, before, sound, quiet = deque(maxlen=50), deque(maxlen=4), [], 0
        hits = 0                                          # 소리가 컸던 횟수 (0.1초마다)
        while not stop():
            try:
                x = self.q.get(timeout=0.1)
            except queue.Empty:
                continue
            v = float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))
            low = float(np.percentile(level, 20)) if len(level) > 5 else v
            loud = len(level) > 5 and v > low * 2.5 + 100
            if not sound:
                level.append(v)
                before.append(x)
                if loud:
                    sound, quiet, hits = list(before), 0, 1
                continue
            sound.append(x)
            quiet, hits = (0, hits + 1) if loud else (quiet + 1, hits)
            if quiet >= 8 or len(sound) > 120:
                if hits >= 3:                             # 톡 하는 짧은 소리는 버린다
                    text = self.write(np.concatenate(sound).astype(np.float32) / 32768)
                    if text:
                        return text
                level.clear()
                before.clear()
                sound, quiet = [], 0
        return None
    def write(self, x):
        try:
            seg, _ = self.ai.transcribe(x, language="ko", vad_filter=True, condition_on_previous_text=False,
                                        initial_prompt="라임아, 책상 위에 뭐가 보여? 팽도리, 뜨아거, 트레이서. 제일 인기 있는 거.")
            text = " ".join(s.text.strip() for s in seg if s.no_speech_prob < 0.7 and s.avg_logprob > -1.2).strip()
            return "" if re.search(JUNK, text) or len(re.sub(r"\W", "", text)) < 1 else text
        except Exception as e:
            print(f"  [듣기 오류] {type(e).__name__}: {str(e)[:150]}")
            return ""
    def close(self):
        self.alive = False
        if self.p:
            self.p.kill()

class Brain:
    """Claude와 이어지는 대화. 할 일의 이름과 피규어 이름만 고른다. 관절 각도는 만들지 않는다"""
    def __init__(self):
        import anthropic
        with open(KEY) as f:
            self.ai = anthropic.Anthropic(api_key=f.read().strip(), timeout=8, max_retries=0)
        self.past, self.note = [], ""
        self.schema = {"type": "object", "additionalProperties": False, "required": ["action", "toy", "say"],
                       "properties": {"action": {"type": "string", "enum": [PICK, DOWN, SEE, CHAT, SKIP]},
                                      "toy": {"type": "string", "enum": [*TOYS, "없음"]}, "say": {"type": "string"}}}
        self.rules = f"""너는 책상 위 작은 로봇팔 라임이다. 공대생 주인이 직접 만들었다. 카메라로 원판 위 피규어를 보고, 스스로 고르고, 집어서 들어 올린다.
주인과 실제로 대화한다. 밝고 장난기 있지만 솔직하다. 질문에는 그 질문에 맞는 답을 한다. 되물으면 앞에서 한 말을 이어서 답한다.
주인의 말은 음성 인식이라 조금 틀릴 수 있다 (뜨거워, 뜨악어 = 뜨아거 / 팽돌이 = 팽도리). 뜻을 헤아린다.

네가 가진 인기 자료 (전부):
{FACTS}

action
- "{PICK}": 골라 줘, 집어 줘, 잡아 줘, 들어 줘, 줘. toy에 집을 피규어를 적는다. 주인이 이름을 말했으면 그것, 아니면 지금 보이는 것 중에서 네가 정한다. 인기는 위 자료를 비교해서, 귀여움 같은 취향은 네 마음대로 정한다. 이때 say는 빈 글자로 둔다. 집기 전에 누구인지 절대 말하지 않는다.
- "{DOWN}": 들고 있는 것을 내려놓으라는 말.
- "{SEE}": 지금 뭐가 보이는지 묻는 말. say는 빈 글자.
- "{CHAT}": 그 밖의 모든 대화. 왜 골랐는지, 다른 나라는 어떤지, 농담, 네 이야기, 일반 상식 등.
- "{SKIP}": 너에게 한 말이 아닌 것이 분명하거나 뜻을 알 수 없는 소리. say는 빈 글자.
say
- 말로 들려줄 짧은 존댓말 1~2문장, 60자 안쪽. 이모지, 괄호, 목록은 쓰지 않는다. 숫자는 아라비아 숫자로 쓴다.
- 등수, 투표, 참여자 수는 위 자료에 있는 것만 말하고 어느 나라, 어떤 투표인지 붙인다. 자료에 없으면 "그 자료는 못 찾았어요"처럼 솔직하게 말한다. 절대 지어내지 않는다.
- 주인이 근거의 약점을 짚으면 인정하고, 다른 자료가 있으면 알려 준다. 생각이 바뀌면 바뀌었다고 말해도 된다.
- 주인이 고른 이유를 물으면 실제로 고른 기준을 말한다."""
    def think(self, text, state):
        ask = {"role": "user", "content": f"[{state}{' / ' + self.note if self.note else ''}]\n{text}"}
        r = self.ai.messages.create(
            model=MODEL, max_tokens=400, system=self.rules, thinking={"type": "disabled"},
            output_config={"format": {"type": "json_schema", "schema": self.schema}},
            messages=[*self.past[-20:], ask])
        raw = next(b.text for b in r.content if b.type == "text")
        d = json.loads(raw)
        if d["action"] not in (PICK, DOWN, SEE, CHAT, SKIP) or d["toy"] not in (*TOYS, "없음"):
            raise ValueError(raw[:80])
        d["say"] = d["say"].strip()
        for m in re.finditer(r"(\d[\d,]*)\s*(등|위|표|명|만|천|%|퍼센트|년)", d["say"]):
            if m[1].replace(",", "") not in numbers(FACTS):   # 자료에 없는 숫자는 말하지 않는다
                print(f"  [막음] 자료에 없는 숫자: {d['say']}")
                d["say"] = "그건 제가 확인한 자료가 없어요."
                break
        if d["action"] != SKIP:
            self.past += [ask, {"role": "assistant", "content": json.dumps(d, ensure_ascii=False)}]
            self.note = ""
        return d

class Show:
    def __init__(self, arm):
        self.arm, self.toys, self.face = arm, Toys(), Face()
        self.toys.cam.zone = None                         # 촬영 화면에는 흰 선을 안 그린다
        self.voice, self.brain, self.mouth = Voice(self.face), Brain(), ThreadPoolExecutor(1)
        self.photo, self.shown, self.same = None, (), False
        self.held, self.since = None, 0.0                 # (이름, 자세), 들기 시작한 때
        for w in (THINKING, WELCOME, OOPS, SORRY, "네, 내려놓을게요.", *(self.reveal(n) for n in TOYS), *(f"네, {n} 집을게요!" for n in TOYS), "팽도리, 뜨아거, 트레이서가 보여요!"):
            self.voice.say(w, play=False)                 # 미리 만들어 두면 바로 나온다
        self.ear = Ear()
    def reveal(self, n):
        return f"짠! 저는 {n}{'이요' if (ord(n[-1]) - 0xAC00) % 28 else '요'}!"
    def say(self, text, emo=None):
        print(f"\n라임이 > {text}", flush=True)
        if emo:
            self.face.send(emo)
        self.voice.say(speak(text))
    def again(self):
        """피규어가 아까 그 자리에 그대로면 이름을 다시 묻지 않는다"""
        self.same, old = False, self.toys.found
        if len(old) != len(TOYS) or self.photo is None:
            return False
        img = self.toys.cam.frame(3)
        now, got = blobs(img, self.toys.mask), {}
        for n, c in old.items():
            x, y, w, h = cv2.boundingRect(c)
            for d in now:
                x2, y2, w2, h2 = cv2.boundingRect(d)
                if max(abs(x - x2), abs(y - y2), abs(w - w2), abs(h - h2)) < 10:
                    a, b = (cv2.resize(i[y:y + h, x:x + w], (8, 8), interpolation=cv2.INTER_AREA).astype(float) for i in (self.photo, img))
                    if np.abs(a - b).mean() < 18:
                        got[n] = d
        if len(now) == len(old) == len(got):
            self.toys.found, self.same = got, True
        return self.same
    def look(self):
        """보이는 이름들. 팔로 뭔가 들고 있을 때는 아까 본 것을 그대로 쓴다"""
        if not self.held:
            if self.again():
                self.toys.cam.labels = self.shown
            else:
                why = self.toys.look()
                if why:
                    print("  눈:", why)
            self.toys.cam.marks = ()
            self.shown, self.photo = self.toys.cam.labels, self.toys.cam.frame(3)
        return sorted(self.toys.found, key=list(TOYS).index)
    def down(self):
        """들고 있던 것을 제자리에 놓는다"""
        (name, p), self.held = self.held, None
        r = put_back(self.arm, p) if self.arm else "ok"
        self.brain.note = f"{name}를 제자리에 내려놓았다"
        return r
    def pick(self, name, secret):
        if not self.arm:
            self.held, self.since = (name, None), time.time()
            self.say(THINKING if secret else f"네, {name} 집을게요!", "find")
            self.say(self.reveal(name) if secret else "잡았어요!", "ok")
            self.brain.note = f"{name}를 골라 들고 있다"
            return "연습"
        first = self.mouth.submit(self.say, THINKING if secret else f"네, {name} 집을게요!", "find")
        for turn in range(2):
            p = self.toys.grasp(name)
            self.toys.cam.marks = ()                      # 화면으로도 미리 알려 주지 않는다
            if isinstance(p, str):
                print("  못 집어요:", p)
                first.result()
                self.say("거기는 손이 안 닿아요." if "멀" in p or "닿" in p else "지금은 못 집겠어요.", "no")
                self.brain.note = f"{name}를 못 집었다 ({p})"
                return "못 집음"
            r = lift(self.arm, name, p, self.toys, SPEED)
            first.result()
            if r != "miss" or turn:
                break
            self.say("앗, 다시 해 볼게요!", "find")
            self.toys.look()
            if name not in self.toys.found:
                break
        if r == "ok":                                     # 잡은 것을 확인한 뒤에만 이름을 말한다
            self.held, self.since = (name, p), time.time()
            self.say(self.reveal(name) if secret else "잡았어요!", "ok")
            self.brain.note = f"네가 {name}를 {'스스로 골라 ' if secret else ''}집어 들고 '{self.reveal(name) if secret else '잡았어요!'}'라고 말했다"
        else:
            self.say({"miss": OOPS, "stop": "멈췄어요.", "error": "팔이 이상해요."}[r], "idle" if r == "stop" else "no")
            self.brain.note = f"{name}를 집으려다 {'놓쳤다' if r == 'miss' else '멈췄다'}"
        return r
    def turn(self, text):
        """한 번 주고받기. (한 일, 결과)"""
        if re.search(r"고마|고맙|감사|땡큐", text) and len(text) < 20 and not re.search(r"줘|주세요|왜|\?", text):
            self.say(WELCOME, "ok")
            return "고마워", self.down() if self.held else "-"
        try:
            seen = self.look()
            state = f"보이는 피규어: {', '.join(seen) or '없음'} / 들고 있는 것: {self.held[0] if self.held else '없음'}"
            d = self.brain.think(text, state)
        except Exception as e:                            # AI가 이상하거나 늦으면 팔은 움직이지 않는다
            print(f"  [AI 오류] {type(e).__name__}: {str(e)[:200]}")
            self.say(SORRY, "no")
            return "오류", "-"
        act, name, say = d["action"], d["toy"], d["say"]
        if act == SKIP:
            print("  (나한테 한 말이 아닌 것 같아서 넘어감)")
            return act, "-"
        if act == SEE:
            self.say(f"{', '.join(seen[:-1]) + ', ' if seen[1:] else ''}{ga(seen[-1])} 보여요!" if seen else "아무것도 안 보여요.", "ok" if seen else "no")
            return act, ", ".join(seen)
        if act == DOWN:
            if not self.held:
                self.say("지금 들고 있는 게 없어요.")
                return act, "-"
            self.say("네, 내려놓을게요.")
            return act, self.down()
        if act == PICK:
            if self.held and self.held[0] == name:
                self.say("지금 들고 있어요!", "ok")
                return name, "들고 있음"
            if name not in self.toys.found:
                self.say("그건 지금 안 보여요." if name == "없음" else f"{ga(name)} 지금 안 보여요.", "no")
                return name, "안 보임"
            if self.held:
                if self.down() != "ok" or name not in self.look():
                    return name, "멈춤"
            return name, self.pick(name, name not in text)
        self.say(say or "다시 말해 주세요.", "ok" if self.held else "idle")
        return act, say
    def listen(self):
        """(말, 글자로 쳤나). 오래 들고 있었으면 ('', False)"""
        typed = lambda: bool(select.select([sys.stdin], [], [], 0)[0])
        tired = lambda: self.held and time.time() - self.since > HOLD_SEC
        print("\n(듣는 중)", flush=True)
        text = self.ear.wait(lambda: typed() or tired())
        self.ear.mute()                                   # 대답하고 움직이는 동안은 안 듣는다
        if text:
            print("나 >", text)
            return text, False
        if typed():
            line = sys.stdin.readline()
            return (line.strip() if line else "q"), True
        return "", False

def save(row):
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "heard", "action", "result", "sec"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), *row])

def main(use_arm=True):
    if not os.path.exists(KEY):
        raise SystemExit("키가 없습니다 (~/.robot_key)")
    arm = show = None
    if use_arm:
        from arm import Arm
        arm = Arm()
    try:
        show = Show(arm)
        for n in TOYS:
            ask_height(show.toys, n)
        print("얼굴:", "연결됨" if show.face.send("idle") else "안 보임 (소리가 안 나요. 얼굴 USB를 확인하세요)")
        print("화면: http://localhost:8000\n그냥 말하면 됩니다. 글자로 쳐도 됨 / q 엔터 = 끝 / 팔이 움직일 때 아무 키 = 멈춤")
        result = ""
        while result != "error":
            text, typed = show.listen()
            if typed and text.lower() == "q":
                break
            if not text:
                if show.held and time.time() - show.since > HOLD_SEC:
                    show.say("팔이 힘들어서 내려놓을게요.")
                    result = show.down()
                continue
            t = time.time()
            act, result = show.turn(text)
            save([text, act, result, round(time.time() - t, 1)])
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        if show:
            show.ear.close()
            if show.held and arm:
                print("들고 있던 것을 내려놓습니다")
                show.down()
            show.face.send("idle")
            show.toys.cam.close()
        if arm:
            arm.end()

if __name__ == "__main__":
    main(sys.argv[1:2] != ["talk"])
