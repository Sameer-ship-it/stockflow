"""Cached access to runtime secrets stored in AWS Secrets Manager."""

from functools import lru_cache

import boto3


@lru_cache(maxsize=16)
def get_secret_string(secret_arn: str) -> str:
    """Read a secret once per Lambda execution environment without logging its value."""

    response = boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn)
    secret = response.get("SecretString")
    if not secret:
        raise ValueError("The configured Secrets Manager secret has no SecretString value")
    return secret
