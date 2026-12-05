from http import HTTPStatus

import pytest
from django.core.exceptions import DisallowedRedirect

from dmr import RedirectTo, SecureRedirectTo
from dmr.response import MAX_URL_REDIRECT_LENGTH


@pytest.mark.parametrize(
    'url',
    [
        'http://example.com',
        'https://example.com',
        'example.com/address',
        '/api/url',
    ],
)
def test_valid_redirects(*, url: str) -> None:
    """Test that valid schemes are accepted."""
    RedirectTo(url)


@pytest.mark.parametrize(
    'url',
    [
        'https://example.com',
        'example.com/address',
        '/api/url',
    ],
)
def test_valid_secure_redirects(*, url: str) -> None:
    """Test that valid schemes are accepted for safe redirects."""
    SecureRedirectTo(url)


def test_invalid_secure_redirect() -> None:
    """Test that http secure redirects are not possible."""
    with pytest.raises(DisallowedRedirect, match="with protocol 'http'"):
        SecureRedirectTo('http://url.com')


@pytest.mark.parametrize('redirect_cls', [RedirectTo, SecureRedirectTo])
def test_invalid_redirect_length(
    *,
    redirect_cls: type[RedirectTo | SecureRedirectTo],
) -> None:
    """We can't redirect to very long urls."""
    long_url = 'a' * MAX_URL_REDIRECT_LENGTH
    with pytest.raises(DisallowedRedirect, match='Unsafe redirect exceeding'):
        redirect_cls(f'https://{long_url}.com')


@pytest.mark.parametrize('redirect_cls', [RedirectTo, SecureRedirectTo])
def test_invalid_redirect_scheme(
    *,
    redirect_cls: type[RedirectTo | SecureRedirectTo],
) -> None:
    """We can't redirect to untrusted protocols."""
    with pytest.raises(DisallowedRedirect, match='with protocol'):
        redirect_cls('custom://example.com')


@pytest.mark.parametrize('redirect_cls', [RedirectTo, SecureRedirectTo])
def test_invalid_status_code(
    *,
    redirect_cls: type[RedirectTo | SecureRedirectTo],
) -> None:
    """We can't redirect with wrong status code."""
    with pytest.raises(DisallowedRedirect, match='3xx statuses'):
        redirect_cls('https://example.com', status_code=HTTPStatus.BAD_REQUEST)
    with pytest.raises(DisallowedRedirect, match='3xx statuses'):
        redirect_cls('https://example.com', status_code=HTTPStatus.IM_USED)
