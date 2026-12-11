#!/usr/bin/env python3

import csv, json, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = "https://economia.awesomeapi.com.br/json/last/USD-BRL"
path=f"/var/lib/etl/cotacao_usd_brl_{(datetime.now(timezone.utc).strftime('%Y-%m'))}.csv"
OUT = Path(path)

def last_bid():
    if not OUT.exists():
        return None
    linhas = OUT.read_text().splitlines()
    if len(linhas)< 2:
        return None
    return next(csv.reader([linhas[-1]]))[1]


def main():
    with urllib.request.urlopen(URL, timeout=15) as r:
        d = json.load(r)["USDBRL"]

    if d["bid"]==last_bid():
        print(f"cotação sem mudança: {d['bid']}")
        return
    novo = not OUT.exists()
    with OUT.open("a", newline="") as f:
        w = csv.writer(f)
        if novo:
            w.writerow(["coletado_em_utc", "bid", "ask", "high", "low", "fonte_em"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    d["bid"], d["ask"], d["high"], d["low"], d["create_date"]])
    print(f"ok bid={d['bid']}")          # vai para o journal

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"erro: {e}", file=sys.stderr)
        sys.exit(1)
