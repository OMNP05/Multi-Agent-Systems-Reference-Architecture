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

    def valid_layer(self, layer):
        n = norm_layer(layer)
        if not n:
            return False
        for l in self.layers:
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


def load_kb():
    if 'kb' not in _CACHE:
        _CACHE['kb'] = KnowledgeBase()
    return _CACHE['kb']
