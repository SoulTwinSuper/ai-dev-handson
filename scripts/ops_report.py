"""運用の、監視の報告（運用・保守編 第 3 章。要件 NFR-OPS-004・NFR-OPS-006。決定 0054）。

アプリの、構造化ログ（1 行 1 件の JSON）を、読み、**エラー率・応答時間・ログイン失敗・AI の警告・ログの途絶**を、数え、
**閾値**（`ops/thresholds.json`）と、比べて、警告を出す。**相関 ID で、1 つの要求を、追う**（`--trace`）。
標準ライブラリだけ（確認環境・本番の機器に、依存を、入れない）。ログに、機密は、含まれない（ログ設計）ので、この報告にも、含まれない。

使い方:
  docker compose ... logs --no-log-prefix --since 1h api | python3 scripts/ops_report.py --since 1h
  python3 scripts/ops_report.py --file api.log --trace <相関 ID>
終了コード: 0＝正常／1＝注意（warn）／2＝重大（critical）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc  # サーバーの OS の、標準の Python（3.10）でも、動く（`UTC` の名前は、3.11 以降）
DEFAULT_THRESHOLDS = {
    "min_requests": 20,  # これ未満の要求では、率を、評価しない（少数の、誤差）
    "error_rate_5xx_warn": 0.01,
    "error_rate_5xx_critical": 0.05,
    "p95_ms_warn": 1000,
    "p95_ms_critical": 3000,
    "login_failed_warn": 20,
    "login_failed_critical": 100,
    "locked_warn": 3,
    "unhandled_error_critical": 1,
    "upstream_failed_warn": 3,
    "ai_warning_ratio_warn": 0.3,
    "ai_min_drafts": 10,
    "silence_minutes_critical": 10,  # ログ（外形監視の /health も含む）が、途絶えた
    "unparsed_ratio_warn": 0.2,
}
EXCLUDED_PATHS = ("/health", "/health/ready")
UNIT = {"s": 1, "m": 60, "h": 3600, "d": 86400}


@dataclass
class Alert:
    level: str  # warn / critical
    rule: str
    message: str


@dataclass
class Summary:
    total_lines: int = 0
    unparsed: int = 0
    server_lines: int = 0  # サーバー（uvicorn）自身の、文章の行（起動・停止・アクセス）。形式の、乱れでは、ない
    server_errors: int = 0  # その中の、ERROR・CRITICAL・Traceback
    events: int = 0
    requests: int = 0
    status_classes: dict[str, int] = field(default_factory=dict)
    p50_ms: int | None = None
    p95_ms: int | None = None
    p99_ms: int | None = None
    slowest: list[tuple[str, int]] = field(default_factory=list)
    login_failed: int = 0
    locked: int = 0
    unhandled: int = 0
    not_ready: int = 0  # /health/ready が、使えないと、答えた（データベースに、つながらない）
    upstream_failed: int = 0
    drafts: int = 0
    drafts_with_warnings: int = 0
    approvals: int = 0
    approvals_edited: int = 0
    last_event_at: datetime | None = None
    first_event_at: datetime | None = None


def parse_duration(text: str) -> timedelta:
    match = re.fullmatch(r"(\d+)([smhd])", text.strip())
    if not match:
        raise ValueError("期間は、30m・1h・1d の形で、指定する")
    return timedelta(seconds=int(match.group(1)) * UNIT[match.group(2)])


def parse_ts(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    except (ValueError, TypeError):
        return None


SERVER_LINE = re.compile(r"^(INFO|WARNING|ERROR|CRITICAL|DEBUG):\s")


def read_events(lines) -> tuple[list[dict], int, int]:
    """JSON の行だけを、読む。戻り値: (イベント, 全ての行数, 読めなかった行数)。docker のログの、前置きも、許す。

    uvicorn の、自身の行（`INFO:     Started server process` など）は、JSON ではない。**読めない行には、数えない**
    （数えると、形式の乱れの、誤った、警告が、出る。#035）。ERROR・Traceback は、別に、数える（read_server_errors）。
    """
    events: list[dict] = []
    total = unparsed = 0
    in_traceback = False  # サーバーの ERROR の後に、続く、スタックトレースの行（JSON ではない）
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        server = SERVER_LINE.match(line)
        if server:
            in_traceback = server.group(1) in ("ERROR", "CRITICAL")
            if in_traceback:
                events.append({"event": "server.error", "line": line[:200]})  # サーバー自身の、異常（時刻は、ない）
            continue
        if in_traceback and "{" not in line[:60]:  # JSON の行は、先頭（docker の前置きの後）に、{ が、ある
            continue  # スタックトレースの続き。1 つの異常の、一部（形式の乱れでは、ない）
        in_traceback = False
        total += 1
        start = line.find("{")
        try:
            entry = json.loads(line[start:]) if start >= 0 else None
        except json.JSONDecodeError:
            entry = None
        if not isinstance(entry, dict) or "event" not in entry:
            unparsed += 1
            continue
        events.append(entry)
    return events, total, unparsed


def percentile(values: list[int], p: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(p * len(ordered) + 0.5)) - 1))
    return ordered[index]


def summarize(events: list[dict], total: int = 0, unparsed: int = 0, since: datetime | None = None) -> Summary:
    s = Summary(total_lines=total, unparsed=unparsed)
    durations: list[int] = []
    by_path: dict[str, int] = {}
    for e in events:
        ts = parse_ts(e.get("ts", ""))
        if since and ts and ts < since:
            continue
        s.events += 1
        if ts:
            s.first_event_at = ts if s.first_event_at is None or ts < s.first_event_at else s.first_event_at
            s.last_event_at = ts if s.last_event_at is None or ts > s.last_event_at else s.last_event_at
        name = e.get("event")
        if name == "http.request":
            if e.get("path") in EXCLUDED_PATHS:
                continue
            s.requests += 1
            status = int(e.get("status_code", 0))
            key = f"{status // 100}xx"
            s.status_classes[key] = s.status_classes.get(key, 0) + 1
            duration = int(e.get("duration_ms", 0))
            durations.append(duration)
            path = str(e.get("path", ""))
            by_path[path] = max(by_path.get(path, 0), duration)
        elif name == "auth.login_failed":
            s.login_failed += 1
        elif name == "auth.locked":
            s.locked += 1
        elif name == "health.not_ready":
            s.not_ready += 1
        elif name == "server.error":
            s.server_errors += 1
        elif name == "error.unhandled":
            s.unhandled += 1
        elif name == "error.upstream_failed":
            s.upstream_failed += 1
        elif name == "ai_draft.created":
            s.drafts += 1
            if e.get("warnings"):
                s.drafts_with_warnings += 1
        elif name == "ai_draft.approved":
            s.approvals += 1
            if e.get("edited"):
                s.approvals_edited += 1
    s.p50_ms, s.p95_ms, s.p99_ms = (percentile(durations, p) for p in (0.50, 0.95, 0.99))
    s.slowest = sorted(by_path.items(), key=lambda kv: -kv[1])[:3]
    return s


def evaluate(s: Summary, t: dict, now: datetime | None = None) -> list[Alert]:
    alerts: list[Alert] = []
    if s.unhandled >= t["unhandled_error_critical"]:
        alerts.append(Alert("critical", "unhandled", f"想定外のエラーが {s.unhandled} 件（相関 ID で、追う）"))
    if s.not_ready:
        alerts.append(Alert("critical", "not_ready", f"使える状態でない（データベースに、つながらない）: {s.not_ready} 回"))
    if s.server_errors:
        alerts.append(Alert("critical", "server_error", f"サーバー（uvicorn）の ERROR が {s.server_errors} 件"))
    if s.requests >= t["min_requests"]:
        rate = s.status_classes.get("5xx", 0) / s.requests
        if rate >= t["error_rate_5xx_critical"]:
            alerts.append(Alert("critical", "error_rate", f"5xx の率 {rate:.1%}（{s.requests} 件中）"))
        elif rate >= t["error_rate_5xx_warn"]:
            alerts.append(Alert("warn", "error_rate", f"5xx の率 {rate:.1%}（{s.requests} 件中）"))
        if s.p95_ms is not None and s.p95_ms >= t["p95_ms_critical"]:
            alerts.append(Alert("critical", "latency", f"応答時間 p95 {s.p95_ms} ms"))
        elif s.p95_ms is not None and s.p95_ms >= t["p95_ms_warn"]:
            alerts.append(Alert("warn", "latency", f"応答時間 p95 {s.p95_ms} ms"))
    if s.login_failed >= t["login_failed_critical"]:
        alerts.append(Alert("critical", "login_failed", f"ログイン失敗 {s.login_failed} 件（総当たりの、可能性）"))
    elif s.login_failed >= t["login_failed_warn"]:
        alerts.append(Alert("warn", "login_failed", f"ログイン失敗 {s.login_failed} 件"))
    if s.locked >= t["locked_warn"]:
        alerts.append(Alert("warn", "locked", f"アカウントのロック {s.locked} 件（ロックアウトの攻撃の、可能性）"))
    if s.upstream_failed >= t["upstream_failed_warn"]:
        alerts.append(Alert("warn", "upstream", f"外部（AI・メール）の失敗 {s.upstream_failed} 件"))
    if s.drafts >= t["ai_min_drafts"] and s.drafts_with_warnings / s.drafts >= t["ai_warning_ratio_warn"]:
        ratio = s.drafts_with_warnings / s.drafts
        alerts.append(Alert("warn", "ai_warnings", f"回答案の警告の率 {ratio:.0%}（{s.drafts} 件中。攻撃の兆候か、検査の過剰）"))
    if s.total_lines and s.unparsed / s.total_lines >= t["unparsed_ratio_warn"]:
        alerts.append(Alert("warn", "log_format", f"読めない行が {s.unparsed}/{s.total_lines}（ログの形式の変更・混入）"))
    now = now or datetime.now(UTC)
    if s.last_event_at is None:
        alerts.append(Alert("critical", "silence", "ログが、1 件も、ない（止まっている・取得の誤り）"))
    elif now - s.last_event_at >= timedelta(minutes=t["silence_minutes_critical"]):
        minutes = int((now - s.last_event_at).total_seconds() // 60)
        alerts.append(Alert("critical", "silence", f"最後のログから {minutes} 分（外形監視の /health も、記録される）"))
    return alerts


def trace(events: list[dict], correlation_id: str) -> list[dict]:
    return [e for e in events if e.get("correlation_id") == correlation_id]


def render(s: Summary, alerts: list[Alert]) -> str:
    out = ["# 運用の報告", ""]
    out.append(f"- 期間: {s.first_event_at:%Y-%m-%d %H:%M} 〜 {s.last_event_at:%Y-%m-%d %H:%M}（UTC）" if s.last_event_at else "- 期間: （ログなし）")
    out.append(f"- 要求: {s.requests} 件（/health を除く）。応答コード: " + (
        "、".join(f"{k} {v}" for k, v in sorted(s.status_classes.items())) or "なし"))
    if s.p50_ms is not None:
        out.append(f"- 応答時間: p50 {s.p50_ms} ms／p95 {s.p95_ms} ms／p99 {s.p99_ms} ms")
    if s.slowest:
        out.append("- 遅い経路（最大）: " + "、".join(f"{p} {ms} ms" for p, ms in s.slowest))
    out.append(f"- ログイン失敗 {s.login_failed} 件・ロック {s.locked} 件・想定外のエラー {s.unhandled} 件・外部の失敗 {s.upstream_failed} 件")
    if s.drafts:
        out.append(f"- 回答案: 作成 {s.drafts} 件（警告つき {s.drafts_with_warnings} 件）・承認 {s.approvals} 件（編集あり {s.approvals_edited} 件）")
    out.append("")
    if alerts:
        out.append("## 警告")
        out += [f"- **{a.level}** [{a.rule}] {a.message}" for a in alerts]
    else:
        out.append("## 警告\n- なし")
    return "\n".join(out)


def load_thresholds(path: Path | None) -> dict:
    t = dict(DEFAULT_THRESHOLDS)
    if path and path.exists():
        t.update(json.loads(path.read_text(encoding="utf-8")))
    return t


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", help="ログのファイル（なければ、標準入力）")
    parser.add_argument("--since", help="この期間だけ（30m・1h・1d）。最後の時刻から、さかのぼる")
    parser.add_argument("--thresholds", default=str(Path(__file__).resolve().parent.parent / "ops" / "thresholds.json"))
    parser.add_argument("--trace", help="相関 ID。この要求の、ログを、時刻順に、表示")
    parser.add_argument("--now", help="現在の時刻（試験用。YYYY-MM-DDTHH:MM:SSZ）")
    args = parser.parse_args(argv)

    source = open(args.file, encoding="utf-8", errors="replace") if args.file else sys.stdin
    events, total, unparsed = read_events(source)
    if args.trace:
        found = trace(events, args.trace)
        for e in sorted(found, key=lambda x: x.get("ts", "")):
            print(json.dumps(e, ensure_ascii=False))
        print(f"-- 相関 ID {args.trace}: {len(found)} 件", file=sys.stderr)
        return 0 if found else 1
    now = datetime.strptime(args.now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) if args.now else datetime.now(UTC)
    since = None
    if args.since:
        last = max((parse_ts(e.get("ts", "")) for e in events if parse_ts(e.get("ts", ""))), default=None)
        since = (last or now) - parse_duration(args.since)
    summary = summarize(events, total, unparsed, since)
    alerts = evaluate(summary, load_thresholds(Path(args.thresholds)), now)
    print(render(summary, alerts))
    if any(a.level == "critical" for a in alerts):
        return 2
    return 1 if alerts else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
