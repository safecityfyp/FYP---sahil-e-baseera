"""Materialize the explicit operator approval for the selected Cultus tracks."""
import argparse
from pathlib import Path
import subprocess
import sys
from common import OUT, PREP, read, digest, save, provenance


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('review_csv', type=Path)
    parser.add_argument('--approved-count', type=int, required=True)
    args = parser.parse_args()
    base = OUT/'reviews/identities_before_cultus_review.json'
    staged = OUT/'reviews/Cultus_Link_Review_validated.json'
    approval = OUT/'reviews/Cultus_Link_Review_approved.json'
    expected = read(staged)
    assert expected['review_sha256'] == digest(args.review_csv)
    assert not expected['conflicts'] and len(expected['new_selected_links']) == args.approved_count == 32
    if not base.exists():
        base.write_bytes((OUT/'identities.json').read_bytes())
    subprocess.run([sys.executable,str(PREP/'stage_cultus_review.py'),str(args.review_csv),
                    '--identity-snapshot',str(base)],check=True)
    staged_data = read(staged)
    assert staged_data['new_selected_links'] == expected['new_selected_links'] and not staged_data['conflicts']
    save(approval, {
        'identity_id': 'M00', 'authorization': 'Operator approved the 32 selected links on 3 December 2026',
        'staged_review': str(staged), 'staged_review_sha256': digest(staged),
        'review_csv': str(args.review_csv), 'review_csv_sha256': digest(args.review_csv),
        'approved_links': staged_data['new_selected_links'],
        'original_app_snapshot_sha256': digest(base),
        'scope': 'Selected positive tracks only. Fragment remarks remain evidence.'
    })
    provenance([base.relative_to(OUT).as_posix(),approval.relative_to(OUT).as_posix()],
               ['app identity snapshot before approval','operator authorization and exact approved track keys'],
               [args.review_csv,staged],__file__)


if __name__=='__main__':
    main()
