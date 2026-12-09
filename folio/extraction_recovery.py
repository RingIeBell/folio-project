"""Plan conservative, deterministic fixes from a separately extracted original."""

def recovery_plan(previous, extracted, corrections, is_corrupt):
    if len(previous)!=len(extracted):return []
    if any(row['seq']!=i or row['locator']!=new.locator for i,(row,new) in enumerate(zip(previous,extracted))):return []
    result=[];seen={}
    for row,new in zip(previous,extracted):
        locator=row['locator'];ordinal=seen.get(locator,0);seen[locator]=ordinal+1
        corrected=(locator,ordinal) in corrections
        original=row['original_text'] if row['original_text'] is not None else row['text']
        if corrected and row['text']!=original:continue
        if not is_corrupt(row['text']) or not new.text.strip() or is_corrupt(new.text):continue
        result.append(dict(seq=row['seq'],locator=locator,ordinal=ordinal,expected_text=row['text'],
                           expected_original=row['original_text'],text=new.text,noop_correction=corrected))
    return result
