from dataclasses import dataclass

from ..contracts import Rejected, identifier, integer, object_value

FIELDS = {'request_id', 'at'}

UPHELD = 'clause-upheld'
AMENDED = 'clause-amended'
WITHDRAWN = 'clause-withdrawn'
NO_CORRECTION = 'no-correction'
CORRECTION_REQUIRED = 'correction-required'


@dataclass(frozen=True)
class WarrantyReviewScope:
    clause_token: str
    clause_as_of: int

    @classmethod
    def from_body(cls, clause_request_body):
        data = object_value(clause_request_body, 'review')
        unknown = data.keys() - FIELDS
        if unknown:
            raise Rejected('unknown-fields', 'unsupported review fields: ' + ', '.join(sorted(unknown)))
        return cls(identifier(data.get('request_id'), 'request_id'), integer(data.get('at'), 'at'))
