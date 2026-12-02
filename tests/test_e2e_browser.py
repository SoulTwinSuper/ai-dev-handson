"""ブラウザでの、操作確認（E2E）。実際の画面を、実際の API につないで、利用者と同じ手順で、操作する。

実行: 画面を、ビルドしておく（`cd frontend && npm ci && npm run build`）→ `E2E=1 pytest -m e2e`。
必要なもの: `pip install playwright` と `playwright install chromium`、Node.js。
API は、SQLite（一時ファイル）で、起動する。AI・メールは、モック・ログ（既定）。
単体・結合のテストでは、確かめられない、「画面と API が、つながって、動くか」を、確かめる。
"""
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
PASSWORD = "correct-horse-battery"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until_up(url: str, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=1).status_code < 500:
                return
        except httpx.HTTPError:
            time.sleep(0.3)
    raise RuntimeError(f"起動しない: {url}")


def stop(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """API（uvicorn）と、ビルドした画面（vite preview）を、起動する。"""
    if not (FRONTEND / "dist").exists():
        pytest.skip("frontend/dist が、ない（npm run build を、先に実行する）")
    tmp = tmp_path_factory.mktemp("e2e")
    api_port, web_port = free_port(), free_port()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp / 'e2e.db'}", "BCRYPT_ROUNDS": "4",
           "SECRET_KEY": "e7c1a94d2b6f08e35a7d9c1b4f6e8a02d3c5b7e9f1a4c6d8"}  # 弱い鍵では、起動しない（決定 0044）
    api = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory", "--port", str(api_port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    npx = shutil.which("npx") or "npx"
    web = subprocess.Popen(
        [npx, "vite", "preview", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
        cwd=FRONTEND, env={**env, "API_ORIGIN": f"http://127.0.0.1:{api_port}"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_until_up(f"http://127.0.0.1:{api_port}/health")
        wait_until_up(f"http://127.0.0.1:{web_port}/")
        yield {"url": f"http://127.0.0.1:{web_port}", "api": f"http://127.0.0.1:{api_port}", "env": env}
    finally:
        stop(web)
        stop(api)


def add_user(env: dict, role: str, email: str) -> None:
    """担当者・管理者は、登録の API では作れない（依頼者だけ）。運用コマンドと同じ、DB への直接の作成。"""
    code = (
        "import os;from app.db import make_engine,make_session_factory,utcnow;"
        "from app.models import User;from app.security import hash_password;"
        "f=make_session_factory(make_engine(os.environ['DATABASE_URL']));"
        f"s=f();s.add(User(email='{email}',password_hash=hash_password('{PASSWORD}',4),role='{role}',"
        "active=True,created_at=utcnow()));s.commit()"
    )
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True)


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def new_page(browser, site):
    pages = []

    def make():
        context = browser.new_context(locale="ja-JP")
        page = context.new_page()
        page.set_default_timeout(8000)
        pages.append(context)
        page.goto(site["url"])
        return page

    yield make
    for context in pages:
        context.close()


def sign_in(page, email: str) -> None:
    page.get_by_label("メールアドレス").fill(email)
    page.get_by_label("パスワード").fill(PASSWORD)
    page.get_by_role("button", name="ログイン", exact=True).click()
    page.get_by_role("button", name="ログアウト").wait_for()


def test_full_journey_from_registration_to_approved_reply(site, new_page):
    """REQ-AUTH-001・REQ-TKT-001・REQ-TKT-004・REQ-TKT-005・REQ-AI-001・REQ-AI-002・REQ-TKT-006:
    依頼者が登録して問い合わせを作り、担当者が着手・回答案・承認して返信し、依頼者が回答を読む。"""
    add_user(site["env"], "agent", "agent@example.com")

    # 依頼者: 登録 → ログイン → 問い合わせの作成
    req = new_page()
    req.get_by_role("button", name="新規登録はこちら").click()
    req.get_by_label("メールアドレス").fill("requester@example.com")
    req.get_by_label("パスワード", exact=False).fill(PASSWORD)
    req.get_by_role("button", name="登録", exact=True).click()
    req.get_by_text("登録しました。ログインしてください。").wait_for()
    sign_in(req, "requester@example.com")
    req.get_by_role("button", name="新規作成").click()
    req.get_by_label("件名").fill("VPN につながりません")
    req.get_by_label("本文").fill("昨日から、社外から、接続できません。")
    req.get_by_role("button", name="作成する").click()
    req.get_by_role("heading", name="VPN につながりません").wait_for()

    # 担当者: 一覧で見つける → 自分を担当に → 対応中 → 回答案 → 編集して承認
    agent = new_page()
    sign_in(agent, "agent@example.com")
    agent.get_by_role("button", name="VPN につながりません").click()
    agent.get_by_role("button", name="自分を担当にする").click()
    agent.get_by_text("担当者: 自分").wait_for()
    agent.get_by_text("対応中", exact=True).first.wait_for()  # 割り当てると、対応中（REQ-TKT-005）
    agent.get_by_role("button", name="回答案を作る").click()
    agent.get_by_text("未送信（依頼者には、見えません）").wait_for()
    draft = agent.locator(".draft textarea")
    draft.fill(draft.input_value() + " 手順書は、社内ポータルにあります。")
    agent.once("dialog", lambda dialog: dialog.accept())  # 戻せない操作の確認
    agent.get_by_role("button", name="承認して返信").click()
    agent.get_by_text("承認済み").wait_for()

    # 依頼者: 回答を読める。状態は「解決済み」
    req.get_by_role("button", name="問い合わせ一覧").click()
    req.locator("span.badge", has_text="解決済み").wait_for()
    req.get_by_role("button", name="VPN につながりません").click()
    req.get_by_text("手順書は、社内ポータルにあります。").wait_for()


def test_requester_never_sees_staff_controls_or_unapproved_drafts(site, new_page):
    """REQ-AUTH-003・REQ-AI-002: 依頼者の画面には、担当者の操作も、未承認の回答案も、出ない。"""
    page = new_page()
    sign_in(page, "requester@example.com")
    page.get_by_role("button", name="VPN につながりません").click()
    page.get_by_role("heading", name="VPN につながりません").wait_for()
    assert page.get_by_role("button", name="回答案を作る").count() == 0
    assert page.get_by_label("状態の変更").count() == 0
    assert page.get_by_role("button", name="管理").count() == 0


def test_admin_can_open_the_admin_and_report_screens(site, new_page):
    """REQ-ADM-001・REQ-AUD-002・REQ-RPT-001: 管理者は、利用者・監査ログ・集計を、見られる。"""
    add_user(site["env"], "admin", "admin@example.com")
    page = new_page()
    sign_in(page, "admin@example.com")
    page.get_by_role("button", name="管理").click()
    page.get_by_role("heading", name="利用者").wait_for()
    page.get_by_role("heading", name="監査ログ（新しい順）").wait_for()
    page.get_by_text("agent@example.com").first.wait_for()
    page.get_by_role("button", name="集計").click()
    page.get_by_label("期間（から）").fill("2020-01-01")
    page.get_by_label("期間（まで）").fill("2099-12-31")
    page.get_by_role("button", name="集計する").click()
    page.get_by_role("columnheader", name="件数").first.wait_for()


def test_an_expired_session_returns_to_the_login_screen(site, new_page):
    """画面設計 2: 401 を受けたら、S01 へ戻す（案内の文つき）。"""
    page = new_page()
    broken = "{token:'broken.token.value', role:'agent', userId: 1}"
    page.evaluate(f"sessionStorage.setItem('helpdesk.session', JSON.stringify({broken}))")
    page.reload()
    page.get_by_text("ログインの期限が切れました").wait_for()
    page.get_by_role("button", name="ログイン", exact=True).wait_for()


def test_login_failure_does_not_reveal_which_part_is_wrong(site, new_page):
    """REQ-AUTH-002: メールか、パスワードか、どちらが誤りかを、示さない。"""
    page = new_page()
    page.get_by_label("メールアドレス").fill("nobody@example.com")
    page.get_by_label("パスワード").fill("wrong-password-1")
    page.get_by_role("button", name="ログイン", exact=True).click()
    page.get_by_text("メールアドレスまたはパスワードが、正しくありません。").wait_for()
