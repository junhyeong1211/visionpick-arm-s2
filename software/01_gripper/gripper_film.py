"""
VisionPick S2 그리퍼 구동·힘 시험 스크립트 (STS3215 ID 6)
- 보드: Waveshare Bus Servo Adapter (A), 점퍼 B(USB), Windows COM5, 1 Mbps
- 실측(12/20, 브래킷 v3 재조립): 위치 700 = 25 mm, 1900 = 66 mm, 위치가 커질수록 열림
- 실행: uv run --with pyserial gripper_film.py mech   (FD는 닫고 실행)

장면별 실행
  uv run --with pyserial gripper_film.py center 29.5   가운데 정렬 장면: Enter = 닫기, Enter = 열기 (테이크 반복)
  uv run --with pyserial gripper_film.py mech          기구 클로즈업: 느리게 계속 여닫기 (Ctrl+C로 정지)
  uv run --with pyserial gripper_film.py hold 29.5     들어 올리기: Enter = 닫고 유지, 손으로 들기, Enter = 열기
  uv run --with pyserial gripper_film.py egg 30 300    계란 시험: 느리게 닫기 + 토크 30% (세 번째 숫자 = 토크 0~1000)
  uv run --with pyserial gripper_film.py ramp 3 15 0.5 45  힘 올리기: 3N부터 0.5N씩 15N까지, 물체 폭 45 mm (CSV 저장)

닫힘 폭은 31.8~64.3 mm (FD 각도 제한 900~1850, 완성 조립 상태 기준)
여는 폭은 OPEN_MM(기본 50 mm). 끝낼 때: q + Enter 또는 Ctrl+C
"""
import sys
import time

import serial  # pyserial: SDK 버전 차이를 피하려고 Feetech 프로토콜을 직접 보냄

PORT = "COM5"
BAUD = 1_000_000
SERVO_ID = 6

POS_MIN, POS_MAX = 900, 1850          # 31.8 mm, 64.3 mm (12/20 완성 조립 후 FD 각도 제한 Min 900 / Max 1850과 같게)

# 장면별 속도 (카운트/초, 가감속)
FAST = (1500, 80)    # 닫는 속도 (빠르게). 블록이 튕기면 1200으로
SLOW = (300, 20)     # 기구 클로즈업: 톱니가 또렷하게 보이는 속도
OPEN_SPEED = (1200, 60)
OPEN_MM = 50         # 여는 폭 (mm). 65까지 열 필요 없을 때


MM_PER_COUNT = 41 / 1200     # 실측 0.0342 mm/카운트


def to_pos(mm):
    return round(700 + (mm - 25) / MM_PER_COUNT)


def to_mm(pos):
    return 25 + (pos - 700) * MM_PER_COUNT


class Gripper:
    """STS 시리즈 쓰기 명령: FF FF ID LEN 03 ADDR DATA... CHK
    주소 41부터 7바이트 = 가속, 목표위치(L,H), 시간(L,H), 속도(L,H)  (리틀 엔디언)"""

    def __init__(self):
        try:
            self.ser = serial.Serial(PORT, BAUD, timeout=0.05)
        except serial.SerialException as e:
            sys.exit(f"{PORT}를 열 수 없습니다. FD를 닫았는지, 포트 번호가 맞는지 확인하세요.\n{e}")
        self.pos = to_pos(OPEN_MM)

    def set_torque(self, value, quiet=False):
        """주소 48 Torque Limit (RAM). 전원을 끄면 FD에 저장한 Max Torque(150)로 돌아감"""
        value = max(0, min(1000, int(value)))
        self._write(48, [value & 0xFF, value >> 8])
        if not quiet:
            print(f"  토크 제한 {value / 10:.0f}% (손가락당 약 {123 * value / 1000:.0f} N)")

    def _write(self, addr, data):
        params = [addr] + list(data)
        length = len(params) + 2
        chk = (~(SERVO_ID + length + 0x03 + sum(params))) & 0xFF
        pkt = bytes([0xFF, 0xFF, SERVO_ID, length, 0x03] + params + [chk])
        self.ser.reset_input_buffer()
        self.ser.write(pkt)
        reply = self.ser.read(6)                  # 상태 응답 FF FF ID 02 ERR CHK
        if len(reply) < 6:
            print("  응답 없음: 12V 전원, 케이블, ID 6인지 확인")
        elif reply[4] != 0:
            print(f"  서보 경고 코드 {reply[4]} (과부하·과열 등). 잠시 쉬었다가 다시")

    def read(self, addr, n):
        chk = (~(SERVO_ID + 4 + 0x02 + addr + n)) & 0xFF
        self.ser.reset_input_buffer()
        self.ser.write(bytes([0xFF, 0xFF, SERVO_ID, 4, 0x02, addr, n, chk]))
        r = self.ser.read(6 + n)
        return list(r[5:5 + n]) if len(r) == 6 + n else None

    def load_force(self):
        """주소 60 현재 부하(0~1000 = 최대 토크 대비, 10번 비트 = 방향) -> 손가락당 힘 추정(N)"""
        d = self.read(60, 2)
        if d is None:
            return None, None
        raw = d[0] | (d[1] << 8)
        load = raw & 0x3FF
        return load / 10, 123 * load / 1000

    def go(self, pos, speed_acc):
        pos = max(POS_MIN, min(POS_MAX, pos))
        speed, acc = speed_acc
        self._write(41, [acc, pos & 0xFF, pos >> 8, 0, 0, speed & 0xFF, speed >> 8])
        time.sleep(abs(pos - self.pos) / speed + 0.4)
        self.pos = pos

    def close(self):
        self.go(to_pos(OPEN_MM), OPEN_SPEED)
        self.ser.close()


def ask(msg):
    s = input(msg).strip().lower()
    if s == "q":
        raise KeyboardInterrupt
    return s


def scene_center(g, target_mm):
    target = to_pos(target_mm)
    print(f"[가운데 정렬] 닫힘 목표 {target_mm} mm (위치 {target})")
    g.go(to_pos(OPEN_MM), OPEN_SPEED)
    take = 1
    while True:
        ask(f"\n테이크 {take}: 블록을 한쪽 손가락 쪽에 놓고 녹화 시작 -> Enter (q = 끝)")
        g.go(target, FAST)
        print("  닫힘. 가운데 왔는지 확인")
        ask("  Enter = 열기")
        g.go(to_pos(OPEN_MM), OPEN_SPEED)
        take += 1


def scene_mech(g):
    print(f"[기구 클로즈업] 25 <-> {OPEN_MM} mm 느리게 반복. Ctrl+C로 정지")
    g.go(to_pos(OPEN_MM), OPEN_SPEED)
    time.sleep(1.0)
    while True:
        g.go(POS_MIN, SLOW)
        time.sleep(0.6)
        g.go(to_pos(OPEN_MM), SLOW)
        time.sleep(0.6)


def scene_hold(g, target_mm):
    target = to_pos(target_mm)
    print(f"[들어 올리기] 닫힘 목표 {target_mm} mm (위치 {target})")
    g.go(to_pos(OPEN_MM), OPEN_SPEED)
    while True:
        ask("\n물체를 가운데 놓고 -> Enter = 닫고 유지 (q = 끝)")
        g.go(target, FAST)
        ask("  잡았음. 섀시를 손으로 들어 올려 촬영 -> 내려놓고 Enter = 열기")
        g.go(to_pos(OPEN_MM), OPEN_SPEED)


def scene_egg(g, target_mm):
    target = to_pos(target_mm)
    print(f"[계란 시험] 닫힘 목표 {target_mm} mm, 느린 속도")
    g.go(to_pos(OPEN_MM), OPEN_SPEED)
    while True:
        ask("\n계란을 가운데 놓고 녹화 시작 -> Enter = 천천히 닫기 (q = 끝)")
        g.go(target, SLOW)
        vals = []
        for _ in range(10):
            pct, f = g.load_force()
            if f is not None:
                vals.append((pct, f))
            time.sleep(0.1)
        if vals:
            pct = max(v[0] for v in vals); f = max(v[1] for v in vals)
            print(f"  측정 부하 최대 {pct:.1f}%  ->  손가락당 약 {f:.1f} N (마찰 포함 추정치)")
        ask("  결과 기록 후 Enter = 열기")
        g.go(to_pos(OPEN_MM), OPEN_SPEED)


N_PER_UNIT = 2.94 / (2 * 0.012) / 1000   # 토크 설정값 1 = 약 0.1225 N (손가락당, 계산상 최대)
STABLE = 4        # 한 단계에 이 카운트 이하로 움직이면 '멈춤'
STABLE_STEPS = 3  # 몇 단계 연속 멈춰야 '닿음'으로 볼지
MIN_TRAVEL = 2.0  # 출발 후 최소 이만큼(mm) 움직인 뒤 멈춰야 '닿음' (마찰로 못 출발한 것과 구분)
BREAK_MM = 2.5    # 닿은 자리에서 이만큼(mm) 더 닫히면 '깨짐' (살짝 밀리는 건 무시)
DWELL = 0.7       # 힘 단계마다 기다리는 시간(초)
MAX_N = 80        # 설정 힘 상한. 이 이상은 PLA 피니언 톱니가 부러질 위험 (서보 최대는 약 123 N)
FRICTION_N = 4.0  # 12/20 감자칩 시험에서 잰 마찰. 시작 힘이 이보다 커서 마찰을 못 잴 때 대신 씀


def scene_ramp(g, f0, f1, step, width=None):
    """width(mm)를 주면 손가락이 그 폭에 닿는 순간을 '닿음'으로 본다 (휘는 물체에 필요)"""
    import csv, datetime
    name = datetime.datetime.now().strftime("ramp_%m%d_%H%M%S.csv")
    print(f"[힘 올리기] {f0} N -> {f1} N, {step} N씩, 단계마다 {DWELL}s. 물체 폭: {width or '모름'} mm. 로그: {name}")
    g.go(to_pos(OPEN_MM), OPEN_SPEED)
    ask("물체를 가운데 놓고 녹화 시작 -> Enter (q = 끝)")

    def pos_now():
        d = g.read(56, 2)
        return None if d is None else (d[0] | (d[1] << 8)) & 0x7FFF

    rows, contact, gripped, broke, slid = [], False, False, None, None
    f_fric, contact_mm, prev_mm, stable_cnt = None, None, None, 0
    min_mm = to_mm(POS_MIN)
    f = f0
    g.set_torque(round(f / N_PER_UNIT), quiet=True)
    start = pos_now()
    t0 = time.time()
    print("  t=0 (첫 움직임 소리에 영상 싱크)")
    g._write(41, [20, POS_MIN & 0xFF, POS_MIN >> 8, 0, 0, 300 & 0xFF, 300 >> 8])   # 끝까지 닫으라고 명령
    try:
        while f <= f1 + 1e-9:
            g.set_torque(round(f / N_PER_UNIT), quiet=True)
            time.sleep(DWELL)
            p = pos_now()
            _, load_n = g.load_force()
            t = time.time() - t0
            mm = to_mm(p) if p is not None else float("nan")
            grip = max(0.0, f - f_fric) if (f_fric is not None and gripped) else 0.0
            tag = ""
            if p is not None:
                moved = (start - p) * MM_PER_COUNT
                step_close = (prev_mm - mm) if prev_mm is not None else 0
                if f_fric is None and moved >= 0.5:
                    if f > f0:
                        f_fric = f - step
                        tag = f"  <- 출발 (마찰 약 {f_fric:.1f} N)"
                    else:                                  # 첫 단계부터 움직임 = 시작 힘이 마찰보다 큼
                        f_fric = FRICTION_N
                        tag = f"  <- 출발 (시작 힘이 커서 마찰은 기존값 {FRICTION_N} N 사용)"
                if not contact:
                    if width is not None:
                        hit = mm <= width + 0.3
                    else:
                        stable_cnt = stable_cnt + 1 if abs(step_close) <= STABLE * MM_PER_COUNT else 0
                        hit = stable_cnt >= STABLE_STEPS and moved >= MIN_TRAVEL
                    if hit and mm > min_mm + 0.5:
                        contact, contact_mm = True, mm
                        tag += f"  <- 닿음 ({mm:.1f} mm)"
                elif not gripped:
                    # 닿은 뒤 실제로 멈춰야 '잡음'. 그 전까지는 손가락이 아직 밀고 들어가는 중
                    stable_cnt = stable_cnt + 1 if step_close <= 0.15 else 0
                    if mm <= min_mm + 1.0:            # 최소 폭(약 30 mm)에 닿아 멈춘 것은 '잡음'이 아님
                        slid = (t, f, mm)
                        tag += "  <- 최소 폭까지 밀림 (물체가 뭉개지거나 빠짐)"
                    elif stable_cnt >= 2:
                        gripped = True
                        tag += f"  <- 잡음 ({mm:.1f} mm, 닿은 뒤 {contact_mm - mm:.1f} mm 눌림)"
                    elif mm <= min_mm + 0.2:
                        slid = (t, f, mm)
                        tag += "  <- 끝까지 밀림 (멈춰서 잡은 적 없음)"
                    else:
                        tag += f"  (밀고 들어가는 중, {contact_mm - mm:.1f} mm)"
                else:
                    if mm <= min_mm + 0.2 or step_close >= BREAK_MM:
                        broke = (t, f, mm)
                        tag += f"  <- !!! 버티지 못함 ({step_close:.1f} mm 쑥)"
                    elif step_close > 0.15:
                        tag += f"  (조금 눌림 {step_close:.1f} mm)"
            rows.append([round(t, 2), round(f, 2), round(grip, 2), round(load_n or 0, 2), p, round(mm, 2)])
            print(f"  {t:5.2f}s  설정 {f:5.1f} N  잡는 힘 {grip:5.1f} N  폭 {mm:5.1f} mm{tag}")
            if broke or slid:
                break
            prev_mm = mm
            f += step
    finally:
        g.go(to_pos(OPEN_MM), OPEN_SPEED)        # 깨지든 아니든 바로 열기
        with open(name, "w", newline="", encoding="utf-8-sig") as fp:
            w = csv.writer(fp)
            w.writerow(["시간(s)", "설정 힘(N)", "잡는 힘 추정(N)", "서보 부하(N)", "위치", "폭(mm)"])
            w.writerows(rows)

    fr = f_fric or 0
    print("\n" + "=" * 52)
    print(f"  마찰(손가락이 움직이기 시작한 힘): 약 {fr:.1f} N")
    if broke:
        t, fset, mm = broke
        held = fset - step
        print(f"  버티지 못함!  {t:.2f}초, 설정 {fset:.1f} N에서")
        print(f"  마지막으로 버틴 힘: 설정 {held:.1f} N  ->  잡는 힘 약 {max(0, held - fr):.1f} N")
        print("  (깨졌는지, 미끄러졌는지, 휘었는지는 영상으로 확인)")
    elif slid:
        t, fset, mm = slid
        print(f"  {t:.2f}초, 설정 {fset:.1f} N에서 끝까지 밀림. 한 번도 멈춰서 잡지 못함")
        print("  -> 물체가 휘거나 미끄러짐. 폭을 다시 재거나, 물체가 넘어지지 않게 고정해서 다시")
    elif gripped:
        print(f"  {f1} N까지 버팀. 잡는 힘 약 {max(0, f1 - fr):.1f} N")
    elif contact:
        print("  닿았지만 멈춰서 잡는 순간이 없었음")
    else:
        print("  닿음을 못 찾음. 물체 폭을 재서 다섯 번째 숫자로 넣어 보세요 (예: ramp 3 15 0.5 45)")
    print("=" * 52 + f"\n  로그 저장: {name}")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("center", "mech", "hold", "egg", "ramp"):
        sys.exit(__doc__)
    mode = sys.argv[1]
    if mode == "ramp":
        f0 = float(sys.argv[2]) if len(sys.argv) > 2 else 3
        f1 = float(sys.argv[3]) if len(sys.argv) > 3 else 15
        step = float(sys.argv[4]) if len(sys.argv) > 4 else 0.5
        width = float(sys.argv[5]) if len(sys.argv) > 5 else None
        if f1 > MAX_N:
            sys.exit(f"안전을 위해 최대 {MAX_N} N까지만 허용합니다 (PLA 톱니 강도 한계).")
        g = Gripper()
        try:
            scene_ramp(g, f0, f1, step, width)
        except KeyboardInterrupt:
            print("\n중지")
        finally:
            g.set_torque(150)
            g.close()
        return
    mm = float(sys.argv[2]) if len(sys.argv) > 2 else 29.5
    torque = int(sys.argv[3]) if len(sys.argv) > 3 else None
    lo, hi = to_mm(POS_MIN), to_mm(POS_MAX)
    if not lo <= mm <= hi:
        print(f"주의: 닫힘 폭은 {lo:.1f}~{hi:.1f} mm 사이만 가능합니다. {mm} mm -> {min(max(mm, lo), hi):.1f} mm로 맞춥니다.")
    if torque is not None and torque < 60:
        print("주의: 토크 60(6%) 미만은 기어·레일 마찰을 못 이겨서 안 닫힐 수 있습니다.")

    g = Gripper()
    if torque is not None:
        g.set_torque(torque)
    try:
        if mode == "center":
            scene_center(g, mm)
        elif mode == "mech":
            scene_mech(g)
        elif mode == "egg":
            scene_egg(g, mm)
        else:
            scene_hold(g, mm)
    except KeyboardInterrupt:
        print(f"\n종료: {OPEN_MM} mm로 엽니다")
    finally:
        if torque is not None:
            g.set_torque(150)            # 시험이 끝나면 15%로 복귀
        g.close()


if __name__ == "__main__":
    main()
