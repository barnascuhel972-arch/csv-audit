"""Generate a deliberately messy example CSV for csv-audit.

Deterministic (fixed seed), no dependencies.
"""
import csv
import io
import os
import random

random.seed(42)

FIRST = ["Alice", "Bob", "陈晨", "Diego", "Eva", "Farah", "郭磊", "Hana"]
LAST = ["Wang", "Li", "Garcia", "Müller", "Smith", "Khan", "Chen", "Rossi"]
STATUS = ["paid", "pending", "refunded", ""]


def email_for(i):
    if i % 11 == 0:
        return "n/a"
    if i % 7 == 0:
        return ""
    return "user%d@example.com" % i


def amount_for(i):
    if i % 13 == 0:
        return "N/A"
    if i % 9 == 0:
        return "1,200"
    return "%d.%02d" % (random.randint(5, 480), random.randint(0, 99))


def date_for(i):
    if i % 2 == 0:
        return "2024-01-%02d" % (i % 28 + 1)
    return "%02d/01/2024" % (i % 28 + 1)


def main():
    rows = [["order_id", "order_date", "customer", "email", "amount", "status", "region", "note"]]
    for i in range(1, 161):
        rows.append([
            "%04d" % i,
            date_for(i),
            "%s %s" % (random.choice(FIRST), random.choice(LAST)),
            email_for(i),
            amount_for(i),
            random.choice(STATUS) + (" " if i % 17 == 0 else ""),
            "华东",
            "" if i % 5 else "urgent",
        ])

    # duplicate rows
    rows.extend([list(r) for r in rows[1:6]])

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerows(rows)
    text = buf.getvalue()
    # one ragged row
    text += "9999,2024-02-01,Test,test@example.com\n"

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "messy_orders.csv")
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    print(out)


if __name__ == "__main__":
    main()
