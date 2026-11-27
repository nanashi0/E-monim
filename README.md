# E-모님

카카오톡으로 말하면 집안 가전을 대신 다뤄 주는 생활·가전 비서 챗봇입니다. 생성AI응용프로그래밍 조별 과제로 만들었습니다.

- **카카오톡 채널**: https://pf.kakao.com/_KExeWX
- **문서**: [PRD](docs/E-모님_PRD.md) · [TechSpec](docs/E-모님_TechSpec.md) · [린 캔버스](docs/E-모님_LeanCanvas.md) · 시스템 구조도(`docs/E모님_시스템구조.html`, 내려받아 브라우저로 열기)

## 동작 방식

- 오픈빌더 시나리오 블록에 맞는 말은 카카오가 바로 답하고, 나머지 말은 폴백 블록이 이 스킬 서버를 부릅니다.
- 카카오 스킬은 5초 안에 응답해야 합니다. 그래서 서버는 먼저 접수 응답(`useCallback`)만 보내고, LLM이 만든 답은 `callbackUrl`로 따로 보냅니다.

```mermaid
sequenceDiagram
    participant U as 사용자 (카카오톡)
    participant K as 카카오 챗봇 (오픈빌더)
    participant S as E-모님 서버
    participant L as LLM (gpt-6-luna)
    U->>K: "더운데 에어컨 23도로 켜줘"
    K->>S: 폴백 블록 → 스킬 호출 (발화, 사용자 ID, callbackUrl)
    S-->>K: useCallback 응답 (5초 안에)
    K-->>U: "잠깐만요, 확인하고 있어요"
    S->>L: 대화 기록 + 현재 기기 상태
    L-->>S: control_device(에어컨, 냉방 23도, 확인 문장)
    S->>K: callbackUrl로 답변 전송
    K-->>U: "에어컨을 23도로 켰어요."
```

## 주요 기능

- **자연어 가전 제어**: Responses API의 function calling(`control_device`, strict 스키마)으로 기기, 바꿀 상태, 사용자에게 보낼 확인 문장을 한 번에 받습니다. 요청 하나에 LLM은 한 번만 부릅니다.
- **쉬운 말투와 되묻기**: 1~3문장의 쉬운 우리말로 답하고, 요청이 애매하면 되묻습니다. 날씨처럼 연결되지 않은 실시간 정보는 지어내지 않습니다.
- **대화 맥락**: 사용자별 최근 대화 10개와 현재 기기 상태를 함께 넘깁니다.
- **요청 제한**: 같은 사용자의 요청은 도착 순서대로 하나씩 처리합니다. 사용자당 1분에 4번까지만 LLM으로 처리하고, 전체 동시 처리는 4개로 제한합니다.
- **보안**: 스킬 주소에 무작위 비밀 경로를 붙이고, 카카오 도메인의 `callbackUrl`에만 답을 보냅니다. API 키는 코드에 넣지 않고 실행할 때 입력합니다.
- **아침 알림 프로토타입**: `send_me.py`가 카카오 메시지 API의 '나에게 보내기'로 메시지를 보냅니다.

## 현재 한계

- 가전은 서버 안의 가상 기기(딕셔너리)로 시뮬레이션합니다. Home Assistant 연동을 진행하고 있습니다.
- 날씨, 버스 도착 정보 도구는 아직 없습니다.
- 대화 기록과 기기 상태는 메모리에만 있어서 서버를 다시 켜면 초기화됩니다.
- 발표 영상 녹화용으로 정해 둔 몇 문장은 LLM 없이 3초 뒤 고정 답변을 보냅니다 (`skill_server.py`의 `FIXED`).

## 실행 방법

### 스킬 서버

```
pip install -r requirements.txt
python skill_server.py
```

- 실행하면 OpenAI API 키를 묻습니다. `OPENAI_API_KEY` 환경변수가 있으면 그 값을 씁니다.
- 카카오가 부를 공개 HTTPS 주소가 필요합니다. 시연에서는 Tailscale Funnel(`tailscale funnel 8765`)을 썼습니다.
- 처음 실행하면 `skill_path.txt`에 무작위 비밀 경로가 만들어집니다. 오픈빌더 스킬 URL에 `https://<공개 주소>/skill/<skill_path.txt 내용>`을 등록합니다.
- 폴백 블록의 봇 응답을 "스킬데이터 사용"으로 바꾸고 Callback 설정을 켭니다.
- Windows에서는 `restart_server.bat`이 기존 서버 종료, Funnel 확인, 서버 시작을 한 번에 합니다.

### 아침 알림 (나에게 보내기)

```
python send_me.py "좋은 아침이에요! 오늘 비 올 확률 60%예요."
```

- 카카오 디벨로퍼스 앱의 REST API 키와 클라이언트 시크릿을 실행할 때 입력합니다.
- 처음 한 번 카카오 로그인을 하면 토큰을 `token.json`에 저장하고, 그 뒤로는 로그인 없이 보냅니다.

### 환경변수

| 이름 | 용도 | 없을 때 |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI API 키 | 실행할 때 입력 |
| `SKILL_PORT` | 스킬 서버 포트 | 8765 |
| `SKILL_PUBLIC_URL` | 시작할 때 안내하는 공개 주소 | 자리 표시 문구 |
| `KAKAO_REST_API_KEY`, `KAKAO_CLIENT_SECRET` | `send_me.py`의 카카오 앱 키 | 실행할 때 입력 |
| `KAKAO_REDIRECT_URI` | 카카오 로그인 리다이렉트 URI | 실행할 때 입력 |

`token.json`과 `skill_path.txt`는 비밀번호처럼 다뤄야 해서 저장소에 올리지 않습니다 (`.gitignore`).

## 파일 구성

| 파일 | 내용 |
|---|---|
| `skill_server.py` | 오픈빌더 스킬 서버 (LLM, 기기 제어, 콜백, 요청 제한) |
| `send_me.py` | 아침 알림 프로토타입 |
| `restart_server.bat` | Windows용 서버 재시작 스크립트 |
| `docs/` | PRD, TechSpec, 린 캔버스, 시스템 구조도 |

## 기술 스택

Python 3.12 표준 라이브러리(`http.server`), OpenAI Python SDK(Responses API, `gpt-6-luna`), 카카오 챗봇 관리자센터(오픈빌더), 카카오 로그인·메시지 API, Tailscale Funnel
