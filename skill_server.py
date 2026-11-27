"""E-모님 카카오 오픈빌더 스킬 서버 (시연용, 이 PC에서 실행).

카톡 → E-모님 채널 → 오픈빌더(폴백 블록 → 스킬) → 이 서버 → gpt-6-luna → 채널 답장
블록에 Callback 설정이 켜져 있으면 "확인하고 있어요"로 먼저 답하고, 진짜 답은 callbackUrl로 보낸다.
기기는 실제 가전 대신 DEVICES 딕셔너리로 흉내 낸다.
요청 제한: 같은 사용자의 요청은 도착 순서대로 하나씩, 사용자당 1분에 4번, 전체 동시 처리 4개.

실행: python skill_server.py        (다른 창에서: tailscale funnel 8765)
OpenAI 키는 실행할 때 입력한다 (환경변수 OPENAI_API_KEY가 있으면 그걸 사용).
"""
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from getpass import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from openai import OpenAI

PORT = int(os.environ.get("SKILL_PORT", "8765"))
PUBLIC_URL = os.environ.get("SKILL_PUBLIC_URL", "https://<공개 HTTPS 주소>")  # 시작할 때 스킬 URL 안내용
MODEL = "gpt-6-luna"

# 공개 주소로 아무나 호출해서 API 요금을 쓰지 못하게, 오픈빌더에만 알려 줄 비밀 경로. 공유·커밋 금지
SECRET_FILE = Path(__file__).resolve().parent / "skill_path.txt"
if not SECRET_FILE.exists():
    SECRET_FILE.write_text(secrets.token_urlsafe(16))
SKILL_PATH = "/skill/" + SECRET_FILE.read_text().strip()

# ponytail: 메모리에만 저장, 서버 재시작하면 기기 상태·대화 기록 초기화
DEVICES = {"에어컨": "꺼짐", "로봇청소기": "충전 중", "공기청정기": "꺼짐", "세탁건조기": "꺼짐"}
HISTORY = defaultdict(lambda: deque(maxlen=10))  # 사용자별 최근 대화 10개

RATE_LIMIT, RATE_WINDOW = 4, 60  # 사용자당 1분에 4번까지만 LLM 처리
LIMIT_TEXT = "요청이 너무 많아요. 1분 뒤에 다시 말씀해 주세요."
POOL = ThreadPoolExecutor(max_workers=4)  # 전체 동시 처리 상한 (몰려도 작업이 무한정 늘지 않게)

# 시연 녹화용 고정 답변: 이 문장이 오면 LLM 없이 몇 초 뒤 이 답을 보낸다 (비용 0이라 횟수 제한도 안 셈)
# 폰 자동 띄어쓰기 때문에 띄어쓰기·문장부호는 무시하고 비교
def _norm(text):
    return re.sub(r"[\s.,!?~]", "", text)


FIXED = {_norm(k): v for k, v in {
    "에어컨 켜줘": "네, 에어컨을 켤게요.",
    "전등 꺼줘": "네, 전등을 끌게요.",
    "너무 덥다 이런날에 어떻게 사냐 에어컨 18도로 켜줘": "많이 더우시죠? 에어컨을 18도로 켤게요.",
    "너무 어둡다 불좀 켜줘": "네, 불을 켰어요.",
}.items()}
FIXED_DELAY = 3  # 초. 콜백이 꺼진 블록은 4.5초 안에 답해야 하니 4 미만으로
_lock = threading.Lock()
_recent = defaultdict(lambda: deque(maxlen=RATE_LIMIT))  # 사용자별 최근 처리 시각
_pending = {}  # 사용자별 대기열 (도착 순서)


def allow(user):
    """1분 안에 이미 4번 처리했으면 False. 거절된 요청은 LLM을 부르지 않으므로 비용 0."""
    now = time.time()
    with _lock:
        recent = _recent[user]
        if len(recent) == RATE_LIMIT and now - recent[0] < RATE_WINDOW:
            return False
        recent.append(now)
        return True


def enqueue(user, job):
    """같은 사용자의 요청은 앞의 것이 끝나야 다음 것을 처리한다 (켜줘/꺼줘 순서 뒤바뀜 방지)."""
    with _lock:
        if user in _pending:  # 이미 처리 중인 사용자: 뒤에 줄 세우기만
            _pending[user].append(job)
            return
        _pending[user] = deque([job])
    POOL.submit(_drain, user)


def _drain(user):
    while True:
        with _lock:
            if not _pending[user]:
                del _pending[user]
                return
            job = _pending[user].popleft()
        try:
            job()
        except Exception as e:  # 한 요청이 실패해도 이 사용자의 다음 요청은 계속 처리
            print("작업 오류:", repr(e), flush=True)

INSTRUCTIONS = """너는 '이모님'이다. 카카오톡에서 집안 가전을 대신 다뤄 주는 도우미다.
사용자는 스마트기기 앱이 어려운 중노년층이 많다.
- 답은 1~3문장, 쉬운 우리말로 한다. 영어나 전문용어는 쓰지 않는다.
- 가전을 켜고 끄거나 설정을 바꾸는 요청이면 control_device를 호출한다. 무엇을 할지 애매하면 되묻는다.
- 기기 상태를 물으면 아래 '현재 기기 상태'를 보고 답한다.
- 버스 도착, 날씨 같은 실시간 정보는 아직 연결돼 있지 않다. 지어내지 말고 아직 준비 중이라고 답한다."""

TOOLS = [{
    "type": "function",
    "name": "control_device",
    "description": "집안 가전의 상태를 바꾼다 (켜기, 끄기, 온도·모드 변경, 청소 시작 등).",
    "strict": True,
    "parameters": {
        "type": "object",
        "properties": {
            "device": {"type": "string", "enum": list(DEVICES)},
            "state": {"type": "string", "description": "바꾼 뒤 상태. 예: '켜짐, 냉방 24도', '청소 중', '꺼짐'"},
            "reply": {"type": "string", "description": "사용자에게 보낼 확인 문장 하나. 예: '에어컨을 24도로 켰어요.'"},
        },
        "required": ["device", "state", "reply"],
        "additionalProperties": False,
    },
}]


def answer(user, utterance, timeout):
    """LLM 호출 한 번으로 답을 만든다."""
    fixed = FIXED.get(_norm(utterance))
    if fixed:
        time.sleep(FIXED_DELAY)
        return fixed
    history = HISTORY[user]
    history.append({"role": "user", "content": utterance})
    try:
        res = client.responses.create(
            model=MODEL,
            instructions=INSTRUCTIONS + "\n\n현재 기기 상태: " + json.dumps(DEVICES, ensure_ascii=False),
            input=list(history),
            tools=TOOLS,
            timeout=timeout,
        )
    except Exception as e:  # 시간 초과 등: 그래도 채팅방에는 답을 보낸다
        print("LLM 오류:", repr(e), flush=True)
        history.pop()
        return "잠시 문제가 생겼어요. 한 번만 다시 말씀해 주세요."

    replies = []
    for item in res.output:
        if item.type == "function_call" and item.name == "control_device":
            args = json.loads(item.arguments)
            DEVICES[args["device"]] = args["state"]
            replies.append(args["reply"])
    reply = "\n".join(replies) or res.output_text or "다시 한 번 말씀해 주세요."
    history.append({"role": "assistant", "content": reply})
    return reply


def kakao_text(reply):
    return {"version": "2.0", "template": {"outputs": [{"simpleText": {"text": reply[:1000]}}]}}


def log(utterance, reply, start, note=""):
    print(f"[{time.strftime('%H:%M:%S')}] {utterance!r} -> {reply!r} ({time.time() - start:.1f}초) {note}", flush=True)


def is_kakao(url):
    """요청에 들어온 callbackUrl이 카카오 주소일 때만 POST (아무 주소로나 보내지 않게)."""
    u = urllib.parse.urlparse(url)
    return u.scheme == "https" and (u.hostname == "kakao.com" or (u.hostname or "").endswith(".kakao.com"))


def reply_later(user, utterance, callback_url):
    """콜백: 진짜 답을 만들어 callbackUrl로 보낸다 (URL은 5분 동안 1번만 유효)."""
    start = time.time()
    try:
        reply = answer(user, utterance, timeout=30)
    except Exception as e:  # 처리 중 오류가 나도 대기 말풍선만 남지 않게 안내 문구는 보낸다
        print("작업 오류:", repr(e), flush=True)
        reply = "잠시 문제가 생겼어요. 한 번만 다시 말씀해 주세요."
    data = json.dumps(kakao_text(reply), ensure_ascii=False).encode()
    req = urllib.request.Request(callback_url, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            result = r.read().decode()
    except Exception as e:
        result = repr(e)
    log(utterance, reply, start, f"[콜백 전송: {result}]")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != SKILL_PATH:
            return self._send(404, {})
        size = int(self.headers.get("Content-Length") or 0)
        if size > 65536:
            return self._send(413, {})
        try:
            req = json.loads(self.rfile.read(size))
            utterance = req["userRequest"]["utterance"]
            user = req["userRequest"]["user"]["id"]
        except (ValueError, KeyError, TypeError):
            return self._send(400, {})

        callback_url = req["userRequest"].get("callbackUrl")
        if callback_url and not is_kakao(callback_url):
            print("카카오가 아닌 콜백 주소라 무시:", callback_url, flush=True)
            return self._send(400, {})
        if _norm(utterance) not in FIXED and not allow(user):
            log(utterance, LIMIT_TEXT, time.time(), "[횟수 제한]")
            return self._send(200, kakao_text(LIMIT_TEXT))

        if callback_url:  # 블록에서 Callback 설정을 켠 경우: 먼저 대기 응답, 진짜 답은 대기열에서 순서대로
            enqueue(user, lambda: reply_later(user, utterance, callback_url))
            return self._send(200, {"version": "2.0", "useCallback": True, "data": {"text": "확인하고 있어요. 잠깐만요."}})

        # 콜백이 꺼진 블록: 오픈빌더 5초 제한이 있어서 대기열 결과를 최대 4.5초만 기다림
        start = time.time()
        done, box = threading.Event(), {}

        def job():
            box["reply"] = answer(user, utterance, timeout=4)
            done.set()

        enqueue(user, job)
        reply = box["reply"] if done.wait(4.5) else "잠시 후 다시 말씀해 주세요."
        log(utterance, reply, start)
        self._send(200, kakao_text(reply))

    def _send(self, code, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


ThreadingHTTPServer.allow_reuse_address = False  # 이미 실행 중이면 조용히 겹치지 말고 바로 에러

if __name__ == "__main__":
    # 재시도하면 콜백 없는 블록의 5초 제한을 넘기므로 0회. 시간 제한은 answer()에서 호출마다 지정
    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY") or getpass("OpenAI API 키: "), max_retries=0)
    print(f"오픈빌더 스킬 URL: {PUBLIC_URL}{SKILL_PATH}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
