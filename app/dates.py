"""The calendar rules of a re-attempt, all in India time."""

import datetime

INDIA_TIME = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
SLOTS = ("morning", "afternoon", "evening")
DAYS_AHEAD = 3
SUNDAY = 6
# The hour in IST before which a delivery can still be asked for on the same day.
SLOT_CUTOFF_HOURS = {"morning": 11, "afternoon": 15, "evening": 19}


def utc_now():
    """Return the current time in UTC, the clock that is used outside tests."""
    return datetime.datetime.now(datetime.timezone.utc)


def india_date(moment):
    """Return the date in India of an aware datetime, because the TMS books by that calendar."""
    return moment.astimezone(INDIA_TIME).date()


def is_allowed(day, today):
    """Tell whether a re-attempt may be booked on this day."""
    last_day = today + datetime.timedelta(days=DAYS_AHEAD)
    return today <= day <= last_day and day.weekday() != SUNDAY


def nearest_allowed(day, today):
    """Return the day itself, else the next allowed day, else the one before, to propose to the customer."""
    if is_allowed(day, today):
        return day
    window = [today + datetime.timedelta(days=offset) for offset in range(DAYS_AHEAD + 1)]
    allowed = [candidate for candidate in window if is_allowed(candidate, today)]
    later = [candidate for candidate in allowed if candidate > day]
    if later:
        return later[0]
    earlier = [candidate for candidate in allowed if candidate < day]
    if earlier:
        return earlier[-1]
    return None


def next_weekday(weekday, today):
    """Return the first day from today on with this weekday, where 0 is Monday."""
    return today + datetime.timedelta(days=(weekday - today.weekday()) % 7)


def next_day_of_month(number, today):
    """Return the first date from today on with this day number, which a short month may not have."""
    day = today
    while day.day != number:
        day += datetime.timedelta(days=1)
    return day


def asked_day(day_offset, weekday, day_of_month, today):
    """Return the date the customer named, or None. "Tomorrow" wins over a weekday or a date."""
    if day_offset is not None:
        return today + datetime.timedelta(days=day_offset)
    if weekday is not None:
        return next_weekday(weekday, today)
    if day_of_month is not None:
        return next_day_of_month(day_of_month, today)
    return None


def bookable_day(day, slot, moment):
    """Return the wanted day when this slot can still be booked on it, else the nearest day that can."""
    today = india_date(moment)
    day = nearest_allowed(day, today)
    if day == today and not slot_still_possible(slot, moment):
        day = nearest_allowed(today + datetime.timedelta(days=1), today)
    return day


def slot_still_possible(slot, moment):
    """Tell whether a delivery today can still make this slot."""
    return moment.astimezone(INDIA_TIME).hour < SLOT_CUTOFF_HOURS[slot]
