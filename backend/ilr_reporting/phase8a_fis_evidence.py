"""Collect offline FIS 2627.3 synthetic results without touching any database."""
import csv
import hashlib
import json
import re
import shutil
from collections import Counter
from pathlib import Path
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / 'docs'
RESULTS = ROOT / 'private' / 'phase8a-fis-results'
ARCHIVE = ROOT / 'private' / 'phase8a-fis-runtime' / 'ReferenceData' / 'FISReferenceData.8.zip'
DEST = DOCS / 'ilr-phase8a-fis-evidence'


def key(value):
    return re.sub(r'[^a-z0-9]', '', value.casefold())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    original_manifest = json.loads((DOCS / 'ilr-phase8a-fixtures' / 'manifest.json').read_text())
    corrected_manifest = json.loads((DOCS / 'ilr-phase8a-fis-corrected' / 'manifest.json').read_text())
    with (DOCS / 'ilr-reference/2026-27/validation-rules-v5.csv').open(newline='', encoding='utf-8-sig') as handle:
        official = {key(row['Name']): row for row in csv.DictReader(handle)}
    with ZipFile(ARCHIVE) as archive:
        metadata = json.loads(archive.read('MetaData.json'))
    available = {key(row['RuleName']) for row in metadata['ValidationRules']}
    fis_messages = {key(row['RuleName']): row['Message'] for row in metadata['ValidationErrors']}
    DEST.mkdir(exist_ok=True)
    summary = {
        'fis_release': '2627.3', 'wpf_file_version': '2627.3.13',
        'cli_reported_version': '0.0.0.0', 'reference_archive_sha256': digest(ARCHIVE),
        'reference_generated_utc': metadata['DateGenerated'],
        'reference_schema_version': metadata['SchemaVersion'],
        'reference_data_versions': metadata['ReferenceDataVersions'],
        'fis_available_rule_count': len(metadata['ValidationRules']),
        'fis_available_rule_ids': sorted({official[k]['Name'] if k in official else k for k in available}),
        'inputs': [],
    }
    groups = [
        ('original', DOCS / 'ilr-phase8a-fixtures', original_manifest['inputs']),
        ('corrected', DOCS / 'ilr-phase8a-fis-corrected', corrected_manifest['inputs']),
    ]
    for group, source_dir, inputs in groups:
        for item in inputs:
            input_path = source_dir / item['file']
            if digest(input_path) != item['sha256'] or input_path.stat().st_size != item['bytes']:
                raise RuntimeError(f'Input manifest mismatch: {input_path}')
            name = Path(item['file']).stem
            run = (RESULTS / name / 'rerun' if group == 'original' and name == 'positive-individual'
                   else RESULTS / name if group == 'original' else RESULTS / f'corrected-{name}')
            sandbox = run / 'Sandbox'
            if not sandbox.exists():
                if group == 'corrected':
                    continue
                raise RuntimeError(f'Missing FIS run: {run}')
            context = json.loads((sandbox / 'DesktopContext.json').read_text())
            violations = json.loads((sandbox / 'ValidationErrors.json').read_text())
            counts = Counter(row['RuleName'] for row in violations)
            generated_report_dir = run / name
            report = next(generated_report_dir.glob('Rule Violation Report *.csv'), None)
            report_summary = next(generated_report_dir.glob('Rule Violation Summary Report *.xlsx'), None)
            if report is None or report_summary is None:
                raise RuntimeError(f'Missing official validation report: {run}')
            evidence_dir = DEST / (f'{group}-{name}')
            evidence_dir.mkdir(exist_ok=True)
            outputs = {}
            for source, target_name in [
                (report, 'rule-violations.csv'), (report_summary, 'rule-violation-summary.xlsx'),
                (sandbox / 'ValidationErrors.json', 'validation-errors.json'),
                (sandbox / 'DesktopContext.json', 'desktop-context.json'),
                (run / 'cli-output.txt', 'cli-output.txt'),
                (run / 'fis-log.csv', 'fis-log.csv'),
            ]:
                if not source.exists():
                    if target_name == 'cli-output.txt' and group == 'original' and name == 'positive-individual':
                        continue
                    raise RuntimeError(f'Missing FIS evidence file: {source}')
                target = evidence_dir / target_name
                shutil.copyfile(source, target)
                outputs[target_name] = {'sha256': digest(target), 'bytes': target.stat().st_size}
            all_reports = evidence_dir / 'all-generated-reports'
            if all_reports.exists():
                if (all_reports.resolve().parent != evidence_dir.resolve()
                        or not all_reports.resolve().is_relative_to(DEST.resolve())):
                    raise RuntimeError(f'Unsafe generated-report cleanup path: {all_reports}')
                shutil.rmtree(all_reports)
            all_reports.mkdir(exist_ok=True)
            for source in sorted(report.parent.iterdir()):
                if not source.is_file():
                    continue
                target = all_reports / source.name
                shutil.copyfile(source, target)
                outputs[f'all-generated-reports/{source.name}'] = {
                    'sha256': digest(target), 'bytes': target.stat().st_size}
            details = []
            for raw_id, count in sorted(counts.items()):
                normalized = key(raw_id)
                details.append({
                    'fis_rule_id': raw_id,
                    'official_rule_id': official[normalized]['Name'] if normalized in official else None,
                    'count': count,
                    'severity': next(row['Severity'] for row in violations if row['RuleName'] == raw_id),
                    'description': fis_messages.get(normalized) or
                                   (official[normalized]['ErrorMessage'].strip() if normalized in official else ''),
                })
            kv = context['KeyValuePairs']
            if sum(counts.values()) != int(kv['ValidationTotalErrorCount']) + int(kv['ValidationTotalWarningCount']):
                raise RuntimeError(f'FIS count mismatch: {name}')
            summary['inputs'].append({
                'group': group, 'input': item['file'], 'source_fixture': item.get('source_fixture'),
                'input_sha256': item['sha256'], 'input_bytes': item['bytes'],
                'errors': int(kv['ValidationTotalErrorCount']),
                'warnings': int(kv['ValidationTotalWarningCount']),
                'findings': details, 'evidence_dir': evidence_dir.relative_to(DOCS).as_posix(),
                'reports': outputs,
            })
    (DEST / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(f"{len(summary['inputs'])} FIS runs collected; {len(available)} available FIS rule IDs")


if __name__ == '__main__':
    main()
