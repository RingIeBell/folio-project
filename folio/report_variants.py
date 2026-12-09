"""Pure operations for retaining independently edited report versions."""

FIELDS=('title','text','ids','instructionIds','purpose','instruction_text','citations','request_id','report_format','edited','highlights','figures')


def snapshot(document):
    return {key:document[key] for key in FIELDS if key in document}


def ensure(document,make_id):
    doc=dict(document)
    doc['variants']=[dict(item) for item in doc.get('variants',[])]
    if not doc.get('active_variant'):
        key=make_id()
        doc['variants'].append(dict(id=key,format=doc.get('report_format') or 'original',
                                    reviewed=True,content=snapshot(doc)))
        doc['active_variant']=key
    candidate=doc.get('candidate')
    if candidate and not candidate.get('variant_id') and candidate.get('request_id'):
        key=candidate['request_id']
        if not any(item['id']==key for item in doc['variants']):
            content={k:v for k,v in candidate.items() if k not in ('base','variant_id')}
            content['edited']=False
            doc['variants'].append(dict(id=key,format=candidate.get('report_format') or 'original',
                                        reviewed=False,content=content))
        doc['candidate']=dict(candidate,variant_id=key)
    return doc


def save_active(document):
    doc=dict(document)
    doc['variants']=[dict(item,content=snapshot(doc)) if item['id']==doc['active_variant'] else item
                     for item in doc['variants']]
    return doc


def select(document,key):
    doc=save_active(document)
    variant=next((item for item in doc['variants'] if item['id']==key),None)
    if variant is None:raise KeyError(key)
    for field in FIELDS:doc.pop(field,None)
    doc.update(variant['content'])
    doc['active_variant']=key
    doc['variants']=[dict(item,reviewed=True) if item['id']==key else item for item in doc['variants']]
    return doc
