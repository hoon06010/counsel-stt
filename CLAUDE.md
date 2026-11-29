# CLAUDE.md

Claude Code가 이 저장소에서 작업할 때 참고하는 지침입니다.

## 프로젝트 개요

Galaxy Tab에서 녹음한 상담 음성을 Galaxy Book4 Edge가 자동으로 텍스트 변환·요약해
태블릿으로 돌려보내는 **완전 로컬** 시스템입니다. 외부로 데이터가 나가지 않습니다.

- **파이프라인**: Syncthing 수신 → watchdog 감지 → faster-whisper STT → EXAONE 요약 → results 저장 → Syncthing 송신
- **실행 환경**: Windows on ARM (Snapdragon X Plus), **CPU 전용**
- **구성**: 운영 코드는 `main.py`, 비교 실행은 `benchmark.py`

## 데이터 경로

```
~/상담/
├── recordings/     입력 (Syncthing 받기 전용)
├── results/        출력 (Syncthing 보내기 전용)
├── processed.json  처리 이력
└── log.txt         실행 로그 (5MB 초과 시 log.old.txt로 로테이션)
```

## 실행

```powershell
python main.py       # 화면 확인용
pythonw main.py      # 백그라운드 (작업 스케줄러 등록용, 로그는 log.txt에만)
```

설치 순서와 Syncthing/전원 옵션/작업 스케줄러 설정은 `README.md` 참고.
기존 Windows ARM 운영 환경은 x64 Python 가상환경을 사용합니다. 해당 가상환경의 Python으로 `-m pip install -r requirements.txt`를 실행합니다.

## 코드 구조

`main.py`가 모델 설정, 추론, 큐와 파일 처리 이력을 소유합니다.
`InferenceSettings`는 변경 불가능한 설정이고 `main()`에서 워커 시작 전에 적용합니다.
모델 초기화 이후에는 설정을 바꿀 수 없습니다.
`benchmark.py`는 같은 추론 함수를 새 프로세스에서 순차 실행하며 운영 폴더에 쓰지 않습니다.

| 영역 | 심벌 |
|---|---|
| 설정 검증 | `InferenceSettings`, `load_inference_settings`, `configure_inference` |
| 모델과 추론 | `get_whisper_model`, `run_stt`, `run_summary` |
| 파일 처리와 복구 | `wait_for_stable`, `process_file`, `load_processed`, `save_processed` |
| 직렬 실행 | `worker_loop`, `RecordingHandler`, `scan_existing`, `main` |
| 로그 | `_Tee`, `setup_logging` |

함수 위치는 `rg -n '^(class|def) ' main.py`로 확인합니다.
줄 번호를 문서에 중복 관리하지 않습니다.

## 설계상 지켜야 할 것

- **STT는 반드시 직렬.** `WhisperModel` 인스턴스는 동시 `transcribe()` 호출에 안전하지 않고,
  large-v3는 CPU/메모리를 모두 점유합니다. `_work_queue` + 단일 워커 구조를 깨지 마세요.
- **저장된 전사문으로 요약만 재시도할 때는 음성을 기다리지 않음.** 전사문이 없거나 비어 있는 STT 경로에서는 파일 안정화 확인을 유지합니다.
- **빈 결과를 LLM에 넘기지 말 것.** 무음/녹음 실패로 STT 결과가 비면 요약을 건너뜁니다.
  빈 텍스트를 요약시키면 상담 내용을 창작합니다 — 의료 맥락에서 심각한 오작동입니다.
- **요약 프롬프트는 보수적으로.** `SYSTEM_PROMPT`는 "텍스트에 없는 내용 추가·추론 금지"를 명시합니다.
  이 제약을 완화하지 마세요.
- **오류는 삼키되 죽지 말 것.** 한 파일이 실패해도 시스템 전체는 계속 실행되어야 합니다.
- **모든 출력은 `log.txt`에도 남아야 함.** `pythonw` 실행 시 터미널이 없어 로그가 유일한 진단 수단입니다.

## 알려진 이슈

`PLAN-windows-test.md`의 A-1~A-6은 기존 변경 기록상 **2026-07-25 수정 완료**했습니다. 계획 문서의 옛 코드 인용은 현재 구현이 아닙니다.
검증 결과와 남은 항목은 `PLAN-windows-test.md`를 참고하세요.

남은 확인 항목:

| 이슈 | 내용 |
|---|---|
| 실행 환경 | 기존 운영 기록은 **x64 Python venv(`.venv`)** 입니다. 2026-11-29 CTranslate2 4.9.1 배포에는 Windows ARM64 wheel이 없습니다. 에뮬레이션의 실제 속도 영향은 대상 PC에서 비교해야 합니다 |
| 처리 속도 | 근거 없는 예상 시간은 제거했습니다. `benchmark.py` 결과와 대상 PC 로그를 확인합니다. Mac 측정을 Windows 결과로 표시하지 않습니다 |
| 콘솔 인코딩 | 윈도우 기본 cp949 — 실행 시 `PYTHONUTF8=1` 권장. `log.txt`는 UTF-8로 정상 기록됨 |
| 덮개 닫힘 동작 | Modern Standby 기기라 제어판에 `덮개를 닫을 때 설정`이 없습니다. `powercfg`로 설정(관리자 권한 불필요, `README.md` 3장). 2026-07-26 설정 적용 완료, **덮개 닫고 실제 처리되는지는 미검증** |

## 테스트

```bash
python -m pytest -q
```

동작 테스트는 추론을 대체해 설정, 지연 생성자 소비, 무음, 재시도와 큐 순서를 확인합니다.
`tests/test_audio_decode.py`는 설치된 실제 PyAV 경로를 검증합니다.
`av<19`는 faster-whisper가 사용하는 `metadata_errors` 인자와의 호환성 제약입니다.

실제 모델 비교는 `docs/PERFORMANCE.md`의 명령을 사용합니다.
최소 5회 반복과 원문 비교 없이 속도 개선이나 정확도 유지를 주장하지 않습니다.
테스트를 위해 운영 `~/상담` 폴더를 삭제하지 않습니다.
감시 동작을 업무시간 밖에서 확인할 때만 `COUNSEL_STT_ALWAYS_ON=1`을 사용하고 검증 후 해제합니다.

## 문서 갱신 규칙

코드를 수정하면 함께 갱신합니다.

- `README.md` — 사용자용. 설치/운영 절차와 하단 "변경 내역"
- `CLAUDE.md` — 이 파일. 심벌 기반 코드 구조와 "알려진 이슈" 표
- `PLAN-windows-test.md` — 해결된 이슈는 0장으로 옮기고 해당 Step을 회귀 확인용으로 정리
