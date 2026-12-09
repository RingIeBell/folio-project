import time
from .bootstrap import assemble_report_worker


def run():
    requests, gateway, access = assemble_report_worker()
    while True:
        if not requests.work_once(gateway, access):
            time.sleep(1)


if __name__ == '__main__':
    run()
