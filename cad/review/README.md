# 조립 검토와 메시 수정 기록 (2026-12-19 ~ 12-20)

조립 중 부품이 부서진 뒤, 모든 부품 STL을 조립 좌표에 놓고 코드로 검사했다. 과정과 원인은 [EXP-009](../../docs/experiments.md#exp-009).

| 스크립트 | 내용 |
|---|---|
| `scripts/scene.py` | 전체 부품을 한 장면으로 불러오기. 개폐 폭에 따라 브래킷, 손가락, 블록 이동 |
| `scripts/check_interference.py` | 개폐 30 / 35 / 45 / 55 / 65 mm에서 모든 부품 쌍의 겹침 부피 |
| `scripts/check_assembly_paths.py` | 부품을 끼우는 경로를 0.5~1 mm씩 이동하며 간섭 확인 |
| `scripts/check_clearance.py` | 부품 쌍 사이 최소 틈 |
| `scripts/bracket_v3.py`, `bracket_v4_base_v3.py`, `base_v4.py`, `09b_v2.py` | 각 수정본을 만든 불리언 연산 |

도구: Python, `trimesh`, `manifold3d`. 스크립트 안의 파일 경로는 작업 당시 경로라서 다시 돌리려면 고쳐야 한다. 서보와 레일은 상자로 근사했고, 케이블, 패드, 라임 띠는 검사에 포함되지 않았다.

| 그림 | 내용 |
|---|---|
| ![](images/2026-12-19_bracket-v3.png) | 브래킷 v3: 블록 나사 2개 → 3개 |
| ![](images/2026-12-20_bracket-v4_base-v3.png) | 브래킷 v4 목 보강, 받침대 슬롯과 레일 틈 |
| ![](images/2026-12-20_base-v4-ledge.png) | 받침대 v4: 조립 경로를 막던 윗면 턱 제거 |
| ![](images/2026-12-20_09b-v2-tool-access.png) | 09b v2: 나사와 렌치가 들어갈 공간 |
