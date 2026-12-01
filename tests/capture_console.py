"""Capture dans la console : le pilote simulé émet des repères sans ouvrir les périphériques."""
import io
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from oris_local import pont_gestes as pont

def test():
    proc=Mock()
    proc.stdin=io.BytesIO()
    proc.poll.return_value=None
    stop=threading.Event()
    def produire():
        while not stop.wait(.04):
            if proc.stdin.getvalue():
                points=[(i*.01,.2,.1) for i in range(21)]
                with pont._condition:
                    pont._frames.append((time.monotonic(),points,[.2,.3]))
                    pont._condition.notify_all()
    with patch.object(pont,"_proc",proc):
        thread=threading.Thread(target=produire)
        thread.start()
        try:
            prise=pont.repetition()
            assert len(prise)==8 and all(len(row)==62 for row in prise)
            assert proc.stdin.getvalue()==b"capture\n"
        finally:
            stop.set()
            thread.join()
if __name__=="__main__":
    test()
    print("Capture console OK")
