"""Decide whether one connected ChatGPT account may use included usage."""
from dataclasses import dataclass
import hashlib
import json
from math import isfinite


@dataclass(frozen=True)
class CostTerms:
    subject: str
    client_id: str
    valid_until: float
    paid_credits_blocked: bool
    auto_recharge_blocked: bool
    evidence: str = 'provider'


class SubscriptionAccess:
    def __init__(self, read_session, read_terms, clock):
        self.read_session = read_session
        self.read_terms = read_terms
        self.clock = clock

    def _evaluate(self):
        session = self.read_session()
        now = self.clock()
        if not session.get('linked'):
            return 'not_connected', None
        identity = (session.get('subject'), session.get('client_id'), session.get('grant'))
        if not all(identity) or not session.get('permitted'):
            return 'permission_required', None
        admission = session.get('admission')
        if admission in ('reconnect','permission_required','limit_reached','unavailable'):
            return admission, None
        if session.get('expires',0) <= now and not session.get('renewable'):
            return 'reconnect', None
        if (admission != 'accepted' or not 0 <= now-session.get('checked_at',0) < 600
                or session.get('expires',0) <= now):
            return 'check_required', None
        terms = self.read_terms(identity[0],identity[1])
        if (not terms or (terms.subject,terms.client_id) != identity[:2]
                or not isfinite(terms.valid_until) or terms.valid_until <= now
                or terms.paid_credits_blocked is not True or terms.auto_recharge_blocked is not True):
            return 'cost_unverified', None
        return 'ready', identity

    def status(self):
        state,_ = self._evaluate()
        result=dict(state=state,linked=state!='not_connected',included_only=state=='ready')
        if state=='ready':
            session=self.read_session()
            terms=self.read_terms(session.get('subject'),session.get('client_id'))
            result['cost_evidence']=terms.evidence if terms else None
        return result

    def for_request(self):
        state,identity = self._evaluate()
        if state != 'ready':
            return lambda:False
        return lambda:self._evaluate()==('ready',identity)

    def ready_binding(self):
        """Bind a queued click to the same authorized grant without storing credentials."""
        state, identity = self._evaluate()
        if state == 'ready':
            return hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        return None
