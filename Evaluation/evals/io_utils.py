"""Load one case bundle: input, output, scenario, manifest entry, KB."""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from . import config
from .kb_loader import load_kb


def read_json(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


@dataclass
class Case:
    nn: str
    input_path: Path
    output_path: Path
    input: dict = None
    output: dict = None
    scenario: dict = field(default_factory=dict)
    manifest: dict = field(default_factory=dict)
    kb: object = None
    load_error: str = ''

    @property
    def case_id(self):
        return f'case_{self.nn}'

    @property
    def req_block(self):
        return self.input['content']['requirements'] if self.input else {}


def list_case_numbers():
    out = []
    for p in sorted(config.INPUT_DIR.glob('case_*.jsonld')):
        m = re.match(r'case_(\d+)_', p.name)
        if m:
            out.append((m.group(1), p))
    return out


def load_case(nn, input_path, run_subdir=''):
    """Output layout: output_sample/<input file stem>/output_NN.json and output_sample/run_manifest.json."""
    out_dir = config.OUTPUT_DIR / Path(input_path).stem
    c = Case(nn=nn, input_path=Path(input_path), output_path=out_dir / f'output_{nn}.json', kb=load_kb())
    try:
        c.input = read_json(input_path)
    except Exception as e:
        c.load_error = f'input unreadable: {e}'
    if c.output_path.exists():
        try:
            c.output = read_json(c.output_path)
        except Exception as e:
            c.load_error = (c.load_error + f' output unreadable: {e}').strip()
    else:
        c.load_error = (c.load_error + ' output file missing').strip()
    if config.SCENARIOS.exists():
        c.scenario = next((s for s in read_json(config.SCENARIOS) if s.get('case_id') == c.case_id), {})
    manifest = config.OUTPUT_DIR / config.MANIFEST_NAME
    if manifest.exists():
        c.manifest = next((m for m in read_json(manifest) if m.get('case_id') == c.case_id), {})
    return c
