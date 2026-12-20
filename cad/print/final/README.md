# 출력용 최종 파일 (그리퍼 v1, 2026-12-20 동결)

**출력은 이 폴더만 쓴다.** 좌표는 Fusion 조립 좌표 그대로(개폐 30 mm 상태)라서 모든 파일을 한꺼번에 불러오면 조립된 모습이 된다.

| 파일 | 수량 | 소재 | 방향 | 벽 / 채움 | 서포트 |
|---|---|---|---|---|---|
| `01_Chassis.stl` | 1 | PETG Translucent | 뒤집음 (브릿지 면이 판) | 4 / 20% | 트리 |
| `02_Pinion_24T_m1_v3.stl` | 1 | PLA Matte | 허브 위 | 4 / 40% | 없음 |
| `04_Bracket_A_v4.stl`, `04_Bracket_B_v4.stl` | 각 1 | PLA Matte | 손가락 쪽 아래판이 판, 블록 면이 맨 위 | 5 / 60% | 트리 (빌드 플레이트 전용 끔), 최상단 다림질 |
| `05_Finger_A.stl`, `05_Finger_B.stl` | 각 1 | PLA Matte | 눕힘 | 3 / 15% | 트리 |
| `06_Base_v4.stl` | 1 | PLA Matte | 바닥이 판 | 4 / 30% | 트리 (빌드 플레이트 전용) |
| `07_Drum_Top.stl` | 1 | PLA Matte | 세움 (88 mm) | 3 / 15% | 없음, 브림 5 mm |
| `07_Drum_Bottom_F.stl`, `07_Drum_Bottom_R.stl` | 각 1 | PLA Matte | 세움 | 3 / 15% | 없음, 브림 5 mm |
| `08_Endcap.stl` | 2 | PLA Matte | 바깥면이 판 | 3 / 15% | 없음 |
| `09a_Arm_Flange.stl` | 1 | PLA Basic 라임 | 혼 홈이 위 | 4 / 40% | — |
| `09b_Tool_Adapter_v2.stl` | 1 | PLA Matte | 원판이 판 | 4 / 40% | 없음 |

- 03 랙은 04 브래킷과 한 몸이라 파일이 따로 없다.
- **이 폴더에 아직 없는 것**: `05_Pad1/Pad2`(라임, 각 2개, X-Y 수평확장 −0.1), `08_Lime_Ring`(라임 띠, 2개). Fusion에서 내보내 추가한다.
- 공통: Bambu P2S, 0.4 노즐, 레이어 0.20, Matte는 노즐 +5~10℃. 자세한 이유는 [print-settings.md](../../../docs/print-settings.md).
- v4, v2가 붙은 파일은 메시를 직접 수정한 것이다([cad/review](../../review/)). **Fusion 원본에는 아직 반영되지 않았다.**
