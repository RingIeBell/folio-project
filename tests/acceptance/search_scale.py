"""Opt-in local search benchmark. All generated rows live in PostgreSQL temporary tables."""
import json
import os
import time
import sqlalchemy as sa
from sqlalchemy.pool import StaticPool

from folio.adapters import Catalog
from folio.application import Library
from folio.embedding import LocalEncoder


def benchmark():
    engine=sa.create_engine(os.environ['FOLIO_DATABASE_URL'],poolclass=StaticPool)
    catalog=Catalog(os.environ['FOLIO_DATABASE_URL'])
    catalog.close()
    catalog.engine=engine
    encoder=LocalEncoder(os.environ['FOLIO_MODEL'])
    library=Library(None,catalog,None,encoder)
    try:
        with engine.begin() as conn:
            for name in ('documents','passages','source_names','embeddings'):
                conn.exec_driver_sql(f'CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING DEFAULTS)')
            conn.exec_driver_sql("""INSERT INTO pg_temp.documents(id,version,name,deleted,created,rev,size)
                SELECT md5(i::text),md5(i::text),'강의 '||i,false,'2026-11-30',0,100 FROM generate_series(1,10000) AS i""")
            conn.exec_driver_sql('CREATE UNIQUE INDEX ON pg_temp.documents(id)')
            conn.exec_driver_sql("""INSERT INTO pg_temp.passages(doc_id,seq,locator,text,focus)
                SELECT md5(i::text),j,j||'쪽','합성 연습 문제 주제'||(mod(i,100))||' 본문 '||j,'강의'
                FROM generate_series(1,10000) i CROSS JOIN generate_series(0,9) j""")
            conn.exec_driver_sql('CREATE UNIQUE INDEX ON pg_temp.passages(doc_id,seq)')
            conn.exec_driver_sql('CREATE TEMP TABLE prototypes (n integer, v vector(384))')
            vectors=encoder.encode(['합성 연습 문제 주제'+str(i) for i in range(100)])
            conn.execute(sa.text('INSERT INTO prototypes VALUES (:n,CAST(:v AS vector))'),
                         [{'n':i,'v':json.dumps(v)} for i,v in enumerate(vectors)])
            conn.exec_driver_sql("""INSERT INTO pg_temp.embeddings SELECT md5(i::text),j,v FROM
                generate_series(1,10000) i CROSS JOIN generate_series(0,9) j JOIN prototypes ON true
                WHERE n=mod(i,100)""")
            conn.exec_driver_sql('SET LOCAL max_parallel_maintenance_workers=0')
            conn.exec_driver_sql('CREATE INDEX ON pg_temp.embeddings USING hnsw (embedding vector_cosine_ops)')
            for name in ('documents','passages','embeddings'):
                conn.exec_driver_sql('ANALYZE pg_temp.'+name)
        library.search('주제42')
        samples=[]
        for i in range(100):
            start=time.perf_counter()
            assert library.search('주제'+str(i))
            samples.append(time.perf_counter()-start)
        print('10k documents / 100k passages / 100 repeated vector prototypes; service search p95 seconds',
              round(sorted(samples)[94],3))
    finally:
        engine.dispose()


if __name__=='__main__':benchmark()
