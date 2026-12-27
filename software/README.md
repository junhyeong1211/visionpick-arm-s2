# software

시즌 1의 `firmware/01_~` 방식처럼 단계 순서대로 번호를 붙여 추가한다.

| 폴더 | 내용 | 상태 |
|---|---|---|
| [`01_gripper/`](01_gripper/) | 그리퍼 단독 구동, 촬영용 동작, 힘 올리기 시험 | 동작 확인 (12/20) |
| [`02_teaching/`](02_teaching/) | 손으로 가르친 자세 재생, 성공률 기록 | 동작 확인 (12/22) |
| [`03_lime/`](03_lime/) | 카메라로 찾아 집기, 음성 대화, 크리스마스 공연 | 동작 확인 (12/25) |
| [`04_face/robot_face/`](04_face/robot_face/) | 얼굴 모듈 펌웨어 v0.2 (ESP32-S3) | 동작 확인 |
| [`05_turntable/disc_motor/`](05_turntable/disc_motor/) | 원판 모터 펌웨어 (ESP32 + TMC2209) | 2 rpm 확인 (12/27) |
| `06_predict/` | 원판 각도 추적과 예측 집기 | 예정 |
| `07_moveit/` | ROS 2 Jazzy + MoveIt 2 연동 | 예정 |

## 01_gripper/gripper_film.py

PC에서 버스 서보 보드로 그리퍼 서보(ID 6)를 직접 구동한다. Feetech SDK 없이 `pyserial`로 STS 프로토콜 패킷을 직접 보낸다(SDK 버전마다 클래스 이름이 달라서).

**환경**: Waveshare Bus Servo Adapter (A), 점퍼 B(USB), 12V 6A, Windows COM5, 1 Mbps. 포트와 ID는 파일 위쪽 상수로 바꾼다. FD(Feetech Debug)가 같은 포트를 잡고 있으면 열리지 않는다.

```
uv run --with pyserial gripper_film.py mech            # 느리게 계속 여닫기
uv run --with pyserial gripper_film.py center 32       # Enter = 닫기 / Enter = 열기
uv run --with pyserial gripper_film.py hold 32         # 닫고 유지
uv run --with pyserial gripper_film.py egg 32 100      # 느리게 닫기 + 토크 제한 10%
uv run --with pyserial gripper_film.py ramp 5 60 2 44  # 5 N부터 2 N씩 60 N까지, 물체 폭 44 mm
```

| 기능 | 방법 |
|---|---|
| 위치 ↔ 개폐 폭 | 실측 보정: 위치 700 = 25 mm, 1900 = 66 mm (0.0342 mm/카운트, [EXP-007](../docs/experiments.md#exp-007)) |
| 이중 안전 범위 | 스크립트 `POS_MIN/POS_MAX` = FD 각도 제한 (900 / 1850) |
| 토크 제한 | 주소 48(RAM)에 임시로 쓴다. 종료 시 15%로 복귀, 전원을 끄면 EEPROM 값으로 돌아감 |
| `ramp` 판정 | 출발(마찰 측정) → 닿음(물체 폭 도달) → 잡음(2단계 연속 정지) → 버티지 못함(2.5 mm 이상 급히 닫힘). CSV 로그 저장 |
| 잡는 힘 추정 | 설정 힘 − 마찰. 설정 힘 = 토크 제한 × 2.94 N·m ÷ (2 × 12 mm). **센서 실측이 아닌 추정값** |

한계: 힘은 서보 토크 제한에서 계산한 값이고 로드셀로 검증하지 않았다. 깨짐, 미끄러짐, 휨은 서보 데이터만으로 구분할 수 없어 영상으로 확인한다([EXP-008](../docs/experiments.md#exp-008)).

## 02_teaching/pick.py

팔을 손으로 옮겨 자세 4개를 저장하고, 그 각도를 재생해 물체를 집어 통에 넣는다. 카메라는 쓰지 않는다.

**환경**: Ubuntu 24.04, LeRobot 0.7.2, SO-101 follower 캘리브레이션 완료(id `visionpick`). 포트는 `/dev/ttyACM*`에서 자동으로 찾는다.

```
python pick.py teach      # 자세 4개 저장
python pick.py play 0.5   # 절반 속도로 재생 (처음에는 물체 없이)
python pick.py play       # 보통 속도
```

| 기능 | 방법 |
|---|---|
| 출발할 때 튀지 않기 | 현재 위치를 목표로 쓴 뒤 토크를 켠다 |
| 부드러운 이동 | 관절 각도를 S자 곡선으로 보간, 최고 45°/s |
| 처짐 보정 | 멈춘 뒤 목표와 실제 각도 차이만큼 목표를 더한다 (관절당 최대 8°) |
| 잡기 | 토크 제한 13%로 닫고, **손가락이 멈출 때까지** 기다린다 |
| 막힘 감지 | 25° 이상 못 따라가는 상태가 0.3초 넘으면 그 자리에 멈춘다 |
| 기록 | 시각, 배속, 벌림, 부하, 성공 여부를 CSV로 저장 |

한계: 관절 각도만 외우므로 물체나 받침이 움직이면 빗나간다. 힘은 토크 제한 값이며 로드셀로 검증하지 않았다. 시험 결과는 [EXP-010](../docs/experiments.md#exp-010).

## 04_face/robot_face

Arduino IDE: **ESP32S3 Dev Module**, USB CDC On Boot: Enabled, Flash 4MB, 라이브러리 LovyanGFX. 시리얼 115200으로 `idle`, `find`, `ok`, `no`, `vol 0~100`, `pcm 바이트수`(목소리)를 받는다.

## 05_turntable/disc_motor

Arduino IDE: **ESP32 Dev Module**. 시리얼 115200으로 숫자를 보내면 원판이 1분에 그만큼 돈다. 명령은 [turntable.md](../docs/turntable.md#구동).
