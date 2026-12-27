import glob, sys, time
import serial

WORDS = ("idle", "find", "ok", "no", "ding", "inv", "rgb", "rot")

class Face:
    """얼굴 모듈. 연결이 끊겨도 오류를 내지 않고, 다음 명령 때 다시 연결한다."""
    def __init__(self, port=None):
        self.port, self.s, self.tried = port, None, 0

    def _open(self):
        if self.s or time.time() - self.tried < 2:
            return
        self.tried = time.time()
        found = [self.port] if self.port else sorted(glob.glob("/dev/serial/by-id/usb-Espressif*"))
        try:
            self.s = serial.Serial(found[0], 115200, timeout=0.05, write_timeout=0.5) if found else None
        except (OSError, serial.SerialException):
            self.s = None

    def send(self, cmd):
        """명령을 보내고 얼굴의 답을 돌려준다. 연결이 없으면 빈 글자."""
        self._open()
        if not self.s:
            return ""
        try:
            self.s.reset_input_buffer()
            self.s.write((cmd + "\n").encode())
            end = time.time() + 0.5
            while time.time() < end:
                line = self.s.readline().decode("utf-8", "ignore").strip()
                if line.startswith("["):
                    return line
        except (OSError, serial.SerialException):
            try:
                self.s.close()
            except Exception:
                pass
            self.s = None
            return ""
        return "보냄 (답 없음)"

    def play(self, pcm):
        """목소리(22050Hz, 16비트, 모노)를 얼굴 스피커로 보낸다. 다 말하면 True."""
        self._open()
        if not self.s:
            return False
        def wait(want, sec):
            end = time.time() + sec
            while time.time() < end:
                line = self.s.readline().decode("utf-8", "ignore").strip()
                if line == want:
                    return True
                if line.startswith(("명령", "[pcm] no", "[pcm] timeout")):
                    return False
            return False
        try:
            self.s.reset_input_buffer()
            self.s.write(f"pcm {len(pcm)}\n".encode())
            for i in range(0, len(pcm), 2048):
                if not wait("+", 5):
                    return False
                self.s.write(pcm[i:i + 2048])
            return wait("[pcm] end", 8)
        except (OSError, serial.SerialException):
            self.s = None
            return False

if __name__ == "__main__":
    face = Face(sys.argv[1] if len(sys.argv) > 1 else None)
    print("명령:", " ".join(WORDS), "/ vol 0~100 / 끝내기 q")
    while True:
        try:
            cmd = input("얼굴 > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            break
        if cmd == "q":
            break
        if cmd in WORDS or cmd.startswith("vol "):
            print(" ", face.send(cmd) or "얼굴 연결 안 됨. USB를 확인하세요 (프로그램은 계속 돌아갑니다)")
        elif cmd:
            print("  모르는 명령입니다")
