def fetch_tradingview_usd(days):
    """Fetch USD High/Medium events with Actual results from TradingView Economic Calendar API."""
    start_dt = datetime.combine(min(days), datetime.min.time(), tzinfo=timezone.utc)
    end_dt = datetime.combine(max(days) + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    url = "https://economic-calendar.tradingview.com/events"
    params = {
        "from": start_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "to": end_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "countries": "US",
    }
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Origin": "https://www.tradingview.com",
        "Referer": "https://www.tradingview.com/",
    }
    r = requests.get(url, params=params, headers=headers, timeout=30)
    r.raise_for_status()
    items = r.json().get("result", [])

    events, counts = [], {}
    for item in items:
        imp_num = item.get("importance", 0)
        impact = "High" if imp_num >= 1 else "Medium" if imp_num == 0 else "Low"
        title = (item.get("title") or "").strip()
        if not title:
            continue
        ev_date = datetime.fromisoformat(item["date"].replace("Z", "+00:00")).date()
        if ev_date not in days:
            continue
        counts[title] = counts.get(title, 0) + 1

        unit = item.get("unit") or ""
        def fmt(val):
            if val is None or val == "":
                return ""
            return f"{val}{unit}"

        act_str = fmt(item.get("actual"))
        fc_str = fmt(item.get("forecast"))
        prev_str = fmt(item.get("previous"))

        trend = None
        a_num, f_num = to_num(act_str), to_num(fc_str) if fc_str else None
        if a_num is not None and f_num is not None:
            if a_num > f_num:
                trend = "better"
            elif a_num < f_num:
                trend = "worse"

        events.append({
            "key": f"{ev_date.isoformat()}|USD|{title}|{counts[title]}",
            "currency": "USD",
            "title": title,
            "impact": impact,
            "actual": act_str,
            "forecast": fc_str,
            "previous": prev_str,
            "trend": trend,
        })
    return events

def get_events():
    days = days_to_check()
    events = fetch_tradingview_usd(days)
    if events:
        return events, "tradingview"
    raise RuntimeError("TradingView calendar returned 0 events")
