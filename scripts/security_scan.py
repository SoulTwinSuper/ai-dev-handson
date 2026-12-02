"""認証情報の混入の検査（セキュリティ編 第 9 章。脅威 T-13。NFR-SEC-003・NFR-SEC-009）。

git が、追跡している全てのファイル（または、履歴の追加行）に、認証情報らしい文字列が、ないかを、調べる。
値は、表示しない（場所と、規則名だけ。ログ・画面に、残さない）。

  python scripts/security_scan.py                 追跡しているファイルを、検査
  python scripts/security_scan.py --history       履歴の、追加行も、検査（公開の前に）
  python scripts/security_scan.py --explain       規則の、一覧

許可リスト `.security-scan-allow`: 「パスの glob | 規則名 | 理由」。理由が、ない行は、無効。
終了コード: 0＝なし／1＝あり／2＝使い方の誤り
"""
from __future__ import annotations

import fnmatch
import math
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 1_000_000
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".woff", ".woff2", ".zip", ".gz", ".lock"}

PLACEHOLDER = re.compile(
    r"example|placeholder|replace|change-?me|your[-_]|dummy|sample|xxxx|<[^>]+>|\$\{|\$\(|%\(|os\.environ|getenv|process\.env",
    re.IGNORECASE,
)

RULES: dict[str, re.Pattern[str]] = {
    "private-key": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    "aws-access-key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "github-token": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{30,}\b"),
    "slack-token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "anthropic-or-openai-key": re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}\b"),
    "url-with-password": re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:([^\s:/@${}<>]{6,})@"),
    "secret-assignment": re.compile(
        r"""(?ix)\b[\w.-]*(?:password|passwd|secret|token|api[_-]?key|private[_-]?key)[\w.-]*\s*[:=]\s*["']?([A-Za-z0-9+/=_\-.!@#$%^&*]{16,})["']?"""
    ),
}
# 高いエントロピーの、長い文字列（上の規則に、当たらない、鍵・トークン）
HIGH_ENTROPY = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
ENTROPY_THRESHOLD = 4.0


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}  [{self.rule}]"


def entropy(text: str) -> float:
    counts = {c: text.count(c) for c in set(text)}
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def load_allow(root: Path = ROOT) -> list[tuple[str, str]]:
    rules: list[tuple[str, str]] = []
    allow_file = root / ".security-scan-allow"
    if not allow_file.exists():
        return rules
    for raw in allow_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 3 or not all(parts):
            raise SystemExit(f"許可リストの形式が、誤り（パス | 規則 | 理由）: {raw}")
        rules.append((parts[0], parts[1]))
    return rules


def allowed(path: str, rule: str, allow: list[tuple[str, str]]) -> bool:
    return any(fnmatch.fnmatch(path, g) and (r in ("*", rule)) for g, r in allow)


def scan_line(line: str) -> list[str]:
    """1 行を、検査する。当たった、規則の名前（値は、返さない）。"""
    hits: list[str] = []
    for name, pattern in RULES.items():
        for match in pattern.finditer(line):
            value = match.group(1) if match.groups() else match.group(0)
            if name in ("secret-assignment", "url-with-password") and PLACEHOLDER.search(line):
                continue
            if name == "secret-assignment" and (
                entropy(value) < 3.0 or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", value) or "_" in value and value.islower()
            ):
                continue  # 識別子・属性の連なり・変数名（値でなく、名前）。値は、数字や記号が、混ざる
            hits.append(name)
    if not hits and not PLACEHOLDER.search(line):
        for token in HIGH_ENTROPY.findall(re.sub(r"https?://\S+", "", line)):  # URL の、パスは、秘密ではない
            classes = [any(c.isupper() for c in token), any(c.islower() for c in token), any(c.isdigit() for c in token)]
            # 大文字・小文字・数字が、全て、混ざる（文書の、ID・リンク・ファイル名は、小文字と、ハイフンだけ）
            if entropy(token) >= ENTROPY_THRESHOLD and all(classes) and "/" not in token[:2]:
                hits.append("high-entropy")
    return hits


def tracked_files(root: Path = ROOT) -> list[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def scan_files(allow: list[tuple[str, str]], root: Path = ROOT) -> list[Finding]:
    findings: list[Finding] = []
    for rel in tracked_files(root):
        path = root / rel
        if path.suffix.lower() in BINARY_SUFFIXES or not path.is_file() or path.stat().st_size > MAX_BYTES:
            continue
        # 追跡してはいけない、ファイル
        if re.search(r"(^|/)(\.env|id_rsa|id_ed25519)$|\.(pem|key|p12|pfx)$", rel) and not rel.endswith(".example"):
            if not allowed(rel, "tracked-secret-file", allow):
                findings.append(Finding(rel, 0, "tracked-secret-file"))
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for rule in dict.fromkeys(scan_line(line)):
                if not allowed(rel, rule, allow):
                    findings.append(Finding(rel, number, rule))
    return findings


def scan_history(allow: list[tuple[str, str]], root: Path = ROOT) -> list[Finding]:
    """全ての履歴の、追加行（削除した後でも、履歴には、残っている）。"""
    proc = subprocess.run(
        ["git", "-C", str(root), "log", "--all", "-p", "--no-color", "-U0", "--format=commit %h"],
        capture_output=True, check=True,
    )
    findings: list[Finding] = []
    commit, path, seen = "", "", set()
    for line in proc.stdout.decode("utf-8", errors="replace").splitlines():
        if line.startswith("commit "):
            commit = line.split()[1]
        elif line.startswith("+++ b/"):
            path = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            for rule in dict.fromkeys(scan_line(line[1:])):
                key = (path, rule, commit)
                if key not in seen and not allowed(path, rule, allow):
                    seen.add(key)
                    findings.append(Finding(f"{path}@{commit}", 0, rule))
    return findings


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]  # Windows の既定の文字コードで、文字化けしない
    if "--explain" in argv:
        for name in [*RULES, "high-entropy", "tracked-secret-file"]:
            print(name)
        return 0
    allow = load_allow()
    findings = scan_history(allow) if "--history" in argv else scan_files(allow)
    for f in findings:
        print(f"NG  {f}")
    print(f"結果: {'問題なし' if not findings else f'{len(findings)} 件（値は、表示しない。場所を、確認する）'}")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
