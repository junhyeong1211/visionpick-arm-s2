# 03_lime — 라임이

카메라로 물건을 찾아 집고, 도는 물체는 자리를 예측해서 집는다. 말로 시키면 표정과 목소리로 대답한다.

```
마이크 ─▶ hear.py ─▶ talk.py ─▶ AI가 물건 이름만 고름 ─▶ eye.py(위치) / arm.py(티칭) ─▶ 팔
                         └▶ voice.py ─▶ face.py ─▶ 얼굴 모듈 (표정, 스피커)
```

| 파일 | 역할 |
|---|---|
| `arm.py` | 팔. `teach 이름`으로 손으로 가르치고 `run 이름 속도`로 재생 |
| `eye.py` | 카메라. `see` 화면 보기, `calib 큐브` 15점 보정, `finish 큐브` 마무리, `learn 이름` 색 배우기, `pick 이름 속도` 집기 |
| **`spin.py`** | 도는 물체 따라가기와 예측. `spin.py 큐브 2`는 팔 없이 예측만 연습 |
| **`catch.py`** | **도는 큐브 집기.** `practice` 멈춘 큐브, `0.5` / `2` 도는 큐브, `turn` 원판 속도 재기 |
| **`sushi.py`** | **접시 위의 검정 블록 집기.** `see` 찾기만, `height` 손끝 높이 정하기, 인자 없이 멈춘 블록, `2` 도는 블록 |
| `look.py`, `toy.py` | 피규어의 이름을 AI가 맞히고 팔로 집기 |
| `show.py`, `chat.py` | 말로 시키면 고르고, 집고, 이유를 말하기 |
| `talk.py` | 메인. 듣고, 생각하고, 대답하고, 집기 |
| `hear.py` | 웹캠 마이크 + faster-whisper |
| `voice.py` | Supertonic 음성 합성 |
| `face.py` | 얼굴 모듈 제어. 끊겨도 멈추지 않음 |
| `song.py`, `xmas.py` | 징글벨(1857, 저작권 만료) 종소리 연주와 트리 춤 |

![트리 자세](../../media/photos/2026-12-25_christmas-tree-show.jpg)

## 도는 물체를 집는 순서

```
python eye.py calib 큐브     # 카메라 ↔ 로봇 맞추기 (카메라나 팔이 움직이면 다시)
python spin.py 큐브 2        # 팔 없이 예측만
python catch.py 2            # 2 rpm으로 도는 큐브
python sushi.py height       # 손끝 높이를 눈으로 정하기
python sushi.py 2            # 2 rpm으로 도는 블록
```

먼저 멈춘 물체를 한 번 집어 걸리는 시간을 재고, 실패하면 도는 물체로 넘어가지 않는다. 원판 보드 USB는 허브가 아니라 PC에 바로 꽂는다.

## 환경

Ubuntu 24.04, LeRobot 0.7.2, SO-101 follower 보정 완료(id `visionpick`). 파일은 모두 `~/robotics`에 둔다. 보정값과 기록은 `~/robotics/data`에 저장되며 PC마다 달라서 저장소에 올리지 않는다.

```
pip install opencv-python faster-whisper supertonic soundfile pyserial
pip install anthropic          # Claude API를 쓸 때만
```

AI는 기본으로 PC 안의 Ollama(`qwen3:8b`)를 쓴다. `~/.robot_key` 파일에 API 키가 있으면 Claude API로 바뀐다. **키는 저장소에 올리지 않는다.**

## 안전 규칙

- 움직이는 동안 아무 키나 누르면 멈춘다.
- AI는 저장된 물건 이름만 고른다. 관절 각도는 티칭 값이나 `eye.py`의 계산에서만 나온다.
- AI의 답이 이상하거나 8초를 넘으면 팔은 움직이지 않는다.
- 도는 물체를 집을 때 키를 누르면 **원판과 팔이 함께** 멈춘다. 물체가 6초 넘게 안 보여도 멈춘다.
- 관절이 목표보다 30° 넘게 0.3초 밀리면 막힌 것으로 보고 멈춘다.
- "성공" 표정은 벌림이나 부하로 잡은 것을 확인했을 때만 나온다.

## 확인 상태 (2026-12-31)

| 기능 | 상태 |
|---|---|
| 멈춘 큐브 카메라 집기 | **10/10** ([EXP-011](../../docs/experiments.md#exp-011)) |
| 도는 큐브 집기 | 0.5 rpm **10/10**, 2 rpm **21/21** ([EXP-014](../../docs/experiments.md#exp-014)) |
| 접시 위 초밥 크기 블록 | 멈춤 **4/4**, 2 rpm **4/4** ([EXP-015](../../docs/experiments.md#exp-015)) |
| 피규어 집기, 이유 말하기 | 동작 확인, 성공 횟수 기록 없음 |
| 진짜 초밥 | 시험 전 |
| 말로 시켜 티칭한 자리의 큐브 집기 | 동작 확인, 성공 횟수 기록 없음 |
| 트리 공연 | 동작 확인 (사용자 보고) |
| 귤 집기, 카메라와 음성을 합친 동작 | 시험 전 |
