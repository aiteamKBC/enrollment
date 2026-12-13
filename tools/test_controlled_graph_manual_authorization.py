from copy import deepcopy
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import unittest
from controlled_graph_guard import Guard,OfflineWire,SafetyViolation

class ManualApprovalTests(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory());self.guard=Guard(Path(folder)/'ledger.json',wire=OfflineWire())
        d=self.guard.snapshot();d.update(createAttempts=7,cleanup=True,activeRetry={
            'uuid':str(uuid4()),'startingAttempts':4,'additionalLimit':3,'cumulativeLimit':7,
            'approvalRef':'previous approval','acceptedPriorUncertainty':True})
        d['operations']={str(uuid4()):{'kind':'MCM','creationState':'uncertain' if i<2 else 'absent','attempted':True} for i in range(7)}
        ids=list(d['operations']);d['events']={str(uuid4()):{'operation':ids[i+2],'deleted':True} for i in range(5)}
        d['invitationEvents']={'MCM':next(iter(d['events']))};self.guard._save(d);self.before=deepcopy(d)
    def test_history_budgets_and_one_each(self):
        retry=self.guard.authorize_manual_acceptance('explicit two event approval')
        now=datetime.now(timezone.utc)+timedelta(days=3)
        ids=[self.guard.register(str(uuid4()),kind,now.isoformat(),(now+timedelta(minutes=50)).isoformat()) for kind in ('MCM','PR')]
        d=self.guard.snapshot();self.assertEqual(d['operations']|self.before['operations'],d['operations'])
        self.assertEqual(d['invitationEvents'],self.before['invitationEvents']);self.assertEqual(d['createAttempts'],7)
        self.guard._reserve(d,[{'action':'create','operation':v} for v in ids]);self.assertEqual(d['createAttempts'],9)
        with self.assertRaises(SafetyViolation):self.guard._reserve(d,[{'action':'create','operation':ids[0]}])
        with self.assertRaises(SafetyViolation):self.guard.register(str(uuid4()),'MCM',now.isoformat(),(now+timedelta(minutes=50)).isoformat())
        with self.assertRaises(SafetyViolation):self.guard.authorize_manual_acceptance('cannot repeat')
    def test_unclean_previous_event_blocks_new_approval(self):
        d=self.guard.snapshot();next(iter(d['events'].values()))['deleted']=False;self.guard._save(d)
        with self.assertRaises(SafetyViolation):self.guard.authorize_manual_acceptance('approval')
        self.assertEqual(self.guard.snapshot()['createAttempts'],7)
    def test_invitation_history_preserved_and_old_operation_blocked(self):
        retry=self.guard.authorize_manual_acceptance('approval');now=datetime.now(timezone.utc)+timedelta(days=3)
        op=self.guard.register(str(uuid4()),'MCM',now.isoformat(),(now+timedelta(minutes=50)).isoformat());d=self.guard.snapshot()
        d['events']['new']={'operation':op};self.guard._reserve(d,[{'action':'invite','operation':op,'event':'new'}])
        self.assertEqual(d['invitationEvents'],self.before['invitationEvents']);self.assertEqual(d['activeRetry']['invitationEvents'],{'MCM':'new'})
        with self.assertRaises(SafetyViolation):self.guard._reserve(d,[{'action':'invite','operation':op,'event':'different'}])
        old=next(iter(self.before['operations']))
        with self.assertRaises(SafetyViolation):self.guard._reserve(d,[{'action':'invite','operation':old,'event':'old'}])
class CorrectedETagApprovalTests(unittest.TestCase):
    def setUp(self):
        ManualApprovalTests.setUp(self)
        retry=self.guard.authorize_manual_acceptance('previous explicit approval')
        now=datetime.now(timezone.utc)+timedelta(days=3)
        ids=[self.guard.register(str(uuid4()),kind,now.isoformat(),(now+timedelta(minutes=50)).isoformat()) for kind in ('MCM','PR')]
        d=self.guard.snapshot();d['createAttempts']=9;d['cleanup']=True
        for op in ids:
            d['operations'][op]['creationState']='absent'
            d['events'][str(uuid4())]={'operation':op,'deleted':True}
        self.guard._save(d);self.before=deepcopy(d)
    def test_eleven_cumulative_two_additional_and_one_each_preserve_history(self):
        self.guard.authorize_corrected_etag_acceptance('explicit eleven cumulative approval')
        d=self.guard.snapshot()
        self.assertEqual(d['createAttempts'],9);self.assertEqual(d['operations'],self.before['operations'])
        self.assertEqual(d['invitationEvents'],self.before['invitationEvents'])
        self.assertEqual(d['retryHistory'][-1],self.before['activeRetry'])
        now=datetime.now(timezone.utc)+timedelta(days=4)
        ids=[self.guard.register(str(uuid4()),kind,now.isoformat(),(now+timedelta(minutes=50)).isoformat()) for kind in ('MCM','PR')]
        d=self.guard.snapshot();self.guard._reserve(d,[{'action':'create','operation':op} for op in ids])
        self.assertEqual(d['createAttempts'],11)
        with self.assertRaises(SafetyViolation):self.guard._reserve(d,[{'action':'create','operation':ids[0]}])
        with self.assertRaises(SafetyViolation):self.guard.register(str(uuid4()),'MCM',now.isoformat(),(now+timedelta(minutes=50)).isoformat())
        with self.assertRaises(SafetyViolation):self.guard.authorize_corrected_etag_acceptance('cannot repeat')
    def test_cleanup_and_historical_invitation_scope_remain_strict(self):
        d=self.guard.snapshot();eid=next(iter(d['events']));d['events'][eid]['deleted']=False;self.guard._save(d)
        with self.assertRaises(SafetyViolation):self.guard.authorize_corrected_etag_acceptance('approval')
        d['events'][eid]['deleted']=True;self.guard._save(d)
        self.guard.authorize_corrected_etag_acceptance('approval');d=self.guard.snapshot()
        old=next(iter(self.before['operations']))
        with self.assertRaises(SafetyViolation):self.guard._reserve(d,[{'action':'invite','operation':old,'event':'old'}])
        self.assertEqual(self.guard.snapshot()['createAttempts'],9)

if __name__=='__main__':unittest.main(verbosity=2)
