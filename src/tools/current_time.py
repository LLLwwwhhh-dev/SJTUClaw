"""current_time: 获取当前日期和时间"""
from datetime import datetime
def handler(args: dict) -> str:
    now = datetime.now()
    return f"{now.strftime('%Y-%m-%d %H:%M:%S')} (星期{['一','二','三','四','五','六','日'][now.weekday()]})"