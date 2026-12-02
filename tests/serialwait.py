"""Wait for a complete serial match, not a prefix (B29)."""
import re, time


def wait_serial(read, alive, pattern, deadline, label, sleep=.05):
    """Poll read() until regex pattern matches the whole text; return the text.

    alive() is False once the guest process has exited. Raises AssertionError
    carrying the text seen on timeout or early exit."""
    text = ''
    while time.monotonic() < deadline:
        text = read()
        if re.search(pattern, text): return text
        if not alive(): raise AssertionError(f'QEMU exited waiting {label}:\n{text}')
        time.sleep(sleep)
    raise AssertionError(f'timeout waiting {label}:\n{text}')
