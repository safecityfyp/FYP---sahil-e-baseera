"""Normalize checked links without registering new human verdicts."""
from collections import defaultdict
from common import *

POS = {'accepted_positive','known_same','verified_same'}
NEG = {'accepted_negative','known_different','verified_different','different_vehicle'}


def endpoint(row, prefix):
    data = row.get(prefix+'_key') or row.get(prefix)
    if data:
        return key(data)
    return key([row[prefix+'_camera'],row[prefix+'_clip'],row[prefix+'_track']])


def load_links():
    all_cases = read(COHORT)['cases']
    edges, negatives, source_files, items = [], [], [COHORT, DEMO], []
    published = {}
    for case in all_cases:
        q = key(case['query'])
        members = {q,*map(key,case['known'])}
        published[case['id']] = (case, members)
        edges.extend((q,b,COHORT,case['id'],'cohort_verified') for b in members-{q})
        negatives.extend((q,key(b),COHORT,case['id'],'cohort_different') for b in case['different'])
    for ledger in sorted((P/'Handoff').rglob('Reviewed_identity_links.json')):
        payload = read(ledger)
        manifest_file = ledger.parent/'Review_manifest.json'
        manifest = read(manifest_file)
        source_files.extend([ledger,manifest_file])
        queries = {x['id']:(x.get('query') or x, x.get('gallery',[]))
                   for x in manifest.get('cases',[])}
        for group in manifest.get('cohorts',[]):
            for x in group.get('queries',[]):
                queries[x['id']] = (x.get('query') or x,x.get('gallery',group.get('gallery',[])))
        for row in payload.get('judgments',[]):
            a,b = endpoint(row,'query'),endpoint(row,'candidate')
            id_ = row.get('gallery_id') or row.get('pair_id')
            status=row['status']
            item=(a,b,ledger,id_,status)
            items.append(item)
            if status in POS:
                edges.append(item)
            elif status in NEG:
                negatives.append(item)
        for row in payload.get('accepted_positive_links',[]):
            data = (endpoint(row,'query'),endpoint(row,'candidate'),ledger,row['gallery_id'],'accepted_positive')
            edges.append(data)
            items.append(data)
        for row in payload.get('held_pairs',[]):
            items.append((endpoint(row,'query'),endpoint(row,'candidate'),ledger,row['gallery_id'],'held'))
        for row in payload.get('corroborated_cross_case_links',[]):
            data=(key(row['a']),key(row['b']),ledger,row['id'],'corroborated')
            edges.append(data)
            items.append(data)
        for row in payload.get('cross_case_leads',[]):
            items.append((key(row['subject_a']),key(row['subject_b']),ledger,row['from_pair'],'held_unresolved'))
        qrows=payload.get('queries',[])+[q for g in payload.get('cohorts',[]) for q in g['queries']]
        for row in qrows:
            if 'verified_matches' not in row:
                continue
            a0, cards = queries[row['id']]
            a=key(row.get('query') or a0)
            gallery={c['id']:key(c.get('candidate') or c.get('sighting') or c) for c in cards}
            match_ids=set()
            for hit in row['verified_matches']:
                b=key(hit['track']) if isinstance(hit,dict) else gallery[hit]
                ident=hit['id'] if isinstance(hit,dict) else hit
                match_ids.add(ident)
                status = 'held_mixed_query' if row.get('usable_for_reviewed_gallery') is False else 'verified_same'
                item=(a,b,ledger,ident,status)
                items.append(item)
                if status=='verified_same':
                    edges.append(item)
            if row.get('usable_for_reviewed_gallery') is not False:
                for ident in row['retained_gallery_ids']:
                    if ident in gallery and ident not in match_ids:
                        item=(a,gallery[ident],ledger,ident,'verified_different')
                        negatives.append(item)
                        items.append(item)
            for special in ('frame_only_evidence','manual_frame_evidence'):
                if special in row:
                    items.append((a,None,ledger,row['id'],special))
    return published,edges,negatives,items,source_files


def main():
    cohorts,positive,negative,judgments,files=load_links()
    hashes={p:digest(p) for p in files}
    def evidence(item):
        a,b,f,ref,status=item
        return {'ledger_file':str(f),'sha256':hashes[f],'pair_id':ref,'from':a,'to':b,'original_status':status}
    graph=defaultdict(set)
    for a,b,*_ in positive:
        graph[a].add(b)
        graph[b].add(a)
    archive, claimed, conflicts = [],set(),[]
    # Build connected components from previously adjudicated links and hold conflicts.
    for orig in sorted(graph):
        if orig in claimed:
            continue
        cluster={orig}
        stack=[orig]
        while stack:
            add=graph[stack.pop()]-cluster
            stack.extend(add)
            cluster.update(add)
        claimed.update(cluster)
        touching=sorted(k for k,(_,members) in cohorts.items() if cluster&members)
        bad=[x for x in negative if x[0] in cluster and x[1] in cluster]
        sources=[evidence(x) for x in positive if x[0] in cluster and x[1] in cluster]
        groups=[]
        if bad or len(touching)>1:
            conflicts.append({'members':sorted(cluster),'cohort_ids':touching,
                              'positive_evidence':sources,'conflicts':[evidence(x) for x in bad]})
            # Never fold conflicting legacy links into a published benchmark identity.
            groups=[(c,cohorts[c][1],'verified','Preserved published Cohort group; additional component evidence held')
                    for c in touching]
            groups.append(('HELD-'+str(len(conflicts)).zfill(3),cluster,'candidate','Conflicting identity component; inspect evidence'))
        elif touching:
            groups.append((touching[0],cluster,'verified','Previously adjudicated links'))
        else:
            groups.append((f'LEDGER-{len(archive)+1:03d}',cluster,'verified','Previously adjudicated links outside published Cohort'))
        for ident,members,status,note in groups:
            case=cohorts[ident][0] if ident in cohorts else {}
            archive.append({'identity_id':ident,'name':case.get('name',ident),'status':status,
                            'seed':key(case['query']) if case else sorted(members)[0],
                            'members':sorted(members),'excluded_members':[k for k in sorted(members) if k[0] in EXCLUDED],
                            'evidence_refs':[r for r in sources if r['from'] in members and r['to'] in members],
                            'notes':note,'published_cohort':ident in cohorts})
    candidate = read(OUT/'cultus_proposals.json')
    approval_path = OUT/'reviews/Cultus_Link_Review_approved.json'
    review_judgments = []
    approved_count = 0
    pending = len(candidate)
    if approval_path.exists():
        approval = read(approval_path)
        staged = Path(approval['staged_review'])
        csv_path = Path(approval['review_csv'])
        assert digest(staged) == approval['staged_review_sha256']
        assert digest(csv_path) == approval['review_csv_sha256']
        review = read(staged)
        assert review['new_selected_links'] == approval['approved_links'] and not review['conflicts']
        group = next(g for g in archive if g['identity_id'] == 'M00' and g['status'] == 'verified')
        members = set(map(key, group['members']))
        new = set(map(key, approval['approved_links']))
        assert len(new) == 32 and not (members & new)
        for g in archive:
            if g['status'] == 'verified' and g['identity_id'] != 'M00':
                assert not (set(map(key,g['members'])) & new),g['identity_id']
        for row in review['rows']:
            selected = row['selected_track_key']
            ref = {'ledger_file':str(csv_path),'sha256':approval['review_csv_sha256'],
                        'pair_id':row['proposal_id'],'from':group['seed'],'to':selected,
                        'original_status':row['review_verdict'],'notes':row['review_notes'],
                        'approval_file':str(approval_path)}
            review_judgments.append(ref)
            if selected and key(selected) in new and row['review_verdict'] == 'same':
                group['evidence_refs'].append(ref)
        group['members'] = sorted(members | new)
        group['notes'] += '. Includes 32 operator-approved P0 track selections.'
        approved_count = len(new)
        ids_reviewed = {r['proposal_id'] for r in review['rows']}
        candidate = [r for r in candidate if r['proposal_id'] not in ids_reviewed]
        pending = len(candidate)
        files.extend([approval_path, staged, csv_path])
    for r in candidate:
        ident=r['proposal_id']
        track=r['proposed_track_id']
        archive.append({'identity_id':ident,'name':'Cultus candidate','status':'candidate','seed':key(cohorts['M00'][0]['query']),
                        'members':[[r['camera'],r['clip_stem'],track]] if track is not None else [],
                        'excluded_members':[],'evidence_refs':[{'ledger_file':str(OUT/'cultus_proposals.json'),
                       'sha256':digest(OUT/'cultus_proposals.json'),'pair_id':ident,
                       'original_status':'pending human review'}],'notes':r['notes'],'published_cohort':False})
    summary={'cohort_groups':len(cohorts),
             'cohort_groups_on_3plus_in_scope_cameras':sum(len({k[0] for k in ks if k[0] not in EXCLUDED})>=3
                                                          for _,ks in cohorts.values()),
             'consolidated_verified_groups':sum(r['status']=='verified' for r in archive),
             'pending_cultus_groups':pending,'approved_cultus_links':approved_count,'held_components':len(conflicts),
             'reviewed_ledgers':len({x for x in files if x.name=='Reviewed_identity_links.json'})}
    save(OUT/'identities.json',{'groups':sorted(archive,key=lambda x:x['identity_id']),'summary':summary,
                               'held_components':conflicts,'judgments':[evidence(x) for x in judgments]+review_judgments})
    provenance(['identities.json'],['groups[], summary, held_components[], judgments[]'],
               [*files, OUT/'cultus_proposals.json'],__file__)
    print(summary)


if __name__=='__main__':
    main()
