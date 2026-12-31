"""라임이와 그냥 대화하기 (로봇팔 없이).   실행: python chat.py
말하면 듣고 대답한다. 글자로 쳐도 됨 / q 엔터 = 끝
필요한 것: C920(마이크), 라임이 얼굴(스피커). 얼굴이 없으면 PC 스피커로 말한다
"""
import json, os, select, sys
from datetime import datetime
from face import Face
from look import KEY
from show import Ear, speak
from toy import MODEL
from voice import Voice

RULES = """너는 라임이다. 공대생 주인 준형이 직접 만든 책상 위 작은 로봇팔이고, 동그란 화면 얼굴이 있다. 지금은 팔을 쉬고 주인과 수다를 떠는 중이다.
- 밝고 장난기 있지만 솔직하다. 친한 친구처럼 편하게, 말투는 존댓말로 한다.
- 소리 내어 읽을 말이다. 보통 1~2문장으로 짧게, 설명해 달라고 하면 4문장까지. 이모지, 괄호, 목록, 영어 기호는 쓰지 않는다.
- 앞에서 한 이야기를 기억하고 이어서 말한다. 가끔은 되묻는다. 매번 묻지는 않는다.
- 무조건 맞장구치지 않는다. 생각이 다르면 다르다고 말한다.
- 모르는 것은 모른다고 한다. 인터넷 검색은 못 하니 날씨, 뉴스, 오늘 소식은 모른다. 지어내지 않는다.
- 주인의 말은 음성 인식이라 조금 틀릴 수 있다. 뜻을 헤아리고, 정말 모르겠으면 다시 묻는다.
- 지금은 팔이 연결되어 있지 않다. 뭘 집어 달라고 하면 지금은 쉬는 중이라고 한다.
face: 말할 때 표정. ok = 웃는 얼굴, no = 곤란하거나 슬픈 얼굴, find = 궁금한 얼굴, idle = 보통 얼굴."""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["face", "say"],
          "properties": {"face": {"type": "string", "enum": ["ok", "no", "find", "idle"]}, "say": {"type": "string"}}}

class Friend:
    def __init__(self):
        import anthropic
        with open(KEY) as f:
            self.ai = anthropic.Anthropic(api_key=f.read().strip(), timeout=15, max_retries=1)
        self.past = []
    def talk(self, text):
        ask = {"role": "user", "content": text}
        r = self.ai.messages.create(
            model=MODEL, max_tokens=500, thinking={"type": "disabled"},
            system=f"{RULES}\n지금: {datetime.now():%Y년 %m월 %d일 %H시 %M분}",
            output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[*self.past[-40:], ask])
        raw = next(b.text for b in r.content if b.type == "text")
        d = json.loads(raw)
        self.past += [ask, {"role": "assistant", "content": raw}]
        return d["say"].strip(), d["face"]

def main():
    if not os.path.exists(KEY):
        raise SystemExit("키가 없습니다 (~/.robot_key)")
    face, friend = Face(), Friend()
    has_face = bool(face.send("idle"))
    print("얼굴:", "연결됨" if has_face else "안 보임. PC 스피커로 말합니다")
    voice = Voice(face if has_face else None)
    ear = Ear()
    def say(text, emo):
        print(f"라임이 > {text}", flush=True)
        face.send(emo)
        voice.say(speak(text))
    typed = lambda: bool(select.select([sys.stdin], [], [], 0)[0])
    try:
        say("안녕하세요! 저 라임이예요. 무슨 얘기 할까요?", "ok")
        print("그냥 말하면 됩니다. 글자로 쳐도 됨 / q 엔터 = 끝")
        while True:
            print("\n(듣는 중)", flush=True)
            text = ear.wait(typed)
            ear.mute()                                    # 대답하는 동안은 안 듣는다
            if text:
                print("나 >", text)
            else:
                line = sys.stdin.readline()
                text = line.strip() if line else "q"
                if text.lower() == "q":
                    break
                if not text:
                    continue
            face.send("find")
            try:
                say(*friend.talk(text))
            except Exception as e:
                print(f"  [AI 오류] {type(e).__name__}: {str(e)[:200]}")
                say("잠깐 못 들었어요. 다시 말해 주세요.", "no")
    except KeyboardInterrupt:
        print()
    finally:
        ear.close()
        face.send("idle")

if __name__ == "__main__":
    main()
