"""Aggregate valid observations into aligned local-time intervals."""
from datetime import datetime
from math import isfinite


def metric_trend(vars):
    from dbqueries import DBInsert

    now = datetime.now()
    start = now.replace(minute=now.minute // vars.minutes * vars.minutes,
                        second=0, microsecond=0)
    if vars.bucket != start:
        if vars.count:
            sql = f"INSERT INTO middle_{vars.db_idx} VALUES (%s,%s,%s),(%s,%s,%s),(%s,%s,%s)"
            vars.db_queue.put(DBInsert(sql, (
                vars.low_id, vars.bucket, vars.low,
                vars.mean_id, vars.bucket, vars.total / vars.count,
                vars.high_id, vars.bucket, vars.high,
            )))
        vars.bucket = start
        vars.count = vars.total = 0
    value = vars.data
    if not vars.valid or not isinstance(value, (float, int)) or not isfinite(value):
        return
    vars.low = min(vars.low, value) if vars.count else value
    vars.high = max(vars.high, value) if vars.count else value
    vars.total += value
    vars.count += 1
