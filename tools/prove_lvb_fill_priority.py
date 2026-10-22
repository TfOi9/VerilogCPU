#!/usr/bin/env python3
"""Exhaust the per-entry priority proof using symbolic payload identities."""
import itertools
import json
from pathlib import Path

rows = []
for old_valid, fill, same_store, same_request, invalidate_store, invalidate_request, word_commit, partial_commit in itertools.product((False, True), repeat=8):
    if same_store and not invalidate_store:
        continue
    if same_request and not invalidate_request:
        continue
    if word_commit and partial_commit:
        continue
    old = [old_valid, 'previous' if old_valid else 'reference_hidden']
    new = [old_valid, 'previous' if old_valid else 'candidate_hidden']
    if fill and not same_store and not same_request:
        old = [True, 'response']
    if fill:
        new = [True, 'response']
    if invalidate_store or invalidate_request:
        old[0] = False
        new[0] = False
    if word_commit:
        old = [True, 'committed_store']
        new = [True, 'committed_store']
    elif partial_commit:
        old[0] = False
        new[0] = False
    assert old[0] == new[0]
    assert not old[0] or old[1] == new[1]
    rows.append(dict(old_valid=old_valid, fill=fill, same_store=same_store,
                     same_request=same_request, invalidate_store=invalidate_store,
                     invalidate_request=invalidate_request, word_commit=word_commit,
                     partial_commit=partial_commit, result_valid=new[0],
                     result_payload=new[1] if new[0] else 'unobservable'))
print(json.dumps(dict(completed=True, passed=True, combinations=len(rows),
                     abstraction='One target entry; a payload symbol represents both tag and data. Same-word conflicts imply same hash invalidation. Commit is last. Other entries are unchanged.',
                     rows=rows), indent=2))
