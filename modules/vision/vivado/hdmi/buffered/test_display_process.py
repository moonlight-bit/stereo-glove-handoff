import unittest
from collections import deque
from types import SimpleNamespace
from display_process import AsyncDisplay

class Connection:
    def __init__(self):self.replies=deque();self.sent=[]
    def poll(self):return bool(self.replies)
    def recv(self):return self.replies.popleft()
    def send(self,job):
        self.sent.append(job)
        if job is None:self.replies.append(dict(stopped=True,maxrss_kib=1234))
    def close(self):pass

class TestOwnership(unittest.TestCase):
    def test_clean_shutdown_collects_worker_memory(self):
        worker=AsyncDisplay.__new__(AsyncDisplay);worker.closed=False;worker.reserved=set();worker.connection=Connection()
        worker.process=SimpleNamespace(join=lambda timeout:None,is_alive=lambda:False,exitcode=0)
        worker.close();self.assertEqual(worker.worker_maxrss_kib,1234);self.assertTrue(worker.closed)
        worker.close();self.assertEqual(worker.connection.sent,[None])
    def test_source_is_held_until_worker_completion_and_queue_is_bounded(self):
        token=dict(base=0x1e000000,frame_id=13)
        worker=AsyncDisplay.__new__(AsyncDisplay)
        worker.hardware=SimpleNamespace(token=token);worker.reserved=set();worker.records=[]
        worker.updated=worker.skipped=0;worker.closed=False
        worker.process=SimpleNamespace(is_alive=lambda:True);worker.connection=Connection()
        self.assertTrue(worker.submit(token,{})['queued'])
        self.assertEqual(worker.held_slots,{token['base']})
        self.assertFalse(worker.submit(token,{})['queued'])
        self.assertEqual(len(worker.connection.sent),1)
        slots=(0x1e000000,0x1e200000,0x1e600000)
        current=0x1e200000
        self.assertEqual(next(b for b in slots if b!=current and b not in worker.held_slots),0x1e600000)
        worker.connection.replies.append(dict(base=token['base'],result=dict(updated=True)))
        self.assertEqual(worker.held_slots,set());self.assertEqual(worker.updated,1)
        with self.assertRaises(RuntimeError):worker.submit(dict(base=0,frame_id=13),{})
    def test_worker_error_preserves_source_reservation(self):
        worker=AsyncDisplay.__new__(AsyncDisplay);worker.reserved={0x1e000000};worker.connection=Connection()
        worker.connection.replies.append(dict(error='copy failed'))
        with self.assertRaises(RuntimeError):worker.poll()
        self.assertEqual(worker.reserved,{0x1e000000})

if __name__=='__main__':unittest.main()
