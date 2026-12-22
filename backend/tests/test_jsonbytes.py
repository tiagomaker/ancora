import json
import math
import uuid

from ancora.services.events import sse
from ancora.services.jsonbytes import dumps


def test_sse_frame_is_one_line_of_utf8_json():
    frame = sse("token", {"text": "Olá,\nnão há taxa"})
    assert frame == 'event: token\ndata: {"text":"Olá,\\nnão há taxa"}\n\n'.encode()


def test_ids_become_strings():
    document_id = uuid.uuid4()
    assert json.loads(dumps({"document_id": document_id})) == {"document_id": str(document_id)}


def test_a_score_that_is_not_a_number_is_still_valid_json():
    assert dumps({"score": math.nan, "best": math.inf}) == b'{"score":null,"best":null}'
