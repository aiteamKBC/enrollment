"""Create FIS-only corrected synthetic copies; never change the original fixtures."""
import hashlib
import json
from pathlib import Path

from lxml import etree

repo = Path(__file__).resolve().parents[2]
source = repo / 'docs' / 'ilr-phase8a-fixtures'
target = repo / 'docs' / 'ilr-phase8a-fis-corrected'
target.mkdir(exist_ok=True)
ns = {'i': 'ILR/2026-27'}
q = lambda name: f"{{ILR/2026-27}}{name}"
manifest = {'purpose': 'Synthetic FIS retests only; original 11 inputs remain unchanged', 'inputs': []}
for original, serial in [('positive-individual.xml', '01'), ('positive-batch.xml', '02'),
                         ('negative-duplicate-uln.xml', '03'), ('scenario-restart.xml', '04'),
                         ('scenario-transfer.xml', '05')]:
    root = etree.fromstring((source / original).read_bytes())
    for learner in root.xpath('/i:Message/i:Learner', namespaces=ns):
        address = etree.Element(q('AddLine1'))
        address.text = '1 Synthetic Street'
        email = learner.find(q('Email'))
        learner.insert(learner.index(email) if email is not None else len(learner), address)
        employment = learner.find(q('LearnerEmploymentStatus'))
        employment.find(q('DateEmpStatApp')).text = '2026-09-09'
        for kind, code in [('EII', '8'), ('LOE', '1')]:
            node = etree.SubElement(employment, q('EmploymentStatusMonitoring'))
            etree.SubElement(node, q('ESMType')).text = kind
            etree.SubElement(node, q('ESMCode')).text = code
        for delivery in learner.findall(q('LearningDelivery')):
            if delivery.findtext(q('AimType')) != '1':
                continue
            if any(row.findtext(q('AFinCode')) in {'2', '4'}
                   for row in delivery.findall(q('AppFinRecord'))):
                epa = etree.Element(q('EPAOrgID'))
                epa.text = 'EPA0001'
                completion = delivery.find(q('CompStatus'))
                delivery.insert(delivery.index(completion), epa)
        if original.startswith('scenario-'):
            for delivery in learner.findall(q('LearningDelivery')):
                status = delivery.findtext(q('CompStatus'))
                if status not in {'3', '6'}:
                    continue
                actual_end = delivery.findtext(q('LearnActEndDate'))
                if not actual_end:
                    raise RuntimeError('Ended synthetic scenario aim lacks actual end date')
                if status == '3':
                    reason = etree.Element(q('WithdrawReason'))
                    reason.text = '40'
                    after = delivery.find(q('LearnActEndDate'))
                    delivery.insert(delivery.index(after) + 1, reason)
                    if delivery.findtext(q('AimType')) == '1':
                        hours = etree.Element(q('HRSRecord'))
                        etree.SubElement(hours, q('HRSType')).text = 'HRS'
                        etree.SubElement(hours, q('HRSCode')).text = '3'
                        etree.SubElement(hours, q('HRSAmount')).text = '50'
                        before = delivery.find(q('AppFinRecord'))
                        delivery.insert(delivery.index(before), hours)
                outcome = etree.Element(q('Outcome'))
                outcome.text = '3'
                after = delivery.find(q('WithdrawReason'))
                if after is None:
                    after = delivery.find(q('LearnActEndDate'))
                delivery.insert(delivery.index(after) + 1, outcome)
                for fam in delivery.findall(q('LearningDeliveryFAM')):
                    if fam.findtext(q('LearnDelFAMType')) == 'ACT':
                        etree.SubElement(fam, q('LearnDelFAMDateTo')).text = actual_end
    payload = etree.tostring(root, encoding='UTF-8', xml_declaration=True, pretty_print=True)
    name = f'ILR-42897208-2627-20261212-161708-{serial}.XML'
    (target / name).write_bytes(payload)
    manifest['inputs'].append({'file': name, 'source_fixture': original,
                               'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload)})
(target / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
