# 03_lime — 라임이

카메라로 물건을 찾아 집고, 말로 시키면 표정과 목소리로 대답한다.

```
마이크 ─▶ hear.py ─▶ talk.py ─▶ AI가 물건 이름만 고름 ─▶ eye.py(위치) / arm.py(티칭) ─▶ 팔
                         └▶ voice.py ─▶ face.py ─▶ 얼굴 모듈 (표정, 스피커)
```

| 파일 | 역할 |
|---|---|
| `arm.py` | 팔. `teach 이름`으로 손으로 가르치고 `run 이름 속도`로 재생 |
| `eye.py` | 카메라. `see` 화면 보기, `calib 큐브` 9점 보정, `finish 큐브` 마무리, `learn 이름` 색 배우기, `pick 이름 속도` 집기 |
| `talk.py` | 메인. 듣고, 생각하고, 대답하고, 집기 |
| `hear.py` | 웹캠 마이크 + faster-whisper |
| `voice.py` | Supertonic 음성 합성 |
| `face.py` | 얼굴 모듈 제어. 끊겨도 멈추지 않음 |
| `song.py`, `xmas.py` | 징글벨(1857, 저작권 만료) 종소리 연주와 트리 춤 |

![트리 자세](../../media/photos/2026-12-25_christmas-tree-show.jpg)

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
- 관절이 목표보다 30° 넘게 0.3초 밀리면 막힌 것으로 보고 멈춘다.
- "성공" 표정은 벌림이나 부하로 잡은 것을 확인했을 때만 나온다.

## 확인 상태 (2026-12-26)

| 기능 | 상태 |
|---|---|
| 멈춘 큐브 카메라 집기 | **10/10** ([EXP-011](../../docs/experiments.md#exp-011)) |
| 말로 시켜 티칭한 자리의 큐브 집기 | 동작 확인, 성공 횟수 기록 없음 |
| 트리 공연 | 동작 확인 (사용자 보고) |
| 귤 집기, 카메라와 음성을 합친 동작 | 시험 전 |
