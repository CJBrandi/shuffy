"""Minimal S-expression reader/writer for KiCad files."""
import re
_tok = re.compile(r'\s*(\(|\)|"(?:\\.|[^"\\])*"|[^\s()"]+)')
class Q(str):
    """quoted string"""
def parse(text):
    pos = 0; stack = [[]]
    n = len(text)
    while True:
        m = _tok.match(text, pos)
        if not m: break
        pos = m.end(); t = m.group(1)
        if t == '(':
            l = []; stack[-1].append(l); stack.append(l)
        elif t == ')':
            stack.pop()
        elif t[0] == '"':
            stack[-1].append(Q(t[1:-1].replace('\\"', '"').replace('\\\\', '\\')))
        else:
            stack[-1].append(t)
    return stack[0][0]
def find(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]
def first(node, name):
    r = find(node, name)
    return r[0] if r else None
