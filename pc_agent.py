#!/usr/bin/env python3
import base64
import getpass
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import actuals_bot as ab  # noqa: E402
import news_bot as nb  # noqa: E402

CFG_PATH = os.path.join(HERE, "sfx_agent_config.json")
POLL_COMMAND_SECONDS = 15
TG_CHECK_INTERVAL_SECONDS = 30 * 60  # هر ۳۰ دقیقه (۱۸۰۰ ثانیه)
last_tg_check_ts = 0

_real_sleep = time.sleep
IRAN_TZ = timezone(timedelta(hours=3, minutes=30))


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


class GH:
    def __init__(self, owner, repo, token):
        self.base = f"https://api.github.com/repos/{owner}/{repo}"
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "sfx-agent",
        }

    def req(self, method, path, **kw):
        url = self.base + ("/" + path if path else "")
        return requests.request(method, url, headers=self.headers, timeout=45, **kw)

    def get_file(self, path):
        r = self.req("GET", f"contents/{path}?ref=main")
        if r.status_code == 404:
            return None, None
        r.raise_for_status()
        j = r.json()
        return base64.b64decode(j["content"]).decode("utf-8"), j["sha"]

    def put_file(self, path, text, message, sha=None):
        body = {
            "message": message,
            "branch": "main",
            "content": base64.b64encode(text.encode("utf-8")).decode(),
        }
        if sha:
            body["sha"] = sha
        r = self.req("PUT", f"contents/{path}", json=body)
        r.raise_for_status()

    def dispatch(self, inputs, workflow="actuals.yml"):
        r = self.req(
            "POST",
            f"actions/workflows/{workflow}/dispatches",
            json={"ref": "main", "inputs": inputs},
        )
        r.raise_for_status()


def load_config():
    env = (
        os.getenv("SFX_GH_OWNER"),
        os.getenv("SFX_GH_REPO"),
        os.getenv("SFX_GH_TOKEN"),
    )
    if all(env):
        return {"owner": env[0], "repo": env[1], "token": env[2]}
    if os.path.exists(CFG_PATH):
        with open(CFG_PATH, encoding="utf-8") as f:
            return json.load(f)
    owner = input("GitHub username: ").strip()
    repo = input("Repository name [SFX_NEWS]: ").strip() or "SFX_NEWS"
    token = getpass.getpass("GitHub token: ").strip()
    cfg = {"owner": owner, "repo": repo, "token": token}
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    return cfg


gh = None
last_seen = None
triggered_today_slot = None


def relay_post(events, keys):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    path = f"data/relay/{stamp}.json"
    gh.put_file(
        path,
        json.dumps({"events": events}, ensure_ascii=False),
        "relay actual results",
    )
    gh.dispatch({"relay_file": path}, workflow="actuals.yml")
    new_keys = list(keys) + [e["key"] for e in events if e["key"] not in keys]
    ab.save_state(new_keys)
    log("Sent to GitHub: " + ", ".join(f"{e['title']} = {e['actual']}" for e in events))
    return new_keys


def prepare_items(items):
    prepared = []
    for it in items:
        d = {k: v for k, v in it.items() if not k.startswith("_")}
        body = nb.extract_full_body(d["url"], d.get("title", ""))
        d["body"] = body
        d["title"] = body
        prepared.append(d)
    return prepared


def relay_news(pending_items):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    path = f"data/news_relay/{stamp}.json"
    gh.put_file(
        path,
        json.dumps(pending_items, ensure_ascii=False),
        "relay hot news to github",
    )
    gh.dispatch({"news_file": path}, workflow="news_relay.yml")
    seen = nb.load_seen()
    for it in pending_items:
        if it["id"] not in seen:
            seen.append(it["id"])
    nb.save_seen(seen)
    log(f"Sent {len(pending_items)} hot news item(s) to GitHub.")


def write_status(command, status, count, message):
    path = "data/agent_last.json"
    payload = {
        "command": command,
        "status": status,
        "count": count,
        "message": message,
        "time": datetime.now(timezone.utc).isoformat(),
    }
    for _ in range(3):
        try:
            _, sha = gh.get_file(path)
            gh.put_file(
                path, json.dumps(payload, ensure_ascii=False), "agent status", sha
            )
            return
        except Exception:
            _real_sleep(1.5)


def run_actuals_check(command_id, force=False, reason_label="Manual button"):
    log(f"{reason_label}: Checking Forex Factory Calendar Actuals...")
    try:
        events, src = ab.get_events()
        released = [
            e
            for e in events
            if e["currency"] == ab.bot.CURRENCY
            and e["impact"] in ab.WANTED
            and e["actual"]
        ]
        keys = ab.load_state()
        new = released if force else [e for e in released if e["key"] not in set(keys)]
        if new:
            relay_post(new, keys)
            write_status(command_id, "sent", len(new), f"{len(new)} نتیجه واقعی منتشر شد!")
        else:
            log("Nothing new to send.")
            write_status(
                command_id,
                "nothing",
                0,
                "نتیجه جدیدی منتشر نشده است"
                if released
                else "هنوز خبر قرمز یا نارنجی امروز منتشر نشده است",
            )
    except Exception as ex:
        log(f"Actuals check ERROR: {ex}")
        try:
            write_status(command_id, "error", 0, str(ex)[:200])
        except Exception:
            pass


def run_hot_news_check(command_id):
    log("Button pressed: Checking Forex Factory News / Hot Story (Red & Orange)...")
    try:
        items = nb.fetch_items()
        if not items:
            write_status(command_id, "error", 0, "خطا در دریافت اخبار از فارکس فکتوری")
            return
        wanted = [it for it in items if it.get("impact") in nb.WANTED]
        seen = set(nb.load_seen())
        pending = [it for it in wanted if it["id"] not in seen]
        pending = list(reversed(pending[:nb.MAX_PER_RUN]))
        if pending:
            prepared = prepare_items(pending)
            relay_news(prepared)
            write_status(command_id, "sent", len(prepared), f"{len(prepared)} خبر فوری جدید برای ترجمه و انتشار ارسال شد!")
        else:
            log("No new red/orange hot news.")
            write_status(command_id, "nothing", 0, "خبر قرمز یا نارنجی جدیدی در اخبار فوری منتشر نشده است")
    except Exception as ex:
        log(f"Hot news ERROR: {ex}")
        try:
            write_status(command_id, "error", 0, str(ex)[:200])
        except Exception:
            pass


def run_hot_news_by_date_and_count(command_id, target_date, count=1):
    log(f"Button pressed: Fetching top {count} Red/Orange Hot Story item(s) for date {target_date}...")
    try:
        items = nb.fetch_items()
        if not items:
            write_status(command_id, "error", 0, "خطا در دریافت اخبار از فارکس فکتوری")
            return
        wanted = [it for it in items if it.get("impact") in nb.WANTED]
        if not wanted:
            write_status(command_id, "nothing", 0, "خبر قرمز یا نارنجی در بخش News / Hot Story یافت نشد")
            return
        selected = list(reversed(wanted[:max(1, min(int(count), 10))]))
        prepared = prepare_items(selected)
        relay_news(prepared)
        write_status(
            command_id,
            "sent",
            len(prepared),
            f"{len(prepared)} خبر آخر قرمز/نارنجی (تاریخ {target_date}) برای ترجمه و انتشار ارسال شد!"
        )
    except Exception as ex:
        log(f"Hot news by date/count ERROR: {ex}")
        try:
            write_status(command_id, "error", 0, str(ex)[:200])
        except Exception:
            pass


def handle_command(value):
    if "|news_date|" in value:
        parts = value.split("|")
        target_date = ""
        count = 1
        for idx, p in enumerate(parts):
            if p == "news_date" and idx + 1 < len(parts):
                target_date = parts[idx + 1]
            elif p == "count" and idx + 1 < len(parts):
                try:
                    count = int(parts[idx + 1])
                except ValueError:
                    count = 1
        run_hot_news_by_date_and_count(value, target_date, count)
    elif value.endswith("|news"):
        run_hot_news_check(value)
    elif value.endswith("|force"):
        run_actuals_check(value, force=True, reason_label="Button (force resend)")
    else:
        run_actuals_check(value, force=False, reason_label="Button (check now)")


def read_schedule():
    text, _ = gh.get_file("schedule.json")
    return json.loads(text) if text else {}


def poll_command_and_today_timer():
    global last_seen, triggered_today_slot, last_tg_check_ts
    try:
        sched = read_schedule()
    except Exception as ex:
        log(f"(could not read GitHub: {ex})")
        return

    value = str(sched.get("check_now", "") or "")
    if last_seen is None:
        last_seen = value
    elif value and value != last_seen:
        last_seen = value
        handle_command(value)

    today_time = str(sched.get("today_check_time", "") or "").strip()
    today_date = str(sched.get("today_check_date", "") or "").strip()
    if today_time and today_date:
        now_ir = datetime.now(IRAN_TZ)
        cur_date = now_ir.strftime("%Y-%m-%d")
        cur_hm = now_ir.strftime("%H:%M")
        slot_id = f"{today_date}_{today_time}"
        if cur_date == today_date and cur_hm == today_time and triggered_today_slot != slot_id:
            triggered_today_slot = slot_id
            run_actuals_check(f"timer_{slot_id}", force=False, reason_label=f"Scheduled today timer ({today_time} IR)")

def check_connection(cfg):
    print(f"Connecting to GitHub: {cfg['owner']}/{cfg['repo']} ...")
    try:
        r = gh.req("GET", "")
    except Exception as ex:
        return f"No internet or GitHub is unreachable: {ex}"
    if r.status_code == 200:
        return None
    return f"GitHub answered HTTP {r.status_code}."


def main():
    global gh
    cfg = load_config()
    gh = GH(cfg["owner"], cfg["repo"], cfg["token"])
    os.environ["GITHUB_REPOSITORY"] = f"{cfg['owner']}/{cfg['repo']}"
    problem = check_connection(cfg)
    if problem:
        print(chr(10) + problem)
        return

    poll_command_and_today_timer()
    print(chr(10) + "==============================================")
    print("  SFX Agent is running (Manual & Timer Mode).")
    print("  Waiting for your button clicks or today timer...")
    print("==============================================" + chr(10))

    while True:
        _real_sleep(POLL_COMMAND_SECONDS)
        poll_command_and_today_timer()


if __name__ == "__main__":
    main()
