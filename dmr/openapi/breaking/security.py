"""Changes in security requirements."""

import itertools
from collections.abc import Iterator

from dmr.openapi.breaking.documents import (
    Credential,
    Finding,
    Flow,
    Node,
    Operation,
    SecurityRequirement,
    is_case_insensitive,
    lowercase,
)
from dmr.openapi.breaking.keywords import EXTENSION_PREFIX, SECURITY
from dmr.openapi.breaking.messages import counted
from dmr.types import Json


def _credentials(name: str, scheme: Node) -> list[Credential]:
    """An OAuth client uses one of the flows."""
    if scheme.text('type') == 'oauth2':
        return _flow_credentials(scheme.child('flows'))
    return [_credential(name, scheme)]


def _credential(name: str, scheme: Node) -> Credential:
    """Schemes are the same when clients send the same things."""
    kind = scheme.text('type')
    if kind == 'apiKey':
        location = scheme.text('in')
        sent_name = scheme.text('name')
        return Credential(
            kind=kind,
            name=(
                lowercase(sent_name)
                if is_case_insensitive(location)
                else sent_name
            ),
            location=location,
        )
    if kind == 'http':
        return Credential(kind=kind, name=lowercase(scheme.text('scheme')))
    if kind == 'openIdConnect':
        return Credential(kind=kind, name=scheme.text('openIdConnectUrl'))
    return Credential(kind=kind, name=None if kind == 'mutualTLS' else name)


def _flow_credentials(flows: Node) -> list[Credential]:
    return [
        Credential(
            kind='oauth2',
            flow=Flow(
                name=name,
                authorization_url=flows.child(name).text('authorizationUrl'),
                token_url=flows.child(name).text('tokenUrl'),
                device_authorization_url=flows.child(name).text(
                    'deviceAuthorizationUrl',
                ),
            ),
        )
        for name in flows.spec
        if not name.startswith(EXTENSION_PREFIX)
    ] or [Credential(kind='oauth2')]


def _scopes(scopes: Json) -> frozenset[str]:
    listed = scopes if isinstance(scopes, list) else ()
    return frozenset(scope for scope in listed if isinstance(scope, str))


def _security_requirement(
    requirement: Node,
    schemes: Node,
) -> Iterator[SecurityRequirement]:
    """One way to authenticate for every choice of credentials."""
    choices = [
        _credentials(name, schemes.referenced(name))
        for name in requirement.spec
    ]
    for chosen in itertools.product(*choices):
        yield SecurityRequirement(
            schemes=dict(zip(requirement.spec, chosen, strict=True)),
            credentials=_required_scopes(chosen, requirement),
        )


def _required_scopes(
    chosen: tuple[Credential, ...],
    requirement: Node,
) -> dict[Credential, frozenset[str]]:
    credentials: dict[Credential, frozenset[str]] = {}
    for sent, scopes in zip(chosen, requirement.spec.values(), strict=True):
        # Several schemes can describe the same credential:
        known = credentials.get(sent, frozenset())
        credentials[sent] = known | _scopes(scopes)
    return credentials


def _security_owner(operation: Operation) -> Node:
    """Operations override the security of the whole document."""
    if operation.node.child(SECURITY).exists:
        return operation.node
    return operation.document


def _security_requirements(operation: Operation) -> list[SecurityRequirement]:
    schemes = operation.document.child('components').child('securitySchemes')
    requirements = _security_owner(operation).elements(SECURITY)
    return [
        found
        for requirement in requirements
        for found in _security_requirement(requirement, schemes)
    ] or [SecurityRequirement(schemes={}, credentials={})]


def security_changes(old: Operation, new: Operation) -> Iterator[Finding]:
    """Changes in what clients must send to authenticate."""
    new_requirements = _security_requirements(new)
    location = _security_owner(new).child(SECURITY).pointer
    for client in _security_requirements(old):
        if not any(
            requirement.is_satisfied_by(client)
            for requirement in new_requirements
        ):
            yield Finding(
                location=location,
                message=_unmet_message(client, new_requirements),
            )


def _unmet_message(
    client: SecurityRequirement,
    requirements: list[SecurityRequirement],
) -> str:
    """What the closest way to authenticate asks of old clients."""
    if not client.schemes:
        return 'authentication became required'
    closest = max(requirements, key=client.shared_with)
    dropped = client.names_missing_in(closest)
    if dropped:
        return counted(dropped, 'security scheme').message('request')
    added = closest.names_missing_in(client)
    if added:
        return f'{counted(added, "security scheme").name} became required'
    return ' and '.join(_scope_messages(client, closest))


def _scope_messages(
    client: SecurityRequirement,
    closest: SecurityRequirement,
) -> Iterator[str]:
    for sent, held in client.credentials.items():
        scopes = closest.credentials[sent] - held
        if scopes:
            required = counted(
                [f'"{scope}"' for scope in sorted(scopes)],
                'scope',
            )
            schemes = counted(client.names_sending(sent), 'security scheme')
            yield f'{required.name} became required for {schemes.name}'
