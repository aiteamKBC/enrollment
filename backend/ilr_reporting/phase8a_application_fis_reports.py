"""Run pinned offline FIS against exact downloaded application artifact bytes."""
import hashlib
import json
import os
import shutil
import subprocess
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / 'private' / 'phase8a-final-fis-runtime'
RESULTS = ROOT / 'private' / 'phase8a-final-fis-results'
MANIFEST = ROOT / 'docs' / 'ilr-phase8a-application-artifacts' / 'manifest.json'
EVIDENCE = ROOT / 'docs' / 'ilr-phase8a-fis-evidence'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    manifest = json.loads(MANIFEST.read_text())
    old = json.loads((EVIDENCE / 'summary.json').read_text())
    assert old['fis_release'] == '2627.3'
    assert sha(RUNTIME / 'DC.ILR.Desktop.CLI.exe') == 'ca6f691f73d3160e22bc9f399bd5dd7e61033931d268281a134c29cc147ff101'
    assert sha(RUNTIME / 'ReferenceData' / 'FISReferenceData.8.zip') == old['reference_archive_sha256']
    rows = []
    for item in manifest['artifacts']:
        name = item['name']
        original, renamed = ROOT / item['original_path'], ROOT / item['fis_path']
        assert original.name == item['original_filename']
        assert renamed.name == item['fis_filename']
        assert sha(original) == sha(renamed) == item['artifact_sha256']
        result = RESULTS / name
        generated = result / renamed.stem
        if name != 'individual':
            result.mkdir(parents=True, exist_ok=False)
            env = dict(os.environ, DOTNET_BUNDLE_EXTRACT_BASE_DIR=str(RUNTIME))
            command = [str(RUNTIME / 'DC.ILR.Desktop.CLI.exe'), '--filepath', str(renamed),
                       '--outputdirectory', str(result), '--updatereferencedata', 'N',
                       '--downloadcsv', 'Y']
            completed = subprocess.run(command, cwd=RUNTIME, env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       timeout=900, check=False)
            (result / 'cli-output.txt').write_bytes(completed.stdout)
            if completed.returncode:
                raise RuntimeError(f'FIS {name} exited {completed.returncode}: {completed.stdout[-2000:]!r}')
        sandbox = RUNTIME / 'Sandbox'
        context = json.loads((sandbox / 'DesktopContext.json').read_text())
        errors = json.loads((sandbox / 'ValidationErrors.json').read_text())
        reports = sorted(path for path in generated.iterdir() if path.is_file())
        violation = next((path for path in reports if path.name.startswith('Rule Violation Report ') and path.suffix == '.csv'), None)
        summary = next((path for path in reports if path.name.startswith('Rule Violation Summary Report ') and path.suffix == '.xlsx'), None)
        if not violation or not summary:
            raise RuntimeError(f'Official FIS reports are missing for {name}')
        destination = EVIDENCE / f'application-{name}'
        destination.mkdir(parents=True, exist_ok=False)
        files = {
            'desktop-context.json': sandbox / 'DesktopContext.json',
            'validation-errors.json': sandbox / 'ValidationErrors.json',
            'cli-output.txt': result / 'cli-output.txt',
            'rule-violations.csv': violation,
            'rule-violation-summary.xlsx': summary,
        }
        log = RUNTIME / 'Logs' / '2026-12-12.csv'
        if log.exists():
            files['fis-log.csv'] = log
        copied = {}
        for filename, source in files.items():
            target = destination / filename
            shutil.copyfile(source, target)
            copied[filename] = {'sha256': sha(target), 'bytes': target.stat().st_size}
        all_reports = destination / 'all-generated-reports'
        all_reports.mkdir()
        for source in reports:
            target = all_reports / source.name
            shutil.copyfile(source, target)
            copied[f'all-generated-reports/{source.name}'] = {'sha256': sha(target),
                                                                'bytes': target.stat().st_size}
        kv = context['KeyValuePairs']
        error_count = int(kv['ValidationTotalErrorCount'])
        warning_count = int(kv['ValidationTotalWarningCount'])
        assert len(errors) == error_count + warning_count
        counts = Counter((row['RuleName'], row['Severity']) for row in errors)
        rows.append({
            'name': name, 'artifact_sha256': item['artifact_sha256'],
            'original_filename': item['original_filename'], 'fis_filename': item['fis_filename'],
            'revision_ids': item['revision_ids'], 'errors': error_count, 'warnings': warning_count,
            'findings': [{'rule_id': rule, 'severity': severity, 'count': count}
                         for (rule, severity), count in sorted(counts.items())],
            'evidence_dir': destination.relative_to(ROOT / 'docs').as_posix(),
            'reports': copied,
        })
        print(f'{name}: {error_count} errors, {warning_count} warnings, {_short(counts)}', flush=True)
    old['application_artifacts'] = rows
    (EVIDENCE / 'summary.json').write_text(json.dumps(old, indent=2) + '\n')


def _short(counts):
    return ', '.join(f'{rule}={count}' for (rule, _), count in sorted(counts.items()))


if __name__ == '__main__':
    main()
