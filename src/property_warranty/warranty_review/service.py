from hashlib import sha256

from ..building_permissions.conditions import has_grant
from ..contracts import encode
from .contracts import AMENDED, CORRECTION_REQUIRED, NO_CORRECTION, UPHELD, WITHDRAWN

DEFAULT_CORRECTION = {'team': 'Warranty Desk', 'action': 'Issue a corrected reply for the invalidated citations.'}


def correction_channel(clause_rules):
    directory = clause_rules.get('cite_handoff_directory', {})
    if not isinstance(directory, dict):
        return dict(DEFAULT_CORRECTION)
    action = directory.get('default')
    if not isinstance(action, dict) or set(action) != {'team', 'action'} or any(
        not isinstance(value, str) or not value.strip() for value in action.values()
    ):
        return dict(DEFAULT_CORRECTION)
    return dict(action)


def cited_disposition(citation, warranty_provision):
    if warranty_provision is None:
        return WITHDRAWN, None
    text = warranty_provision.get('text')
    clause_begin, end = citation['span']
    upheld = isinstance(text, str) and text[clause_begin:end] == citation['quote']
    return (UPHELD if upheld else AMENDED), warranty_provision['_revision']


def plan_warranty_review(statement, clause_edition, clause_as_of):
    records = {warranty_provision['id']: warranty_provision for warranty_provision in clause_edition.warranty_provision_records}
    basis = []
    invalidated = []
    for citation in statement.get('citations') or ():
        verdict, current_clause = cited_disposition(citation, records.get(citation['id']))
        if verdict != UPHELD:
            invalidated.append(citation['id'])
        basis.append({'warranty_clause': citation['id'], 'row_version': citation['row_version'],
                      'current_row_version': current_clause, 'disposition': verdict, 'quote': citation['quote']})
    cited = {entry['warranty_clause'] for entry in basis}
    original_release = statement['release']
    unapplied = sorted(warranty_provision['id'] for warranty_provision in clause_edition.warranty_provision_records
                       if warranty_provision['_revision'] > original_release and warranty_provision['id'] not in cited)
    if not basis:
        summary = 'no-cited-basis'
    elif invalidated:
        summary = 'cited-basis-invalidated'
    else:
        summary = 'cited-basis-upheld'
    decision = {'request_id': statement['request_id'], 'receipt': statement['receipt'], 'state': statement['state'],
                'original_release': original_release, 'original_at': statement['at'],
                'reviewed_release': clause_edition.clause_edition_id, 'reviewed_at': clause_as_of,
                'decision': CORRECTION_REQUIRED if invalidated else NO_CORRECTION, 'summary': summary,
                'basis': basis, 'unapplied_changes': unapplied}
    if invalidated:
        grounds = sorted({entry['warranty_clause'] + ':' + entry['disposition'] for entry in basis if entry['disposition'] != UPHELD})
        decision['correction'] = correction_channel(clause_edition.clause_rules) | {
            'todo': 'issue-correction', 'grounds': grounds,
            'correction_id': sha256(encode([statement['request_id'], clause_edition.clause_edition_id]).encode()).hexdigest()[:24]}
    return decision


def present_warranty_review(decision, clause_edition, actor):
    records = {warranty_provision['id']: warranty_provision for warranty_provision in clause_edition.warranty_provision_records}
    basis = []
    withheld = 0
    for entry in decision['basis']:
        warranty_provision = records.get(entry['warranty_clause'])
        if warranty_provision is not None and has_grant(warranty_provision, actor):
            basis.append(dict(entry))
        else:
            withheld += 1
            basis.append({key: value for key, value in entry.items() if key != 'quote'} | {'quote_withheld': True})
    presented = dict(decision) | {'basis': basis}
    if withheld:
        presented['notes'] = ['citation-text-withheld-by-authority']
    return presented
