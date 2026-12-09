"""Resolve a saved citation against current passages without altering its evidence."""

def resolve_citation(ref, document, passages, histories):
    unavailable={'status':'unavailable'}
    if not document or document.get('deleted') or document.get('version')!=ref.get('version'):
        return unavailable
    quote=ref.get('quote')
    if not isinstance(quote,str) or not quote or type(ref.get('seq')) is not int:
        return unavailable
    def result(status,row):
        return {'status':status,'seq':row['seq'],'locator':row['locator'],
                'text':row['text'],'revision':document.get('rev')}
    exact=[p for p in passages if p.get('text')==quote]
    for p in exact:
        if p.get('seq')==ref['seq'] and p.get('locator')==ref.get('locator'):
            return result('unchanged',p)
    if len(exact)==1:
        return result('moved',exact[0])
    if exact:
        return unavailable
    origins=set()
    for snapshot in histories:
        for p in snapshot:
            if p.get('seq')==ref['seq'] and p.get('locator')==ref.get('locator') and p.get('text')==quote:
                origins.add(p.get('original_text') if p.get('original_text') is not None else p['text'])
    if len(origins)!=1:
        return unavailable
    origin=next(iter(origins))
    matches=[p for p in passages if (p.get('original_text') if p.get('original_text') is not None else p.get('text'))==origin]
    if len(matches)!=1:
        return unavailable
    return result('changed',matches[0])
