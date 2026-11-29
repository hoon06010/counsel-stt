"""Measure cached-transcript retry overhead with the same fixed summary response."""
import argparse
import importlib.util
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
import main as candidate


def measure(app, output):
    app.RESULTS_DIR = output
    app.PROCESSED_FILE = output / 'processed.json'
    app._failures = {}
    audio = output / 'retry.m4a'
    audio.write_bytes((REPO / 'benchmarks/fixtures/synthetic-korean.m4a').read_bytes())
    audio.with_suffix('.txt').write_text('persisted transcript', encoding='utf-8')
    calls = []

    def summary(text, name):
        calls.append((text, name))
        return 'same summary stub'

    def unexpected_stt(path):
        raise AssertionError('A cached-transcript retry must not run STT')

    app.run_summary = summary
    app.run_stt = unexpected_stt
    processed = set()
    started = time.perf_counter()
    app.process_file(audio, processed)
    seconds = time.perf_counter() - started
    assert processed == {'retry.m4a'}
    assert calls == [('persisted transcript', 'retry.m4a')]
    assert audio.with_name('retry_요약.txt').read_text(encoding='utf-8') == 'same summary stub'
    assert app.load_processed() == processed
    return seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='new JSON file')
    args = parser.parse_args()
    baseline_ref = '84054cb673e01bc584f5971327aea5570014a0d5'
    source = subprocess.check_output(['git', 'show', f'{baseline_ref}:main.py'], cwd=REPO)
    results = []
    with args.output.open('x', encoding='utf-8') as destination, tempfile.TemporaryDirectory(prefix='counsel-retry-') as temp:
        directory = Path(temp)
        baseline_path = directory / 'baseline.py'
        baseline_path.write_bytes(source)
        spec = importlib.util.spec_from_file_location('baseline_main', baseline_path)
        baseline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(baseline)
        for repetition in range(5):
            order = [('baseline', baseline), ('candidate', candidate)]
            if repetition % 2:
                order.reverse()
            for name, app in order:
                output = directory / f'{repetition}-{name}'
                output.mkdir()
                results.append({'repetition': repetition + 1, 'side': name, 'seconds': measure(app, output)})
        summary = {}
        for side in ('baseline', 'candidate'):
            values = [r['seconds'] for r in results if r['side'] == side]
            summary[side] = {'count': len(values), 'median_seconds': statistics.median(values),
                             'min_seconds': min(values), 'max_seconds': max(values)}
        json.dump({'scope': 'process_file cached-transcript retry; real filesystem and stability sleeps; same deterministic summary stub on both sides; no model latency claim',
                   'baseline_ref': baseline_ref, 'errors': 0, 'results': results, 'summary': summary}, destination, indent=2)
        destination.write('\n')


if __name__ == '__main__':
    main()
