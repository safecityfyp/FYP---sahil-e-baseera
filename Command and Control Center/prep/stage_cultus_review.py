"""Validate and stage an operator review without changing identity membership."""
import argparse
from collections import Counter
from pathlib import Path
from common import OUT, BATCH, read, rows, key, save, digest, provenance, clip_inventory


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('review_csv')
    parser.add_argument('--identity-snapshot', type=Path, default=OUT/'identities.json')
    args = parser.parse_args()
    proposals_path = OUT / 'cultus_proposals.json'
    identities_path = args.identity_snapshot
    proposals = {r['proposal_id']: r for r in read(proposals_path)}
    identities = read(identities_path)
    m00 = next(r for r in identities['groups'] if r['identity_id'] == 'M00')
    current = set(map(key, m00['members']))
    other_verified = {
        key(member): group['identity_id']
        for group in identities['groups']
        if group['status'] == 'verified' and group['identity_id'] != 'M00'
        for member in group['members']
    }
    verdicts = rows(args.review_csv)
    assert len(verdicts) == len(proposals) == len({r['proposal_id'] for r in verdicts})
    assert {r['proposal_id'] for r in verdicts} == proposals.keys()
    inventory = clip_inventory()
    records, conflicts, manifest_paths = [], [], set()
    for row in verdicts:
        proposal = proposals[row['proposal_id']]
        cam, clip = row['camera'], row['clip_stem']
        assert (cam, clip) == (proposal['camera'], proposal['clip_stem']), row
        assert row['proposed_track_id'] == str(proposal['proposed_track_id'] or ''), row
        status = row['verdict']
        assert status in {'same', 'different', 'unsure'}, row
        selected = int(row['selected_track_id']) if row['selected_track_id'] else None
        assert status != 'same' or selected is not None, row
        shown = {c['track_id']: c for c in proposal['candidates']}
        candidate = None
        if selected is not None:
            assert selected in shown, row
            candidate = (cam, clip, selected)
            track_path = Path(inventory[(cam, clip)]['canonical_output']) / 'Data/tracks.csv'
            manifest_paths.add(track_path)
            assert any(int(t['track_id']) == selected and t['track_class'] == 'car' for t in rows(track_path)), row
            if status == 'same' and candidate in other_verified:
                conflicts.append({'proposal_id': row['proposal_id'], 'track_key': candidate,
                                  'existing_identity': other_verified[candidate]})
            if status == 'different' and candidate in current:
                conflicts.append({'proposal_id': row['proposal_id'], 'track_key': candidate,
                                  'existing_identity': 'M00'})
        records.append({
            'proposal_id': row['proposal_id'], 'camera': cam, 'clip_stem': clip,
            'proposed_track_id': proposal['proposed_track_id'], 'selected_track_key': candidate,
            'review_verdict': status, 'review_notes': row['notes'],
            'review_scope': 'selected track' if candidate else 'no track selected',
            'shown_track_ids': sorted(shown),
            'best_crop': shown[selected]['best_crop'] if selected is not None else None,
        })
    accepted = {tuple(r['selected_track_key']) for r in records if r['review_verdict'] == 'same'}
    path = 'reviews/Cultus_Link_Review_validated.json'
    save(OUT / path, {
        'status': 'validated, awaiting approval to publish', 'identity_id': 'M00', 'seed': m00['seed'],
        'review_csv': args.review_csv, 'review_sha256': digest(args.review_csv),
        'proposals_sha256': digest(proposals_path), 'counts': Counter(r['review_verdict'] for r in records),
        'new_selected_links': sorted(accepted - current), 'conflicts': conflicts,
        'notes_policy': 'Retain fragment remarks as evidence. Only explicitly selected IDs are staged for membership.',
        'rows': records,
    })
    provenance([path], ['validated per-proposal reviewer verdicts and proposed M00 membership changes'],
               [args.review_csv, proposals_path, identities_path, BATCH, *manifest_paths], __file__)
    print(len(records), 'validated rows;', len(accepted - current), 'new selected same-vehicle links;', len(conflicts), 'conflicts')


if __name__ == '__main__':
    main()
