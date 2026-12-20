"""freshness-check 워크플로의 판정 시험 (2026-12-20) — 네트워크 없이 돈다.

워크플로 `.github/workflows/freshness-check.yml` 의 인라인 파이썬을 그대로 꺼내 `urlopen`·`sleep` 만 바꿔 끼워 실행한다.
지키는 것: 국토부 API 가 응답 없이 실패해도 그 API 로 만든 데이터가 신선하면 경고(성공 종료) ·
데이터가 거래 지표를 이어받는 중이거나 HTTP 오류 응답이면 실패 · 순간 장애가 지나 두 번째 시도에 붙으면 조용히 통과.

사용: python scripts/test_freshness_check.py
"""
import io
import json
import re
import sys
import textwrap
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

WF = Path(__file__).resolve().parents[1] / ".github/workflows/freshness-check.yml"
SRC = textwrap.dedent(re.search(r"python3 - <<'EOF'\n(.*?)\n\s*EOF\n", WF.read_text(encoding="utf-8"), re.S).group(1))


def run(*, carried=False, age_h=5.0, molit="timeout", molit_ok_after=None):
    """국토부 호출 결과를 바꿔 가며 스크립트를 돌린다 → (종료 코드, 출력)."""
    now = datetime.now(timezone.utc)
    realty = {"generated_at": (now - timedelta(hours=age_h)).isoformat(), "source": "rone+datago",
              "asof": {"trade_ym": "202611", "trade_carried": carried}}
    pulse = {"updated": (now - timedelta(hours=3)).isoformat()}
    calls = {"molit": 0}

    def fake_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "map.enxight.com" in url:
            return io.BytesIO(json.dumps(realty).encode())
        if "data.enxight.com" in url:
            return io.BytesIO(json.dumps(pulse).encode())
        if "reb.or.kr" in url:
            return io.BytesIO(b"{}")
        if "apis.data.go.kr" in url:
            calls["molit"] += 1
            if molit_ok_after and calls["molit"] >= molit_ok_after:
                return io.BytesIO(b"<ok/>")
            if molit == "http":
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            raise urllib.error.URLError(TimeoutError("timed out"))
        raise AssertionError(url)

    out = io.StringIO()
    code = 0
    env = {"DATA_GO_API_KEY": "k", "REP_API_KEY": "k"}
    with mock.patch.object(urllib.request, "urlopen", fake_urlopen), mock.patch.object(time, "sleep", lambda s: None), \
         mock.patch.dict("os.environ", env), mock.patch("sys.stdout", out):
        try:
            exec(compile(SRC, str(WF), "exec"), {"__name__": "__main__"})
        except SystemExit as e:
            code = 1 if e.code else 0
            print(e.code, file=out)
    return code, out.getvalue(), calls["molit"]


FAILS = []


def check(label, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond else f" — {detail}"))
    if not cond:
        FAILS.append(label)


c, o, n = run()
check("응답 없음 4회 + 데이터 신선 → 성공 종료 · 경고 한 줄", c == 0 and "::warning::" in o and "응답 없음" in o and n == 4, o[-300:])
c, o, n = run(carried=True)
check("응답 없음 + 거래 지표 이어받기 중 → 실패(R66 유형)", c == 1 and "R66" in o, o[-300:])
c, o, n = run(age_h=45)
check("응답 없음 + 데이터 45h → 실패", c == 1 and "R66" in o and "45h" in o, o[-300:])
c, o, n = run(molit="http")
check("HTTP 404 응답 → 데이터가 신선해도 실패", c == 1 and "HTTPError" in o, o[-300:])
c, o, n = run(molit_ok_after=2)
check("두 번째 시도에 붙음 → 경고 없이 통과", c == 0 and "::warning::" not in o and n == 2, o[-300:])

print(f"\n{'✅' if not FAILS else '❌'} {5 - len(FAILS)}/5")
sys.exit(1 if FAILS else 0)
