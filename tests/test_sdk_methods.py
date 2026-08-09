from exchange.signer import sign


def test_request_signature_is_deterministic():
    assert sign("secret", "payload") == (
        "b82fcb791acec57859b989b430a826488ce2e479fdf92326bd0a2e8375a42ba4"
    )
