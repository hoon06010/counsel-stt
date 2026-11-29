# 2026-11-29 M1 측정 기록

[해석과 한계](../../../docs/PERFORMANCE_RESULTS.md)를 먼저 읽습니다.
숫자, 출력 텍스트, 오류와 해시는 측정 산출물에서 그대로 복사했습니다.
개인 경로만 `$REPO`, `$HOME`, `$MODEL_SNAPSHOT`으로 바꿨습니다.
`artifacts` 경로의 상세 로그는 실행자의 로컬 감사 폴더에 있습니다.
합성 입력과 정답은 [fixtures](../../fixtures)에 있습니다.

`$MODEL_SNAPSHOT`은 `Systran/faster-whisper-large-v3`의
`edaa852ec7e145841d8ffdb056a99866b5f0a478` 리비전입니다.
첫 실험은 `large-v3` 이름을 사용했고, 다음 실험은 같은 로컬 스냅샷을 명시했습니다.

- `comparison-large`는 기본값, 8스레드, 탐색 폭 1을 각 5회 비교했습니다.
- `comparison-threads2`는 기본값과 2스레드를 각 5회 비교했습니다.
- `retry-measurement.json`은 실제 파일 처리와 안정화 대기를 측정했습니다. 양쪽 요약 함수는 같은 고정 응답으로 대체했습니다. 실제 요약 모델 시간은 아닙니다.

`initial`과 `warm`은 같은 자식 프로세스 안의 첫 번째와 두 번째 실제 추론입니다.
초기화는 별도이며 각 반복은 새 프로세스입니다. 프로필 순서는 반복마다 반대로 바뀝니다.
실험끼리 기본값 표본을 합쳐 비교하지 않습니다.

공개한 `benchmarks/measure_retry.py`를 다시 실행한 `retry-reproduction.json`에서도 기존 중앙값 6.029초, 변경 후 0.00096초, 오류 0건을 확인했습니다. 이 추가 실행은 첫 측정 표본과 합치지 않았습니다.

`smoke-quiet-silence`는 낮은 음량과 무음의 처리 결과를 각 설정당 1회 확인한 별도 검증입니다. 속도 개선 판정에는 사용하지 않았습니다.
