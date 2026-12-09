import time
from .bootstrap import assemble

def run():
    library=assemble()
    library.safe_recategorize()
    while True:
        if not library.work_once():
            time.sleep(0.8)

if __name__=='__main__':
    run()

