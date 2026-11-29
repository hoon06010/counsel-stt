# 상담 녹음 자동 STT + 요약 시스템

Galaxy Tab에서 녹음한 상담 음성을 Galaxy Book4 Edge가 자동으로 텍스트 변환·요약하여 태블릿으로 돌려보내는 완전 로컬 시스템입니다.  
모든 데이터는 두 기기 안에서만 처리됩니다.

---

## 폴더 구조

```
C:\Users\{사용자명}\상담\
├── recordings\    ← 태블릿 녹음 파일(m4a) 수신 (Syncthing 동기화)
├── results\       ← 변환 텍스트 + 요약 파일 저장 (Syncthing 동기화)
├── processed.json ← 처리 완료 파일 기록
└── log.txt        ← 실행 로그 (5MB 초과 시 log.old.txt로 보관)
```

스크립트를 처음 실행하면 폴더가 자동으로 생성됩니다.

---

## 설치 순서

### 1. Ollama 설치 및 EXAONE 모델 다운로드

1. [https://ollama.com/download](https://ollama.com/download) 에서 **Windows** 설치 파일을 받아 실행합니다.
2. 설치 후 터미널(PowerShell)을 열고 EXAONE 모델을 다운로드합니다.

```powershell
ollama pull exaone3.5:7.8b
```

3. 다운로드 완료 후 Ollama가 백그라운드에서 자동 실행됩니다.  
   시스템 트레이에 Ollama 아이콘이 표시되면 정상입니다.

---

### 2. Syncthing 설치 및 폴더 연결

Syncthing은 두 기기(Galaxy Tab, Galaxy Book4 Edge)에 각각 설치해야 합니다.

#### Galaxy Book4 Edge (Windows)

관리자 권한이 없으므로 **무설치(portable) 방식**으로 사용자 폴더에 설치합니다.

1. [Syncthing 릴리스](https://github.com/syncthing/syncthing/releases/latest)에서
   `syncthing-windows-arm64-<버전>.zip` 을 받아 압축을 풀고,
   내용을 `%LOCALAPPDATA%\Programs\Syncthing` 에 복사합니다. (ARM64 네이티브 빌드)
2. 첫 실행 전에 설정과 장치 키를 만듭니다.
   ```powershell
   & "$env:LOCALAPPDATA\Programs\Syncthing\syncthing.exe" generate
   ```
3. `%LOCALAPPDATA%\Syncthing\config.xml` 에서 외부 통신을 끕니다 (상담 음성이 외부 서버를 경유하지 않도록).

   | 항목 | 값 | 이유 |
   |---|---|---|
   | `globalAnnounceEnabled` | `false` | 외부 디스커버리 서버 미사용 |
   | `relaysEnabled` | `false` | 외부 릴리스 경유 차단 |
   | `natEnabled` | `false` | 공유기 포트 개방 안 함 |
   | `crashReportingEnabled` | `false` | 크래시 리포트 전송 안 함 |
   | `urAccepted` | `-1` | 사용 통계 전송 거부 |
   | `startBrowser` | `false` | 자동 실행 시 브라우저 안 뜨게 |
   | `localAnnounceEnabled` | `true` (유지) | 같은 WiFi에서 태블릿 탐색 |

   이 설정에서는 **두 기기가 같은 WiFi에 있을 때만** 동기화됩니다.
4. 로그인 시 자동 실행되도록 시작프로그램 폴더
   (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`)에 바로가기를 만듭니다.
   - 대상: `%LOCALAPPDATA%\Programs\Syncthing\syncthing.exe`
   - 인수: `serve --no-console --no-browser --log-file="%LOCALAPPDATA%\Syncthing\syncthing.log"`
5. 브라우저에서 `http://127.0.0.1:8384` 에 접속하면 Syncthing 관리 화면이 열립니다.
6. 오른쪽 상단 **장치 ID**를 메모해 둡니다.

#### Galaxy Tab (Android)

1. Play 스토어에서 **Syncthing** 앱을 설치합니다.
2. 앱을 열고 오른쪽 상단 **장치 ID**를 확인합니다.
3. **기기 추가** → Galaxy Book4 Edge의 장치 ID를 입력해 연결 요청을 보냅니다.
4. Galaxy Book4 Edge의 Syncthing 화면에서 연결 수락 알림을 승인합니다.

#### 폴더 공유 설정

| 폴더 | 태블릿 역할 | 노트북 역할 |
|------|------------|------------|
| `recordings` | **보내기 전용** | **받기 전용** |
| `results` | **받기 전용** | **보내기 전용** |

1. Galaxy Book4 Edge Syncthing에서 **폴더 추가**를 클릭합니다.
2. `recordings` 폴더 경로를 `C:\Users\{사용자명}\상담\recordings`로 설정하고, 역할을 **받기 전용**으로 설정합니다.
3. 같은 방법으로 `results` 폴더를 추가하고 역할을 **보내기 전용**으로 설정합니다.
4. 태블릿 Syncthing에서 각 폴더를 수락하고 역할을 반대로 설정합니다.

---

### 3. 덮개를 닫아도 동작하도록 설정 (Windows 전원 옵션)

노트북 덮개를 닫은 상태에서도 STT 처리가 계속 실행되도록 설정합니다.

> **Galaxy Book4 Edge는 제어판에 이 항목이 없습니다.**
> 최신 대기 모드(Modern Standby) 기기라 `덮개를 닫을 때 설정` 페이지 자체가 숨겨져 있습니다
> (레지스트리 `LIDACTION` 의 `Attributes=1`). 아래 명령으로 직접 설정합니다.
> **관리자 권한은 필요 없습니다.**

```powershell
# 덮개를 닫을 때: 아무 것도 하지 않음 (전원 연결 시 / 배터리 사용 시 모두)
powercfg /setacvalueindex SCHEME_CURRENT 4f971e89-eebd-4455-a8de-9e59040e7347 5ca83367-6e45-459f-a27b-476b1d01c936 0
powercfg /setdcvalueindex SCHEME_CURRENT 4f971e89-eebd-4455-a8de-9e59040e7347 5ca83367-6e45-459f-a27b-476b1d01c936 0

# 절전 모드로 전환: 안 함
powercfg /change standby-timeout-ac 0
powercfg /change standby-timeout-dc 0

# 무인 절전 시간 제한: 안 함 (절전에서 깨어난 뒤 2분 만에 다시 자는 것 방지)
powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP 7bc4a2f9-d8fc-4469-b07b-33eb785aaca0 0
powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP 7bc4a2f9-d8fc-4469-b07b-33eb785aaca0 0

# 변경 사항 적용
powercfg /setactive SCHEME_CURRENT
```

원래대로 되돌리려면 마지막 인자 `0`을 `1`(절전)로 바꿔 다시 실행합니다.

확인:

```powershell
powercfg /q SCHEME_CURRENT SUB_SLEEP
```

`STANDBYIDLE`의 AC/DC 설정 색인이 모두 `0x00000000`이면 정상입니다.

> **작업 스케줄러 작업도 함께 확인하세요.**
> 작업 속성 → **조건** 탭에서 `컴퓨터의 AC 전원이 켜져 있는 경우에만 작업 시작`과
> `컴퓨터가 배터리 전원으로 전환되면 중지`가 **모두 해제**되어 있어야
> 배터리 상태에서 덮개를 닫아도 처리가 계속됩니다.

> **덮개를 닫은 채로 돌릴 때는 전원 어댑터를 연결해 두세요.**
> large-v3 STT는 CPU를 계속 100% 가까이 쓰기 때문에 배터리 소모가 매우 빠릅니다.
> 또한 배터리 상태로 3일간 방치하면 최대 절전 모드로 들어갑니다(`HIBERNATEIDLE` 기본값).

---

### 4. Python 설치 및 패키지 설치

1. [https://www.python.org/downloads/](https://www.python.org/downloads/) 에서 Python 3.12 이상의 **Windows installer (64-bit), x64 빌드**를 설치합니다.
   설치 시 **"Add Python to PATH"** 옵션을 반드시 체크합니다.

2. 이 프로젝트 폴더로 이동한 뒤 패키지를 설치합니다.

```powershell
cd C:\Users\{사용자명}\Downloads\counsel-stt
```

> **Galaxy Book4 Edge의 Python 아키텍처를 확인하세요.**
> 이 프로젝트의 기존 Windows 운영 기록은 ARM 기기에서 x64 Python 가상환경을 사용합니다.
> 2026-11-29 확인한 CTranslate2 4.9.1 배포에는 Windows x64 wheel이 있고 Windows ARM64 wheel은 없습니다.
> `--only-binary`는 호환 wheel이 없으면 실패합니다. ARM64 wheel을 만들어 주는 옵션이 아닙니다.
> 출처는 [CTranslate2 배포 파일](https://pypi.org/project/ctranslate2/#files)입니다.

처음 설치한다면 먼저 사용할 Python 빌드를 확인합니다.

```powershell
python -c "import sysconfig; print(sysconfig.get_platform())"
```

`win-amd64`가 출력되는 x64 Python으로 가상환경을 만듭니다.
다른 값이 나오면 설치한 x64 `python.exe`의 전체 경로를 사용합니다.
이미 동작하는 x64 `.venv`가 있다면 생성 단계는 건너뜁니다.

```powershell
python -m venv .venv
```

패키지 설치와 실행에는 같은 가상환경의 Python을 사용합니다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "import platform, sysconfig, sys; print(platform.machine()); print(sysconfig.get_platform()); print(sys.version)"
```

`sysconfig.get_platform()`의 `win-amd64`는 x64 Python 빌드를 뜻합니다.
OS 아키텍처와 Python 빌드 아키텍처를 함께 기록합니다.

`av<19`는 faster-whisper의 `metadata_errors` 호출과 호환되도록 제한합니다.
PyAV 19에서 이 인자가 제거돼 실제 디코딩 오류가 재현됐습니다.
[PyAV 변경 기록](https://pyav.basswood.io/docs/stable/development/changelog.html)을 참고하세요.

---

### 5. 실행

```powershell
.\.venv\Scripts\python.exe main.py
```

터미널에 아래와 같이 출력되면 정상입니다.

```
처리 완료 기록: 0개
감시 폴더: C:\Users\{사용자명}\상담\recordings
로그 파일: C:\Users\{사용자명}\상담\log.txt
업무 시간: 매일 09:00~20:00 자동 실행
종료하려면 Ctrl+C
```

화면에 나오는 모든 메시지는 `상담\log.txt`에도 시간과 함께 기록됩니다.

**업무 시간(매일 09:00~20:00) 동안만 파일 감시가 활성화됩니다.**
업무 시간 외에는 아래처럼 대기 상태로 유지되다가 다음 날 자동으로 재시작합니다.

```
[대기] 05/23 20:00 업무 시간 종료 — 내일 09:00에 재시작
[시작] 05/24 09:00 업무 시간 — 감시 시작
```

이후 태블릿에서 녹음을 저장하면 업무 시간 내에 자동으로 처리됩니다.

```
[감지] 상담_2025-01-15.m4a
[STT] 변환 중... (상담_2025-01-15.m4a)
[STT] 완료 (상담_2025-01-15.m4a)
[요약] 요약 중... (상담_2025-01-15.m4a)
[요약] 완료 (상담_2025-01-15.m4a)
[완료] 상담_2025-01-15.txt / 상담_2025-01-15_요약.txt 저장됨
```

---

### 6. Windows 시작 시 자동 실행 등록

로그인할 때마다 `main.py`가 자동으로 실행되도록 작업 스케줄러에 등록합니다.
PowerShell 창을 열고 아래를 그대로 붙여넣습니다. **관리자 권한이 필요하지 않습니다.**

```powershell
$action = New-ScheduledTaskAction -Execute "C:\counsel-stt-main\.venv\Scripts\pythonw.exe" `
    -Argument "main.py" -WorkingDirectory "C:\counsel-stt-main"
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$trigger.Delay = "PT1M"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "counsel-stt" -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Description "Counsel STT watcher (pythonw, no console)" -Force
```

각 설정의 이유입니다.

| 설정 | 이유 |
|---|---|
| `.venv\Scripts\pythonw.exe` **전체 경로** | `pythonw`만 쓰면 PATH의 ARM64 파이썬이 잡혀 `ctranslate2` 임포트에서 죽습니다 |
| 트리거 = **로그온 시** | "컴퓨터 시작 시"는 관리자 권한이 필요합니다 |
| `Delay = PT1M` | Syncthing이 먼저 뜨도록 1분 늦춥니다 |
| `MultipleInstances IgnoreNew` | 중복 실행을 막습니다 — STT 직렬 처리 원칙 |
| `ExecutionTimeLimit 0` | 기본값(3일)에 걸려 종료되지 않게 합니다 |
| `AllowStartIfOnBatteries` | 배터리 상태에서도 실행·유지합니다 |

등록 확인과 즉시 실행:

```powershell
Get-ScheduledTask -TaskName "counsel-stt" | Select-Object TaskName, State
Start-ScheduledTask -TaskName "counsel-stt"
```

> `pythonw`는 터미널 창 없이 백그라운드로 실행합니다.  
> 터미널 창이 없어도 모든 로그는 `상담\log.txt`에 기록되므로, 문제가 생기면 이 파일을 확인하세요.  
> 실행 화면을 직접 보고 싶을 때만 `.venv\Scripts\python.exe main.py`로 실행하면 됩니다.

> **업무 시간 밖에 실행하면 로그에 시작 배너만 찍히고 조용합니다.** 정상입니다.
> 매일 09:00 전에는 감시를 시작하지 않으며, 이때는 `[대기]` 메시지도 남기지 않습니다.

---

## 처리 상태 메시지

| 메시지 | 의미 |
|--------|------|
| `[감지] 파일명.m4a` | 새 녹음 파일 발견 |
| `[STT] 변환 중...` | Whisper 모델이 텍스트 변환 중 |
| `[STT] 완료` | 텍스트 변환 완료 |
| `[요약] 요약 중...` | EXAONE이 요약 생성 중 |
| `[요약] 완료` | 요약 완료 |
| `[완료] ...` | 결과 파일 저장 완료 |
| `[오류] ...` | 오류 발생 (해당 파일 건너뜀, 시스템은 계속 실행) |

---

## 처리 시간을 측정하고 조정하기

처리 시간은 CPU, Python 아키텍처, 모델, 음성 길이에 따라 달라집니다.
기존 문서의 예상 시간은 재현 가능한 측정 기록이 없어 제거했습니다.

로그는 모델 로딩, STT, 요약, 파일 처리 완료 시간을 기록합니다.
첫 STT 시간에는 모델 로딩이 포함되므로 두 시간을 합산하지 마세요.
파일 전체 시간은 큐에서 작업을 꺼낸 이후부터 계산하며 동기화와 큐 대기는 포함하지 않습니다.

설정 방법과 반복 비교 명령은 [성능 비교 안내](docs/PERFORMANCE.md)를 참고하세요.
기본값은 large-v3, CPU INT8, beam 5를 유지합니다.
모델이나 beam을 바꾸면 인식 결과가 달라질 수 있으므로 한국어 녹음으로 비교한 뒤 적용하세요.

---

## 문제 해결

**무엇이 잘못됐는지 모를 때**  
`C:\Users\{사용자명}\상담\log.txt`를 메모장으로 엽니다.  
자동 실행(`pythonw`) 중 발생한 오류도 이 파일에 그대로 기록됩니다.

**Ollama 연결 오류가 발생할 때**  
시스템 트레이에서 Ollama가 실행 중인지 확인합니다. 실행 중이지 않으면 시작 메뉴에서 Ollama를 실행합니다.

**파일이 감지되지 않을 때**  
Syncthing이 실행 중인지, 두 기기가 연결되어 있는지 확인합니다.

**처리 완료 파일을 다시 처리하고 싶을 때**  
`C:\Users\{사용자명}\상담\processed.json`에서 해당 파일명을 삭제하고 스크립트를 재시작합니다.

---

## 변경 내역

### 2026-11-29

- 저장된 전사문을 사용하는 요약 재시도에서 불필요한 원본 음성 안정화 대기를 제거합니다.
- 추론 설정을 환경변수로 조절하고 잘못된 설정은 워커 시작 전에 로그에 남깁니다.
- 모델 로딩, STT, 요약, 완료 시간과 Ollama가 제공하는 단계별 시간을 기록합니다.
- 운영 처리 이력과 분리된 반복 비교 도구를 추가합니다.
- PyAV 19의 디코딩 API 불일치를 피하도록 의존성을 제한합니다.
- Windows ARM 설치 설명과 측정 근거가 없는 예상 시간을 정정합니다.


### 2026-07-25 (2차 — 윈도우 테스트 반영)

**처리 이력 파일이 손상돼도 시작되도록 수정**
`processed.json`이 깨져 있으면 프로그램이 아무 메시지 없이 즉시 종료되던 문제를 수정했습니다.
이제 경고를 남기고 빈 이력으로 시작합니다. 저장할 때도 임시 파일에 먼저 쓴 뒤 교체해,
저장 도중 컴퓨터가 꺼져도 기존 이력이 남습니다.

**모델 다운로드 중 종료되던 문제 수정**
Whisper 모델을 처음 받을 때 진행률 표시 때문에 오류가 나거나 `log.txt`가 급격히 커지던 문제를 수정했습니다.

**녹음 폴더 주기적 재확인**
10분마다 폴더를 다시 확인해, 변환에 실패했거나 감지되지 않고 지나간 파일을 자동으로 재시도합니다.
같은 파일이 3회 연속 실패하면 더 이상 시도하지 않고 로그에 남깁니다.

**업무 시간 경계에서 같은 파일이 두 번 처리되던 문제 수정**
18:00을 넘겨 처리가 이어질 때, 다음 날 같은 파일이 다시 변환될 수 있던 문제를 수정했습니다.

**폴더 확인 중 파일이 사라져도 계속 실행**
Syncthing이 동기화 중 파일을 옮기면 프로그램 전체가 종료되던 문제를 수정했습니다.

**필요 패키지 버전 정정**
`ollama` 최소 버전을 0.4.0으로 올렸습니다. 이보다 낮은 버전에서는 요약이 항상 실패합니다.

### 2026-07-25

**녹음 파일 직렬 처리**  
미처리 파일이 여러 개 쌓여 있을 때 모두 동시에 변환을 시작해 메모리가 부족해지던 문제를 수정했습니다.  
이제 작업 큐를 통해 한 번에 한 파일씩(오래된 녹음부터) 순차 처리합니다.

**로그 파일 기록**  
모든 실행 메시지와 오류를 `상담\log.txt`에 시간과 함께 남깁니다.  
작업 스케줄러에서 `pythonw`로 자동 실행할 때도 로그를 확인할 수 있습니다.

**빈 결과 처리 보강**  
STT 결과가 비어 있으면(무음·녹음 실패) 건너뛰고, 요약 응답이 비어 있으면 오류로 처리해  
빈 파일이 태블릿으로 전송되지 않도록 했습니다.

### 2026-05-24

**ARM64 설치 오류 수정**  
`pip install -r requirements.txt`로 설치 시 `ctranslate2` 빌드 오류가 발생하는 문제를 수정했습니다.  
ARM64 전용 설치 명령을 사용해야 합니다 (설치 순서 4번 참고).

**업무 시간 자동 실행**  
평일 09:00~18:00에만 파일 감시가 활성화되도록 변경했습니다.  
업무 시간 외에는 대기 상태로 유지되며, 다음 업무 시간이 되면 자동으로 재시작합니다.  
Windows 시작 시 자동 실행(작업 스케줄러)과 함께 설정하면 별도 조작 없이 운영할 수 있습니다.

2026-11-29의 변경, 실제 측정값과 한계는 [성능 개선 결과](docs/PERFORMANCE_RESULTS.md)에 기록했습니다.
