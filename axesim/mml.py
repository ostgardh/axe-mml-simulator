"""MML syntax: CODE:PAR=value&value,PAR=a&&b,FLAG;  ! comment !"""
import re


class MMLError(Exception):
    """Fault response sent back to the operator."""

    def __init__(self, text, code=None, detail=None):
        if code is not None:
            text += f"\nFAULT CODE {code}"
        if detail:
            text += f"\n{detail}"
        super().__init__(text)


def format_error():
    return MMLError("FORMAT ERROR")


def unreasonable(value):
    return MMLError("UNREASONABLE VALUE", detail=value)


def not_accepted(code, detail):
    return MMLError("NOT ACCEPTED", code, detail)


def split_quoted(text, sep):
    """Split on sep, ignoring separators inside double quotes."""
    parts, current, quoted = [], "", False
    for ch in text:
        if ch == '"':
            quoted = not quoted
        if ch == sep and not quoted:
            parts.append(current)
            current = ""
        else:
            current += ch
    if quoted and sep != ";":
        raise format_error()
    return parts + [current]


def strip_comments(line):
    """Remove ! comments !; an unclosed one runs to the end of the line."""
    return re.sub(r'("[^"]*")|![^!]*(?:!|$)', lambda m: m[1] or "", line)


MAX_RANGE = 4096


def expand(value):
    """'1&3' -> [1, 3];  'MBLT-0&&-2' -> [MBLT-0, MBLT-1, MBLT-2]."""
    if len(value) > 1 and value[0] == value[-1] == '"':
        return [value]
    result, prefix = [], None
    for part in re.split(r"(?<!&)&(?!&)", value):
        if re.match(r"-\d", part) and prefix:   # UPDR-1&-33 means UPDR-1&UPDR-33
            part = prefix + part[1:]
        head = re.match(r"([A-Z]\w*-)\d+(?:&&|$)", part)
        prefix = head[1] if head else None
        ends = part.split("&&")
        if len(ends) == 1:
            result.append(part)
        elif len(ends) == 2:
            first = re.fullmatch(r"(.*?)(\d+)", ends[0])
            last = re.fullmatch(r"(.*?)(\d+)", ends[1])
            if not first or not last or last[1] not in ("", "-", first[1]):
                raise format_error()
            low, high = int(first[2]), int(last[2])
            if not low <= high < low + MAX_RANGE:
                raise unreasonable(part)
            result += [f"{first[1]}{n}" for n in range(low, high + 1)]
        else:
            raise format_error()
    if "" in result:
        raise format_error()
    return result


def parse(text):
    """Return (code, {parameter: [values]}). A flag has an empty list."""
    code, *blocks = split_quoted(text.strip(), ":")
    code = code.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9]{2,7}", code):
        raise format_error()
    params = {}
    for block in blocks:
        for item in split_quoted(block, ","):
            name, eq, value = item.partition("=")
            name, value = name.strip().upper(), value.strip()
            if not re.fullmatch(r"[A-Z][A-Z0-9]*", name) or name in params:
                raise format_error()
            if eq and not value:
                raise format_error()
            if not value.startswith('"'):
                value = value.upper().replace(" ", "")
            params[name] = expand(value) if eq else []
    return code, params
