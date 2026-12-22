"""휴지 집어서 휴지통에 넣기 (티칭 / 재생)
  python pick.py teach      손으로 팔을 옮기며 자세 4개 저장
  python pick.py play 0.5   저장한 자세를 절반 속도로 재생
  python pick.py play       보통 속도로 재생
"""
import csv, json, os, sys, time
from datetime import datetime
from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
from lerobot.robots.so_follower.so_follower import SOFollower

import glob; PORT, ID = (sorted(glob.glob("/dev/ttyACM*")) or ["/dev/ttyACM0"])[0], "visionpick"
DATA = os.path.expanduser("~/robotics/data")
POSES, LOG = f"{DATA}/pick_poses.json", f"{DATA}/pick_log.csv"
ARM = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
KOR = ["1 회전", "2 어깨", "3 팔꿈치", "4 손목", "5 손목회전"]
OPEN = 90          # 그리퍼 벌림 (0~100)
HOLD_LIMIT = 130   # 잡는 힘 제한
MAX_SPEED = 45.0   # 관절 최고 속도 (도/초), 배속 1.0 기준
MAX_FIX = 8.0      # 처짐 보정 한도 (도)
STOP_ERR = 25.0    # 이만큼 못 따라가면 부딪힌 것으로 보고 정지 (도)
STEPS = [
    ("rest", "대기 자세", "팔을 접어서, 손을 놓아도 안 넘어지는 자세"),
    ("over", "휴지 위", "휴지 바로 위. 휴지통 입구보다 높게"),
    ("grab", "잡는 자리", "휴지가 두 손가락 가운데. 손끝은 바닥에서 5mm 이상 띄우기"),
    ("bin", "휴지통 위", "휴지통 입구 바로 위"),
]


class Blocked(Exception):
    pass


def read_arm(bus):
    p = bus.sync_read("Present_Position", num_retry=3)
    return {m: float(p[m]) for m in ARM}


def grip_load(bus):
    return abs(int(bus.read("Present_Load", "gripper", normalize=False, num_retry=3))) % 1024


def hold_here(bus, motors):
    """지금 위치를 목표로 적은 뒤 힘을 켠다. 갑자기 튀지 않게 하는 순서."""
    now = bus.sync_read("Present_Position", motors, num_retry=3)
    bus.sync_write("Goal_Position", {m: float(now[m]) for m in motors})
    bus.enable_torque(motors, num_retry=3)


def grip(bus, target, limit, sec):
    bus.write("Torque_Limit", "gripper", limit, normalize=False, num_retry=3)
    bus.sync_write("Goal_Position", {"gripper": float(target)})
    time.sleep(sec)


def wait_grip(bus):
    """손가락이 멈출 때까지 기다린다 (최대 5초)"""
    t0 = still = time.time()
    last = float(bus.read("Present_Position", "gripper", num_retry=3))
    while time.time() - t0 < 5:
        time.sleep(0.05)
        p = float(bus.read("Present_Position", "gripper", num_retry=3))
        if abs(p - last) > 0.5:
            last, still = p, time.time()
        if time.time() - still > 0.4:
            break
    print(f"  손가락이 멈추기까지 {time.time() - t0 + 0.3:.1f}초")


def move(bus, st, target, speed, fix=True):
    """st = 마지막 자세(pose)와 처짐 보정값(off). 부드럽게 출발하고 멈춘다."""
    a, off0 = dict(st["pose"]), dict(st["off"])
    off1 = off0 if fix else {m: 0.0 for m in ARM}
    far = max(abs(target[m] - a[m]) for m in ARM)
    T = max(1.0, 1.5 * far / (MAX_SPEED * speed))
    t0, bad = time.time(), None
    while True:
        s = min(1.0, (time.time() - t0) / T)
        k = s * s * (3 - 2 * s)
        cmd = {m: a[m] + (target[m] - a[m]) * k + off0[m] + (off1[m] - off0[m]) * k for m in ARM}
        bus.sync_write("Goal_Position", cmd)
        now = read_arm(bus)
        worst = max(ARM, key=lambda m: abs(now[m] - cmd[m]))
        if abs(now[worst] - cmd[worst]) > STOP_ERR:
            bad = bad or time.time()
            if time.time() - bad > 0.3:
                raise Blocked(KOR[ARM.index(worst)])
        else:
            bad = None
        if s >= 1.0:
            break
        time.sleep(0.015)
    st["pose"], st["off"] = dict(target), dict(off1)
    if fix:                                  # 무게로 처진 만큼 목표를 조금 더 준다
        for _ in range(25):
            time.sleep(0.05)
            now = read_arm(bus)
            err = {m: target[m] - now[m] for m in ARM}
            if max(abs(e) for e in err.values()) < 0.5:
                break
            for m in ARM:
                st["off"][m] = max(-MAX_FIX, min(MAX_FIX, st["off"][m] + 0.25 * err[m]))
            bus.sync_write("Goal_Position", {m: target[m] + st["off"][m] for m in ARM})


def teach(bus):
    print("\n팔을 손으로 잡아 주세요. 곧 팔의 힘이 풀립니다.")
    input("잡았으면 엔터 > ")
    bus.disable_torque(ARM, num_retry=5)
    hold_here(bus, ["gripper"])
    grip(bus, OPEN, 400, 1.0)
    poses, i = {}, 0
    while i < len(STEPS):
        key, name, tip = STEPS[i]
        print(f"\n[{i + 1}/{len(STEPS)}] {name}: {tip}")
        if input("  맞추고 엔터 (앞 단계 다시 = r) > ").strip().lower() == "r":
            i = max(0, i - 1)
            continue
        got = []
        for _ in range(5):
            got.append(read_arm(bus))
            time.sleep(0.02)
        poses[key] = {m: round(sum(g[m] for g in got) / len(got), 2) for m in ARM}
        print("  저장됨")
        for k, m in zip(KOR, ARM):
            print(f"    {k:<8}{poses[key][m]:>8.1f}°")
        print(f"    {'6 그리퍼':<8}{float(bus.read('Present_Position', 'gripper', num_retry=3)):>8.1f}")
        i += 1
    os.makedirs(DATA, exist_ok=True)
    with open(POSES, "w") as f:
        json.dump(poses, f, indent=2)
    print(f"\n자세 4개 저장 완료: {POSES}")
    input("팔을 대기 자세로 접어 놓고 엔터 > ")


def play(bus, speed):
    with open(POSES) as f:
        P = json.load(f)
    now = read_arm(bus)
    off = max(ARM, key=lambda m: abs(now[m] - P["rest"][m]))
    if abs(now[off] - P["rest"][off]) > 20:
        print(f"\n팔이 대기 자세와 다릅니다 ({KOR[ARM.index(off)]} {now[off] - P['rest'][off]:+.0f}°).")
        input("팔을 손으로 잡고 엔터. 힘이 풀리면 대기 자세로 접은 뒤 다시 실행하세요 > ")
        return
    zero = {m: 0.0 for m in ARM}
    hold_here(bus, ARM + ["gripper"])
    st = {"pose": now, "off": dict(zero)}
    n = ok = 0
    try:
        while True:
            c = input("\n휴지를 제자리에 놓고 엔터 = 시작, q = 끝 > ").strip().lower()
            if c == "q":
                break
            grip(bus, OPEN, 400, 0.6)
            move(bus, st, P["over"], speed)
            move(bus, st, P["grab"], speed * 0.6)
            grip(bus, 0, HOLD_LIMIT, 0.3)
            wait_grip(bus)
            u, l = float(bus.read("Present_Position", "gripper", num_retry=3)), grip_load(bus)
            print(f"  잡은 뒤: 벌림 {u:.1f}, 힘 {l}")
            move(bus, st, P["over"], speed * 0.6)
            move(bus, st, P["bin"], speed)
            grip(bus, OPEN, 400, 0.8)
            move(bus, st, P["over"], speed)
            move(bus, st, P["rest"], speed, fix=False)
            r = input("  휴지통에 들어갔나요? (y / n) > ").strip().lower()
            n += 1
            ok += r == "y"
            print(f"  지금까지 {n}번 중 {ok}번 성공")
            new = not os.path.exists(LOG)
            with open(LOG, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "speed", "grip_pos", "grip_load", "success"])
                w.writerow([datetime.now().isoformat(timespec="seconds"), speed, round(u, 1), l, int(r == "y")])
    except (KeyboardInterrupt, Blocked, ConnectionError) as e:
        try:                                 # 힘은 켜 둔 채로 그 자리에 멈춘다
            bus.sync_write("Goal_Position", read_arm(bus))
        except ConnectionError:
            pass
        print("\n멈췄습니다.")
        if isinstance(e, Blocked):
            print(f"관절 [{e}]이(가) 무언가에 막혔습니다.")
        elif isinstance(e, ConnectionError):
            print(f"통신이 끊겼습니다: {e}")
    input("팔을 손으로 받치고 엔터. 힘이 풀립니다 > ")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("teach", "play"):
        sys.exit(__doc__)
    speed = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    if not 0.2 <= speed <= 1.5:
        sys.exit("속도는 0.2 ~ 1.5 사이로 넣어 주세요.")
    if mode == "play" and not os.path.exists(POSES):
        sys.exit("저장된 자세가 없습니다. 먼저 python pick.py teach")
    bus = SOFollower(SOFollowerRobotConfig(port=PORT, id=ID)).bus
    bus.connect()
    try:
        teach(bus) if mode == "teach" else play(bus, speed)
    finally:
        bus.disconnect(disable_torque=True)
        print("연결을 끊었습니다.")


if __name__ == "__main__":
    main()
