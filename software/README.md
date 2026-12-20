# software

시즌 1의 `firmware/01_~` 방식처럼 단계 순서대로 번호를 붙여 추가한다.

| 폴더 | 내용 | 상태 |
|---|---|---|
| [`01_gripper/`](01_gripper/) | 그리퍼 단독 구동, 촬영용 동작, 힘 올리기 시험 | 동작 확인 (12/20) |
| `02_arm_calibration/` | SO-101 관절 ID 1~5 캘리브레이션 | 예정 |
| `03_moveit/` | ROS 2 Jazzy + MoveIt 2 연동 | 예정 |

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
