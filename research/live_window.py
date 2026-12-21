"""Select a whole window on one active, unmirrored display, preferring a secondary when available."""


def contains(display, window):
    left, top, width, height = display
    x, y, w, h = window
    return (
        w > 0
        and h > 0
        and left <= x
        and top <= y
        and x + w <= left + width
        and y + h <= top + height
    )


def display_for_test(window):
    import Quartz as q

    err, displays, count = q.CGGetActiveDisplayList(32, None, None)
    if err or count != len(displays):
        raise RuntimeError("Cannot verify display topology")
    active = [n for n in displays if not q.CGDisplayIsInMirrorSet(n)]
    secondary = [n for n in active if not q.CGDisplayIsMain(n)]
    for number in secondary or active:
        rect = q.CGDisplayBounds(number)
        bounds = (*rect.origin, *rect.size)
        if contains(bounds, window.bounds):
            return number
    raise ValueError(
        "Window must fit on one secondary display, or on the main display when alone"
    )


def destination_goal(city):
    if not city.strip() or not city.isprintable() or len(city) > 80:
        raise ValueError("Expected a city name")
    return (
        f"On TravelHub, select {city} as destination from the autocomplete suggestions. "
        f"Click the destination field, type {city} and select the matching city suggestion. "
        "Stop with the selected city in the field and suggestions closed. "
        "Do not search, book or sign in. No other changes. Require visible evidence after each action."
    )
