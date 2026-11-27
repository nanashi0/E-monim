"""카카오톡 '나에게 보내기' 시연용.

처음 한 번만 카카오 로그인을 한다 (리다이렉트된 Streamlit 페이지의 주소창 URL을 붙여넣기).
받은 토큰은 token.json에 저장하고, 다음부터는 로그인 없이 갱신해서 보낸다 (refresh_token 2개월 유효).
키는 코드에 적지 말고 실행할 때 입력하거나 환경변수(KAKAO_REST_API_KEY, KAKAO_CLIENT_SECRET)로 넘긴다.
사용: python send_me.py 보낼 메시지
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from getpass import getpass

TOKEN_URL = "https://kauth.kakao.com/oauth/token"
# 비밀번호처럼 다룰 것: 공유·커밋 금지. 지우면 다음 실행 때 다시 로그인한다
TOKEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "token.json")


def post(url, data, headers=None, hint=""):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(), headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"{url} 실패 {e.code}: {e.read().decode()}\n{hint}".rstrip())


def login(rest_key, data):
    """브라우저로 카카오 로그인 → 이동한 페이지의 주소창 URL에서 인가 코드를 꺼내 토큰 발급."""
    # 콘솔 리다이렉트 URI에 등록한 값과 글자까지 같아야 함 (KOE006)
    redirect_uri = os.environ.get("KAKAO_REDIRECT_URI") or input("콘솔에 등록한 리다이렉트 URI: ").strip()
    state = secrets.token_urlsafe(16)  # 다른 로그인 시도의 URL이 섞여 들어오는 것 방지
    query = urllib.parse.urlencode({
        "client_id": rest_key,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "talk_message",
        "state": state,
    })
    webbrowser.open(f"https://kauth.kakao.com/oauth/authorize?{query}")
    pasted = input("로그인 후 이동한 페이지의 주소창 URL 전체를 붙여넣으세요: ")
    params = urllib.parse.parse_qs(urllib.parse.urlparse(pasted.strip()).query)
    if params.get("state") != [state] or "code" not in params:
        sys.exit(f"로그인 실패: {params}")

    tok = post(TOKEN_URL, {**data, "grant_type": "authorization_code",
                           "redirect_uri": redirect_uri, "code": params["code"][0]})
    site = urllib.parse.urlparse(redirect_uri)
    tok["site_url"] = f"{site.scheme}://{site.netloc}"  # 메시지 링크용, [제품 링크 관리] > [웹 도메인]에 등록된 주소
    return tok


def get_token(rest_key, secret):
    data = {"client_id": rest_key}
    if secret:
        data["client_secret"] = secret
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, encoding="utf-8") as f:
            tok = json.load(f)
        tok.update(post(TOKEN_URL, {**data, "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]},
                        hint="token.json을 지우고 다시 실행하면 새로 로그인합니다."))
    else:
        tok = login(rest_key, data)
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        json.dump(tok, f)
    return tok


def main():
    text = " ".join(sys.argv[1:]) or "E-모님 테스트 메시지예요."
    rest_key = os.environ.get("KAKAO_REST_API_KEY") or getpass("REST API 키: ")
    secret = os.environ.get("KAKAO_CLIENT_SECRET") or getpass("클라이언트 시크릿 (꺼져 있으면 엔터): ")
    tok = get_token(rest_key, secret)

    template = {
        "object_type": "text",
        "text": text,
        # link는 필수. 도메인은 [앱] > [제품 링크 관리] > [웹 도메인]에 등록돼 있어야 함
        "link": {"web_url": tok["site_url"], "mobile_web_url": tok["site_url"]},
    }
    res = post(
        "https://kapi.kakao.com/v2/api/talk/memo/default/send",
        {"template_object": json.dumps(template, ensure_ascii=False)},
        {"Authorization": f"Bearer {tok['access_token']}"},
    )
    print("전송 완료" if res.get("result_code") == 0 else res)


if __name__ == "__main__":
    main()
