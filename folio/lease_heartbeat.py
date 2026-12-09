from contextlib import contextmanager
import logging
from threading import Event, Thread


@contextmanager
def maintain_report_lease(renew, interval=20):
    stopped = Event()

    def heartbeat():
        while not stopped.wait(interval):
            try:
                if not renew():
                    return
            except Exception:
                # A temporary DB outage can recover within the lease. An expired lease cannot be renewed.
                logging.getLogger(__name__).warning('정리 워커의 소유 기한을 갱신하지 못했습니다.')

    thread = Thread(target=heartbeat, name='folio-report-heartbeat', daemon=True)
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join()
