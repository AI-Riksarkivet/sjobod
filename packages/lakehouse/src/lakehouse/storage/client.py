"""The boto3 S3 client for any S3-compatible store.

A client signs only with the key pair its caller passes. It never looks for a credential in its surroundings.
"""

import os
from functools import cache
from typing import TYPE_CHECKING, Any, Final

import boto3
from botocore.config import Config
from botocore.session import Session as BotocoreSession
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from lakehouse.storage.credential import S3KeyPair
from lakehouse.storage.errors import MissingStoreCredentialError


if TYPE_CHECKING:
    from boto3.session import Session
    from mypy_boto3_s3.client import S3Client as _BotoS3Client


#: The boto3 S3 client's type, named here because `mypy_boto3_s3` is installed for type checking only.
type S3Client = _BotoS3Client

#: The connections a client's pool keeps: as many as the widest fan-out that shares one client,
#: `lakehouse.storage.stored_objects.identities`. A smaller pool closes the others and opens them again.
MAX_POOL_CONNECTIONS: Final = 16

#: The region signed for when nobody names one; the ambient `AWS_REGION` is never used. It is the one RustFS serves.
DEFAULT_REGION: Final = "us-east-1"


class _TlsSettings(BaseSettings):
    """The CA file the deployment names for its store; an empty variable counts as unset."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore", env_ignore_empty=True)

    ca_bundle: str | None = Field(default=None, validation_alias="SJOBOD_S3_CA_BUNDLE")


def ca_bundle() -> str | None:
    """The CA file the store and its STS are verified against, for botocore's `verify`.

    On `None` botocore takes the file `AWS_CA_BUNDLE` names, then the one `REQUESTS_CA_BUNDLE` names, then its own roots.
    """
    return _TlsSettings().ca_bundle


def s3_client(endpoint: str | None, *, key_pair: S3KeyPair, region: str | None = None) -> S3Client:
    """Build an S3 client for the store at `endpoint`, signed by `key_pair`.

    `None` is AWS's own endpoint for the region. An endpoint the environment names is ignored: it would be sent the signed
    requests and the bytes.

    Raises:
        TypeError: `key_pair` is not an `S3KeyPair`.
        MissingStoreCredentialError: `key_pair` has no key id or no secret.
    """
    signing = _signing(key_pair)
    cfg = Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},  # RustFS refuses virtual-hosted signing
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        retries={"max_attempts": 3, "mode": "adaptive"},
        connect_timeout=10,
        read_timeout=60,
        max_pool_connections=MAX_POOL_CONNECTIONS,
    )
    if endpoint is None:
        # Ignore `AWS_ENDPOINT_URL` and its like. The option is missing from botocore's type stub, hence the map.
        unlisted: dict[str, Any] = {"ignore_configured_endpoint_urls": True}
        cfg = cfg.merge(Config(**unlisted))
    return aws_session().client(
        "s3",
        endpoint_url=endpoint,
        region_name=region or DEFAULT_REGION,
        config=cfg,
        verify=ca_bundle(),
        aws_access_key_id=signing.aws_access_key_id,
        aws_secret_access_key=signing.aws_secret_access_key,
        aws_session_token=signing.aws_session_token,
    )


@cache
def aws_session() -> Session:
    """The process's one boto3 session, which reads no profile and no shared file.

    boto3's default session follows `AWS_PROFILE` and the files the environment names, so one variable could change every
    client, or stop them from being built. It is built once because a session is slow to build.
    """
    # Each entry is (config file key, environment variables, default, converter).
    unread = {
        "profile": (None, None, None, None),
        "config_file": (None, None, os.devnull, None),
        "credentials_file": (None, None, os.devnull, None),
    }
    return boto3.session.Session(botocore_session=BotocoreSession(session_vars=unread))


class _Signing(BaseModel):
    """The credential arguments a boto3 client is built with."""

    model_config = ConfigDict(frozen=True)

    aws_access_key_id: str
    aws_secret_access_key: str = Field(repr=False)
    aws_session_token: str | None = Field(default=None, repr=False)


def _signing(key_pair: S3KeyPair) -> _Signing:
    """The credential arguments for `key_pair`.

    A pair that lacks a half is refused, because botocore would sign with whatever its default chain finds.

    Raises:
        TypeError: `key_pair` is not an `S3KeyPair`.
        MissingStoreCredentialError: `key_pair` has no key id or no secret.
    """
    if not isinstance(key_pair, S3KeyPair):
        raise TypeError(f"a store client signs with an S3KeyPair, not {type(key_pair).__name__}")
    secret = key_pair.secret_access_key.get_secret_value()
    if missing := [name for name, value in (("access_key_id", key_pair.access_key_id), ("secret_access_key", secret)) if not value]:
        raise MissingStoreCredentialError(f"the key pair names no {' and no '.join(missing)}, so no store client is built")
    token = key_pair.session_token.get_secret_value() if key_pair.session_token is not None else None
    return _Signing(aws_access_key_id=key_pair.access_key_id, aws_secret_access_key=secret, aws_session_token=token or None)


__all__ = [
    "DEFAULT_REGION",
    "MAX_POOL_CONNECTIONS",
    "S3Client",
    "aws_session",
    "ca_bundle",
    "s3_client",
]
