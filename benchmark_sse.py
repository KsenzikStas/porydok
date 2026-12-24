"""Compare bytes over the real local SSE stream, using only synthetic tasks."""
import argparse
import concurrent.futures
import json
import os
import tempfile
import threading
import time
from urllib.request import Request, urlopen

import server
import widget_client
from benchmark_local import seed_tasks
from test_sse_delta import read_event
from test_server import _api


def run_case(count):
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, 'benchmark.db')
        httpd, _, _ = server.create_server('127.0.0.1',0,db,None,'fixture-benchmark')
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            token, user = httpd.store.authenticate('admin','fixture-benchmark')
            seed_tasks(db,user,count)
            base = 'http://127.0.0.1:%s' % httpd.server_address[1]
            headers = {'Authorization': 'Bearer ' + token}
            with urlopen(Request(base + '/api/events?delta=1',headers=headers),timeout=15) as new, \
                 urlopen(Request(base + '/api/events',headers=headers),timeout=15) as old:
                before, initial_bytes = read_event(new)
                legacy_before, _ = read_event(old)
                assert before['tasks'] == legacy_before['tasks']
                tid = before['tasks'][0]['id']
                start=time.perf_counter()
                def wait_event(response):
                    event, size = read_event(response)
                    return event,size,round((time.perf_counter()-start)*1000,1)
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    n = pool.submit(wait_event,new)
                    o = pool.submit(wait_event,old)
                    code, _ = _api(base,'PATCH','/api/tasks/'+tid,token,{'title':'Synthetic update'})
                    assert code == 200
                    delta, delta_bytes, delta_ms = n.result()
                    full, full_bytes, full_ms = o.result()
                assert widget_client.reconstruct_sse_tasks(before['tasks'],delta)==full['tasks']
                return {'tasks':count,'initial_bytes':initial_bytes,'legacy_update_bytes':full_bytes,
                        'delta_update_bytes':delta_bytes,'reduction_percent':round((1-delta_bytes/full_bytes)*100,2),
                        'legacy_event_ms':full_ms,'delta_event_ms':delta_ms}
        finally:
            httpd.shutdown(); httpd.server_close()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tasks', nargs='+', type=int, default=[1000,5000])
    args=parser.parse_args()
    if any(n<4 or n>10000 for n in args.tasks): parser.error('tasks must be 4..10000')
    for count in args.tasks:
        print(json.dumps(run_case(count)),flush=True)
