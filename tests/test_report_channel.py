#!/usr/bin/env python3
"""A kernel report line reaches the screen, not only the serial log.

Three times in two days a report line was written with print in a kernel that
has a screen: B55's four display lines, then B58's three usb and input lines.
Each time the fix was one call, and each time the only thing that found it was
somebody reading the code. On the trial the photograph of that screen is the
whole evidence we get from that laptop, so a line that exists but never reaches
the screen is worse than a line we never wrote.

So this checks the class, statically and in seconds. In a kernel that imports
kdisplay, a report line must be emitted through say() or put(), never print().

What it resolves:

- a report literal passed to print directly: print "disk: scan ..."
- a report literal assigned to a name and printed later: uline = "usb: ..."
  then print uline
- a report literal assigned to a name that never reaches say() or put() at all,
  which is the same defect one step earlier: the line is computed and dropped
- print of a line produced by kdisplay.line(), kdisk.line() or kacpi.line(),
  which is the report-line-by-function shape the literals do not show

What it fails on rather than skipping:

- a print whose argument is a bare name the file never assigns, because in a
  kernel with a screen we cannot tell what that name carries

Scope: kernel/*.holy files that import kdisplay. A serial-only unit kernel has
no screen to reach, print is its only channel, and there is nothing to check;
the number of those files is printed so the scope stays visible instead of
looking like coverage.

ALLOW holds the reviewed exceptions, each with its reason. The self-test below
runs the scanner over sources whose answer is known, so a checker that has
quietly stopped catching anything fails here instead of passing.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KERNEL = ROOT / 'kernel'

# A report line is what a person reads off the machine: the probe lines and the
# volume line. The prefixes are the ones the kernels actually print.
REPORT = re.compile(r'^(display|disk|usb|acpi|input): |^SHELL VOLUME')
PRODUCERS = ('kdisplay.line(', 'kdisk.line(', 'kacpi.line(', 'line(')

# (file, offending text) -> why this one is allowed to reach only the serial log
ALLOW = {
    # kdisplaytest's subject is the text of the line the parser produced, read
    # from the serial log: it feeds probe_at a block it built itself, which is
    # the no-screen machine, and there is no screen in the gate to say it to.
    ('kdisplaytest.holy', '"displaytest notag", kdisplay.line()'): 'asserts the line text',
    ('kdisplaytest.holy', '"displaytest rgb565", kdisplay.line()'): 'asserts the line text',
    ('kdisplaytest.holy', '"displaytest depth", kdisplay.line()'): 'asserts the line text',
    ('kdisplaytest.holy', '"displaytest masks", kdisplay.line()'): 'asserts the line text',
    # same shape, same reason: kdisp16test's subject is the word the packer
    # produced and the descriptor the decoder handed it, both read from the
    # serial log against a synthetic block, which is the path with no screen.
    ('kdisp16test.holy', '"disp16p line", kdisplay.line()'): 'asserts the line text',
    ('kdisp16test.holy', '"disp16p shifted", kdisplay.line()'): 'asserts the line text',
}

LITERAL = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"' r"|'([^'\\]*(?:\\.[^'\\]*)*)'")


def strip_comment(line):
    """Drop a trailing # comment without touching a # inside a string."""
    out = []
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            out.append(c)
            if c == '\\' and i + 1 < len(line):
                out.append(line[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in '"\'':
            quote = c
            out.append(c)
        elif c == '#':
            break
        else:
            out.append(c)
        i += 1
    return ''.join(out)


def literals(text):
    return [m.group(1) if m.group(1) is not None else m.group(2)
            for m in LITERAL.finditer(text)]


def first_literal(expr):
    got = literals(expr)
    return got[0] if got else ''


def scan(text):
    """(violations, unresolved) for one source, as lists of (line, text, why)."""
    lines = [strip_comment(l) for l in text.splitlines()]
    assigned = {}
    for n, l in enumerate(lines, 1):
        m = re.match(r'\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*$', l)
        if m:
            assigned.setdefault(m.group(1), []).append((n, m.group(2)))
    report_names = {name for name, exprs in assigned.items()
                    if any(REPORT.match(first_literal(e)) for _, e in exprs)}
    emitted = ' '.join(l for l in lines if re.search(r'\b(say|put)\s*\(', l))
    violations, unresolved = [], []
    for n, l in enumerate(lines, 1):
        m = re.match(r'\s*print\s+(.*?)\s*$', l)
        if not m:
            continue
        arg = m.group(1)
        hits = [x for x in literals(arg) if REPORT.match(x)]
        if hits:
            for h in hits:
                if ('file', h) in ALLOW or (CURRENT['name'], h) in ALLOW:
                    continue
                violations.append((n, l.strip(), 'report line printed: %r' % h))
            continue
        if any(p in arg for p in PRODUCERS):
            if (CURRENT['name'], arg) not in ALLOW:
                violations.append((n, l.strip(),
                                   'a report-line producer is printed, not said'))
            continue
        name = arg.strip()
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
            if name in report_names:
                if (CURRENT['name'], name) not in ALLOW:
                    violations.append((n, l.strip(),
                                       'report line %r printed' % name))
            elif name not in assigned:
                unresolved.append((n, l.strip(), 'cannot tell what %r holds' % name))
    # a report line that is computed and never emitted is the same defect
    for name in sorted(report_names):
        if re.search(r'\b(say|put)\s*\([^)]*\b' + re.escape(name) + r'\b', emitted):
            continue
        if (CURRENT['name'], name) in ALLOW:
            continue
        at = assigned[name][0][0]
        violations.append((at, name, 'report line %r never reaches say() or put()' % name))
    return violations, unresolved


CURRENT = {'name': ''}


def selftest():
    """The scanner on sources whose answer is known, so it cannot pass vacuously."""
    cases = [
        ('print "disk: scan ahci=1"\n', 1, 0, 'a report literal printed'),
        ('uline = "usb: scan ctrl=" + str(x)\nprint uline\n', 2, 0,
         'a report line in a name, printed, and never said'),
        ('uline = "usb: scan ctrl=" + str(x)\nkdisplay.say(uline)\n', 0, 0,
         'the same line said'),
        ('kdisplay.say("acpi: scan rsdp=1")\n', 0, 0, 'a report literal said'),
        ('print "shell start"\n', 0, 0, 'a non-report line printed'),
        ('print unknown_name\n', 0, 1, 'a name the file never assigns'),
        ('print kdisplay.line()\n', 1, 0, 'a producer printed'),
    ]
    bad = []
    for src, want_v, want_u, why in cases:
        CURRENT['name'] = 'selftest.holy'
        v, u = scan(src)
        if len(v) != want_v or len(u) != want_u:
            bad.append((why, src, v, u))
    if bad:
        for b in bad:
            print('FAIL selftest', b)
        raise SystemExit('the report-channel checker does not catch what it says it catches')
    print('ok selftest %d/%d cases' % (len(cases), len(cases)))


def main():
    selftest()
    files = sorted(KERNEL.glob('*.holy'))
    with_screen, serial_only = [], []
    violations, unresolved = [], []
    for p in files:
        text = p.read_text()
        if re.search(r'^\s*import kdisplay\s*$', text, re.M):
            with_screen.append(p)
        else:
            serial_only.append(p)
    for p in with_screen:
        CURRENT['name'] = p.name
        v, u = scan(p.read_text())
        violations += [(p.name,) + x for x in v]
        unresolved += [(p.name,) + x for x in u]
    for name, n, line, why in violations:
        print('FAIL %s:%s %s  (%s)' % (name, n, line, why))
    for name, n, line, why in unresolved:
        print('FAIL %s:%s %s  (%s)' % (name, n, line, why))
    print(' checked %d kernels with a screen, %d serial-only (no screen to reach)'
          % (len(with_screen), len(serial_only)))
    print(' %d report lines printed instead of said, %d prints not resolvable'
          % (len(violations), len(unresolved)))
    if violations or unresolved:
        raise SystemExit('a kernel report line does not reach the screen')
    print('ok report channel')


if __name__ == '__main__':
    main()
