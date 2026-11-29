# 합성 한국어 평가 파일

macOS 26.6.2의 Yuna 음성을 속도 170으로 합성했습니다.
원문은 `reference.txt`입니다. PyAV 18.1.1로 16kHz 모노로 변환하고 AAC를 m4a에 저장했습니다.
`say`가 만든 음성을 faster-whisper의 decode_audio로 읽고 PyAV의 AAC 인코더에 전달했습니다.

- `synthetic-korean.m4a`는 디코딩 기준 26.176초입니다.
- `synthetic-korean-quiet.m4a`는 인코딩 전 진폭에 0.1을 곱한 파일입니다.
- `silence.m4a`는 5초의 영값 입력을 AAC로 인코딩한 파일이며 디코딩 결과는 5.12초입니다.

속도 비교와 전사 일관성 확인에 사용합니다. 이 샘플의 결과를 실제 상담 품질로 일반화하지 않습니다.
새 모델이나 디코딩 설정을 적용하기 전에는 실제 녹음 길이, 배경 소음과 여러 화자를 포함한 자료로 확인합니다.

```powershell
.\.venv\Scripts\python.exe benchmark.py `
    --audio benchmarks/fixtures/synthetic-korean.m4a `
    --reference benchmarks/fixtures/reference.txt `
    --profiles benchmark-profiles.example.json `
    --trials 5 `
    --stt-only `
    --output benchmark-results/run-01
```
