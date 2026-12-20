"""One display worker; retain each source slot until its copy completes."""
import multiprocessing as mp
import time


def _worker(connection, registers, copy_mode):
    import mmap,os
    from types import SimpleNamespace
    from display_double_buffer import DoubleBufferedDisplay
    fd=None
    try:
        fd=os.open('/dev/mem',os.O_RDWR|os.O_SYNC)
        with mmap.mmap(fd,0x1000000,flags=mmap.MAP_SHARED,prot=mmap.PROT_READ|mmap.PROT_WRITE,offset=0x1e000000) as mem:
            hw=SimpleNamespace(mem=mem,token=None)
            display=DoubleBufferedDisplay(hw,registers,copy_mode=copy_mode)
            display.attach_existing()
            connection.send(dict(ready=True))
            while True:
                job=connection.recv()
                if job is None:break
                token,result=job
                if token['base'] not in (0x1e000000,0x1e200000,0x1e600000):
                    raise ValueError('Unreserved source slot')
                hw.token=token
                reply=display.update(token,result)
                connection.send(dict(base=token['base'],result=reply))
                hw.token=None
            import resource
            connection.send(dict(stopped=True,maxrss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
    except BaseException as error:
        connection.send(dict(error=repr(error)))
        raise
    finally:
        if fd is not None:os.close(fd)
        connection.close()


class AsyncDisplay:
    def __init__(self,hardware,registers,copy_mode):
        self.hardware=hardware;self.reserved=set();self.records=[]
        self.updated=0;self.skipped=0;self.closed=False;self.worker_maxrss_kib=0
        context=mp.get_context('spawn')
        self.connection,child=context.Pipe()
        self.process=context.Process(target=_worker,args=(child,registers,copy_mode),daemon=True)
        self.process.start();child.close()
        if not self.connection.poll(15):
            self.process.terminate();self.process.join(5)
            raise RuntimeError('Display worker startup timeout')
        ready=self.connection.recv()
        if not ready.get('ready'):raise RuntimeError('Display worker: '+str(ready))

    def poll(self):
        while self.connection.poll():
            reply=self.connection.recv()
            if 'error' in reply:raise RuntimeError('Display worker: '+reply['error'])
            self.reserved.remove(reply['base'])
            result=reply['result'];self.records.append(result)
            if len(self.records)>600:self.records.pop(0)
            self.updated+=int(result['updated']);self.skipped+=int(not result['updated'])
        if not self.process.is_alive():raise RuntimeError('Display worker exited')

    @property
    def held_slots(self):
        self.poll();return set(self.reserved)

    def submit(self,token,result):
        if self.closed or token!=self.hardware.token or token['base'] not in (0x1e000000,0x1e200000,0x1e600000):
            raise RuntimeError('Display submission requires active capture lease')
        self.poll()
        if self.reserved:
            self.skipped+=1;return dict(queued=False,reason='display copy pending')
        self.reserved.add(token['base'])
        self.connection.send((dict(token),result))
        return dict(queued=True,source_frame_id=token['frame_id'])

    def close(self):
        if self.closed:return
        deadline=time.monotonic()+10
        while self.reserved:
            self.poll()
            if time.monotonic()>deadline:raise RuntimeError('Display copy drain timed out; preserve reserved source')
            time.sleep(.001)
        self.connection.send(None);self.process.join(5)
        if self.process.is_alive() or self.process.exitcode!=0:raise RuntimeError('Display worker failed to stop')
        stopped=self.connection.recv()
        if not stopped.get('stopped'):raise RuntimeError('Display worker shutdown: '+str(stopped))
        self.worker_maxrss_kib=stopped['maxrss_kib']
        self.connection.close();self.closed=True
