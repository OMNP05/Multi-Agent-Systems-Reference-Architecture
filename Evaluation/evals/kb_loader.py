"""Read the KB files and resolve `file:line` evidence ids. Independent of the agent's own kb.py."""
import re
from pathlib import Path
from . import config

_CACHE = {}


def norm(s):
    return re.sub(r'\s+', ' ', s or '').strip()


def norm_layer(s):
    """Layer names compared ignoring case, spacing and dash type (hyphen, en dash, em dash)."""
    return re.sub(r'\s+', ' ', re.sub(r'[‐-―−-]', '-', s or '')).strip().lower()


class KnowledgeBase:
    def __init__(self, kb_dir=None):
        kb_dir = Path(kb_dir or config.KB_DIR)
        self.files, self.lines = {}, {}
        for p in sorted(kb_dir.glob('[0-9][0-9]_*.md')):
            self.files[p.name[:2]] = p.name
            self.lines[p.name[:2]] = p.read_text(encoding='utf-8').splitlines()
        self.text_norm = norm(' '.join(' '.join(v) for v in self.lines.values())).lower()
        self.layers = self._layers()

    def _layers(self):
        out, on = [], False
        for ln in self.lines.get('01', []):
            if ln.startswith('## 2. Layer stack'):
                on = True
            elif on and ln.startswith('###'):
                break
            elif on and ln.startswith('|') and not re.match(r'^\|\s*-', ln):
                cells = [c.strip() for c in ln.strip().strip('|').split('|')]
                if len(cells) > 1 and 'Layer block' not in cells[1]:
                    out.append(re.sub(r'\*', '', cells[1]).strip())
        return out

    def layers_04(self):
        return [re.sub(r'^\d+\.\s*', '', l.lstrip('# ').strip()) for l in self.lines.get('04', []) if re.match(r'^##\s+\d+\.\s', l)]

    def valid_layer(self, layer):
        n = norm_layer(layer)
        if not n:
            return False
        for l in list(self.layers) + self.layers_04():
            ln = norm_layer(l)
            if n == ln or n in ln or ln in n:
                return True
        return False

    def line(self, evidence_id):
        """`03:34` -> text of line 34 (1-based) of the KB file starting with 03_. None if unresolvable."""
        m = re.fullmatch(r'(\d{2}):(\d+)', (evidence_id or '').strip())
        if not m or m.group(1) not in self.lines:
            return None
        i = int(m.group(2))
        lines = self.lines[m.group(1)]
        return lines[i - 1] if 1 <= i <= len(lines) else None

    def section_and_header(self, evidence_id):
        """(section heading, table header row) for a line, for building judge context."""
        m = re.fullmatch(r'(\d{2}):(\d+)', (evidence_id or '').strip())
        if not m or m.group(1) not in self.lines:
            return '', ''
        lines, i = self.lines[m.group(1)], int(m.group(2)) - 1
        if not 0 <= i < len(lines):
            return '', ''
        section, header = '', ''
        for j in range(i, -1, -1):
            if re.match(r'^#{1,4}\s', lines[j]):
                section = lines[j].lstrip('# ').strip()
                break
        if lines[i].startswith('|'):
            j = i
            while j > 0 and lines[j - 1].startswith('|'):
                j -= 1
            header = lines[j]
        return section, header

    # ---- file 04 is the highest-priority source: a component may be named in 04's own words
    def _section04(self, line_no):
        """Name of the numbered `## N. Layer` section of file 04 that contains line `line_no` (1-based)."""
        L = self.lines.get('04', [])
        for i in range(min(line_no, len(L)) - 1, -1, -1):
            m = re.match(r'^##\s+\d+\.\s+(.*)', L[i])
            if m:
                return m.group(1).strip()
        return ''

    @staticmethod
    def _wanted(name):
        strip = lambda t: norm(re.sub(r'\(.*?\)', ' ', t)).lower()
        w = {norm(name).lower(), strip(name)} | {strip(p) for p in re.split(r'\s*/\s*', name)}
        for a in config.ALIASES_04.get(name, []):
            w |= {norm(a).lower(), strip(a)}
        return w, strip

    def names_component(self, name, evidence_id):
        """Does the cited KB line name the component? Files 01-03: the exact name. File 04: its own wording too
        (row first cell = name / an "A / B" part / alias; or, for a layer-level component, any line of that layer's 04 section)."""
        line = self.line(evidence_id)
        if line is None:
            return False
        if norm(name).lower() in norm(line).lower():
            return True
        if not (evidence_id or '').startswith('04:'):
            return False
        w, strip = self._wanted(name)
        if line.lstrip().startswith('|'):
            first = [c.strip() for c in line.strip().strip('|').split('|')][0]
            if norm(first).lower() in w or strip(first) in w:
                return True
        return norm(name).lower() == norm(self._section04(int(evidence_id.split(':')[1]))).lower()

    def ref04(self, name):
        """What file 04 says about a component (its layer's purpose, its table row, its note). '' if 04 does not mention it."""
        L = self.lines.get('04', [])
        w, strip = self._wanted(name)
        layer_level = norm(name).lower() in {norm(x).lower() for x in self.layers_04()}
        out, layer = [], ''
        for i, ln in enumerate(L, 1):
            s = ln.strip()
            hit = False
            if s.startswith('|') and not re.match(r'^\|\s*-', s):
                first = [c.strip() for c in s.strip('|').split('|')][0]
                hit = norm(first).lower() in w or strip(first) in w
            elif s.startswith('**'):
                m = re.match(r'^\*\*(.+?)\*\*', s)
                hit = bool(m) and (norm(m.group(1)).lower() in w or strip(m.group(1)) in w)
            if hit and len(out) < 3:
                out.append(s[:420])
                layer = layer or self._section04(i)
        if layer_level:
            layer = norm(name)
        if not layer and not out:
            return ''
        purpose = ''
        for i, ln in enumerate(L):
            if re.match(r'^##\s+\d+\.\s+' + re.escape(layer) + r'\s*$', ln):
                purpose = next((x.strip() for x in L[i + 1:i + 8] if x.strip().startswith('*Purpose:*')), '')
                break
        return f"[04 layer '{layer}'] {purpose}" + ''.join('\n  ' + o for o in out)


def load_kb():
    if 'kb' not in _CACHE:
        _CACHE['kb'] = KnowledgeBase()
    return _CACHE['kb']
