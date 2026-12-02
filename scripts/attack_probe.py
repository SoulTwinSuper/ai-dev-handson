"""実際に動いている環境（確認環境・本番）に、攻撃を、送って、拒否されるかを、確かめる（セキュリティ編 第 10 章）。

テスト（`tests/test_security_attacks.py`）は、アプリだけを、確かめる。ここは、**入口（nginx）・本物の DB まで、含めた、実機**に、
同じ種類の、攻撃を、送る。標準ライブラリだけで、動く（確認環境の機器に、依存を、入れない）。
**書き込みを、伴う**（試験用の利用者・問い合わせを、作る）。**確認環境でのみ、実行する。本番では、実行しない。**

使い方: python3 scripts/attack_probe.py https://127.0.0.1:18443        終了コード: 0＝全て、拒否された／1＝拒否されない攻撃がある
"""
from __future__ import annotations

import base64
import json
import ssl
import sys
import urllib.error
import urllib.request
import uuid

PASSWORD = "Tr0ub4dor&3-xylophone"


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).rstrip(b"=").decode()


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE  # 確認環境の、自己署名の証明書

    def call(self, method: str, path: str, body=None, token: str | None = None, raw: bytes | None = None, headers=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = urllib.request.Request(self.base + path, data=data, method=method)
        if body is not None:
            request.add_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, context=self.ctx, timeout=15) as response:
                text = response.read().decode("utf-8", "replace")
                return response.status, text, dict(response.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers)


def main(base: str) -> int:
    c = Client(base)
    results: list[tuple[bool, str]] = []

    def check(ok: bool, text: str) -> None:
        results.append((ok, text))
        print(("  OK  " if ok else "  NG  ") + text, flush=True)

    suffix = uuid.uuid4().hex[:8]

    def register(name: str):
        email = f"probe-{name}-{suffix}@example.com"
        status, _, _ = c.call("POST", "/api/auth/register", {"email": email, "password": PASSWORD})
        _, text, _ = c.call("POST", "/api/auth/login", {"email": email, "password": PASSWORD})
        return email, json.loads(text)["access_token"] if status == 201 else None

    a_email, a = register("a")
    b_email, b = register("b")
    if not a or not b:
        check(False, "試験用の利用者を、作れない（登録の回数制限に、当たった可能性。しばらく、待つ）")
        return 1
    _, text, _ = c.call("POST", "/api/tickets", {"title": "試験", "body": "本文", "category": "other"}, a)
    ticket = json.loads(text)["id"]

    print("== T-01 トークンの偽造")
    forged = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': '1'})}."
    check(c.call("GET", "/api/users", token=forged)[0] == 401, "alg=none（署名なし）は、401")
    wrong_key = f"{b64({'alg': 'HS256', 'typ': 'JWT'})}.{b64({'sub': '1', 'iat': 1, 'exp': 99999999999})}.AAAA"
    check(c.call("GET", "/api/users", token=wrong_key)[0] == 401, "署名が、誤っているトークンは、401")
    check(c.call("GET", "/api/tickets?access_token=" + a)[0] == 401, "トークンを、クエリで、渡しても、無効（401）")
    check(c.call("GET", "/api/tickets", token=a[:-3] + "AAA")[0] == 401, "署名を、改ざんしたトークンは、401")

    print("== T-02 権限の昇格")
    status, text, _ = c.call("POST", "/api/auth/register", {"email": f"probe-evil-{suffix}@example.com", "password": PASSWORD, "role": "admin"})
    check(status in (201, 422) and (status == 422 or json.loads(text)["role"] == "requester"), "登録で、role=admin を指定しても、依頼者")
    check(c.call("GET", "/api/users", token=a)[0] == 403, "依頼者は、利用者の一覧を、見られない（403）")
    check(c.call("POST", f"/api/tickets/{ticket}/ai-drafts", token=a)[0] == 403, "依頼者は、回答案を、作れない（403）")

    print("== T-03 他人のデータ")
    other = c.call("GET", f"/api/tickets/{ticket}", token=b)
    missing = c.call("GET", "/api/tickets/9999999", token=b)
    check(other[0] == 404 and missing[0] == 404, "他人の問い合わせは、404")
    check(json.loads(other[1])["error"]["message"] == json.loads(missing[1])["error"]["message"], "他人の ID と、存在しない ID は、同じ応答")
    check(c.call("POST", f"/api/tickets/{ticket}/comments", {"body": "割り込み"}, b)[0] == 404, "他人の問い合わせに、コメントできない（404）")

    print("== T-04 入力")
    status, text, _ = c.call("GET", "/api/tickets?q=" + urllib.request.quote("'; DROP TABLE tickets; --"), token=a)
    check(status == 200 and json.loads(text)["total"] == 0, "SQL の注入は、データとして、扱われる")
    check(c.call("GET", "/api/tickets", token=a)[0] == 200, "（対）その後も、正常に、動く（表は、無事）")
    check(c.call("POST", "/api/tickets", {"title": "あ" * 101, "body": "x", "category": "other"}, a)[0] == 422, "長すぎる件名は、422")
    boundary = "----probe" + suffix
    fake = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"../../x.png\"\r\nContent-Type: image/png\r\n\r\n"
            f"<html><script>alert(1)</script></html>\r\n--{boundary}--\r\n").encode()
    status, _, _ = c.call("POST", f"/api/tickets/{ticket}/attachments", raw=fake, token=a,
                          headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    check(status == 422, "PNG と申告した、HTML の添付は、422")

    print("== T-07 応答")
    for path in ("/docs", "/openapi.json"):
        status, text, headers = c.call("GET", path)
        check("swagger" not in text.lower() and '"openapi"' not in text, f"{path} に、API の文書が、出ない")
    status, text, headers = c.call("GET", "/api/tickets", token=a)
    lowered = {k.lower(): v for k, v in headers.items()}
    check(lowered.get("cache-control") == "no-store", "API の応答は、no-store")
    check("nginx/" not in lowered.get("server", ""), "Server ヘッダに、バージョンが、出ない")

    failed = [t for ok, t in results if not ok]
    print(f"結果: {len(results)} 件の攻撃のうち、拒否されなかった: {len(failed)} 件")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "https://127.0.0.1"))
