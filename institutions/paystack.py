"""Small server-only Paystack adapter. Never persist provider authorization payloads."""
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from django.conf import settings
from rest_framework.exceptions import APIException


class PaymentUnavailable(APIException):
    status_code = 503
    default_detail = 'Payment is currently unavailable. Please try again or contact Madaar.'


def secret_key(mode=None):
    mode = mode or settings.MADAAR_PAYSTACK_MODE
    if mode not in {'test', 'live'}:
        raise PaymentUnavailable()
    key = getattr(settings, f'MADAAR_PAYSTACK_{mode.upper()}_SECRET_KEY', '')
    if not key.startswith(f'sk_{mode}_'):
        raise PaymentUnavailable()
    return key


def request(path, payload=None, *, mode=None):
    key = secret_key(mode)
    body = None if payload is None else json.dumps(payload).encode()
    req = Request('https://api.paystack.co/' + path, data=body,
                  headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=10) as response:
            result = json.load(response)
        if result.get('status') is not True or not isinstance(result.get('data'), dict):
            raise PaymentUnavailable()
        return result['data']
    except (HTTPError, URLError, TimeoutError, ValueError, OSError):
        raise PaymentUnavailable() from None


def verify(reference, mode):
    return request('transaction/verify/' + quote(reference, safe=''), mode=mode)


def subscription(code, mode):
    return request('subscription/' + quote(code, safe=''), mode=mode)


def transaction_by_id(identifier, mode):
    return request('transaction/' + quote(str(identifier), safe=''), mode=mode)


def authorization_url(value):
    parsed = urlparse(value or '')
    if parsed.scheme != 'https' or parsed.hostname != 'checkout.paystack.com' or parsed.username or parsed.password:
        raise PaymentUnavailable()
    return value
