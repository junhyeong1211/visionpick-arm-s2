# 배선 (Season 2)

```
12V 6A 어댑터 ─(DC 5.5×2.1)─▶ Bus Servo Adapter (A) ─(3핀 버스)─▶ STS3215 ID 1 → 2 → … → 6
                                   │ 점퍼 B (USB)
                                   └─(USB-C)─▶ PC (FD, Python, 이후 ROS 2)
```

- STS3215는 PWM이 아니라 **시리얼 버스**(반이중 TTL, 1 Mbps)로 명령을 받는다. 보드가 USB ↔ 버스 변환과 12V 전달을 맡는다.
- 서보는 데이지 체인으로 잇는다. 그리퍼 서보(ID 6)의 케이블은 드럼 위 커버의 노치(+Y)로 나온다.
- 서보를 연결하거나 뺄 때는 **12V를 먼저 뽑는다.**
- 그리퍼 서보 EEPROM 설정 (FD Programming 탭): Min Angle 900, Max Angle 1850, Max Torque 150 (15%)

회전 원판(NEMA17 + TMC2209, AS5600) 배선은 원판 제작 때 추가한다.
