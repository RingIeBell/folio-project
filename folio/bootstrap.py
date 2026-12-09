from pathlib import Path
import os
from .application import Library
from .request_storage import RequestStore
from .report_requests import ReportRequests
from .lease_heartbeat import maintain_report_lease
from .adapters import BlobStore, Catalog
from .extract import extract, pdf_extent

def assemble_subscription(auth_path,public_port,gateway=None,visual_factory=None):
    import time
    from .chatgpt import ChatGPT
    from .subscription_access import SubscriptionAccess
    plan=gateway if gateway is not None else ChatGPT(auth_path,public_port=public_port,visual_factory=visual_factory)
    return plan,SubscriptionAccess(plan.subscription_session,plan.verified_cost_terms,time.time)


def assemble_report_worker():
    catalog=Catalog(os.environ['FOLIO_DATABASE_URL'],all_materials_ai=os.environ.get('FOLIO_ALL_MATERIALS_AI')=='1')
    catalog.initialize()
    from .visual_source import visual_reader
    from functools import partial
    gateway,access=assemble_subscription(os.environ['FOLIO_AUTH'],os.environ.get('FOLIO_PUBLIC_PORT','8765'),
                                         visual_factory=partial(visual_reader,os.environ.get('FOLIO_DATA','/data')))
    return ReportRequests(RequestStore(catalog.engine),maintain_report_lease),gateway,access


def assemble(root=None,url=None,original_summary=None):
    root=Path(root or os.environ.get('FOLIO_DATA','.folio/data')).resolve()
    root.mkdir(parents=True,exist_ok=True)
    url=url or os.environ.get('FOLIO_DATABASE_URL') or 'sqlite:///'+(root/'archive.db').as_posix()
    if original_summary is None:
        original_summary=os.environ.get('FOLIO_ORIGINAL_SUMMARY')=='1'
    catalog=Catalog(url,all_materials_ai=os.environ.get('FOLIO_ALL_MATERIALS_AI')=='1',original_summary=original_summary)
    catalog.initialize()
    encoder=None
    if catalog.postgres and os.environ.get('FOLIO_MODEL'):
        from .embedding import LocalEncoder
        encoder=LocalEncoder(os.environ['FOLIO_MODEL'])
    max_bytes=int(os.environ.get('FOLIO_UPLOAD_LIMIT_BYTES',128*1024*1024))
    requests=ReportRequests(RequestStore(catalog.engine),maintain_report_lease)
    return Library(BlobStore(root/'originals',max_bytes=max_bytes),catalog,extract,encoder,requests,pdf_extent=pdf_extent)

