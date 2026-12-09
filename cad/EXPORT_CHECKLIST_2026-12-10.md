# CAD 내보내기 체크리스트 (2026-12-10)

- [ ] Fusion 브라우저에서 **바디 우클릭 → Save As Mesh** (컴포넌트 단위 내보내기는 링크 부품이 있으면 실패함)
- [ ] 단위 **Millimeter**, Refinement **High**
- [ ] 미러로 만든 바디(엔드캡, 링)도 각각 내보내기
- [ ] Bambu Studio에서 non-manifold 경고가 뜨면 (수리) 후 미리보기에서 랙-브래킷 경계 확인
- [ ] STEP도 함께 `cad/fusion/`에 저장 (Fusion 없이도 열 수 있게)
- [ ] 파일 이름: `번호_부품명.stl` (예: `06_Base.stl`, `07_Drum_Bottom_F.stl`)

| 번호 | 부품 | 출처 |
|---|---|---|
| 01 | Chassis | Fusion |
| 02 | Pinion 24T m1 v3 | `cad/print/generated/` (CadQuery 스크립트) |
| 03 | Rack A·B | 브래킷에 일체화 |
| 04 | Bracket A, B | Fusion |
| 05 | Finger A, B / Pad 1, 2 | Fusion |
| 06 | Base | Fusion |
| 07 | Drum Top / Bottom F, R | Fusion |
| 08 | Endcap ×2 / Lime Ring ×2 | Fusion |
| 09 | Flange Adapter | 설계 중 |
| 10 | Test Stand | 예정 |
