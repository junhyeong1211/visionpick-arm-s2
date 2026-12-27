# 회전 원판 출력 파일

| 파일 | 내용 | 상태 |
|---|---|---|
| **`spring_mount.stl`** | NEMA17을 거꾸로 매다는 스프링 거치대, 82.7 × 68 × 37 mm. 1.2 mm 판 두 장이 휘며 바퀴를 원판에 붙인다 | **사용 중 (12/27)** |
| `motor_mount.stl` | 처음 만든 고정식 거치대, 79.5 × 58 × 37 mm | 쓰지 않음. 원판이 밀려 교체 ([EXP-012](../../../docs/experiments.md#exp-012)) |
| `drive_wheel_x2.stl` | Ø38 × 12 바퀴 2개. 점 1개 = 구멍 5.15 / 평면 4.65, 점 2개 = 5.30 / 4.80 | 점 1개짜리 사용 |
| `box_fit_check.stl` | 배선 상자의 보드 자리만 얇게 뽑는 시험판. **먼저 출력** | 보드 두 개 맞음 |
| `box_ring.stl` | 스위치 둘레 링 | 사용 중 |
| `box_base.stl`, `box_lid.stl` | 배선 상자 아래, 뚜껑. 뚜껑의 22 mm 구멍은 비상정지용이라 둥근 스위치가 조금 헐겁다 | 사용 중 |
| `scripts/build_disc.py` | 고정식 거치대와 바퀴를 만드는 코드 (manifold3d, trimesh) | |
| `source/spring_mount.part.txt` | 스프링 거치대의 치수가 적힌 설계 원본 (Partdown) | |

출력 설정: [print-settings.md](../../../docs/print-settings.md)
