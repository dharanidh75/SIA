"""Store only the validated response and a digest, never the raw request."""

import hashlib

from fastapi import HTTPException


def once(accounts, learner_id, key, body, model, submit):
    if not key:
        return submit()
    accounts.require(learner_id)
    digest = hashlib.sha256(
        (model.__name__ + body.model_dump_json()).encode()
    ).hexdigest()
    previous = accounts.receipt(learner_id, key)
    if previous:
        if previous.fingerprint != digest:
            raise HTTPException(409, "Answer key already used")
        return model.model_validate_json(previous.result)
    result = submit()
    accounts.record(learner_id, key, digest, result.model_dump_json())
    return result
